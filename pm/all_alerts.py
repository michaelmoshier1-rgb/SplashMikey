"""One ntfy alert for every play +All locks, whatever model it comes from (Dawgz, Median, NHL Totals, ATS Tally).
Title "Play Locked" / "Plays Locked"; body = the plays, one per line. Runs in the 15-minute loop right after
+All is rebuilt. Each bet alerts once (data/all_alerted.json); plays first seen after their game started
(a late catch-up lock) don't alert."""
import json
import os
import urllib.request
from datetime import datetime

from . import config as C

SEEN = os.path.join(C.DATA, "all_alerted.json")
LAB = {"nba": "NBA", "nhl": "NHL", "nfl": "NFL", "ncaab": "NCAAB", "ncaaf": "NCAAF", "atp": "ATP", "wta": "WTA"}


def _load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def line_text(b):
    home, away = b.get("team") or "", b.get("opp") or ""
    if (not home or not away) and " @ " in (b.get("player") or ""):
        away, home = b["player"].split(" @ ", 1)
    pr = b.get("price")
    pr = f"{int(round(pr)):+d}" if isinstance(pr, (int, float)) else ""
    over = b.get("side") == "over"
    if b.get("market") == "total":
        return f"{away}/{home} {'o' if over else 'u'}{b['line']:g} ({pr})"
    team = home if over else away
    if b.get("market") == "ml":
        return f"{team} ML ({pr})"
    sp = -b["line"] if over else b["line"]
    return f"{team} {'PK' if sp == 0 else f'{sp:+g}'} ({pr})"


def run(now):
    bets = _load(os.path.join(C.DOCS, "all.json"), {}).get("bets", [])
    first = not os.path.exists(SEEN)
    seen = set(_load(SEEN, []))
    new = [b for b in bets if b["key"] not in seen]
    if first:                                   # first run: remember everything already locked, alert nothing
        seen |= {b["key"] for b in new}
        new = []
    live = []
    for b in new:
        try:                                    # tipped over an hour ago when first seen = a late catch-up lock: no alert
            started = (now - datetime.fromisoformat(b["start"])).total_seconds() > 3600
        except (KeyError, TypeError, ValueError):
            started = True
        if b.get("res") or b.get("backfilled") or b.get("backfill") or started:
            seen.add(b["key"])                  # graded, backfilled or already started: never alert
        else:
            live.append(b)
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if live and topic:
        live.sort(key=lambda b: b.get("start") or "")
        body = "\n".join(f"{LAB.get(b['sport'], b['sport'].upper())} · {line_text(b)} · {b.get('mname', '')}".rstrip(" ·") for b in live)
        msg = {"topic": topic, "title": "Play Locked" if len(live) == 1 else "Plays Locked", "message": body,
               "click": "https://michaelmoshier1-rgb.github.io/SplashMikey/"}
        try:
            urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode("utf-8"),
                                                          method="POST", headers={"Content-Type": "application/json"}), timeout=15)
            seen |= {b["key"] for b in live}
            print("+All alert:", body.replace("\n", " | "))
        except Exception as e:
            print("+All alert failed:", e)
    elif live:
        print("+All alerts: NTFY_TOPIC not set; holding", len(live))
    with open(SEEN, "w") as f:
        json.dump(sorted(seen), f, indent=0)
