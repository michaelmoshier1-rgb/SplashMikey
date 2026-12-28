"""One-off: pull finished NBA/NHL events of this season from SportsGameOdds with each player prop's opening and
closing line/price (Fanatics, else FanDuel), for a props backtest. Saves data/props_hist/<sport>.json.
Run from GitHub Actions only (the SGO key lives in the repo's secrets)."""
import json
import os
import sys
from datetime import datetime, timedelta

from . import config as C, sgo
from .util import fnum, parse_am


def _entry(odd, book):
    """Like sgo._book_entry, but keeps books that have closed (finished games) and uses open/close values."""
    e = (odd.get("byBookmaker") or {}).get(book)
    if not e:
        return None
    ol, op = fnum(e.get("openOverUnder")), parse_am(e.get("openOdds"))
    cl, cp = fnum(e.get("closeOverUnder")), parse_am(e.get("closeOdds"))
    ln, pr = fnum(e.get("overUnder")), parse_am(e.get("odds"))
    if ol is None and cl is None and ln is None:
        return None
    return {"price": pr, "line": ln, "open_line": ol, "open_price": op, "close_line": cl, "close_price": cp}


def props(ev, sport):
    odds = ev.get("odds") or {}
    players = ev.get("players") or {}
    smap = C.STAT_TO_MARKET[sport]
    pairs = {}
    for o in odds.values():
        if o.get("betTypeID") != "ou" or o.get("periodID") != "game":
            continue
        stat, ent = o.get("statID"), o.get("statEntityID")
        if ent in ("home", "away", "all") or stat not in smap:
            continue
        pairs.setdefault((ent, stat), {})[o.get("sideID")] = o
    out = []
    for (ent, stat), sides in pairs.items():
        ov, un = sides.get("over"), sides.get("under")
        if not ov or not un:
            continue
        oo = fnum(ov.get("openBookOverUnder")); co = fnum(ov.get("closeBookOverUnder"))
        if oo is None and co is None:
            continue
        fd_o = _entry(ov, "fanduel") or _entry(ov, "draftkings"); fd_u = _entry(un, "fanduel") or _entry(un, "draftkings")
        p = players.get(ent) or {}
        name = p.get("name") or " ".join(x for x in [p.get("firstName"), p.get("lastName")] if x) or ent
        out.append({"sgo_player": ent, "name": name, "market": smap[stat][0], "book": "consensus",
                    "open_line": oo, "open_over": parse_am(ov.get("openBookOdds")), "open_under": parse_am(un.get("openBookOdds")),
                    "close_line": co, "close_over": parse_am(ov.get("closeBookOdds")), "close_under": parse_am(un.get("closeBookOdds")),
                    "open_fair_line": fnum(ov.get("openFairOverUnder")), "open_fair_over": parse_am(ov.get("openFairOdds")),
                    "close_fair_over": parse_am(ov.get("closeFairOdds")),
                    "fd_line": fd_o["line"] if fd_o else None, "fd_over": fd_o["price"] if fd_o else None, "fd_under": fd_u["price"] if fd_u else None,
                    "score": ov.get("score")})
    return out

LEAGUE = {"nba": "NBA", "nhl": "NHL", "nfl": "NFL"}


def main(sport, start, end):
    out_p = os.path.join(C.DATA, "props_hist", f"{sport}.json")
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    have = {}
    used_total = 0
    d0 = datetime.fromisoformat(start)
    d1 = datetime.fromisoformat(end)
    while d0 < d1:                                  # one week per request window, to stay under 10 pages
        w1 = min(d0 + timedelta(days=7), d1)
        try:
            evs, used = sgo.fetch_events(LEAGUE[sport], startsAfter=d0.strftime("%Y-%m-%dT00:00:00Z"),
                                         startsBefore=w1.strftime("%Y-%m-%dT00:00:00Z"), finalized="true")
        except sgo.BudgetError as e:
            print("stopped:", e)
            break
        used_total += used
        if evs and not os.path.exists(out_p + ".sample"):
            json.dump(evs[0], open(out_p + ".sample", "w"))      # one raw event, to check the feed's fields
        for ev in evs:
            st = ev.get("status") or {}
            teams = ev.get("teams") or {}
            have[ev.get("eventID")] = {
                "starts": st.get("startsAt"), "home": ((teams.get("home") or {}).get("names") or {}).get("short"),
                "away": ((teams.get("away") or {}).get("names") or {}).get("short"), "props": props(ev, sport)}
        print(f"{sport} {d0:%Y-%m-%d}..{w1:%Y-%m-%d}: {len(evs)} events (objects so far {used_total})")
        json.dump(have, open(out_p, "w"))
        d0 = w1
    print("total events saved:", len(have), "objects used:", used_total)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
