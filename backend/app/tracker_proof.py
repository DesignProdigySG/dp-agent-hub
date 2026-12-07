"""Proof for the event tracker: screenshots, signed quotes, receipt photos and links that back
up an event or one of its plan lines.

Files are kept on disk under data_dir/proof/<event id>/<proof id> (on the server, the hub-data
volume, so its backups must include it). A file's type is checked from its first bytes, not
just its name, and it is served only to signed-in people: images and PDFs open in the browser,
anything else downloads. Adding and removing proof is written to the event's change log.
"""

import io
import re
import zipfile
from pathlib import Path

from app.config import get_settings
from app.db import PlanItem, TrackerChange, TrackerProof, audit, session
from app.events.schema import utcnow
from app.tracker import TrackerError, _clean, _event, proof_out

MAX_BYTES = 15 * 1024 * 1024
TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
    ".heic": "image/heic", ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".eml": "message/rfc822", ".txt": "text/plain",
}
INLINE = {"image/png", "image/jpeg", "image/webp", "application/pdf"}  # shown in the browser
_HEIC = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"mif1", b"msf1"}


def proof_dir() -> Path:
    return get_settings().data_dir / "proof"


def _zip_has(data: bytes, prefix: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return any(n.startswith(prefix) for n in z.namelist())
    except zipfile.BadZipFile:
        return False


def _looks_like(ext: str, data: bytes) -> bool:
    """Whether the bytes really are what the file name says."""
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".heic":
        return data[4:8] == b"ftyp" and data[8:12] in _HEIC
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".docx":
        return data.startswith(b"PK\x03\x04") and _zip_has(data, "word/")
    if ext == ".xlsx":
        return data.startswith(b"PK\x03\x04") and _zip_has(data, "xl/")
    return b"\x00" not in data[:65536]  # .eml and .txt: plain text


def _check_file(filename: str, data: bytes) -> tuple[str, str]:
    """(clean name, mime type), or TrackerError."""
    name = re.sub(r"[\\/\x00-\x1f\"]", "_", filename).strip()[:200] or "proof"
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    if ext not in TYPES:
        raise TrackerError(f"{name}: use an image (PNG, JPG, WEBP, HEIC), PDF, Word, Excel, "
                           "email (.eml) or text file.", 415)
    if len(data) > MAX_BYTES:
        raise TrackerError(f"{name} is over {MAX_BYTES // 1024 // 1024} MB.", 413)
    if not data:
        raise TrackerError(f"{name} is empty.")
    if not _looks_like(ext, data):
        raise TrackerError(f"{name} isn't really a {ext[1:].upper()} file.", 415)
    return name, TYPES[ext]


def _line(db, event_id: str, plan_item_id: str | None) -> PlanItem | None:
    if not plan_item_id:
        return None
    item = db.get(PlanItem, plan_item_id)
    if item is None or item.event_id != event_id:
        raise TrackerError("No such plan line on this event.", 404)
    return item


def _log(db, event_id: str, text: str) -> None:
    db.add(TrackerChange(event_id=event_id, source="manual", summary=text, fields=[text],
                         at=utcnow()))


def add_file(event_id: str, filename: str, data: bytes, *, plan_item_id: str | None = None,
             note: str = "", added_by: str = "person") -> dict:
    name, mime = _check_file(filename, data)
    with session() as db:
        ev = _event(db, event_id)
        item = _line(db, ev.id, plan_item_id)
        pr = TrackerProof(event_id=ev.id, plan_item_id=item.id if item else None, kind="file",
                          filename=name, mime=mime, size=len(data), note=_clean(note)[:300],
                          added_by=added_by)
        path = proof_dir() / ev.id / pr.id
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            where = f"{item.area} / {item.field}" if item else "Event"
            _log(db, ev.id, f"{where}: proof added ({name})")
            db.add(pr)
            db.commit()
            db.refresh(pr)
        except Exception:
            path.unlink(missing_ok=True)
            raise
    audit("tracker_proof_added", f"{ev.id}: {name}", data={"event_id": ev.id, "proof": pr.id})
    return proof_out(pr)


def add_link(event_id: str, url: str, *, plan_item_id: str | None = None, note: str = "",
             added_by: str = "person") -> dict:
    url = url.strip()
    if not re.match(r"^https://\S+$", url) or len(url) > 1000:
        raise TrackerError("A proof link must start with https://")
    with session() as db:
        ev = _event(db, event_id)
        item = _line(db, ev.id, plan_item_id)
        pr = TrackerProof(event_id=ev.id, plan_item_id=item.id if item else None, kind="link",
                          url=url, note=_clean(note)[:300], added_by=added_by)
        where = f"{item.area} / {item.field}" if item else "Event"
        _log(db, ev.id, f"{where}: proof link added")
        db.add(pr)
        db.commit()
        db.refresh(pr)
    audit("tracker_proof_added", f"{ev.id}: {url[:200]}", data={"event_id": ev.id,
                                                                  "proof": pr.id})
    return proof_out(pr)


def get(proof_id: str) -> tuple[TrackerProof, Path | None]:
    """The proof and, for a file, where it is on disk."""
    with session() as db:
        pr = db.get(TrackerProof, proof_id)
    if pr is None:
        raise TrackerError("No such proof.", 404)
    if pr.kind != "file":
        return pr, None
    path = proof_dir() / pr.event_id / pr.id
    if not path.is_file():
        raise TrackerError("This proof's file is missing on the server.", 404)
    return pr, path


def remove(proof_id: str) -> None:
    with session() as db:
        pr = db.get(TrackerProof, proof_id)
        if pr is None:
            raise TrackerError("No such proof.", 404)
        item = db.get(PlanItem, pr.plan_item_id) if pr.plan_item_id else None
        where = f"{item.area} / {item.field}" if item else "Event"
        what = pr.filename if pr.kind == "file" else pr.url[:120]
        _log(db, pr.event_id, f"{where}: proof removed ({what})")
        db.delete(pr)
        db.commit()
    if pr.kind == "file":
        (proof_dir() / pr.event_id / pr.id).unlink(missing_ok=True)
    audit("tracker_proof_removed", f"{pr.event_id}: {what}", data={"event_id": pr.event_id})
