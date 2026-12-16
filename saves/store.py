"""STUB (red run): real code follows the tests."""
from .errors import SavesError  # noqa: F401

KEEP = 5
KEEP_SAFETY = 3


def scan(roots):
    return []


def snapshot(roots, backups_dir, from_version, label=None, now=None, free_fn=None, keep=KEEP):
    return {}


def list_backups(backups_dir):
    return []


def verify_backup(backups_dir, backup_id):
    return {}


def restore(roots, backups_dir, backup_id, from_version="", now=None, free_fn=None):
    return {}


def prune(backups_dir, keep=KEEP, keep_safety=KEEP_SAFETY):
    return []
