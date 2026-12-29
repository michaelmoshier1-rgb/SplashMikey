"""+Unders: NBA player-prop UNDERS where the line sits above the player's recent production (from Dec 28 2026).
Shown on Bet Slip's +Unders tab (it reads docs/unders.json here); it runs in this repo because the odds key is a secret here.

Rules (each player/game gets at most one bet: the qualifying market with the biggest gap):
  bench   player averaging under 24 minutes over his last 10 games, line 15%+ above his last-10 average (any market but steals)
  assists assists line 10%+ above his last-10 assists average (any player)
  both need 5+ prior games with minutes; under price -124 or better (bench) / -138 or better (assists); 1u flat.
  Closing-line season check (Oct 20 - Dec 27, real prices): 639-526, +61.0u, +5.2% with these floors.

Backtest note (Dec 28): SGO's 'opening' prop odds are placeholders (+100 / +100 on a guessed line) until books post, so
the opener backtest was invalid and its backfill was removed. On real closing prices (Oct 20 - Dec 27) these rules were
about break-even (+1% bench, +2% assists). Unproven: live results at FanDuel's real price are the test.

Scans: 10:30 AM, 12:30 PM, 3:00 PM ET (each ~10 SGO objects). Each prop is locked the first scan it qualifies.
Grading: next runs after the game, from ESPN box scores (DNP = void); closing consensus line/price fetched once for
CLV (finished events)."""
import os
import statistics as st
import unicodedata
from datetime import datetime, timedelta, timezone

from . import config as C, sgo
from .util import ET, load, save, to_et

DIR = os.path.join(C.DATA, "unders")
P_BETS = os.path.join(DIR, "bets.json")
P_STATE = os.path.join(DIR, "state.json")
OUT = os.path.join(C.DOCS, "unders.json")
NBA_LOGS = os.path.join(C.DATA, "nba_logs.json")
SLOTS = [(10, 30), (12, 30), (15, 0)]
KEY = os.environ.get("SGO_API_KEY_UNDERS", "").strip() or C.SGO_API_KEY   # +Unders' own SportsGameOdds key if set (repo secret SGO_API_KEY_UNDERS)
BENCH_MPG, BENCH_GAP, AST_GAP, MIN_GP, MIN_PRICE = 24.0, 0.15, 0.10, 5, -160
STLBLK_GAP = 0.10
FLOOR = {"bench": -124, "assists": -138, "stlblk": -138}   # worst under price per rule (break-even at closing-line hit rates minus 2 pts); same as the page's Min column
COMP = {"pts": ["pts"], "reb": ["reb"], "ast": ["ast"], "fg3m": ["fg3m"], "pra": ["pts", "reb", "ast"], "pr": ["pts", "reb"],
        "pa": ["pts", "ast"], "ra": ["reb", "ast"], "blk": ["blk"], "stl": ["stl"]}
