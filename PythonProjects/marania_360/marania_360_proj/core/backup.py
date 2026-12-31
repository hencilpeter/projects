"""Database backup utilities for PostgreSQL and SQLite.

Backups are written to ``settings.BACKUP_DIR`` as
``marania360_backup_<engine>_<timestamp>.<ext>``. Only the newest
``BACKUP_RETENTION_DAYS`` days of backups are kept.
"""
from datetime import datetime, timedelta
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess

from django.conf import settings
from django.db import connection
from django.utils import timezone

BACKUP_PREFIX = "marania360_backup_"


def get_backup_dir():
    directory = Path(settings.BACKUP_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _timestamp():
    return timezone.localtime(timezone.now()).strftime("%Y%m%d_%H%M%S")


def _find_pg_dump():
    configured = getattr(settings, "PG_DUMP_PATH", "") or ""
    if configured and Path(configured).exists():
        return configured

    found = shutil.which("pg_dump")
    if found:
        return found

    # Common Windows install locations, newest major version first.
    program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    postgres_dir = program_files / "PostgreSQL"
    if postgres_dir.exists():
        versions = sorted(
            (p for p in postgres_dir.iterdir() if p.is_dir()),
            key=lambda p: p.name,
            reverse=True,
        )
        for version_dir in versions:
            candidate = version_dir / "bin" / "pg_dump.exe"
            if candidate.exists():
                return str(candidate)
    return None


def _backup_sqlite(target):
    db_name = connection.settings_dict.get("NAME")
    if not db_name or str(db_name) == ":memory:":
        raise RuntimeError(
            "The SQLite database is in-memory; file-based backups are unavailable."
        )
    source = sqlite3.connect(str(db_name))
    try:
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def _backup_postgresql(target):
    pg_dump = _find_pg_dump()
    if not pg_dump:
        raise RuntimeError(
            "pg_dump was not found. Add PostgreSQL's bin directory to PATH or "
            "set PG_DUMP_PATH in .env."
        )

    db = settings.DATABASES["default"]
    command = [
        pg_dump,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        str(target),
        "--host",
        str(db.get("HOST") or "localhost"),
        "--port",
        str(db.get("PORT") or "5432"),
        "--username",
        str(db.get("USER") or "postgres"),
        str(db.get("NAME") or "marania360"),
    ]
    env = os.environ.copy()
    if db.get("PASSWORD"):
        env["PGPASSWORD"] = str(db["PASSWORD"])

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )
    if result.returncode != 0:
        if target.exists():
            target.unlink(missing_ok=True)
        detail = (result.stderr or result.stdout or "unknown pg_dump error").strip()
        raise RuntimeError(f"pg_dump failed: {detail}")


def prune_old_backups(keep_days=None):
    keep_days = settings.BACKUP_RETENTION_DAYS if keep_days is None else keep_days
    if keep_days is None or keep_days <= 0:
        return []
    directory = get_backup_dir()
    cutoff = timezone.now() - timedelta(days=keep_days)
    removed = []
    for path in directory.glob(f"{BACKUP_PREFIX}*"):
        if not path.is_file():
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.get_current_timezone())
        if modified < cutoff:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    return removed


def create_backup():
    """Create a consistent database backup and return its path."""
    directory = get_backup_dir()
    vendor = connection.vendor
    stamp = _timestamp()

    if vendor == "postgresql":
        extension = ".dump"
    elif vendor == "sqlite":
        extension = ".sqlite3"
    else:
        raise RuntimeError(f"Backups are not supported for database vendor '{vendor}'.")

    # Keep every backup even if two are requested within the same second.
    target = directory / f"{BACKUP_PREFIX}{vendor}_{stamp}{extension}"
    counter = 1
    while target.exists():
        target = directory / f"{BACKUP_PREFIX}{vendor}_{stamp}_{counter}{extension}"
        counter += 1

    if vendor == "postgresql":
        _backup_postgresql(target)
    else:
        _backup_sqlite(target)

    prune_old_backups()
    return target


def list_backups():
    directory = get_backup_dir()
    items = []
    for path in directory.glob(f"{BACKUP_PREFIX}*"):
        if not path.is_file():
            continue
        stat = path.stat()
        items.append(
            {
                "name": path.name,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(
                    stat.st_mtime, tz=timezone.get_current_timezone()
                ),
                "engine": "postgresql" if path.name.endswith(".dump") else "sqlite",
            }
        )
    items.sort(key=lambda item: item["modified"], reverse=True)
    return items


def resolve_backup_file(name):
    """Return a safe path for a backup download, or ``None``."""
    if not name or Path(name).name != name or not name.startswith(BACKUP_PREFIX):
        return None
    path = get_backup_dir() / name
    if not path.is_file():
        return None
    return path
