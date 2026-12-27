"""+Overrate: before every game, rank each league's teams by Elo and by win %. A team's overrate metric is
its win-% rank minus its Elo rank (Elo 15th but win-% 30th = +15: better than its record). Bet the team with the
bigger metric, staking units = the gap between the two teams' metrics, on its CLOSING spread (NFL, NBA) or
closing moneyline (NHL). Equal metrics: no bet.

No hindsight: each game's ranks use only games that had finished before it started (start at least 4 hours
earlier, the same cutoff Cukey uses). Elo is Cukey's formula replayed game by game from Cukey's game files.
Today's games show a projected pick (current line, ranks as of now) until tip; at tip the pick is re-decided
with every result known by then and priced at Cukey's closing line ("last 15-min reading before tip")."""
import glob
import json
import math
import os
from datetime import datetime, timedelta

from . import config as C, lines
from .util import am_to_prob

SPORTS = ["nfl", "nba", "nhl"]
SEASON = {"nfl": "2026-08-01", "nba": "2026-10-01", "nhl": "2026-10-01"}
FIRST = {"nfl": "2023-09", "nba": "2023-10", "nhl": "2023-10"}         # Cukey's game history starts here
ELO = {"nfl": (1.5, 25.0, 20, 0.67), "nba": (2.4, 28.0, 18, 0.75), "nhl": (0.2, 140.0, 8, 0.65)}   # hfa, Elo pts per point, K, offseason keep
MARKET = {"nfl": "spread", "nba": "spread", "nhl": "ml"}
MIN_GP = {"nfl": 3, "nba": 5, "nhl": 5}       # both teams need this many games this season before ranks mean anything
KNOWN = timedelta(hours=4)                    # a game's result counts once its start is 4+ hours in the past
DIR = os.path.join(C.DATA, "overrate")
OUT = os.path.join(C.DOCS, "overrate.json")


def _load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def _save(p, obj):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        json.dump(obj, f, indent=1)


def _months(a, b):
    d = datetime.strptime(a + "-01", "%Y-%m-%d")
    while d.strftime("%Y-%m") <= b:
        yield d.strftime("%Y-%m")
        d = (d + timedelta(days=32)).replace(day=1)


def _t(s):
    return datetime.fromisoformat(s)


CACHE = os.path.join(DIR, "cache")
KEEP = ("id", "start", "state", "neutral", "result", "home", "away", "close", "espn_close", "tv")


def all_games(sp, upto):
    """Every Cukey game from FIRST through `upto`. Months older than last month never change, so they're kept as
    small local copies (data/overrate/cache) and only the recent months are downloaded each run."""
    out = {}
    recent = (datetime.strptime(upto[:7] + "-01", "%Y-%m-%d") - timedelta(days=40)).strftime("%Y-%m")
    for m in _months(FIRST[sp], upto[:7]):
        cp = os.path.join(CACHE, f"{sp}-{m}.json")
        if m < recent and os.path.exists(cp):
            out.update(_load(cp, {}))
            continue
        raw = lines._get(f"data/games/{sp}/{m}.json") or {}
        out.update(raw)
        if m < recent:
            _save(cp, {k: {f: g.get(f) for f in KEEP} for k, g in raw.items()})
    return [g for g in out.values() if g.get("start")]


def _final(g):
    r = g.get("result") or {}
    return g.get("state") == "final" and r.get("hs") is not None and r.get("as") is not None


