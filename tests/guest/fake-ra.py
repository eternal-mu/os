#!/usr/bin/env python3
"""A fake RetroAchievements server for the headless melonDS test: answers rcheevos' dorequest.php with one game (any ROM hash) and one
achievement, and logs every request (parsed, one JSON per line, password and token replaced) to LOG.
usage: fake-ra.py PORT LOG [ACH_MEMADDR]   (default achievement: the homebrew sets the word at RAM+0x100 to 1 after a few seconds)"""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PORT, LOG = int(sys.argv[1]), sys.argv[2]
MEM = sys.argv[3] if len(sys.argv) > 3 else "0xX0100=1"
PASSWORD, TOKEN = "hunter2-test", "FAKETOKEN0123456789"
lock = threading.Lock()
PATCH = {"Success": True, "GameId": 777, "Title": "Eternalos Homebrew", "ConsoleId": 18, "ImageIconUrl": "", "RichPresenceGameId": 777, "RichPresencePatch": "",
         "Sets": [{"AchievementSetId": 1, "GameId": 777, "Title": None, "Type": "core", "ImageIconUrl": "", "Leaderboards": [], "Achievements": [
             {"ID": 9001, "Title": "Homebrew flag set", "Description": "Run the homebrew for a moment", "Flags": 3, "Points": 5, "MemAddr": MEM,
              "Author": "t", "BadgeName": "00001", "Created": 1, "Modified": 1}]}]}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        q = {k: v[0] for k, v in parse_qs(body).items()}
        r = q.get("r", "")
        rec = {"r": r, "ua": self.headers.get("User-Agent", ""), **{k: ("<redacted>" if k in ("p", "t") else v) for k, v in q.items() if k != "r"}}
        with lock, open(LOG, "a") as f: f.write(json.dumps(rec) + "\n")
        if r == "login2":
            ok = q.get("p") == PASSWORD or q.get("t") == TOKEN
            out = ({"Success": True, "User": q.get("u", "t"), "DisplayName": q.get("u", "t"), "Token": TOKEN, "Score": 1, "SoftcoreScore": 1, "Messages": 0}
                   if ok else {"Success": False, "Error": "Invalid User/Password combination.", "Code": "invalid_credentials"})
        elif r == "achievementsets": out = PATCH
        elif r == "awardachievement": out = {"Success": True, "Score": 6, "SoftcoreScore": 1, "AchievementID": 9001, "AchievementsRemaining": 0}
        else: out = {"Success": True, "Unlocks": [], "HardcoreUnlocks": []}
        b = json.dumps(out).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    do_GET = do_POST


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
