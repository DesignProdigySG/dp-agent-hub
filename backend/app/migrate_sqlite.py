"""Move a hub from SQLite (a laptop) into Postgres (the server): a one-off copy.

Run it on the server, with the backend stopped (docs/deploy-server.md, "Moving a laptop hub
to the server"):

    docker compose run --rm backend python -m app.migrate_sqlite /data/laptop-hub.db

It brings the Postgres schema up to date (Alembic), then copies every table in one
transaction: if anything fails, nothing is written. It refuses to write into a database that
already has rows, unless --wipe is given (which empties the hub's tables first). Afterwards it
compares row counts and checks that the stored secrets open with this server's
HUB_SECRET_KEY (which must be the laptop's data/secret.key).

Only hub.db is copied. Agent memories (store.db) and paused runs (checkpoints.db) are not:
finish or reject any run awaiting approval before moving.
"""

import argparse
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlmodel import SQLModel

from app import db as hubdb  # noqa: F401  (registers every table on SQLModel.metadata)
from app.config import get_settings

BATCH = 1000


def _clean(v: Any) -> Any:
    """Postgres refuses NUL characters in text and JSON; SQLite doesn't mind them."""
    if isinstance(v, str):
        return v.replace("\x00", "")
    if isinstance(v, list):
        return [_clean(x) for x in v]
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    return v


def _row(row: sa.Row, tz_cols: set[str]) -> dict[str, Any]:
    out = {}
    for k, v in row._mapping.items():
        # SQLite gives back naive datetimes; the hub always stored UTC
        if k in tz_cols and isinstance(v, datetime) and v.tzinfo is None:
            v = v.replace(tzinfo=UTC)
        out[k] = _clean(v)
    return out


def _batches(rows: Iterable[dict], size: int = BATCH):
    batch = []
    for r in rows:
        batch.append(r)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _counts(conn: sa.Connection, tables: list[sa.Table]) -> dict[str, int]:
    return {t.name: conn.execute(sa.select(sa.func.count()).select_from(t)).scalar_one()
            for t in tables}


def _key_check(conn: sa.Connection) -> str:
    """Do the copied secrets open with this server's key? Never creates a key."""
    from cryptography.fernet import Fernet, InvalidToken

    s = get_settings()
    path = s.data_dir / "secret.key"
    key = s.hub_secret_key.encode() if s.hub_secret_key else (
        path.read_bytes().strip() if path.exists() else None)
    t = hubdb.AppSetting.__table__
    secrets = conn.execute(sa.select(t.c.key, t.c.value).where(t.c.secret.is_(True))).all()
    if not secrets:
        return "no stored secrets to check"
    if key is None:
        return ("WARNING: HUB_SECRET_KEY isn't set. Set it to the laptop's data/secret.key "
                "before starting the hub, or the saved API keys can't be read.")
    f = Fernet(key)
    bad = []
    for name, value in secrets:
        try:
            f.decrypt(value.encode())
        except InvalidToken:
            bad.append(name)
    if bad:
        return (f"WARNING: {len(bad)} of {len(secrets)} stored secrets don't open with this "
                f"server's HUB_SECRET_KEY ({', '.join(bad)}). Set HUB_SECRET_KEY to the "
                "laptop's data/secret.key, or re-enter them in Settings.")
    return f"all {len(secrets)} stored secrets open with this server's key"


def migrate(source: Path, wipe: bool = False, log=print) -> dict[str, int]:
    settings = get_settings()
    if not settings.is_postgres:
        raise SystemExit("DATABASE_URL must point at the server's Postgres.")
    if not source.is_file():
        raise SystemExit(f"No SQLite file at {source}.")

    hubdb.init_db()  # Alembic: the schema at head
    dst = hubdb.get_engine()
    src = sa.create_engine(f"sqlite:///file:{source}?mode=ro&uri=true")
    tables = [t for t in SQLModel.metadata.sorted_tables]  # parents before children

    src_cols = {name: {c["name"] for c in sa.inspect(src).get_columns(name)}
                for name in sa.inspect(src).get_table_names()}
    dst_cols = {name: {c["name"] for c in sa.inspect(dst).get_columns(name)}
                for name in sa.inspect(dst).get_table_names()}

    for name in sorted(set(src_cols) - {t.name for t in tables}):
        log(f"  skipped table {name}: not part of the hub")

    copied: dict[str, int] = {}
    with dst.begin() as out:
        present = [t for t in tables if t.name in dst_cols]
        filled = {k: n for k, n in _counts(out, present).items() if n}
        if filled and not wipe:
            raise SystemExit(
                "The server's database already has rows in: "
                + ", ".join(f"{k} ({n})" for k, n in sorted(filled.items()))
                + ".\nIf they're only from trying the empty hub, run again with --wipe.")
        if filled:
            names = ", ".join(f'"{t.name}"' for t in present)
            out.execute(sa.text(f"truncate {names} restart identity cascade"))
            log(f"  emptied {len(filled)} tables first (--wipe)")

        with src.connect() as inp:
            for t in tables:
                if t.name not in src_cols:
                    log(f"  {t.name}: not in the laptop database (stays empty)")
                    continue
                if t.name not in dst_cols:
                    raise SystemExit(f"{t.name} is missing on the server: is the code there "
                                     "the same version as the laptop's?")
                cols = [c for c in t.columns if c.name in src_cols[t.name]
                        and c.name in dst_cols[t.name]]
                dropped = src_cols[t.name] - {c.name for c in cols}
                missing = {c.name for c in t.columns} - {c.name for c in cols}
                if dropped:
                    log(f"  {t.name}: leaving out laptop-only columns {sorted(dropped)}")
                if missing:
                    log(f"  {t.name}: no laptop data for {sorted(missing)} (defaults)")
                tz = {c.name for c in cols
                      if isinstance(c.type, sa.DateTime) and c.type.timezone}
                rows = (_row(r, tz) for r in inp.execute(sa.select(*cols)))
                n = 0
                for batch in _batches(rows):
                    out.execute(sa.insert(t), batch)
                    n += len(batch)
                copied[t.name] = n
                if n:
                    log(f"  {t.name}: {n} rows")
                # an empty value comes across as JSON null; keep it a real NULL, as on SQLite
                for c in cols:
                    if c.nullable and isinstance(c.type, sa.JSON) and n:
                        out.execute(sa.text(f"update \"{t.name}\" set \"{c.name}\" = null "
                                            f"where \"{c.name}\" = 'null'::jsonb"))

        # integer ids carry on from the copied rows
        for t in tables:
            pk = list(t.primary_key.columns)
            if len(pk) == 1 and isinstance(pk[0].type, sa.Integer) and copied.get(t.name):
                out.execute(sa.text(
                    f"select setval(pg_get_serial_sequence('\"{t.name}\"', '{pk[0].name}'), "
                    f"(select max(\"{pk[0].name}\") from \"{t.name}\"))"))

        after = _counts(out, [t for t in tables if t.name in copied])
        wrong = {k: (copied[k], after[k]) for k in copied if copied[k] != after[k]}
        if wrong:
            raise SystemExit(f"Row counts don't match, nothing was written: {wrong}")
        log(f"Copied {sum(copied.values())} rows in {len(copied)} tables; counts match.")
        log(_key_check(out))
    return copied


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("source", type=Path, help="the laptop's hub.db")
    p.add_argument("--wipe", action="store_true",
                   help="empty the server's hub tables first (only if they hold nothing real)")
    args = p.parse_args(argv)
    migrate(args.source, wipe=args.wipe)
    print("Done. Start the hub: docker compose up -d backend")


if __name__ == "__main__":
    main(sys.argv[1:])
