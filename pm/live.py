"""Live CLV for today's card, every ~30 minutes through the day (Today's CLV chart).

Game lines for every sport come free from Cukey (DraftKings via ESPN, recorded every 15 min). NBA / NHL props and NHL
game lines come from FanDuel via SGO, refreshed at most at LIVE_SGO_HOURS to protect the free budget. Each pick's
no-vig chance of winning at the current line (moved to our line with the pick's own ladder) minus the break-even of the
price we took. A line that never moves sits near -2.4% (the juice)."""
import os
from datetime import timedelta

from . import config as C, lines, sgo
from .util import am_to_dec, am_to_prob, devig, load, save, to_et, ymd

LIVE_SGO_HOURS = (13, 17)


def _ladder(lad, d):
    pts = [(float(k), v) for k, v in (lad or {}).items() if v is not None]
    return min(pts, key=lambda kv: abs(kv[0] - d))[1] if pts else None


def _q_side(b, line_now, q_over_now):
    """No-vig chance our side wins at OUR line, from the market's over chance at its current line."""
    q = q_over_now
    d = line_now - b["line"]
    if d:
        a, c = _ladder(b.get("ladder"), 0), _ladder(b.get("ladder"), d)
        if a is not None and c is not None:
            q += a - c
    q = min(max(q, 0.01), 0.99)
    return q if b["side"] == "over" else 1 - q


def _from_cukey(b):
    sp = b["sport"]
    d = lines._get("docs/data.json") or {}
    g = next((x for x in (d.get("lines") or {}).get(sp) or [] if str(x.get("id")) == str(b["game"])), None)
    if not g:
        return None
    cur = (g.get("close") if g.get("state") != "pre" and g.get("close") else g.get("cur")) or {}
    a = cur.get(b["market"])
    if not a:
        return None
    if b["market"] == "ml":
        if len(a) < 2 or None in a[:2]:
            return None
        return _q_side(b, 0.0, devig(am_to_prob(a[0]), am_to_prob(a[1]))[0])
    if len(a) < 3 or None in a[:3]:
        return None
    q = devig(am_to_prob(a[1]), am_to_prob(a[2]))[0]
    return _q_side(b, -a[0] if b["market"] == "spread" else a[0], q)


def run(state, now, sgo_fetch):
    date = ymd(now - timedelta(hours=5))               # after midnight the card is still yesterday's until 5 AM
    lpath = os.path.join(C.DATA, "locks", f"{date}.json")
    lock = load(lpath, {}) or {}
    bets = [b for b in lock.get("bets", []) if b.get("clv") is None]
    if not bets:
        return 0
    lines._cache.clear()
    cur = {}
    for b in bets:
        if b.get("sgo_player") == "GAME" and (str(b.get("sgo_id", "")).startswith("cukey") or b["sport"] == "nba"):
            try:
                q = _from_cukey(b)
            except Exception:
                q = None
            if q is not None:
                cur[b["key"]] = q
    # FanDuel refresh for props (and NHL game lines) a couple of times a day
    need = [b for b in bets if b["key"] not in cur and b["sport"] in ("nba", "nhl", "nfl")]
    done = state.setdefault("live_sgo", {})
    slot = next((h for h in LIVE_SGO_HOURS if now.hour >= h and f"{date}|{h}" not in done), None)
    if need and slot is not None and C.SGO_API_KEY:
        done[f"{date}|{slot}"] = now.isoformat(timespec="minutes")
        for sport in ("nba", "nhl", "nfl"):
            ids = sorted({b["sgo_id"] for b in need if b["sport"] == sport and not str(b["sgo_id"]).startswith("cukey")
                          and (to_et(b["start"]) is None or to_et(b["start"]) > now)})
            if not ids:
                continue
            try:
                evs = sgo_fetch(state, now, sport, f"live {slot}h", eventIDs=",".join(ids))
            except Exception as e:
                print("live fetch failed:", e)
                continue
            idx = {}
            for ev in evs:
                for pr in sgo.parse_props(ev, sport) + sgo.parse_game(ev, sport):
                    idx[(ev.get("eventID"), pr["sgo_player"], pr["market"])] = pr
            for b in need:
                pr = idx.get((b["sgo_id"], b["sgo_player"], b["market"]))
                if pr and pr.get("over") is not None and pr.get("under") is not None:
                    cur[b["key"]] = _q_side(b, pr["line"], devig(am_to_prob(pr["over"]), am_to_prob(pr["under"]))[0])
    path = os.path.join(C.DATA, "live", f"{date}.json")
    live = load(path, {}) or {}
    t = now.isoformat(timespec="minutes")
    for b in bets:
        q = cur.get(b["key"])
        if q is None:
            continue
        clv = round(q - am_to_prob(b["price"]), 4)
        rec = live.setdefault(b["key"], {"hist": []})
        rec["clv"], rec["at"] = clv, t
        rec["hist"].append([t, clv])
    save(path, live, compact=True)
    return len(cur)


def series(date, bets, track):
    """Today's CLV chart: average CLV of the day's picks at each refresh, plus expected profit (units).
    Each pick starts at its no-vig CLV when it was taken; graded picks use their closing CLV."""
    live = load(os.path.join(C.DATA, "live", f"{date}.json"), {}) or {}
    picks = [b for b in bets if b.get("date") == date]
    if not picks:
        return []
    start = {}
    for b in picks:
        t = track.get(b["key"]) or {}
        q = t.get("p_over_mkt")
        if q is not None:
            start[b["key"]] = (q if b["side"] == "over" else 1 - q) - am_to_prob(b["price"])
    from datetime import datetime
    T = lambda x: datetime.fromisoformat(x) if x else None
    times = sorted({T(b["at"]) for b in picks if b.get("at")} | {T(h[0]) for v in live.values() for h in v.get("hist", [])})
    out = []
    for tt in times:
        vals = []
        for b in picks:
            if b.get("at") and T(b["at"]) > tt:
                continue
            v = start.get(b["key"])
            for h in (live.get(b["key"]) or {}).get("hist", []):
                if T(h[0]) <= tt:
                    v = h[1]
            if b.get("clv") is not None and b.get("start") and T(b["start"]) <= tt:
                v = b["clv"]
            if v is not None:
                vals.append((v, b["price"]))
        if vals:
            avg = sum(v for v, _ in vals) / len(vals)
            xp = sum((am_to_prob(p) + v) * (am_to_dec(p) - 1) - (1 - am_to_prob(p) - v) for v, p in vals)
            out.append([tt.isoformat(timespec="minutes"), round(avg, 5), round(xp, 3), len(vals)])
    return out