class Book:
    """Elo + season records, fed game results in start order."""

    def __init__(self, sp):
        self.sp, self.E, self.N, self.rec, self.prev = sp, {}, {}, {}, None

    def apply(self, g):
        sp = self.sp
        hfa, pts, K, keep = ELO[sp]
        st = _t(g["start"])
        if self.prev is not None and (st - self.prev).days >= 100 and self.N:
            for t in self.E:
                self.E[t] = 1500.0 + (self.E[t] - 1500.0) * keep
            for t in self.N:
                self.N[t] = min(self.N[t], 10)
        self.prev = st
        h, a = str(g["home"]["id"]), str(g["away"]["id"])
        hs, as_ = g["result"]["hs"], g["result"]["as"]
        eh = self.E.get(h, 1500.0) + (0 if g.get("neutral") else hfa * pts)
        diff = eh - self.E.get(a, 1500.0)
        exp = 1 / (1 + 10 ** (-diff / 400))
        out = 1.0 if hs > as_ else 0.0 if as_ > hs else 0.5
        mov = math.log(abs(hs - as_) + 1) * 2.2 / (abs(diff) * 0.001 + 2.2) if hs != as_ else 1.0
        d = K * mov * (out - exp)
        self.E[h] = self.E.get(h, 1500.0) + d
        self.E[a] = self.E.get(a, 1500.0) - d
        self.N[h] = self.N.get(h, 0) + 1
        self.N[a] = self.N.get(a, 0) + 1
        if g["start"][:10] >= SEASON[sp]:
            for t, w in ((h, out), (a, 1 - out)):
                r = self.rec.setdefault(t, [0.0, 0])          # [wins (NFL ties = 0.5), games]
                r[0] += w
                r[1] += 1

    def ranks(self):
        """{team: dict(elo, elo_rank, wp, wp_rank, gp, over)} for every team with a game this season."""
        teams = [t for t, r in self.rec.items() if r[1] > 0]
        if not teams:
            return {}
        by_elo = sorted(teams, key=lambda t: -self.E.get(t, 1500.0))
        erank = {t: i + 1 for i, t in enumerate(by_elo)}
        wp = {t: self.rec[t][0] / self.rec[t][1] for t in teams}
        by_wp = sorted(teams, key=lambda t: -wp[t])
        wrank, i = {}, 0
        while i < len(by_wp):                      # ties share the average of the ranks they span
            j = i
            while j + 1 < len(by_wp) and abs(wp[by_wp[j + 1]] - wp[by_wp[i]]) < 1e-12:
                j += 1
            for t in by_wp[i:j + 1]:
                wrank[t] = (i + 1 + j + 1) / 2
            i = j + 1
        return {t: {"elo": round(self.E.get(t, 1500.0), 1), "elo_rank": erank[t], "wp": round(wp[t], 3), "wp_rank": wrank[t],
                    "gp": self.rec[t][1], "over": wrank[t] - erank[t], "n": len(teams)} for t in teams}


def _payout(price):
    return price / 100 if price > 0 else 100 / -price


def decide(sp, g, R, ln):
    """The bet for game g given ranks R and a line dict ln ({'spread': [home, hp, ap], 'ml': [h, a]}). None = no bet."""
    h, a = str(g["home"]["id"]), str(g["away"]["id"])
    if h not in R or a not in R or R[h]["gp"] < MIN_GP[sp] or R[a]["gp"] < MIN_GP[sp]:
        return None
    mh, ma = R[h]["over"], R[a]["over"]
    if abs(mh - ma) < 1e-9:
        return None
    home = mh > ma
    stake = round(abs(mh - ma), 1)
    if MARKET[sp] == "spread":
        sp_ = (ln or {}).get("spread")
        if not sp_ or sp_[0] is None:
            return None
        price = (sp_[1] if home else sp_[2]) or -110.0
        line = -sp_[0]                              # house convention: home spread = -line
    else:
        ml = (ln or {}).get("ml")
        if not ml or ml[0] is None or ml[1] is None:
            return None
        price, line = (ml[0] if home else ml[1]), None
    ht, at = g["home"], g["away"]
    team = ht if home else at
    us, them = (R[h], R[a]) if home else (R[a], R[h])
    return {"key": f"over|{sp}|{g['id']}", "date": g["start"][:10], "sport": sp, "game": str(g["id"]), "start": g["start"],
            "market": MARKET[sp], "side": "over" if home else "under", "line": line, "price": price, "stake": stake,
            "player": f"{at.get('abbr')} @ {ht.get('abbr')}", "team": ht.get("abbr"), "opp": at.get("abbr"), "home": home,
            "logos": [team.get("logo")] if team.get("logo") else [], "tv": g.get("tv"),
            "metric": [us["over"], them["over"]], "elo_rank": [us["elo_rank"], them["elo_rank"]],
            "wp_rank": [us["wp_rank"], them["wp_rank"]], "elo": [us["elo"], them["elo"]], "wp": [us["wp"], them["wp"]], "src": "overrate"}


def grade(b, g):
    if not _final(g):
        return False
    hs, as_ = g["result"]["hs"], g["result"]["as"]
    if b["market"] == "spread":
        v = (hs - as_) + (-b["line"])               # home margin + home spread
        v = v if b["side"] == "over" else -v
    else:
        v = (hs - as_) if b["side"] == "over" else (as_ - hs)
    b["res"] = "push" if abs(v) < 1e-9 else "win" if v > 0 else "loss"
    b["profit"] = 0.0 if b["res"] == "push" else round(b["stake"] * _payout(b["price"]), 3) if b["res"] == "win" else -b["stake"]
    return True


def close_line(g):
    c = g.get("close") or {}
    if c.get("spread") or c.get("ml"):
        return c, c.get("t")
    e = g.get("espn_close") or {}
    return (e, None) if (e.get("spread") or e.get("ml")) else (None, None)


