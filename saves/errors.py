class SavesError(Exception):
    """code: no_space | damaged | bad_archive | not_found | busy | bad_request."""

    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code, self.detail = code, detail
