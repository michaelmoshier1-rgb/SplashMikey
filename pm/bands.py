"""+Bands: the underdog moneyline when both teams sit in the same Elo band, with bands built from Elo strength.
Chosen from 13-17 seasons of history (closing / Pinnacle lines, Elo rebuilt before every game, no hindsight):

  NBA    natural-break bands (a new band wherever two neighbours are > 0.10 league SD apart), whole league, dog +130 or longer
  NFL    fixed bands: the league split into 4 equal bands by Elo rank, dog +130 or longer
  NCAAB  top 15% of the Elo list (8+ games), the two teams within 0.30 league SD of each other, dog +130 or longer
  WTA    top 15% of the Elo list (20+ matches), natural-break bands at 0.15 league SD, dog +150 or longer
  MLB    (from Opening Day, once Cukey tracks MLB) natural-break bands at 0.30 SD, dog +150 or longer

Same 8 AM ET lock and price as +Median (nothing locks midnight-8 AM), 1u flat, graded by dawgz.refresh(v="bands")."""
import math
import os
import statistics as st

from . import config as C, lines
from .dawgz import LOCK_HOUR, SEASON, _load, _save, games, ml_at, pkey
from .util import am_to_prob

DIR = os.path.join(C.DATA, "bands")
OUT = os.path.join(C.DOCS, "bands.json")
MIN_N = {"nba": 10, "nfl": 4, "ncaab": 8, "wta": 20}
RULES = {"nba": dict(kind="gap", sd=0.10, pool=1.0, min=130),
         "nfl": dict(kind="fixed", k=4, pool=1.0, min=130),
         "ncaab": dict(kind="diff", sd=0.30, pool=0.15, min=130),
         "wta": dict(kind="gap", sd=0.15, pool=0.15, min=150)}
SPORTS = list(RULES)


def ratings(cd, sp):
    """{team key: Elo} for teams with enough games, from Cukey's full ratings list."""
    full = (cd.get("elo_all") or {}).get(sp) or {}
    return {k: e for k, (e, n) in full.items() if e is not None and (n or 0) >= MIN_N[sp]}


def same_band(sp, el, h, a):
    """(qualifies, info) for two team keys under the sport's band rule."""
    R = RULES[sp]
    order = sorted(el, key=lambda k: -el[k])
    pos = {k: i for i, k in enumerate(order)}
    if h not in pos or a not in pos or len(order) < 20:
        return False, {}
    sd = st.pstdev([el[k] for k in order]) or 1.0
    if max(pos[h], pos[a]) >= R["pool"] * len(order):
        return False, {}
    info = {"rank": [pos[h] + 1, pos[a] + 1], "teams": len(order)}
    if R["kind"] == "fixed":
        g = math.ceil(len(order) / R["k"])
        info["band"] = [pos[h] // g + 1, pos[a] // g + 1]
        return pos[h] // g == pos[a] // g, info
    if R["kind"] == "diff":
        d = abs(el[h] - el[a]) / sd
        info["gap_sd"] = round(d, 2)
        return d <= R["sd"], info
    band, ids = 1, {}
    for i, k in enumerate(order):
        if i and el[order[i - 1]] - el[k] > R["sd"] * sd:
            band += 1
        ids[k] = band
    info["band"] = [ids[h], ids[a]]
    return ids[h] == ids[a], info


def pick(date, now=None):
    cd = lines._get("docs/data.json") or {}
    lock_t = f"{date}T{LOCK_HOUR:02d}:00-05:00"
    out = []
    for sp in SPORTS:
        el = ratings(cd, sp)
        if not el:
            continue
        tennis = sp == "wta"
        for g in games(sp, SEASON[sp], date).values():
            if (g.get("start") or "")[:10] != date or g.get("start") <= lock_t:
                continue
            h, a = ((pkey(g["home"].get("name")), pkey(g["away"].get("name"))) if tennis else (str(g["home"]["id"]), str(g["away"]["id"])))
            ok, info = same_band(sp, el, h, a)
            if not ok:
                continue
            ml = ml_at(g, lock_t)
            if not ml or ml[0] is None or ml[1] is None:
                continue
            qh, qa = am_to_prob(ml[0]), am_to_prob(ml[1])
            if qh == qa:
                continue
            side = "home" if qh < qa else "away"
            price = ml[0] if side == "home" else ml[1]
            if price < RULES[sp]["min"]:
                continue
            team = g["home"] if side == "home" else g["away"]
            ab = (lambda t: t.get("short") or t.get("abbr")) if tennis else (lambda t: t.get("abbr"))
            out.append({"key": f"bands|{sp}|{g['id']}", "date": date, "sport": sp, "game": g["id"], "start": g["start"],
                        "side": "over" if side == "home" else "under", "price": price, "ml_home": ml[0], "ml_away": ml[1],
                        "player": f"{ab(g['away'])} @ {ab(g['home'])}", "pick": f"{ab(team)} ML",
                        "team": ab(g["home"]), "opp": ab(g["away"]), "home": side == "home",
                        "logos": [team.get("logo")] if team.get("logo") else [], "tv": g.get("tv"),
                        "elo": [round(el[h]), round(el[a])] if side == "home" else [round(el[a]), round(el[h])],
                        "band_info": info, "at": lock_t, "src": "bands", "rule": "bands", "market": "ml"})
    return out


def lock(date, now):
    p = os.path.join(DIR, f"{date}.json")
    lk = _load(p, {"date": date, "bets": []})
    if lk.get("locked_at"):
        return False
    have = {(b["sport"], str(b["game"])) for b in lk["bets"]}
    new = [b for b in pick(date, now) if (b["sport"], str(b["game"])) not in have]
    lk["bets"] += new
    lk["locked_at"] = now.isoformat(timespec="minutes")
    _save(p, lk)
    print(f"bands: {len(new)} plays locked for {date}")
    return True