LABEL = {"stl": "STL", "pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "pra": "PRA", "pr": "P+R", "pa": "P+A", "ra": "R+A", "blk": "BLK"}


def nk(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = "".join(c for c in s if c.isalpha() or c == " ")
    for suf in (" jr", " iii", " ii", " iv"):
        s = s.replace(suf, "")
    return " ".join(s.split())


def _pay(a):
    return a / 100 if a > 0 else 100 / -a


def _index(logs):
    by = {}
    for r in logs.get("rows") or []:
        by.setdefault(nk(r["n"]), []).append(r)
    for v in by.values():
        v.sort(key=lambda r: r["d"])
    return by


def _form(rows, before, market):
    played = [r for r in rows if r["d"] < before and (r.get("min") or 0) > 0][-10:]
    if len(played) < MIN_GP:
        return None
    vals = [sum(r.get(c) or 0 for c in COMP[market]) for r in played]
    return dict(avg=st.mean(vals), mpg=st.mean(r.get("min") or 0 for r in played), gp=len(played), team=played[-1].get("t"))


def _qualifies(market, line, f):
    if not f or line is None or line <= 0:
        return None
    gap = (line - f["avg"]) / max(line, 1)
    if market in ("stl", "blk") and gap >= STLBLK_GAP:          # steals/blocks: line 10%+ above last-10 avg (any minutes)
        return "stlblk", gap
    if market == "ast" and gap >= AST_GAP:
        return "assists", gap
    if f["mpg"] < BENCH_MPG and gap >= BENCH_GAP:
        return "bench", gap
    return None


def scan(now, state, bets, force=False):
    today = now.strftime("%Y-%m-%d")
    slot = "manual " + now.strftime("%H:%M") if force else max((s for s in SLOTS if (now.hour, now.minute) >= s), default=None)
    key = f"{today}|{slot}"
    if slot is None or key in state.setdefault("scans", {}) or not KEY:
        return 0
    state["scans"][key] = now.isoformat(timespec="minutes")
    a_ = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    b_ = (datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=ET) + timedelta(days=1, hours=5)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        evs, used = sgo.fetch_events("NBA", api_key=KEY, startsAfter=a_, startsBefore=b_)
    except sgo.BudgetError as e:
        state["last_error"] = str(e)[:200]
        return 0
    state["objects"] = state.get("objects", 0) + used
    idx = _index(load(NBA_LOGS, {"rows": []}))
    new = 0
    for ev in evs:
        stt = ev.get("status") or {}
        if stt.get("started"):
            continue
        start = stt.get("startsAt")
        teams = ev.get("teams") or {}
        hn = ((teams.get("home") or {}).get("names") or {}).get("short")
        an = ((teams.get("away") or {}).get("names") or {}).get("short")
        cands = {}
        for p in sgo.parse_props(ev, "nba"):
            m = p["market"]
            if m not in COMP or p.get("under") is None or p["under"] < MIN_PRICE:
                continue
            if p["under"] == 100 and p.get("over") in (100, None):       # SGO placeholder (no real price posted yet)
                continue
            rows = idx.get(nk(p["name"]))
            f = _form(rows or [], to_et(start).strftime("%Y-%m-%d"), m)
            q = _qualifies(m, p["line"], f)
            if force and m in ("stl", "blk"):
                print("  ", an, "@", hn, p["name"], m, p["line"], p["under"], "avg", f and round(f["avg"], 2), "->", q and q[0],
                      "LOCKED ALREADY" if f"nba|{ev.get('eventID')}|{p['sgo_player']}" in bets else "")
            if not q or p["under"] < FLOOR[q[0]]:
                continue
            k = f"nba|{ev.get('eventID')}|{p['sgo_player']}"
            if k in bets:                                   # already locked one prop for this player/game
                continue
            if k not in cands or q[1] > cands[k][1]:
                cands[k] = (p, q[1], q[0], f)
        for k, (p, gap, rule, f) in cands.items():
            m = p["market"]
            bets[k] = dict(key=k, sport="nba", event=ev.get("eventID"), start=start, date=to_et(start).strftime("%Y-%m-%d"),
                           player=p["name"], team=f.get("team"), game=f"{an} @ {hn}", market=m,
                           pick=f"{p['name']} U {p['line']:g} {LABEL[m]}", line=p["line"], price=p["under"], book=p["book"],
                           rule=rule, avg=round(f["avg"], 2), mpg=round(f["mpg"], 1), gap=round(gap, 3), gp=f["gp"],
                           locked_at=now.isoformat(timespec="minutes"), units=1.0, res=None, profit=None, actual=None,
                           close_line=None, close_under=None, clv=None)
            new += 1
    return new


def grade(now, state, bets):
    """Box-score grading (ESPN logs, refreshed by run.update_nba) + one closing-line fetch per finished day."""
    pend = [b for b in bets.values() if b["res"] is None and to_et(b["start"]) < now - timedelta(hours=3)]
    if not pend:
        return 0
    from .run import update_nba
    try:
        if state.get("logs_day") != now.strftime("%Y-%m-%d %H"):
            update_nba(now)
            state["logs_day"] = now.strftime("%Y-%m-%d %H")
    except Exception as e:
        print("unders: log update failed", e)
    idx = _index(load(NBA_LOGS, {"rows": []}))
    done = 0
    for b in pend:
        rows = idx.get(nk(b["player"])) or []
        d0 = b["date"]
        d1 = (datetime.strptime(d0, "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        g = [r for r in rows if r["d"] in (d0, d1)]
        if not g:
            if to_et(b["start"]) < now - timedelta(hours=36):    # never appeared in a box score: void
                b.update(res="void", profit=0.0)
                done += 1
            continue
        r = g[0]
        if (r.get("min") or 0) <= 0:
            b.update(res="void", profit=0.0, actual=0)
        else:
            act = sum(r.get(c) or 0 for c in COMP[b["market"]])
            b["actual"] = act
            if act == b["line"]:
                b.update(res="push", profit=0.0)
            elif act < b["line"]:
                b.update(res="win", profit=round(_pay(b["price"]), 3))
            else:
                b.update(res="loss", profit=-1.0)
        done += 1
    # closing consensus for CLV: one fetch per finished day's events
    need = sorted({b["event"] for b in bets.values() if b["res"] and b.get("close_line") is None and not b.get("clv_tried")})
    if need and KEY:
        try:
            evs, used = sgo.fetch_events("NBA", api_key=KEY, eventIDs=",".join(need[:50]))
            state["objects"] = state.get("objects", 0) + used
            by_ev = {e.get("eventID"): e for e in evs}
            for b in bets.values():
                if b.get("event") not in by_ev or b.get("close_line") is not None:
                    continue
                b["clv_tried"] = True
                odds = by_ev[b["event"]].get("odds") or {}
                ou = None
                for o in odds.values():
                    if (o.get("betTypeID") == "ou" and o.get("periodID") == "game" and o.get("sideID") == "under"
                            and o.get("statEntityID") == b["key"].split("|")[2] and C.STAT_TO_MARKET["nba"].get(o.get("statID"), [None])[0] == b["market"]):
                        ou = o
                if ou:
                    from .util import fnum, parse_am
                    cl, cp = fnum(ou.get("closeBookOverUnder")), parse_am(ou.get("closeBookOdds"))
                    b.update(close_line=cl, close_under=cp)
                    if cl is not None:
                        b["clv_pts"] = round(b["line"] - cl, 2)          # + = the line dropped after we bet the under
        except Exception as e:
            print("unders: close fetch failed", e)
    return done


def export(now, bets, state):
    bs = sorted(bets.values(), key=lambda b: (b["start"], b["player"]))
    g = [b for b in bs if b["res"] in ("win", "loss", "push")]
    out = dict(updated=now.isoformat(timespec="minutes"), model="+Unders",
               rules=dict(bench=f"bench (<{BENCH_MPG:g} min) and line {BENCH_GAP*100:g}%+ above last-10 avg",
                          assists=f"assists line {AST_GAP*100:g}%+ above last-10 avg",
                          stlblk=f"steals/blocks line {STLBLK_GAP*100:g}%+ above last-10 avg", min_price=MIN_PRICE),
               record=dict(w=sum(b["res"] == "win" for b in g), l=sum(b["res"] == "loss" for b in g), p=sum(b["res"] == "push" for b in g),
                           units=round(sum(b["profit"] or 0 for b in g), 2)),
               bets=bs, objects=state.get("objects", 0))
    save(OUT, out)


def run(now, force=False):
    os.makedirs(DIR, exist_ok=True)
    state, bets = load(P_STATE, {}), load(P_BETS, {})
    n = scan(now, state, bets, force)
    gr = grade(now, state, bets)
    save(P_BETS, bets)
    save(P_STATE, state)
    export(now, bets, state)
    return dict(locked=n, graded=gr, total=len(bets))


if __name__ == "__main__":          # one-off scan now: python -m pm.unders --scan-now
    import sys
    if "--scan-now" in sys.argv:
        r = run(datetime.now(ET), force=True)
        print("own key" if os.environ.get("SGO_API_KEY_UNDERS") else "fallback key", r, load(P_STATE, {}).get("last_error", ""))
