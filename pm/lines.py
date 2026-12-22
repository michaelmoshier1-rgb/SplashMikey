"""Game lines for every other sport in season (NFL, college football, college basketball, EPL, ATP, WTA): no player props.
Prices: DraftKings via ESPN (tennis: Kalshi), as Cukey records them every 15 minutes. Model: Cukey's fair numbers
(ratings, efficiency, Elo, injuries, rest), blended with the market exactly like the props."""
import json
import urllib.request
from datetime import datetime, timedelta

import numpy as np

from . import config as C
from .price import price
from .util import am_to_prob, devig, to_et

RAW = "https://raw.githubusercontent.com/michaelmoshier1-rgb/cukey/main/{}"
SPORTS = ["nfl", "ncaaf", "ncaab", "epl", "atp", "wta"]
SD = {"nfl": (13.5, 13.5), "ncaaf": (15.5, 16.0), "ncaab": (10.5, 15.0), "epl": (1.6, 1.6)}
_cache = {}


def _get(path):
    if path not in _cache:
        try:
            with urllib.request.urlopen(urllib.request.Request(RAW.format(path), headers={"User-Agent": "splashmikey"}), timeout=60) as r:
                _cache[path] = json.load(r)
        except Exception as e:
            print("cukey fetch failed:", path, e)
            _cache[path] = None
    return _cache[path]


def _items(sp, g, date):
    cur, fair = g.get("cur") or {}, g.get("fair") or {}
    if not cur or not fair:
        return []
    gid = str(g["id"])
    rng = np.random.default_rng(int("".join(ch for ch in gid if ch.isdigit())[-9:] or 1))
    home, away = g["home"]["abbr"], g["away"]["abbr"]
    start = g["start"]
    out = []

    def add(mk, line, over, under, x, open_=None):
        if over is None or under is None or line is None:
            return
        pr = {"sgo_player": "GAME", "name": "", "market": mk, "book": "kalshi" if sp in ("atp", "wta") else "draftkings",
              "line": line, "over": over, "under": under, "open_line": open_[0] if open_ else None,
              "open_over": open_[1] if open_ else None, "open_under": open_[2] if open_ else None,
              "fair_line": None, "fair_over": None, "fair_under": None}
        out.append({"pr": pr, "x": x, "base": {"key": f"{sp}|cukey{gid}|GAME|{mk}", "date": date, "game": gid, "sgo_id": f"cukey{gid}",
                                               "start": start, "player": f"{away} @ {home}", "pid": None, "team": home, "opp": away,
                                               "home": True, "status": "ok", "game_line": True},
                    "ctx": {"fair_line": fair.get("line"), "fair_total": fair.get("total"), "fair_p": fair.get("p"),
                            "injuries": g.get("inj"), "rating_games": (g.get("rating") or {}).get("games")}})

    op = g.get("open") or {}
    if sp in ("atp", "wta"):
        ml = cur.get("ml")
        if ml and fair.get("p") is not None:
            x = np.where(rng.random(C.N_SIMS) < fair["p"], 1.0, -1.0)
            add("ml", 0.0, ml[0], ml[1], x, [0.0] + list(op["ml"][:2]) if op.get("ml") else None)
        return out
    if sp == "epl":
        t = cur.get("total")
        if t and fair.get("total"):
            add("total", t[0], t[1], t[2], rng.poisson(fair["total"], C.N_SIMS).astype(float), op.get("total"))
        return out
    sd_m, sd_t = SD[sp]
    if fair.get("line") is None:
        return out
    margin = rng.normal(-fair["line"], sd_m, C.N_SIMS)
    s = cur.get("spread")
    if s:
        o = op.get("spread")
        add("spread", -s[0], s[1], s[2], margin, [-o[0], o[1], o[2]] if o else None)
    t = cur.get("total")
    if t and fair.get("total"):
        add("total", t[0], t[1], t[2], rng.normal(fair["total"], sd_t, C.N_SIMS), op.get("total"))
    ml = cur.get("ml")
    if ml and len(ml) >= 2:
        o = op.get("ml")
        add("ml", 0.0, ml[0], ml[1], margin, [0.0, o[0], o[1]] if o else None)
    return out


def scan(state, now, date, seen):
    """Board rows for games starting in the next ~30 hours that haven't been priced on an earlier day."""
    d = _get("docs/data.json")
    if not d:
        return []
    rows = []
    end = now + timedelta(hours=30)
    for sp in SPORTS:
        items = []
        for g in (d.get("lines") or {}).get(sp) or []:
            if g.get("state") != "pre" or not g.get("start"):
                continue
            st = to_et(g["start"])
            if not st or not (now <= st <= end):
                continue
            items += [it for it in _items(sp, g, date) if it["base"]["key"] not in seen]
        if not items:
            continue
        r = price(sp, items, state.get("weights", {}).get(sp, {}))
        by = {it["base"]["key"]: it for it in items}
        for x in r:
            x["f"] = dict(by[x["key"]]["ctx"])
        rows += r
    return rows


def settle(track, date):
    """Closing line (q_close) and result for this module's game lines, from Cukey's stored games."""
    changed = False
    need = [t for t in track.values() if str(t.get("sgo_id", "")).startswith("cukey") and ("actual" not in t or "q_close" not in t)]
    for t in need:
        st = to_et(t["start"]) if t.get("start") else None
        if not st:
            continue
        months = {st.strftime("%Y-%m"), (st + timedelta(days=1)).strftime("%Y-%m")}
        g = None
        for m in months:
            f = _get(f"data/games/{t['sport']}/{m}.json") or {}
            g = (f if isinstance(f, dict) else {}).get(str(t["game"]))
            if g:
                break
        if not g:
            continue
        cl = (g.get("close") or {}).get(t["market"] if t["market"] != "ml" else "ml")
        if "q_close" not in t and cl and len(cl) >= 2 and None not in cl[:2]:
            if t["market"] == "ml":
                q, line_c = devig(am_to_prob(cl[0]), am_to_prob(cl[1]))[0], 0.0
            else:
                if len(cl) < 3 or cl[1] is None or cl[2] is None:
                    q = None
                else:
                    q = devig(am_to_prob(cl[1]), am_to_prob(cl[2]))[0]
                line_c = (-cl[0] if t["market"] == "spread" else cl[0])
            if q is not None:
                dd = line_c - t["line"]
                if dd and t.get("ladder"):
                    pts = [(float(k), v) for k, v in t["ladder"].items() if v is not None]
                    a = min(pts, key=lambda kv: abs(kv[0]))[1]
                    b = min(pts, key=lambda kv: abs(kv[0] - dd))[1]
                    q += a - b
                t["q_close"], t["close_line"] = round(min(max(q, 0.01), 0.99), 4), line_c
                if t["market"] == "ml":
                    t["close_over"], t["close_under"] = cl[0], cl[1]
                else:
                    t["close_over"], t["close_under"] = cl[1], cl[2]
                changed = True
        r = g.get("result") or {}
        if "actual" not in t and r.get("hs") is not None and r.get("as") is not None:
            t["actual"] = r["hs"] + r["as"] if t["market"] == "total" else r["hs"] - r["as"]
            changed = True
    return changed