def run(sp, games, targets):
    """Walk every game in start order; before each target game, rank teams using only results known at that
    moment (start <= target start - 4h). targets: {game id: (decision time, line dict)}. Returns {gid: bet or None}."""
    gs = sorted(games, key=lambda g: g["start"])
    fin = [g for g in gs if _final(g)]
    book, i, out = Book(sp), 0, {}
    for g in gs:
        gid = str(g["id"])
        if gid not in targets:
            continue
        T, ln = targets[gid]
        while i < len(fin) and _t(fin[i]["start"]) <= T - KNOWN:
            book.apply(fin[i])
            i += 1
        out[gid] = decide(sp, g, book.ranks(), ln)
    return out


def backfill(now):
    """Every finished game this season, decided at its own tip with its closing line, graded. Writes day files."""
    total = 0
    for sp in SPORTS:
        gs = all_games(sp, now.strftime("%Y-%m"))
        targets = {}
        for g in gs:
            if g["start"][:10] < SEASON[sp] or not _final(g) or _t(g["start"]) >= now:
                continue
            ln, _ = close_line(g)
            if ln:
                targets[str(g["id"])] = (_t(g["start"]), ln)
        res = run(sp, gs, targets)
        byid = {str(g["id"]): g for g in gs}
        for gid, b in res.items():
            if not b:
                continue
            g = byid[gid]
            b["at"] = (close_line(g)[1] or g["start"])
            b["backfill"] = True
            grade(b, g)
            p = os.path.join(DIR, f"{b['date']}.json")
            lk = _load(p, {"date": b["date"], "bets": []})
            lk["bets"] = [x for x in lk["bets"] if x["key"] != b["key"]] + [b]
            _save(p, lk)
            total += 1
    print(f"overrate: backfilled {total} bets")


def live(now):
    """Every 15 minutes: today's projected picks (ranks as of now, current line) until tip; at tip, the pick is
    re-decided with results known then and priced at Cukey's close; finished games get graded."""
    cd = lines._get("docs/data.json") or {}
    day = (now - timedelta(hours=5)).strftime("%Y-%m-%d")
    for sp in SPORTS:
        cur = {str(g["id"]): g for g in (cd.get("lines") or {}).get(sp) or []}
        gs = all_games(sp, (now + timedelta(days=1)).strftime("%Y-%m"))
        byid = {str(g["id"]): g for g in gs}
        targets, pending = {}, {}
        for gid, g in byid.items():
            st = _t(g["start"])
            if g["start"][:10] < SEASON[sp]:
                continue
            p = os.path.join(DIR, f"{g['start'][:10]}.json")
            have = {b["key"]: b for b in _load(p, {}).get("bets", [])}
            b = have.get(f"over|{sp}|{gid}")
            if b and (b.get("res") or b.get("final")):
                if b.get("final") and not b.get("res") and grade(b, g):
                    pending[gid] = b
                continue
            if st <= now:                                   # tipped: decide at tip with the closing line
                ln, t = close_line(g)
                if ln:
                    targets[gid] = (st, ln, "close", t)
            elif g["start"][:10] == day or (b and not b.get("res")):
                c = (cur.get(gid) or {}).get("cur")
                if c:
                    targets[gid] = (now, c, "proj", now.isoformat(timespec="minutes"))
        res = run(sp, gs, {k: (v[0], v[1]) for k, v in targets.items()})
        for gid, b in list(res.items()) + [(k, v) for k, v in pending.items()]:
            g = byid[gid]
            p = os.path.join(DIR, f"{g['start'][:10]}.json")
            lk = _load(p, {"date": g["start"][:10], "bets": []})
            key = f"over|{sp}|{gid}"
            lk["bets"] = [x for x in lk["bets"] if x["key"] != key]
            if b:
                if gid in targets:
                    kind, t = targets[gid][2], targets[gid][3]
                    b["at"] = t
                    if kind == "close":
                        b["final"] = True                   # decided at tip, closing line: frozen
                        grade(b, g)
                lk["bets"].append(b)
            _save(p, lk)


def refresh(now):
    bets = []
    for p in sorted(glob.glob(os.path.join(DIR, "2*.json"))):
        bets += _load(p, {}).get("bets", [])
    day = (now - timedelta(hours=5)).strftime("%Y-%m-%d")
    data = {"updated": now.isoformat(timespec="minutes"), "slate": day, "card_day": day, "scan_hours": [],
            "labels": {sp: {MARKET[sp]: "Spread" if MARKET[sp] == "spread" else "Moneyline"} for sp in SPORTS},
            "board": [], "today_clv": [], "bets": sorted(bets, key=lambda b: (b["date"], b.get("start") or "")), "stats": {}, "model": "overrate"}
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"overrate: page {len(bets)} bets")
