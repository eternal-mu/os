"""A tiny mDNS responder (stdlib): answers A queries for `<name>.local` with the Wi-Fi address, so the Connect page opens at
http://eternalos.local:<port>. Used only when avahi is not running (sysbridge/connectwifi.py choose_name). IPv4 only; no probing or
announcing: a name clash on the LAN is the user's to fix (rename in the profile). RFC 6762."""
import socket
import struct

GROUP, PORT = "224.0.0.251", 5353
TTL = 120


def _qname(msg, pos):
    labels = []
    while True:
        if pos >= len(msg):
            return None, pos
        n = msg[pos]
        if n == 0:
            return ".".join(labels), pos + 1
        if n & 0xC0 or pos + 1 + n > len(msg):    # compression in a question is not something we answer
            return None, pos
        labels.append(msg[pos + 1:pos + 1 + n].decode("ascii", "replace").lower())
        pos += 1 + n


def build_answer(query, name, ip):
    """-> the response datagram for an A/IN question about `<name>.local`, else None."""
    if not ip or len(query) < 12:
        return None
    _qid, flags, qd = struct.unpack_from(">HHH", query)
    if flags & 0x8000 or not qd:
        return None
    pos = 12
    for _ in range(qd):
        qn, pos = _qname(query, pos)
        if qn is None or pos + 4 > len(query):
            return None
        qtype, qclass = struct.unpack_from(">HH", query, pos)
        pos += 4
        if qn == name.lower() + ".local" and qtype in (1, 255) and qclass & 0x7FFF == 1:
            rn = b"".join(bytes([len(p)]) + p.encode() for p in (name + ".local").split(".")) + b"\0"
            return (struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0) + rn + struct.pack(">HHIH", 1, 0x8001, TTL, 4) + socket.inet_aton(ip))
    return None


class Responder:
    def __init__(self, sock, name, ip_fn):
        self.sock, self.name, self.ip_fn = sock, name, ip_fn

    def serve_once(self):
        """Handle one datagram (blocks per the socket's timeout). The reply goes to the multicast group, or straight back for a unicast-only asker."""
        try:
            data, peer = self.sock.recvfrom(1500)
        except (socket.timeout, OSError):
            return
        ans = build_answer(data, self.name, self.ip_fn())
        if ans:
            try:
                self.sock.sendto(ans, peer if peer[1] != PORT else (GROUP, PORT))
            except OSError:
                pass


def open_socket(ip):
    """A socket joined to the mDNS group on the interface that owns `ip` (not on any other)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    except (AttributeError, OSError):
        pass
    try:
        s.setsockopt(socket.IPPROTO_IP, 49, 0)   # IP_MULTICAST_ALL off: this socket hears only the group it joined on its own interface (one responder per link)
    except OSError:
        pass
    s.bind(("", PORT))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(ip))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    s.settimeout(1.0)
    return s
