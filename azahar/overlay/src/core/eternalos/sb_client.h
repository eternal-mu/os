// ds-os: one request line -> one reply line over sysbridge's Unix socket (docs/sysbridge-api.md). Transport only: no protocol knowledge.
// Kept apart from the HLE service so another emulator (melonDS) can carry the same lines over its own channel.
#pragma once
#include <string>

namespace EternalOS {

/// Sends `line` (no newline) and returns the reply line (no newline). On any failure returns
/// {"v":1,"ok":false,"error":"unavailable"} so callers always get well-formed JSON. Blocks up to timeout_ms.
std::string SbRoundTrip(const std::string& line, int timeout_ms);

} // namespace EternalOS
