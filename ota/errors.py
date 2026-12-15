class OtaError(Exception):
    """code is the stable string the sysbridge API returns (docs/sysbridge-api.md)."""

    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code, self.detail = code, detail
