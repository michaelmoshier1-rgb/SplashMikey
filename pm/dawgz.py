"""+Dawgz: at 8 AM ET, for every game today, if the team with the higher pre-game Elo has the worse season record,
bet that team's moneyline at the 8 AM price, underdogs only (longer odds than the opponent); no tennis. Identical records or Elo: no bet.
Ratings, lines, closes and results all come from Cukey (Elo + DraftKings via ESPN; tennis via Kalshi)."""
import glob
import json
import os
from datetime import datetime, timedelta

import requests

from . import config as C, lines
from .util import am_to_prob, devig

LOCK_HOUR = 8
SPORTS = ["nfl", "nba", "nhl"]                              # +Dawgz: pro leagues only (no college, no tennis)
SEASON = {"nfl": "2026-08-01", "ncaaf": "2026-08-01", "nba": "2026-10-01", "nhl": "2026-10-01", "ncaab": "2026-11-01",
          "atp": "2026-01-01", "wta": "2026-01-01"}
DIR = os.path.join(C.DATA, "dawgz")
OUT = os.path.join(C.DOCS, "dawgz.json")
# +Median: underdogs of +200 or longer, only when both teams are on the same side of their league's median Elo. Same 8 AM lock, sports, prices and grading as +Dawgz.
VARIANTS = {"dawgz": (DIR, OUT), "bands": (os.path.join(C.DATA, "bands"), os.path.join(C.DOCS, "bands.json"))}          # Dec 24: +Median folded into +Dawgz (same bets file, page and alerts)
BIG_MIN = 200
MIN_GAMES = {"nfl": 8, "ncaaf": 3, "nba": 10, "ncaab": 3, "nhl": 20, "atp": 20, "wta": 20}   # same lists as the Elo tab
MEDIAN_SPORTS = ["nfl", "nba", "nhl"]                        # +Median: pro leagues only (no college, no tennis)
FAV_MAX = -199                                                # +Median favorites: -199 or shorter (-188, -150, ...)


def pkey(name):
    """Tennis player key, the way Cukey's ratings name players."""
    import unicodedata
    n = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(ch if ch.isalpha() else " " for ch in n).split())
LABEL = {"nba": "NBA", "nhl": "NHL", "nfl": "NFL", "ncaaf": "NCAAF", "ncaab": "NCAAB", "atp": "ATP", "wta": "WTA"}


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


def months(start, end):
    d = datetime.strptime(start[:7] + "-01", "%Y-%m-%d")
    while d.strftime("%Y-%m") <= end[:7]:
        yield d.strftime("%Y-%m")
        d = (d + timedelta(days=32)).replace(day=1)


def games(sp, start, end):
    out = {}
    for m in months(start, end):
        out.update(lines._get(f"data/games/{sp}/{m}.json") or {})
    return out


def tkey(sp, t):
    return (t.get("name") or "").lower() if sp in ("atp", "wta") else str(t.get("id"))


def records(gs, sp, before):
    """{team: [wins, losses]} from final games this season that started before `before` (ET date)."""
    rec = {}
    for g in gs.values():
        r = g.get("result")
        if not r or g.get("state") != "final" or (g.get("start") or "")[:10] < SEASON[sp] or (g.get("start") or "")[:10] >= before:
            continue
        hs, as_ = r.get("hs"), r.get("as")
        if hs is None or as_ is None or hs == as_:
            continue
        h, a = tkey(sp, g["home"]), tkey(sp, g["away"])
        rec.setdefault(h, [0, 0]); rec.setdefault(a, [0, 0])
        if hs > as_:
            rec[h][0] += 1; rec[a][1] += 1
        else:
            rec[a][0] += 1; rec[h][1] += 1
    return rec


ESPN = {"nfl": ("football/nfl", {}), "ncaaf": ("football/college-football", {"groups": 80, "limit": 400}),
        "nba": ("basketball/nba", {}), "ncaab": ("basketball/mens-college-basketball", {"groups": 50, "limit": 400}),
        "nhl": ("hockey/nhl", {})}


