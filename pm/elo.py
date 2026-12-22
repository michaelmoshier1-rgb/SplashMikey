"""Daily Elo table for every team (and tennis player) from Cukey's ratings, with the change since the previous day."""
import json
import os

from . import config as C, lines

SPORTS = [("nfl", 8), ("ncaaf", 3), ("nba", 10), ("ncaab", 3), ("nhl", 20), ("atp", 20), ("wta", 20)]   # (sport, min games)
TENNIS_TOP = 200
OUT = os.path.join(C.DOCS, "elo.json")
BASE = os.path.join(C.DATA, "elo_base.json")


def _load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def export(now):
    d = lines._get("docs/data.json")
    if not d or not d.get("teams"):
        print("elo: no Cukey ratings")
        return False
    today = now.strftime("%Y-%m-%d")
    base = _load(BASE, {})
    if base.get("date") != today:          # first export of a new day: yesterday's numbers become the base for "change"
        prev = _load(OUT, {})
        base = {"date": today, "base": {sp: {t["id"]: t["elo"] for t in rows} for sp, rows in (prev.get("sports") or {}).items()}}
        with open(BASE, "w") as f:
            json.dump(base, f, separators=(",", ":"))
    out = {"updated": now.isoformat(timespec="minutes"), "date": today, "source_updated": d.get("updated"), "sports": {}}
    for sp, mn in SPORTS:
        rows = [t for t in d["teams"].get(sp) or [] if t.get("elo") is not None and (t.get("games") or 0) >= mn]
        rows.sort(key=lambda t: -t["elo"])
        if sp in ("atp", "wta"):
            rows = rows[:TENNIS_TOP]
        b = (base.get("base") or {}).get(sp) or {}
        out["sports"][sp] = [dict(id=t["id"], abbr=t.get("abbr"), name=t.get("name"), logo=t.get("logo"), elo=round(t["elo"]),
                                  games=t.get("games"), net=t.get("net"),
                                  chg=(round(t["elo"] - b[t["id"]]) if t["id"] in b else None)) for t in rows]
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print("elo:", {sp: len(v) for sp, v in out["sports"].items()})
    return True
