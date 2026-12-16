"""A small interpreter for the subset of U-Boot hush that devices/rgds/boot/boot.cmd uses, so the slot script runs on the host.

Covered: `;` and newline separated commands, `# comment` lines, if/then/elif/else/fi (nested), single quotes (no expansion) and double
quotes, ${var} expansion, setenv, setexpr (hex operands, hex result, as U-Boot does), test (-z -n -e, = != !), echo, sleep, run, load,
env import -t / env export -t [-s], fatwrite, booti, reset. An unknown command raises: a script command that U-Boot does not have is
a test failure here, not a surprise on the device.

Not covered (a pass here is not proof for the device): the real parser's corner cases, the real memory layout, the FAT driver, and
whether `fatwrite` / `env export` exist in the loader's U-Boot build. Those stay on the device checklist (devices/rgds.md).
"""
import re

KEYWORDS = ("if", "then", "elif", "else", "fi")


class Booted(Exception):
    """booti ran: control never returns to the script."""
    def __init__(self, ev):
        super().__init__(ev); self.ev = ev


class Reset(Exception):
    pass


class Card:
    """The card as `{(dev, part): {path: bytes}}` (partition 1 esp, 2 boot_a, 3 boot_b)."""

    def __init__(self, esp=None, boot_a=None, boot_b=None):
        self.parts = {("1", "1"): dict(esp or {}), ("1", "2"): dict(boot_a or {}), ("1", "3"): dict(boot_b or {})}
        self.fatwrite_fails = False  # a read-only or removed card: fatwrite errors and writes nothing

    @property
    def esp(self):
        return self.parts[("1", "1")]

    def env(self):
        raw = self.esp.get("eternalos/env.txt", b"").decode("latin-1")
        return dict(l.split("=", 1) for l in raw.splitlines() if "=" in l)

    def set_env(self, **kv):
        self.esp["eternalos/env.txt"] = "".join(f"{k}={v}\n" for k, v in kv.items()).encode()


def boot_piece(tag):
    return {"Image": b"IMG-" + tag.encode(), "initrd.img": b"RD-" + tag.encode(), "dtb/rk3568-anbernic-rg-ds.dtb": b"DT-" + tag.encode()}


def _statements(text):
    """Split on newlines and on `;` outside quotes; drop comment lines. Keywords become statements of their own."""
    raw, cur, q = [], [], None
    text = "\n".join(l for l in text.replace("\r", "").split("\n") if not l.lstrip().startswith("#"))  # before quoting: comments hold apostrophes
    for ch in text:
        if q:
            cur.append(ch)
            q = None if ch == q else q
        elif ch in "'\"":
            q = ch; cur.append(ch)
        elif ch in ";\n":
            raw.append("".join(cur).strip()); cur = []
        else:
            cur.append(ch)
    raw.append("".join(cur).strip())
    out = []
    for s in raw:
        if not s or s.startswith("#"):
            continue
        while s:
            head, _, rest = s.partition(" ")
            if head in KEYWORDS:
                out.append(head); s = rest.strip()
            else:
                out.append(s); break
    return out


def parse(text):
    """-> nodes: ("cmd", line) | ("if", [(cond_nodes, body_nodes), ...], else_nodes)."""
    toks, pos = _statements(text), [0]

    def block(until):
        nodes = []
        while pos[0] < len(toks) and toks[pos[0]] not in until:
            t = toks[pos[0]]; pos[0] += 1
            if t == "if":
                branches, els = [], []
                while True:
                    cond = block(("then",)); expect("then")
                    branches.append((cond, block(("elif", "else", "fi"))))
                    if toks[pos[0]] == "elif":
                        pos[0] += 1; continue
                    if toks[pos[0]] == "else":
                        pos[0] += 1; els = block(("fi",))
                    break
                expect("fi")
                nodes.append(("if", branches, els))
            elif t in KEYWORDS:
                raise SyntaxError(f"unexpected {t!r}")
            else:
                nodes.append(("cmd", t))
        return nodes

    def expect(k):
        if pos[0] >= len(toks) or toks[pos[0]] != k:
            raise SyntaxError(f"expected {k!r}")
        pos[0] += 1

    nodes = block(())
    if pos[0] != len(toks):
        raise SyntaxError("trailing tokens")
    return nodes


def _words(s):
    """-> [(text, single_quoted)]"""
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] in " \t":
            i += 1; continue
        if s[i] in "'\"":
            j = s.index(s[i], i + 1); out.append((s[i + 1:j], s[i] == "'", True)); i = j + 1
        else:
            j = i
            while j < n and s[j] not in " \t":
                j += 1
            out.append((s[i:j], False, False)); i = j
    return out


def _hex(v):
    return int(v, 16)