def espn_records(sp, date):
    """{team id: win share} entering today's games, from ESPN's scoreboard records (ties count half in the NFL;
    NHL overtime/shootout losses count as losses). A game already final has its result taken back out."""
    path, extra = ESPN[sp]
    try:
        r = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard",
                         params=dict(extra, dates=date.replace("-", "")), headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        evs = r.json().get("events", []) if r.status_code == 200 else []
    except (requests.RequestException, ValueError):
        evs = []
    out = {}
    for e in evs:
        comp = (e.get("competitions") or [{}])[0]
        post = ((e.get("status") or {}).get("type") or {}).get("state") == "post"
        for c in comp.get("competitors", []):
            recs = c.get("records") or []
            rec = next((x for x in recs if x.get("type") == "total" or (x.get("name") or "").lower() in ("overall", "all splits")), recs[0] if recs else None)
            if not rec or not rec.get("summary"):
                continue
            try:
                parts = [int(x) for x in rec["summary"].split("-")]
            except ValueError:
                continue
            w, l = parts[0], parts[1] if len(parts) > 1 else 0
            t = parts[2] if len(parts) > 2 else 0
            if post:                                     # back out today's result
                tie = not any(x.get("winner") for x in comp.get("competitors", []))
                if c.get("winner"):
                    w -= 1
                elif sp == "nfl" and tie:
                    t -= 1
                elif sp == "nhl" and ((e.get("status") or {}).get("period") or 3) > 3:
                    t -= 1                               # overtime / shootout loss
                else:
                    l -= 1
            gp = w + l + t
            if gp <= 0:
                continue
            share = (w + 0.5 * t) / gp if sp == "nfl" else w / gp
            out[str((c.get("team") or {}).get("id"))] = (share, f"{w}-{l}" + (f"-{t}" if len(parts) > 2 else ""))
    return out


def ml_at(g, t_iso):
    """Moneyline [home, away] from the last snapshot at or before t_iso."""
    s = [z for z in g.get("snaps") or [] if z[0] <= t_iso and len(z) >= 9 and z[7] is not None and z[8] is not None]
    return [s[-1][7], s[-1][8]] if s else None


def pick_games(date, now=None):
    """Today's +Dawgz bets: (sp, game, side 'home'/'away', price, info)."""
    cd = lines._get("docs/data.json") or {}
    lock_t = f"{date}T{LOCK_HOUR:02d}:00-05:00"
    out = []
    for sp in SPORTS:
        elo = {tkey(sp, t): t["elo"] for t in (cd.get("teams") or {}).get(sp) or [] if t.get("elo") is not None}
        gs = games(sp, SEASON[sp], date)
        if sp in ESPN:
            rec = espn_records(sp, date)
        else:                                            # tennis: this year's match record from Cukey's results
            rec = {k: (v[0] / sum(v), f"{v[0]}-{v[1]}") for k, v in records(gs, sp, date).items() if sum(v)}
        for g in gs.values():
            if (g.get("start") or "")[:10] != date:
                continue
            if g.get("start") <= lock_t:            # already started at lock time
                continue
            h, a = tkey(sp, g["home"]), tkey(sp, g["away"])
            if h not in elo or a not in elo or h not in rec or a not in rec:
                continue
            eh, ea = round(elo[h]), round(elo[a])
            (ph, rh), (pa, ra) = rec[h], rec[a]
            if eh == ea or abs(ph - pa) < 1e-9:
                continue
            side = "home" if eh > ea else "away"
            if (ph if side == "home" else pa) >= (pa if side == "home" else ph):
                continue                            # the higher-Elo team must have the worse record
            ml = ml_at(g, lock_t)
            if not ml:
                continue
            price = ml[0] if side == "home" else ml[1]
            other = ml[1] if side == "home" else ml[0]
            if price is None or other is None or am_to_prob(price) >= am_to_prob(other):
                continue                                # underdogs only: longer odds than the opponent
            team, opp = (g["home"], g["away"]) if side == "home" else (g["away"], g["home"])
            out.append({"key": f"dawgz|{sp}|{g['id']}", "date": date, "sport": sp, "game": g["id"], "start": g["start"],
                        "side": "over" if side == "home" else "under", "price": price, "ml_home": ml[0], "ml_away": ml[1],
                        "player": f"{g['away'].get('abbr')} @ {g['home'].get('abbr')}", "pick": f"{team.get('abbr')} ML",
                        "team": g["home"].get("abbr"), "opp": g["away"].get("abbr"), "home": side == "home", "logos": [team.get("logo")] if team.get("logo") else [],
                        "tv": g.get("tv"), "elo": [eh, ea] if side == "home" else [ea, eh],
                        "rec": [rh, ra] if side == "home" else [ra, rh], "at": lock_t, "src": "dawgz", "market": "ml"})
    return out


