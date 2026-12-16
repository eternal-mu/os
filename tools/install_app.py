#!/usr/bin/env python3
"""Install a homebrew CIA (unencrypted, as makerom builds them) into an Azahar user dir so HOME lists it. No Azahar start needed.
  install_app.py <azahar-emu user dir> <app.cia> [--media sd|nand]      default sd
The title goes where a 3DS keeps installed apps: sdmc/Nintendo 3DS/<id0>/<id1>/title/<hi>/<lo>/content (media sd) or
nand/<id0>/title/<hi>/<lo>/content (media nand); its ticket goes to nand/dbs/ticket.db (HOME lists titles that have one).
Re-running replaces the previous copy (an update of our own app). Prints the title id."""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import install_cias

def install(user, cia, media='sd'):
    """Install the CIA into the Azahar user dir; returns the title id. A previous copy of the same title is replaced."""
    z = '0' * 32
    tmp = tempfile.mkdtemp()
    try:
        tid = install_cias.install(tmp, cia)
        assert tid, 'refused: system module'
        hi, lo = tid[:8].lower(), tid[8:].lower()
        src = os.path.join(tmp, z, 'title', hi, lo)
        base = os.path.join(user, 'sdmc', 'Nintendo 3DS', z, z) if media == 'sd' else os.path.join(user, 'nand', z)
        dst = os.path.join(base, 'title', hi, lo)
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        tdb = os.path.join(user, 'nand', 'dbs', 'ticket.db')
        os.makedirs(tdb, exist_ok=True)
        for f in os.listdir(os.path.join(tmp, 'dbs', 'ticket.db')):
            for old in [x for x in os.listdir(tdb) if x.startswith(tid + '.')]:
                os.unlink(os.path.join(tdb, old))
            shutil.copy(os.path.join(tmp, 'dbs', 'ticket.db', f), os.path.join(tdb, f))
    finally:
        shutil.rmtree(tmp)
    return tid

def main(argv):
    media = 'sd'
    if len(argv) == 3 and argv[2] in ('sd', 'nand'):
        media = argv.pop()
    if '--media' in argv:
        i = argv.index('--media'); media = argv[i + 1]; del argv[i:i + 2]
    user, cia = argv[:2]
    print(install(user, cia, media))

if __name__ == '__main__':
    main(sys.argv[1:])