class Sim:
    def __init__(self, card, preset=None):
        self.card = card
        self.env = {"devtype": "mmc", "devnum": "1", "kernel_addr_r": "0x02000000", "ramdisk_addr_r": "0x0a200000",
                    "fdt_addr_r": "0x0a100000", "pxefile_addr_r": "0x00600000", **(preset or {})}
        self.mem, self.log, self.echo = {}, [], []
        self.kernel_from = None  # partition the kernel was loaded from

    # ---- expansion ---------------------------------------------------------------------------------------------
    def expand(self, s):
        return re.sub(r"\$\{([A-Za-z0-9_]+)\}", lambda m: self.env.get(m.group(1), ""), s)

    def argv(self, line):
        out = []
        for text, single, quoted in _words(line):
            if single:
                out.append(text)
            else:
                v = self.expand(text)
                if v or quoted:
                    out.append(v)  # an unquoted empty expansion vanishes (hush splits it away); a quoted one stays an empty word
        return out

    # ---- running -----------------------------------------------------------------------------------------------
    def run_script(self, text):
        """Run to the end, or until booti/reset. Returns the booti event, "reset", or None when the script ran out (U-Boot would go on)."""
        try:
            self.exec_nodes(parse(text))
        except Booted as b:
            return b.ev
        except Reset:
            return "reset"
        return None

    def exec_nodes(self, nodes):
        rc = 0
        for n in nodes:
            if n[0] == "cmd":
                rc = self.cmd(n[1])
            else:
                _, branches, els = n
                for cond, body in branches:
                    if self.exec_nodes(cond) == 0:
                        rc = self.exec_nodes(body); break
                else:
                    rc = self.exec_nodes(els)
        return rc

    def cmd(self, line):
        a = self.argv(line)
        if not a:
            return 0
        fn = getattr(self, "c_" + a[0].replace(".", "_"), None)
        if fn is None:
            raise NotImplementedError(f"not a U-Boot command the sim knows: {a[0]!r} in {line!r}")
        self.log.append(a)
        return fn(a[1:])

    # ---- commands ----------------------------------------------------------------------------------------------
    def c_setenv(self, a):
        if len(a) == 1:
            self.env.pop(a[0], None)
        else:
            self.env[a[0]] = " ".join(a[1:])
        return 0

    def c_setexpr(self, a):
        name, x, op, y = a
        x, y = _hex(x), _hex(y)
        self.env[name] = format({"+": x + y, "-": x - y}[op], "x")
        return 0

    def c_echo(self, a):
        self.echo.append(" ".join(a)); return 0

    def c_sleep(self, a):
        return 0

    def c_reset(self, a):
        raise Reset()

    def c_run(self, a):
        return self.exec_nodes(parse(self.env.get(a[0], "")))

    def c_test(self, a):
        neg = a and a[0] == "!"
        if neg:
            a = a[1:]
        if len(a) == 2 and a[0] in ("-z", "-n"):
            r = (a[1] == "") if a[0] == "-z" else (a[1] != "")
        elif len(a) == 3 and a[1] in ("=", "!="):
            r = (a[0] == a[2]) == (a[1] == "=")
        elif len(a) == 4 and a[0] == "-e":
            dev, part = a[2].split(":")
            r = a[3].lstrip("/") in self.card.parts.get((dev, part), {})
        else:
            raise NotImplementedError(f"test form {a!r}")
        return 0 if r != bool(neg) else 1

    def c_load(self, a):
        _, devpart, addr, path = a[:4]
        dev, part = devpart.split(":")
        data = self.card.parts.get((dev, part), {}).get(path.lstrip("/"))
        if data is None:
            return 1
        self.mem[_hex(addr)] = data
        self.env["filesize"] = format(len(data), "x")
        if _hex(addr) == _hex(self.env["kernel_addr_r"]):
            self.kernel_from = part
        return 0

    def c_env(self, a):
        sub, rest = a[0], a[1:]
        if sub == "import":
            assert rest[0] == "-t", rest
            addr, size = _hex(rest[1]), _hex(rest[2])
            raw = self.mem.get(addr, b"")[:size].decode("latin-1")
            n = 0
            for l in raw.replace("\0", "\n").splitlines():
                if "=" in l:
                    k, v = l.split("=", 1); self.env[k] = v; n += 1
            return 0 if n else 1
        if sub == "export":
            assert rest[0] == "-t", rest
            rest = rest[1:]
            if rest[0] == "-s":
                rest = rest[2:]
            addr, names = _hex(rest[0]), rest[1:]
            body = "".join(f"{k}={self.env[k]}\n" for k in names if k in self.env).encode()
            self.mem[addr] = body; self.env["filesize"] = format(len(body), "x")
            return 0
        raise NotImplementedError(f"env {sub}")

    def c_fatwrite(self, a):
        _, devpart, addr, path, size = a
        if self.card.fatwrite_fails:
            return 1
        dev, part = devpart.split(":")
        self.card.parts[(dev, part)][path.lstrip("/")] = self.mem[_hex(addr)][:_hex(size)]
        return 0

    def c_booti(self, a):
        raise Booted({"kernel_from": self.kernel_from, "bootargs": self.env.get("bootargs", ""), "args": a,
                      "initrd_size": a[1].split(":")[1] if ":" in a[1] else None})