def pick_big(date, now=None):
    """+Median: the underdog at +200 or longer, when both teams are above, or both below, the league's median Elo."""
    cd = lines._get("docs/data.json") or {}
    lock_t = f"{date}T{LOCK_HOUR:02d}:00-05:00"
    out = []
    meds = median_elos(cd)                      # every rated team (Cukey's full list)
    for sp in MEDIAN_SPORTS:
        tennis = sp in ("atp", "wta")
        if sp not in meds:
            continue
        elo, avg = meds[sp]                         # avg = the league median Elo
        for g in games(sp, SEASON[sp], date).values():
            if (g.get("start") or "")[:10] != date or g.get("start") <= lock_t:
                continue
            h, a = ((pkey(g["home"].get("name")), pkey(g["away"].get("name"))) if tennis else (str(g["home"]["id"]), str(g["away"]["id"])))
            if h not in elo or a not in elo:
                continue
            eh, ea = round(elo[h]), round(elo[a])
            if not ((elo[h] > avg and elo[a] > avg) or (elo[h] < avg and elo[a] < avg)):
                continue                                # both green or both red
            ml = ml_at(g, lock_t)
            if not ml or ml[0] is None or ml[1] is None:
                continue
            side = "home" if am_to_prob(ml[0]) < am_to_prob(ml[1]) else "away" if am_to_prob(ml[1]) < am_to_prob(ml[0]) else None
            if not side:
                continue
            price = ml[0] if side == "home" else ml[1]
            if price < BIG_MIN:
                continue                                # +200 or longer only
            team = g["home"] if side == "home" else g["away"]
            out.append({"key": f"median|{sp}|{g['id']}", "date": date, "sport": sp, "game": g["id"], "start": g["start"],
                        "side": "over" if side == "home" else "under", "price": price, "ml_home": ml[0], "ml_away": ml[1],
                        "player": f"{g['away'].get('abbr')} @ {g['home'].get('abbr')}", "pick": f"{team.get('abbr')} ML",
                        "team": g["home"].get("abbr"), "opp": g["away"].get("abbr"), "home": side == "home",
                        "logos": [team.get("logo")] if team.get("logo") else [], "tv": g.get("tv"),
                        "elo": [eh, ea] if side == "home" else [ea, eh], "elo_median": round(avg, 1), "zone": "green" if elo[h] > avg else "red",
                        "at": lock_t, "src": "median", "market": "ml"})
    return out


CBB_TOP, CBB_MIN_GAMES = 30, 8


def cbb_ranks(cd):
    """{team id: Elo rank} for NCAAB teams with 8+ games in Cukey's full ratings list (1 = best)."""
    full = (cd.get("elo_all") or {}).get("ncaab") or {}
    el = {k: e for k, (e, n) in full.items() if e is not None and (n or 0) >= CBB_MIN_GAMES}
    return {k: i + 1 for i, k in enumerate(sorted(el, key=lambda k: -el[k]))}, el


