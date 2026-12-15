"""ds-os OTA engine: A/B slots, signed manifest, resumable download, verify-before-switch, automatic and user rollback.
Design: docs/ota.md. API for the settings app and the NIM HLE: docs/sysbridge-api.md (ota.*)."""
API = 1  # ota.* command-set version (reported by ota.status); additive changes do not bump it
