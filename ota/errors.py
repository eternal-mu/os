class OtaError(Exception):
    """code is the stable string the sysbridge API returns (docs/sysbridge-api.md)."""

    def __init__(self, code, detail="", http=None):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code, self.detail, self.http = code, detail, http   # http: the status of a server that answered (network errors only), None when nothing did