def pick_cbb(date, now=None):
    """Median CBB: both teams in the NCAAB Elo top 30 and in the same half of it (1-15 or 16-30): the underdog at
    +200 or longer, at the 8 AM line."""
    cd = lines._get("docs/data.json") or {}
    lock_t = f"{date}T{LOCK_HOUR:02d}:00-05:00"
    rk, el = cbb_ranks(cd)
    out = []
    if not rk:
        return out
    half = CBB_TOP / 2
    for g in games("ncaab", SEASON["ncaab"], date).values():
        if (g.get("start") or "")[:10] != date or g.get("start") <= lock_t:
            continue
        h, a = str(g["home"]["id"]), str(g["away"]["id"])
        if rk.get(h, 999) > CBB_TOP or rk.get(a, 999) > CBB_TOP or (rk[h] <= half) != (rk[a] <= half):
            continue
        ml = ml_at(g, lock_t)
        if not ml or ml[0] is None or ml[1] is None:
            continue
        side = "home" if am_to_prob(ml[0]) < am_to_prob(ml[1]) else "away" if am_to_prob(ml[1]) < am_to_prob(ml[0]) else None
        if not side:
            continue
        price = ml[0] if side == "home" else ml[1]
        if price < BIG_MIN:
            continue
        team = g["home"] if side == "home" else g["away"]
        out.append({"key": f"cbb|ncaab|{g['id']}", "date": date, "sport": "ncaab", "game": g["id"], "start": g["start"],
                    "side": "over" if side == "home" else "under", "price": price, "ml_home": ml[0], "ml_away": ml[1],
                    "player": f"{g['away'].get('abbr')} @ {g['home'].get('abbr')}", "pick": f"{team.get('abbr')} ML",
                    "team": g["home"].get("abbr"), "opp": g["away"].get("abbr"), "home": side == "home",
                    "logos": [team.get("logo")] if team.get("logo") else [], "tv": g.get("tv"),
                    "elo": [round(el[h]), round(el[a])] if side == "home" else [round(el[a]), round(el[h])],
                    "elo_rank": [rk[h], rk[a]] if side == "home" else [rk[a], rk[h]], "at": lock_t, "src": "cbb", "market": "ml"})
    return out


def notify(bets, title, tag="dog"):
    """ntfy push (repo secret NTFY_TOPIC)."""
    import urllib.request
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic or not bets:
        return False
    lab = {"nba": "NBA", "nhl": "NHL", "nfl": "NFL", "ncaaf": "NCAAF", "ncaab": "NCAAB", "atp": "ATP", "wta": "WTA"}
    body = "\n".join(f"{lab.get(b['sport'], b['sport'].upper())} {b['player']}: {b['pick']} {'+' if b['price'] > 0 else ''}{b['price']:g}"
                     for b in sorted(bets, key=lambda b: b["start"]))
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), method="POST",
                                 headers={"Title": title, "Tags": tag, "Priority": "high",
                                          "Click": "https://michaelmoshier1-rgb.github.io/SplashMikey/"})
    try:
        urllib.request.urlopen(req, timeout=15)
        return True
    except Exception as e:
        print("notify failed:", e)
        return False


