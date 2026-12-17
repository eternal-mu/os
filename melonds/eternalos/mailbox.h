// ds-os melonDS patch: the guest <-> sysbridge mailbox codec. Pure (no melonDS, no Qt): it works on a byte span that is the guest's main RAM,
// so the host unit test (tests/melonds/run.sh) exercises exactly what the emulator runs.
// Transport (docs/ds-dsi-integration.md 4.4 A): the applet reserves a block in main RAM; once per frame the emulator reads it, forwards one
// request line to sysbridge on a worker thread, writes the reply line back. Little-endian, 16-byte aligned. Layout (docs/melonds-patch.md):
//   +0  char[8] magic "ETOSMBX1"   (the guest writes it LAST, so a half-built header is never bound)
//   +8  u32 version (1)    +12 u32 req_cap    +16 u32 rep_cap
//   +20 u32 req_seq   guest: write request bytes, req_len, THEN bump req_seq
//   +24 u32 req_len
//   +28 u32 rep_seq   host: write reply bytes, rep_len, status, THEN set rep_seq = req_seq (the guest waits for rep_seq == req_seq)
//   +32 u32 rep_len   +36 u32 status (0 ok, 2 request too long, 3 reply too big)   +40..63 reserved
//   +64 req[req_cap], then rep[rep_cap]  (both NUL-terminated by the writer, length excludes the NUL)
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <string>

namespace EternalOS::Mailbox {

constexpr char kMagic[8] = {'E', 'T', 'O', 'S', 'M', 'B', 'X', '1'};
constexpr uint32_t kVersion = 1, kHeaderSize = 64;
constexpr uint32_t kMinCap = 64, kMaxReqCap = 4096, kMaxRepCap = 16384;
enum Off : uint32_t { oVersion = 8, oReqCap = 12, oRepCap = 16, oReqSeq = 20, oReqLen = 24, oRepSeq = 28, oRepLen = 32, oStatus = 36 };
enum Status : uint32_t { kOk = 0, kReqTooLong = 2, kRepTooBig = 3 };

inline uint32_t Rd32(const uint8_t* p) { return p[0] | (p[1] << 8) | (p[2] << 16) | (uint32_t(p[3]) << 24); }
inline void Wr32(uint8_t* p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }

class Port {
public:
    /// Rescan interval while nothing is bound (frames). A scan is a memchr over main RAM, a few hundred microseconds.
    static constexpr int kScanEvery = 30;

    bool Bound() const { return bound_; }
    size_t Offset() const { return off_; }
    uint32_t Served() const { return served_; }
    uint32_t Rejected() const { return rejected_; }
    bool Pending() const { return pending_; }

    /// Call once per frame with the guest's main RAM. Returns true when a NEW request line was copied to `req` (the caller forwards it and
    /// later calls Reply). At most one request is in flight: a bumped sequence while one is pending waits for the reply.
    bool Poll(uint8_t* ram, size_t size, std::string& req) {
        if (!bound_) {
            if (++idle_ < kScanEvery && !first_) return false;
            first_ = false, idle_ = 0;
            if (!Find(ram, size)) return false;
        } else if (!Valid(ram, size, off_)) { // the guest reused the block (a new title): unbind, the pending request dies with it
            bound_ = pending_ = false;
            return false;
        }
        uint8_t* h = ram + off_;
        const uint32_t seq = Rd32(h + oReqSeq);
        if (seq == Rd32(h + oRepSeq) || (pending_ && seq == pend_seq_)) return false;
        const uint32_t len = Rd32(h + oReqLen);
        if (len > reqcap_) { // answer at once, empty, so the applet does not wait for a line that cannot exist
            Wr32(h + oRepLen, 0), Wr32(h + oStatus, kReqTooLong);
            h[kHeaderSize + reqcap_] = 0;
            Wr32(h + oRepSeq, seq);
            ++rejected_;
            return false;
        }
        req.assign(reinterpret_cast<const char*>(h + kHeaderSize), len);
        pend_seq_ = seq, pending_ = true;
        return true;
    }

    /// Writes the reply of the pending request. Returns false when nothing was pending (or the block went away).
    bool Reply(uint8_t* ram, size_t size, const std::string& line) {
        if (!pending_) return false;
        pending_ = false;
        if (!bound_ || !Valid(ram, size, off_)) return bound_ = false;
        uint8_t* h = ram + off_;
        uint8_t* rep = h + kHeaderSize + reqcap_;
        uint32_t status = kOk, n = static_cast<uint32_t>(line.size());
        if (n >= repcap_) status = kRepTooBig, n = 0;
        if (n) std::memcpy(rep, line.data(), n);
        rep[n] = 0;
        Wr32(h + oRepLen, n), Wr32(h + oStatus, status);
        Wr32(h + oRepSeq, pend_seq_); // last: the guest reads the reply only when this equals its request sequence
        ++served_;
        return true;
    }

    /// Looks for the magic on 16-byte boundaries; accepts the first block whose header is sane.
    bool Find(const uint8_t* ram, size_t size) {
        for (size_t o = 0; o + kHeaderSize + 2 * kMinCap <= size; o += 16)
            if (ram[o] == kMagic[0] && std::memcmp(ram + o, kMagic, 8) == 0 && Valid(ram, size, o)) {
                off_ = o, bound_ = true, pending_ = false;
                return true;
            }
        return false;
    }

private:
    bool Valid(const uint8_t* ram, size_t size, size_t o) {
        if (o + kHeaderSize > size || std::memcmp(ram + o, kMagic, 8) != 0) return false;
        const uint32_t rc = Rd32(ram + o + oReqCap), pc = Rd32(ram + o + oRepCap);
        if (Rd32(ram + o + oVersion) != kVersion || rc < kMinCap || rc > kMaxReqCap || pc < kMinCap || pc > kMaxRepCap) return false;
        if (o + kHeaderSize + size_t(rc) + pc > size) return false;
        reqcap_ = rc, repcap_ = pc;
        return true;
    }
    bool bound_ = false, pending_ = false, first_ = true;
    size_t off_ = 0;
    int idle_ = 0;
    uint32_t reqcap_ = 0, repcap_ = 0, pend_seq_ = 0, served_ = 0, rejected_ = 0;
};

} // namespace EternalOS::Mailbox
