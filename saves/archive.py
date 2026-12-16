"""STUB (red run)."""
from .errors import SavesError  # noqa: F401


def export_zip(roots, dest, backups_dir=None, backup_id=None):
    return {}


def validate_zip(roots, path, max_bytes=None):
    return {}


def import_zip(roots, backups_dir, path, from_version="", now=None, free_fn=None):
    return {}
