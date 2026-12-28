"""SportsGameOdds client + prop parsing (NBA and NHL). Every fetch counts against the free-tier object budget."""
import time

import requests

from . import config as C
from .util import fnum, parse_am


class BudgetError(Exception):
    pass


def fetch_events(league, api_key=None, **params):
    """Returns (events, objects_used). api_key: use a specific key (e.g. +Unders' own) instead of SGO_API_KEY."""
    key = api_key or C.SGO_API_KEY
    if not key:
        raise BudgetError("SGO_API_KEY not set")
    q = {"leagueID": league, "limit": 50}
    q.update({k: v for k, v in params.items() if v is not None})
    events, cursor, used = [], None, 0
    for _ in range(10):
        if cursor:
            q["cursor"] = cursor
        r = None
        for i in range(3):
            try:
                r = requests.get(f"{C.SGO_BASE}/events", params=q, headers={"x-api-key": key}, timeout=30)
                if r.status_code == 429:
                    time.sleep(7)
                    continue
                break
            except requests.RequestException:
                time.sleep(3)
        if r is None or r.status_code != 200:
            raise BudgetError(f"SGO error {getattr(r, 'status_code', 'n/a')}: {getattr(r, 'text', '')[:200]}")
        body = r.json()
        batch = body.get("data") or []
        events.extend(batch)
        used += len(batch)
        cursor = body.get("nextCursor")
        if not cursor:
            break
        time.sleep(6.5)
    return events, used


def game_lines(ev, sport):
    """Home spread (NBA) / home moneyline (NHL) and the game total, from the event's own odds."""
    odds = ev.get("odds") or {}
    tot = odds.get("points-all-game-ou-over") or {}
    total = fnum(tot.get("bookOverUnder")) if tot.get("bookOverUnder") is not None else fnum(tot.get("fairOverUnder"))
    if sport in ("nba", "nfl"):
        sp = odds.get("points-home-game-sp-home") or {}
        spread = fnum(sp.get("bookSpread")) if sp.get("bookSpread") is not None else fnum(sp.get("fairSpread"))
        return spread, total
    ml = odds.get("points-home-reg-ml3way-home") or odds.get("points-home-game-ml-home") or {}
    mla = odds.get("points-away-game-ml-away") or {}
    return (parse_am(ml.get("bookOdds") or ml.get("fairOdds")), parse_am(mla.get("bookOdds") or mla.get("fairOdds"))), total


def _book_entry(odd, book):
    e = (odd.get("byBookmaker") or {}).get(book)
    if not e or e.get("available") is False:
        return None
    price = parse_am(e.get("odds"))
    line = fnum(e.get("overUnder"))
    if price is None or line is None:
        return None
    return {"price": price, "line": line, "close_price": parse_am(e.get("closeOdds")), "close_line": fnum(e.get("closeOverUnder")),
            "open_price": parse_am(e.get("openOdds")), "open_line": fnum(e.get("openOverUnder"))}


def parse_props(ev, sport):
    odds = ev.get("odds") or {}
    players = ev.get("players") or {}
    teams = ev.get("teams") or {}
    team_side = {(teams.get(s) or {}).get("teamID"): s for s in ("home", "away")}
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
        if not ov:
            continue
        chosen = None
        for book in C.BOOK_PRIORITY:
            bo = _book_entry(ov, book)
            bu = _book_entry(un, book) if un else None
            if bo and bu and bo["line"] == bu["line"]:
                chosen = (book, bo, bu)
                break
        if not chosen:
            for book in C.BOOK_PRIORITY:
                bo = _book_entry(ov, book)
                if bo:
                    chosen = (book, bo, None)
                    break
        if not chosen:
            continue
        book, bo, bu = chosen
        p = players.get(ent) or {}
        name = p.get("name") or " ".join(x for x in [p.get("firstName"), p.get("lastName")] if x) or ent
        out.append({
            "sgo_player": ent, "name": name, "team_side": team_side.get(p.get("teamID")),
            "market": smap[stat][0], "book": book,
            "line": bo["line"], "over": bo["price"], "under": bu["price"] if bu else None,
            "open_line": bo["open_line"], "open_over": bo["open_price"], "open_under": bu["open_price"] if bu else None,
            "close_line": bo["close_line"], "close_over": bo["close_price"], "close_under": bu["close_price"] if bu else None,
            "fair_line": fnum(ov.get("fairOverUnder")), "fair_over": parse_am(ov.get("fairOdds")),
            "fair_under": parse_am(un.get("fairOdds")) if un else None,
        })
    return out


def summarize_event(ev, sport):
    teams = ev.get("teams") or {}
    st = ev.get("status") or {}
    spread, total = game_lines(ev, sport)
    return {"sgo_id": ev.get("eventID"),
            "home_name": ((teams.get("home") or {}).get("names") or {}).get("long"),
            "away_name": ((teams.get("away") or {}).get("names") or {}).get("long"),
            "starts": st.get("startsAt"), "started": st.get("started"), "finalized": st.get("finalized"),
            "spread": spread, "total": total, "props": parse_props(ev, sport), "lines": parse_game(ev, sport)}


def _game_entry(odd, book):
    e = (odd.get("byBookmaker") or {}).get(book)
    if not e or e.get("available") is False:
        return None
    price = parse_am(e.get("odds"))
    if price is None:
        return None
    line = fnum(e.get("spread")) if e.get("spread") is not None else fnum(e.get("overUnder"))
    oline = fnum(e.get("openSpread")) if e.get("openSpread") is not None else fnum(e.get("openOverUnder"))
    cline = fnum(e.get("closeSpread")) if e.get("closeSpread") is not None else fnum(e.get("closeOverUnder"))
    return {"price": price, "line": line, "open_price": parse_am(e.get("openOdds")), "open_line": oline,
            "close_price": parse_am(e.get("closeOdds")), "close_line": cline}


def parse_game(ev, sport):
    """FanDuel spread (home line), total and moneyline. Over = home side for spread / ML."""
    odds = ev.get("odds") or {}
    pairs = {"spread": ("points-home-game-sp-home", "points-away-game-sp-away"),
             "total": ("points-all-game-ou-over", "points-all-game-ou-under"),
             "ml": ("points-home-game-ml-home", "points-away-game-ml-away")}
    out = []
    for mk, (a, b) in pairs.items():
        if sport == "nhl" and mk == "spread":
            continue
        oa, ob = odds.get(a), odds.get(b)
        if not oa or not ob:
            continue
        for book in C.BOOK_PRIORITY:
            ea, eb = _game_entry(oa, book), _game_entry(ob, book)
            if ea and eb:
                break
        else:
            continue
        line = 0.0 if mk == "ml" else ea["line"]
        if line is None:
            continue
        cl = 0.0 if mk == "ml" else ea["close_line"]
        ol = 0.0 if mk == "ml" else ea["open_line"]
        if mk == "spread":                              # store as the home margin needed: home covers if margin > -spread
            line, cl, ol = -line, (-cl if cl is not None else None), (-ol if ol is not None else None)
        out.append({"sgo_player": "GAME", "name": "", "market": mk, "book": book, "line": line, "over": ea["price"], "under": eb["price"],
                    "open_line": ol, "open_over": ea["open_price"], "open_under": eb["open_price"],
                    "close_line": cl, "close_over": ea["close_price"], "close_under": eb["close_price"],
                    "fair_line": None, "fair_over": None, "fair_under": None})
    return out
