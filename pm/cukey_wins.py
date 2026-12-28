"""ntfy alert whenever a Cukey_ play wins. A Cukey_ play is a +All bet that got its write-up from the 9 AM run
before the game started (same rule the site and the Posts tab use). Losses and pushes never alert.
Each winning bet alerts once (keys kept in data/cukey_wins_alerted.json)."""
import json
import os
import urllib.request
from datetime import datetime

from . import config as C

SEEN = os.path.join(C.DATA, "cukey_wins_alerted.json")


def _load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def _shown(w, b):
    try:
        return bool(w and w.get("written_at") and not w.get("backfill")
                    and datetime.fromisoformat(w["written_at"]) < datetime.fromisoformat(b["start"]))
    except (KeyError, ValueError, TypeError):
        return False


def run(now):
    bets = _load(os.path.join(C.DOCS, "all.json"), {}).get("bets", [])
    posts = _load(os.path.join(C.DOCS, "writeups.json"), {}).get("posts", {})
    first = not os.path.exists(SEEN)
    seen = set(_load(SEEN, []))
    wins = [b for b in bets if b.get("res") == "win" and _shown(posts.get(b["key"]), b) and b["key"] not in seen]
    if first:                                   # first run: remember existing winners, don't alert for old games
        seen |= {b["key"] for b in wins}
        wins = []
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic and wins:
        print("cukey win alerts: NTFY_TOPIC secret is not set on this repo; holding", len(wins), "alert(s) until it is")
        wins = []                               # don't mark as sent: they go out once the secret exists
    for b in sorted(wins, key=lambda b: b.get("start") or ""):
        parts = [p.strip() for p in posts[b["key"]]["text"].split("\n\n")]
        play = parts[1] if len(parts) > 1 else b["key"]
        body = f"{play} | +{(b.get('profit') or 0):.1f}u ✅"
        ok = True
        if topic:
            msg = {"topic": topic, "title": "✅", "message": body, "click": "https://therealcukey.github.io/"}
            req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode("utf-8"), method="POST",
                                         headers={"Content-Type": "application/json"})   # JSON publish: emoji title
            try:
                urllib.request.urlopen(req, timeout=15)
            except Exception as e:
                print("cukey win notify failed:", e)
                ok = False
        if ok:
            seen.add(b["key"])
            print("cukey win alert:", body)
    with open(SEEN, "w") as f:
        json.dump(sorted(seen), f, indent=0)
