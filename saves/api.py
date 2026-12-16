"""STUB (red run)."""


class SavesApi:
    def __init__(self, roots, backups_dir, transfer_dir=None, version_fn=lambda: "dev", free_fn=None, now=None):
        pass

    def handle(self, cmd, req):
        return {}

    def backup_for_update(self):
        return None


def from_profile(profile, version_fn=lambda: "dev"):
    return None
