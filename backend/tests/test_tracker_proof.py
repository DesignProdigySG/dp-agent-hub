"""Proof on the event tracker: files checked by their bytes, served to signed-in people only."""

import io
import zipfile

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n%fake but starts right\n"


def _setup(client):
    r = client.post("/api/tracker/events", json={"id": "gala", "name": "Gala"})
    assert r.status_code == 201, r.text
    client.post("/api/tracker/events/gala/update", json={"plan": [
        {"areas": ["Venue"], "field": "room", "value": "Ballroom", "status": "locked"}]})
    return client.get("/api/tracker/events/gala").json()["plan"][0]["id"]


def test_upload_view_and_remove_proof(client, env):
    from pathlib import Path

    line = _setup(client)
    assert client.get("/api/tracker/events/gala").json()["locked_without_proof"] == 1

    r = client.post("/api/tracker/events/gala/proof/file",
                    files={"file": ("signed.pdf", PDF, "application/pdf")},
                    data={"plan_item_id": line, "note": "Signed booking"})
    assert r.status_code == 201, r.text
    pdf = r.json()
    r = client.post("/api/tracker/events/gala/proof/file",
                    files={"file": ("chat.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    r = client.post("/api/tracker/events/gala/proof/link",
                    json={"url": "https://mail.google.com/x", "plan_item_id": line})
    assert r.status_code == 201, r.text

    snap = client.get("/api/tracker/events/gala").json()
    assert [p["kind"] for p in snap["plan"][0]["proof"]] == ["file", "link"]
    assert snap["proof"][0]["filename"] == "chat.png"  # event-level
    assert snap["locked_without_proof"] == 0
    assert any(c["summary"] == "Venue / room: proof added (signed.pdf)"
               for c in snap["changes"])

    r = client.get(f"/api/tracker/proof/{pdf['id']}")
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline")
    assert r.headers["x-content-type-options"] == "nosniff"

    path = Path(env["DATA_DIR"]) / "proof" / "gala" / pdf["id"]
    assert path.is_file()
    assert client.delete(f"/api/tracker/proof/{pdf['id']}").status_code == 204
    assert not path.exists()
    assert client.get(f"/api/tracker/proof/{pdf['id']}").status_code == 404
    assert any(c["summary"].startswith("Venue / room: proof removed")
               for c in client.get("/api/tracker/events/gala").json()["changes"])


def test_wrong_types_and_sizes_are_refused(client):
    from app import tracker_proof

    _setup(client)

    def up(name, data):
        return client.post("/api/tracker/events/gala/proof/file",
                           files={"file": (name, data, "application/octet-stream")})

    assert up("run.exe", b"MZ...").status_code == 415
    assert up("fake.pdf", PNG).status_code == 415  # the name says PDF, the bytes don't
    assert up("big.png", PNG + b"\x00" * tracker_proof.MAX_BYTES).status_code == 413
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w/>")
    assert up("quote.docx", buf.getvalue()).status_code == 201
    assert up("quote.xlsx", buf.getvalue()).status_code == 415  # a Word file named .xlsx
    assert client.post("/api/tracker/events/gala/proof/link",
                       json={"url": "http://insecure.example"}).status_code == 422
    assert client.post("/api/tracker/events/gala/proof/file", files={"file": ("a.png", PNG)},
                       data={"plan_item_id": "pln_nope"}).status_code == 404


def test_proof_needs_sign_in(client, anon):
    _setup(client)
    pid = client.post("/api/tracker/events/gala/proof/file",
                      files={"file": ("a.png", PNG, "image/png")}).json()["id"]
    r = client.get(f"/api/tracker/proof/{pid}")
    assert r.status_code == 200
    client.post("/api/auth/logout")
    assert anon.get(f"/api/tracker/proof/{pid}").status_code == 401
    assert anon.post("/api/tracker/events/gala/proof/file",
                     files={"file": ("a.png", PNG, "image/png")}).status_code == 401
    assert anon.delete(f"/api/tracker/proof/{pid}").status_code == 401


def test_a_removed_lines_proof_stays_on_the_event(client):
    line = _setup(client)
    client.post("/api/tracker/events/gala/proof/link",
                json={"url": "https://mail.google.com/x", "plan_item_id": line, "note": "mail"})
    assert client.delete(f"/api/tracker/events/gala/plan/{line}").status_code == 204
    [proof] = client.get("/api/tracker/events/gala").json()["proof"]
    assert proof["note"] == "(was on Venue / room) mail"
