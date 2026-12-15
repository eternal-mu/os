#!/usr/bin/env python3
"""Pack an Android boot image, header v2 (kernel + ramdisk + dtb), no AOSP tooling needed.
usage: mkbootimg.py --kernel Image.gz --ramdisk initramfs.cpio.gz --dtb x.dtb --cmdline '...' -o boot.img
`--unpack boot.img` prints the fields (used by the checks)."""
import argparse, struct, sys

PAGE = 2048
def pad(b, n=PAGE): return b + b'\0' * (-len(b) % n)

def pack(kernel, ramdisk, dtb, cmdline, out, base=0x10000000):
    if len(cmdline) > 511: raise SystemExit('cmdline too long for the primary field (512)')
    hdr = b'ANDROID!' + struct.pack('<10I', len(kernel), base + 0x8000, len(ramdisk), base + 0x1000000, 0, base + 0xf00000, base + 0x100,
                                    PAGE, 2, 0)
    hdr += b'eternalos-loader'.ljust(16, b'\0') + cmdline.encode().ljust(512, b'\0') + b'\0' * 32 + b'\0' * 1024
    hdr += struct.pack('<IQIIQ', 0, 0, 1660, len(dtb), base + 0x1f00000)  # recovery_dtbo size/offset, header_size, dtb size/addr
    assert len(hdr) <= PAGE
    open(out, 'wb').write(pad(hdr) + pad(kernel) + pad(ramdisk) + pad(dtb))

def unpack(path):
    d = open(path, 'rb').read()
    assert d[:8] == b'ANDROID!', 'not an Android boot image'
    ks, ka, rs, ra, ss, sa, ta, page, ver, osv = struct.unpack_from('<10I', d, 8)
    cmd = d[64:64 + 512].split(b'\0')[0].decode()
    hdr_size, dtb_size = struct.unpack_from('<II', d, 1644)
    return dict(kernel=ks, ramdisk=rs, second=ss, dtb=dtb_size, page=page, version=ver, header_size=hdr_size, cmdline=cmd, total=len(d))

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--kernel'); ap.add_argument('--ramdisk'); ap.add_argument('--dtb'); ap.add_argument('--cmdline', default='')
    ap.add_argument('-o'); ap.add_argument('--unpack')
    a = ap.parse_args()
    if a.unpack: print(unpack(a.unpack)); sys.exit(0)
    pack(open(a.kernel, 'rb').read(), open(a.ramdisk, 'rb').read(), open(a.dtb, 'rb').read(), a.cmdline, a.o)