def median_elos(cd):
    """{sport: (elo by team key, league median)} from Cukey's full ratings list."""
    out = {}
    full = cd.get("elo_all") or {}
    for sp in MEDIAN_SPORTS:
        tennis = sp in ("atp", "wta")
        if full.get(sp):
            el = {k: e for k, (e, n) in full[sp].items() if e is not None and (n or 0) >= MIN_GAMES[sp]}
        else:                                       # fallback: the published (top-400) table
            el = {(pkey(t.get("name")) if tennis else str(t["id"])): t["elo"] for t in (cd.get("teams") or {}).get(sp) or []
                  if t.get("elo") is not None and (t.get("games") or 0) >= MIN_GAMES[sp]}
        if el:
            es = sorted(el.values()); n = len(es)
            out[sp] = (el, es[n // 2] if n % 2 else (es[n // 2 - 1] + es[n // 2]) / 2)
    return out


def scan_median(now):
    """+Median, every 15 minutes outside midnight-8 AM ET: lock a game's underdog the first time it is +200 or longer
    while both teams sit on the same side of the league median Elo. One bet per game, at the price seen then."""
    if now.hour < LOCK_HOUR:
        return []
    DIR_ = DIR                                  # +Median plays live inside +Dawgz
    cd = lines._get("docs/data.json") or {}
    meds = median_elos(cd)
    have = set()                                # one bet per game across both rules
    for p in glob.glob(os.path.join(DIR_, "2*.json")):
        have |= {(b["sport"], str(b["game"])) for b in _load(p, {}).get("bets", [])}
    new = []
    for sp in MEDIAN_SPORTS:
        if sp not in meds:
            continue
        el, med = meds[sp]
        tennis = sp in ("atp", "wta")
        for g in (cd.get("lines") or {}).get(sp) or []:
            key = f"median|{sp}|{g['id']}"
            if (sp, str(g["id"])) in have or g.get("state") != "pre" or not g.get("start") or datetime.fromisoformat(g["start"]) <= now:
                continue
            ml = (g.get("cur") or {}).get("ml")
            if not ml or ml[0] is None or ml[1] is None:
                continue
            full = (lines._get(f"data/games/{sp}/{g['start'][:7]}.json") or {}).get(str(g["id"])) or {}
            hm, aw = full.get("home") or g.get("home") or {}, full.get("away") or g.get("away") or {}
            h, a = ((pkey(hm.get("name")), pkey(aw.get("name"))) if tennis else (str(hm.get("id")), str(aw.get("id"))))
            if h not in el or a not in el:
                continue
            qh, qa = am_to_prob(ml[0]), am_to_prob(ml[1])
            if qh == qa:
                continue
            dog, fav = ("home", "away") if qh < qa else ("away", "home")
            e_dog, e_fav = (el[h], el[a]) if dog == "home" else (el[a], el[h])
            p_dog, p_fav = (ml[0], ml[1]) if dog == "home" else (ml[1], ml[0])
            if ((e_dog > med and e_fav > med) or (e_dog < med and e_fav < med)) and p_dog >= BIG_MIN:
                side, price, rule = dog, p_dog, "dog"           # same tier, the dog at +200 or longer
            else:                                       # (favorites rule removed Dec 24: +200 dogs only)
                continue
            team = hm if side == "home" else aw
            ab = (lambda t: t.get("short") or t.get("abbr")) if tennis else (lambda t: t.get("abbr"))
            date = datetime.fromisoformat(g["start"]).strftime("%Y-%m-%d")
            b = {"key": key, "date": date, "sport": sp, "game": g["id"], "start": g["start"],
                 "side": "over" if side == "home" else "under", "price": price, "ml_home": ml[0], "ml_away": ml[1],
                 "player": f"{ab(aw)} @ {ab(hm)}", "pick": f"{ab(team)} ML", "team": ab(hm), "opp": ab(aw), "home": side == "home",
                 "logos": [team.get("logo")] if team.get("logo") else [], "tv": g.get("tv"),
                 "elo": [round(el[h]), round(el[a])] if side == "home" else [round(el[a]), round(el[h])],
                 "elo_median": round(med, 1), "zone": "split" if rule == "fav" else ("green" if el[h] > med else "red"), "rule": rule,
                 "at": now.isoformat(timespec="minutes"), "src": "median", "market": "ml"}
            p = os.path.join(DIR_, f"{date}.json")
            lk = _load(p, {"date": date, "bets": []})
            lk["bets"].append(b)
            _save(p, lk)
            have.add((sp, str(g["id"])))
            new.append(b)
            print("median lock:", sp, b["player"], b["pick"], price)
    if new:
        pass  # lock alerts now come from the combined +All alert (pm/all_alerts.py)
        # notify(new, f"+Dawgz - {len(new)} play{'s' if len(new) != 1 else ''} locked", tag="wolf")
        print(f"median: locked {len(new)}")
    return new


def lock(date, now, v="dawgz"):
    """The 8 AM +Dawgz card (higher Elo, worse record, underdog). +Median plays already in the day's file stay."""
    p = os.path.join(DIR, f"{date}.json")
    lk = _load(p, {"date": date, "bets": []})
    if lk.get("locked_at"):
        return False
    have = {(b["sport"], str(b["game"])) for b in lk["bets"]}
    bets = []
    for rule, picks in (("median", pick_big(date, now)), ("cbb", pick_cbb(date, now))):   # Median (pros) + Median CBB
        for b in picks:
            if (b["sport"], str(b["game"])) in have:
                continue
            b["rule"] = rule
            have.add((b["sport"], str(b["game"])))
            bets.append(b)
    lk["bets"] += bets
    lk["locked_at"] = now.isoformat(timespec="minutes")
    _save(p, lk)
    print(f"{v}: {len(bets)} plays locked for {date}")
    if v == "dawgz" and bets:
        pass  # lock alerts now come from the combined +All alert (pm/all_alerts.py)
        # notify(bets, f"+Dawgz - {len(bets)} play{'s' if len(bets) != 1 else ''} locked", tag="wolf")
    return True


def _clv(b, ml):
    if not ml or ml[0] is None or ml[1] is None:
        return None
    qh = devig(am_to_prob(ml[0]), am_to_prob(ml[1]))[0]
    q = qh if b["side"] == "over" else 1 - qh
    return round(q - am_to_prob(b["price"]), 4)


def refresh(now, v="dawgz"):
    DIR, OUT = VARIANTS[v]
    """Grades, closing CLV and live CLV for every +Dawgz bet; writes docs/dawgz.json."""
    cd = lines._get("docs/data.json") or {}
    cur = {(sp, str(g["id"])): g for sp, gs in (cd.get("lines") or {}).items() for g in gs}
    bets = []
    for p in sorted(glob.glob(os.path.join(DIR, "2*.json"))):
        lk = _load(p, {})
        changed = False
        for b in lk.get("bets", []):
            if b.get("res") in ("win", "loss", "push") and b.get("clv") is not None:
                continue
            g = (lines._get(f"data/games/{b['sport']}/{b['start'][:7]}.json") or {}).get(str(b["game"])) or {}
            close = (g.get("close") or {}).get("ml")
            if close and b.get("clv") is None:
                c = _clv(b, close)
                if c is not None:
                    b["clv"], b["close"] = c, close[0] if b["side"] == "over" else close[1]; changed = True
            r = g.get("result")
            if r and g.get("state") == "final" and r.get("hs") is not None and b.get("res") not in ("win", "loss", "push"):
                hs, as_ = r["hs"], r["as"]
                won = (hs > as_) if b["side"] == "over" else (as_ > hs)
                b["res"] = "push" if hs == as_ else ("win" if won else "loss")
                pr = b["price"]
                b["profit"] = 0.0 if hs == as_ else (round((pr / 100 if pr > 0 else 100 / -pr), 3) if won else -1.0)
                changed = True
            if b.get("clv") is None:
                cg = cur.get((b["sport"], str(b["game"])))
                if cg and (cg.get("cur") or {}).get("ml"):
                    b["live_clv"] = _clv(b, cg["cur"]["ml"]); changed = True
        if changed:
            _save(p, lk)
        bets += lk.get("bets", [])
    card_day = (now - timedelta(hours=5)).strftime("%Y-%m-%d")
    hist = _load(os.path.join(DIR, "clv_series.json"), {})
    today = [b for b in bets if b["date"] == card_day]
    vals = [b.get("clv") if b.get("clv") is not None else b.get("live_clv") for b in today]
    vals = [v for v in vals if v is not None]
    if vals:
        ser = hist.setdefault(card_day, [])
        avg = sum(vals) / len(vals)
        exp = sum((v + am_to_prob(b["price"])) * ((b["price"] / 100 if b["price"] > 0 else 100 / -b["price"])) - (1 - v - am_to_prob(b["price"]))
                  for b in today for v in [b.get("clv") if b.get("clv") is not None else b.get("live_clv")] if v is not None)
        ser.append([now.isoformat(timespec="minutes"), round(avg, 4), round(exp, 3), len(vals)])
        hist = {k: v for k, v in hist.items() if k >= (now - timedelta(days=3)).strftime("%Y-%m-%d")}
        _save(os.path.join(DIR, "clv_series.json"), hist)
    data = {"updated": now.isoformat(timespec="minutes"), "slate": card_day, "card_day": card_day, "scan_hours": [LOCK_HOUR],
            "labels": {sp: {"ml": "Moneyline"} for sp in sorted({b["sport"] for b in bets} | set(SPORTS))}, "board": [], "today_clv": hist.get(card_day, []),
            "bets": sorted(bets, key=lambda b: (b["date"], b.get("start") or "")), "stats": {}, "model": v}
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"{v}: page {len(bets)} bets")
