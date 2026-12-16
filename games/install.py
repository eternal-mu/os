"""3DS install pipeline (stub: tests first)."""


class InstallError(Exception):
    def __init__(self, reason, message=""):
        self.reason = reason
        super().__init__(message or reason)


class Azahar:
    def __init__(self, user):
        self.user = user


def install(az, src, owned):
    return None


def verify(az, rec):
    return True


def uninstall(az, rec, owned):
    return True


def delete_source(root, rel, snap, az, rec):
    return True


def snapshot(path):
    return None
