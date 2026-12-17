"""When does a chosen HOME theme show? 3DS HOME reads its theme cache only at its start, and the cache may only be written while Azahar
is stopped (docs/themes.md section 3). So "apply now" is a decision per running system:

  restart       3DS HOME idle: the user confirms, HOME restarts (the same stop and start as Switch System), the files are written in between
  game_running  a game or 3DS app is open: refused, nothing changes
  write         DS, DSi or TWiLight is running: Azahar is stopped, so write now; 3DS HOME shows it the next time it starts

Pure: no files, no processes."""

HOMES_THAT_WRITE_NOW = ("ds", "dsi", "twilight")


def decide(mode, game_running):
    if mode in HOMES_THAT_WRITE_NOW:
        return "write"
    if mode == "3ds" and not game_running:
        return "restart"
    return "game_running"    # a game, a 3DS app (hb), a classic game, or a system this does not know: never restarted under the user
