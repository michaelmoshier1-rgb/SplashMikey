"""SplashMikey: every game's OPENING line (spread, total, moneyline), refreshed every 15 minutes (GitHub Actions).

NFL, NBA, NHL, MLB, NCAAF, NCAAB: ESPN's free scoreboard (DraftKings open and current lines, team logos, neutral sites,
MLB probable pitchers with ERA). ATP and WTA: Cukey's recorded Kalshi match prices (first reading = the opener).
Writes
  docs/games.json   today's and tomorrow's games (football: this week) with their opening lines only (the Openers tab)
  docs/recent.json  the last 10 days and the next few: open, current and closing lines, every line move today (for the
                    live CLV chart), scores and finals. The page grades your picks from it.
Your picks live in your browser; these files only carry games and lines."""
import json
import os
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "games.json")
SB = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={d}&limit=500{q}"   # one day per call: ESPN rejects date ranges
ESPN = {   # key: (label, path, extra query, market)
    "nfl":   ("NFL",   "football/nfl", "", "spread"),
    "nba":   ("NBA",   "basketball/nba", "", "spread"),
    "nhl":   ("NHL",   "hockey/nhl", "", "ml"),
    "mlb":   ("MLB",   "baseball/mlb", "", "ml"),
    "ncaaf": ("NCAAF", "football/college-football", "&groups=80", "spread"),
    "ncaab": ("NCAAB", "basketball/mens-college-basketball", "&groups=50", "spread"),
}
TENNIS = {"atp": "ATP", "wta": "WTA"}
CUKEY_RAW = "https://raw.githubusercontent.com/michaelmoshier1-rgb/cukey/main/data/games/{sp}/{m}.json"


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace("+", "")
    if s.upper() in ("EVEN", "EV"):
        return 100.0
    if s.upper() == "PK":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return None


def dget(d, *ks):
    for k in ks:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def team(c):
    t = c.get("team") or {}
    rec = next((r.get("summary") for r in c.get("records") or [] if r.get("type") == "total" or r.get("name") == "overall"), None)
    return dict(abbr=(t.get("abbreviation") or "").upper(), name=t.get("displayName") or "",
                short=t.get("shortDisplayName") or t.get("location") or t.get("displayName") or "", logo=t.get("logo") or "",
                rec=rec)   # season record, e.g. "14-8" (NHL "W-L-OTL")


def pitcher(c):
    """MLB probable starter: name and ERA (blank when ESPN hasn't posted one)."""
    for p in c.get("probables") or []:
        nm = dget(p, "athlete", "shortName") or dget(p, "athlete", "displayName")
        era = None
        for s in p.get("statistics") or []:
            if str(s.get("abbreviation") or s.get("name") or "").upper() == "ERA":
                era = s.get("displayValue")
        if nm:
            return dict(name=nm, era=era)
    return None


def _ln(x):
    s = str(x if x is not None else "").strip().lower().lstrip("ou")
    if s in ("pk", "pick", "even", "ev"):
        return 0.0
    try:
        return float(s.replace("+", ""))
    except ValueError:
        return None


def fix_sign(sp, ml):
    """ESPN sometimes flips a spread's sign: trust the moneyline's favorite when it clearly disagrees."""
    if not sp or not ml or sp[0] is None or ml[0] is None or ml[1] is None:
        return sp
    p = lambda x: -x / (-x + 100) if x < 0 else 100 / (x + 100)
    ph = p(ml[0]) / (p(ml[0]) + p(ml[1]))
    if abs(ph - 0.5) >= 0.12 and abs(sp[0]) >= 2.5 and ((sp[0] < 0) != (ph > 0.5)):
        return [-sp[0]] + list(sp[1:])
    return sp


def odds_oc(comp):
    """DraftKings (else the first book) opening and current lines:
    {"open": {"spread": [home line, home price, away price], "total": [line, over, under], "ml": [home, away]}, "cur": {...}}"""
    lst = comp.get("odds") or []
    if not lst:
        return {}, {}
    o = next((x for x in lst if "draft" in str(dget(x, "provider", "name") or "").lower()), lst[0])
    out = {"open": {}, "cur": {}}
    for which, key in (("open", "open"), ("close", "cur")):
        l = _ln(dget(o, "pointSpread", "home", which, "line"))
        if l is None:
            al = _ln(dget(o, "pointSpread", "away", which, "line"))
            l = -al if al is not None else None
        if l is not None:
            out[key]["spread"] = [l, num(dget(o, "pointSpread", "home", which, "odds")) or -110, num(dget(o, "pointSpread", "away", which, "odds")) or -110]
        t = _ln(dget(o, "total", "over", which, "line"))
        if t is not None:
            out[key]["total"] = [t, num(dget(o, "total", "over", which, "odds")) or -110, num(dget(o, "total", "under", which, "odds")) or -110]
        h, a = num(dget(o, "moneyline", "home", which, "odds")), num(dget(o, "moneyline", "away", which, "odds"))
        if h and a:
            out[key]["ml"] = [h, a]
    c = out["cur"]                                   # older ESPN layouts: current lines only
    if "spread" not in c and o.get("details") and o.get("spread") is not None:
        det = str(o["details"]).split()
        v = num(det[-1]) if det else None
        hab = str(dget(o, "homeTeamOdds", "team", "abbreviation") or "").upper()
        if v is not None:
            c["spread"] = [v if det[0].upper() == hab else -v, num(dget(o, "homeTeamOdds", "spreadOdds")) or -110, num(dget(o, "awayTeamOdds", "spreadOdds")) or -110]
    if "total" not in c and num(o.get("overUnder")):
        c["total"] = [num(o.get("overUnder")), num(o.get("overOdds")) or -110, num(o.get("underOdds")) or -110]
    if "ml" not in c:
        h, a = num(dget(o, "homeTeamOdds", "moneyLine")), num(dget(o, "awayTeamOdds", "moneyLine"))
        if h and a:
            c["ml"] = [h, a]
    for k in ("open", "cur"):
        if "spread" in out[k] and "ml" in out[k]:
            out[k]["spread"] = fix_sign(out[k]["spread"], out[k]["ml"])
    return out["open"], out["cur"]


def espn_events(sp, days):
    label, path, q, mk = ESPN[sp]
    evs, seen = [], set()
    for d in days:
        try:
            data = get(SB.format(path=path, d=d.strftime("%Y%m%d"), q=q))
        except Exception as e:
            print(sp, d, "fetch failed:", e)
            continue
        for ev in data.get("events") or []:
            if ev.get("id") not in seen:
                seen.add(ev.get("id")); evs.append(ev)
    return evs


WEEKLY = {"nfl", "ncaaf"}   # football shows the whole current week, not just today and tomorrow
SB_WEEK = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?limit=500{q}{w}"


def iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def week_events(sp, now):
    """This week's games: the first calendar week (or postseason block) that hasn't ended; if every game in it is
    already final, the next one. Long blocks like bowl season are cut to the next 7 days."""
    label, path, q, mk = ESPN[sp]
    try:
        cal = (get(SB_WEEK.format(path=path, q=q, w="")).get("leagues") or [{}])[0].get("calendar") or []
    except Exception as e:
        print(sp, "calendar fetch failed:", e)
        return []
    weeks = [(st.get("value"), en.get("value"), iso(en["startDate"]), iso(en["endDate"]))
             for st in cal if isinstance(st, dict) for en in st.get("entries") or [] if en.get("startDate") and en.get("endDate")]
    weeks = sorted([w for w in weeks if w[3] > now - timedelta(days=3) and str(w[1]) != "999"], key=lambda w: w[2])
    out, first = [], None                              # last week (for finals), this week and next week
    for stype, wk, ws, we in weeks[:4]:
        try:
            evs = get(SB_WEEK.format(path=path, q=q, w=f"&seasontype={stype}&week={wk}")).get("events") or []
        except Exception as e:
            print(sp, "week fetch failed:", e)
            continue
        cut = max(ws, now) + timedelta(days=7)
        evs = [ev for ev in evs if iso(ev["date"]) <= cut]
        live = [ev for ev in evs if not dget(ev, "status", "type", "completed")]
        if first is None and live:
            first = len(out)
        for ev in evs:
            ev["_st"] = int(stype or 0)
        out.append(evs)
    if first is None:
        return []
    for i, evs in enumerate(out):
        for ev in evs:
            ev["_show"] = i in (first, first + 1)        # this week and next week on the Openers page
    return [ev for evs in out for ev in evs]


def espn_games(sp, days):
    mk = ESPN[sp][3]
    out = []
    evs = week_events(sp, datetime.now(ET)) if sp in WEEKLY else espn_events(sp, days)
    for ev in evs:
        comp = (ev.get("competitions") or [{}])[0]
        cs = comp.get("competitors") or []
        H = next((c for c in cs if c.get("homeAway") == "home"), None)
        A = next((c for c in cs if c.get("homeAway") == "away"), None)
        if not H or not A:
            continue
        st = (comp.get("status") or ev.get("status") or {}).get("type") or {}
        state = "final" if st.get("completed") else ("live" if st.get("state") == "in" else "pre")
        if "POSTPONED" in str(st.get("name") or "") or "CANCEL" in str(st.get("name") or ""):
            continue
        tv = next((b["names"][0] for b in comp.get("broadcasts") or [] if b.get("names")), None)
        start = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(ET)
        h, a = team(H), team(A)
        op, cu = odds_oc(comp)
        sc = [num(H.get("score")), num(A.get("score"))] if state != "pre" else None
        g = dict(id=f"{sp}-{ev['id']}", sport=sp, market=mk, start=start.isoformat(timespec="minutes"), state=state,
                 detail=st.get("shortDetail") or "", neutral=bool(comp.get("neutralSite")), tv=tv, home=h, away=a,
                 open=op, cur=cu, score=sc)
        if sp in WEEKLY:
            g["stype"], g["show"] = ev.get("_st", 0), ev.get("_show", True)
        if sp == "mlb":
            g["home"]["sp"], g["away"]["sp"] = pitcher(H), pitcher(A)
        out.append(g)
    return out


def tennis_games(sp, now):
    out = []
    for m in sorted({now.strftime("%Y-%m"), (now + timedelta(days=2)).strftime("%Y-%m")}):
        try:
            data = get(CUKEY_RAW.format(sp=sp, m=m))
        except Exception:
            continue
        for g in data.values():
            sn = [s for s in g.get("snaps") or [] if len(s) > 8 and s[7] is not None and s[8] is not None]
            mlo = [sn[0][7], sn[0][8]] if sn else None         # first reading Cukey saw = the opener
            ml = [sn[-1][7], sn[-1][8]] if sn else None
            pl = lambda t: dict(abbr=t.get("short") or t.get("abbr") or "", name=t.get("name") or "", short=t.get("short") or t.get("name") or "", logo="")
            r = g.get("result") or {}
            sc = [r.get("hs"), r.get("as")] if r.get("hs") is not None else None
            out.append(dict(id=f"{sp}-{g['id']}", sport=sp, market="ml", start=g["start"], state=g.get("state") or "pre", detail=g.get("detail") or "",
                            neutral=False, tv=None, home=pl(g["home"]), away=pl(g["away"]),
                            open=({"ml": mlo} if mlo else {}), cur=({"ml": ml} if ml else {}), score=sc))
    return out


CUKEY_ELO = "https://raw.githubusercontent.com/michaelmoshier1-rgb/cukey/main/docs/elo.json"     # every team / player
CUKEY_DATA = "https://raw.githubusercontent.com/michaelmoshier1-rgb/cukey/main/docs/data.json"   # fallback: top 400 only


def elo_tables():
    """Each sport's Elo, straight from Cukey's ratings (win/loss Elo with a margin-of-victory multiplier, 1500 = average):
    rows [abbr, name, logo, elo, games], best first. All-star / exhibition sides and defunct pro teams are dropped; the
    page hides low-sample college teams and players from the Elo tab but still shows their number on matchup rows.
    MLB isn't tracked by Cukey."""
    try:
        full = get(CUKEY_ELO)
    except Exception:
        full = None
    if not full:
        try:
            full = {sp: [[x.get("abbr") or "", x.get("name") or "", x.get("logo") or "", int(x["elo"]), x.get("games") or 0]
                         for x in rows if x.get("elo") is not None] for sp, rows in (get(CUKEY_DATA).get("teams") or {}).items()}
        except Exception as e:
            print("elo fetch failed:", e)
            return None
    out = {}
    for sp in list(ESPN) + list(TENNIS):
        t = full.get(sp) or []
        if t and sp in ("nfl", "nba", "nhl", "mlb"):
            top = max(r[4] for r in t)
            t = [r for r in t if r[4] >= 0.4 * top]
        out[sp] = sorted(t, key=lambda r: -r[3])
    return out


RECENT = os.path.join(os.path.dirname(OUT), "recent.json")
KEEP_DAYS = 10          # games stay in recent.json this long after they start (the page saves your graded picks itself)
SNAP_DAYS = 1           # every line move is kept until a day after the game starts (today's CLV chart)


FB_FLOOR = {"nfl": 19, "ncaaf": 11}   # football lines reopen Sunday evening (NFL) / Sunday late morning (CFB), ET


def fb_valid_from(g, games, R):
    """Regular-season football: when the real opener can first appear. Lines posted earlier are look-ahead lines.
    It is the later of (a) the Sunday before the game at the reopen hour and (b) both teams' previous game going final.
    Returns None while either team's previous game hasn't finished."""
    st = datetime.fromisoformat(g["start"])
    back = (st.weekday() + 1) % 7 or 7
    t = (st - timedelta(days=back)).replace(hour=FB_FLOOR[g["sport"]], minute=0, second=0, microsecond=0)
    for side in ("home", "away"):
        ab = g[side]["abbr"]
        prev = [x for x in games if x["sport"] == g["sport"] and x["start"] < g["start"] and x["id"] != g["id"]
                and ab in (x["home"]["abbr"], x["away"]["abbr"])]
        if not prev:
            continue                                     # bye week / first game: only the Sunday floor applies
        p = max(prev, key=lambda x: x["start"])
        if p["state"] != "final":
            return None
        fin = (R.get(p["id"]) or {}).get("fin")
        est = datetime.fromisoformat(p["start"]) + timedelta(hours=3, minutes=30)
        t = max(t, min(datetime.fromisoformat(fin), est + timedelta(hours=1, minutes=30)) if fin else est)
    return t


def update_recent(all_games, now):
    """open / cur / close lines, every move, scores and finals for each game we've seen recently."""
    try:
        R = json.load(open(RECENT)).get("games") or {}
    except Exception:
        R = {}
    stamp = now.isoformat(timespec="minutes")
    for g in sorted(all_games, key=lambda x: x["start"]):
        r = R.get(g["id"]) or dict(sport=g["sport"], start=g["start"],
                                   away=dict(abbr=g["away"]["abbr"], logo=g["away"].get("logo") or ""),
                                   home=dict(abbr=g["home"]["abbr"], logo=g["home"].get("logo") or ""), snaps=[])
        prev_state = r.get("state")
        r["start"], r["detail"] = g["start"], g.get("detail") or ""
        if g["state"] == "final" and "fin" not in r:   # when it went final; first seen already final: estimate it
            seen_live = prev_state in ("pre", "live")
            r["fin"] = stamp if seen_live else (datetime.fromisoformat(g["start"]) + timedelta(hours=3, minutes=30)).isoformat(timespec="minutes")
        r["state"] = g["state"]
        if g["sport"] in WEEKLY and g.get("stype") == 2:
            # regular-season football: ESPN's "open" can be a look-ahead line, so the opener is the first line we
            # see once the market has reopened for that game (after both teams' previous game and the Sunday reopen)
            if r.get("open") and ("open_at" not in r or r.get("v") != 2):
                r.pop("open")                            # drop a look-ahead "open" stored before this rule existed
            vf = fb_valid_from(g, all_games, R)
            if g["state"] == "pre" and g.get("cur") and vf is not None and now >= vf:
                for k, v in g["cur"].items():
                    if k not in r.get("open", {}):
                        r.setdefault("open", {})[k] = v
                        r["open_at"] = r.get("open_at") if r.get("v") == 2 else stamp
                        r["v"] = 2
            if r.get("open_at") and vf is not None:      # we started tracking well after the reopen: not the true opener
                r["late"] = datetime.fromisoformat(r["open_at"]) - vf > timedelta(hours=12)
        elif g.get("open"):
            for k, v in g["open"].items():
                r.setdefault("open", {}).setdefault(k, v)             # the first opener we see is kept
        if g["state"] == "pre" and g.get("cur"):
            r["cur"] = g["cur"]
            last = r["snaps"][-1][1] if r["snaps"] else None
            if g["cur"] != last:
                r["snaps"].append([stamp, g["cur"]])
        elif g["state"] != "pre" and "close" not in r:
            r["close"] = r.get("cur") or g.get("cur") or {}         # the last pre-game line = the close
        if g.get("score") and None not in g["score"]:
            r["score"] = g["score"]
        R[g["id"]] = r
    cut = (now - timedelta(days=KEEP_DAYS)).isoformat()
    scut = (now - timedelta(days=SNAP_DAYS)).isoformat()
    for k in list(R):
        if R[k]["start"] < cut:
            del R[k]
        elif R[k]["start"] < scut:
            R[k]["snaps"] = []
    json.dump(dict(updated=stamp, games=R), open(RECENT, "w"), separators=(",", ":"))
    return R


DOGS = os.path.join(os.path.dirname(OUT), "elodog_live.json")


def update_elodog(sports, R, elo, now):
    """Elo Dogs, live: when a game's opener is out, if the moneyline underdog has the higher Elo (raw Elo from the
    Elo tab, as it stands before the game), log the underdog at the opening price. Close and result fill in later."""
    try:
        L = json.load(open(DOGS))
    except Exception:
        L = {"bets": {}}
    B = L.setdefault("bets", {})
    for sp, gs in sports.items():
        m = {}
        for r in (elo or {}).get(sp) or []:
            for k in (r[0], r[1]):
                if k and k not in m:
                    m[k] = r[3]
        for g in gs:
            ml = (g.get("open") or {}).get("ml")
            if g["id"] in B or g.get("state") != "pre" or not ml or len(ml) < 2 or None in ml[:2]:
                continue
            eh = m.get(g["home"].get("abbr")) or m.get(g["home"].get("name"))
            ea = m.get(g["away"].get("abbr")) or m.get(g["away"].get("name"))
            if eh is None or ea is None:
                continue
            ih, ia = (100 / (x + 100) if x > 0 else -x / (-x + 100) for x in ml[:2])
            if ih == ia:
                continue
            dog = "home" if ih < ia else "away"
            gap = (eh - ea) if dog == "home" else (ea - eh)
            if gap <= 0:
                continue
            t = g[dog]
            B[g["id"]] = dict(sp=sp, d=g["start"][:10], start=g["start"], side=dog, dog=t.get("abbr") or t.get("name"),
                              game=f"{g['away'].get('abbr') or g['away'].get('name')} @ {g['home'].get('abbr') or g['home'].get('name')}",
                              price=ml[0] if dog == "home" else ml[1], gap=int(gap), at=now.isoformat(timespec="minutes"))
    for gid, b in B.items():
        if b.get("res"):
            continue
        r = R.get(gid) or {}
        c = (r.get("close") or {}).get("ml")
        if c and len(c) >= 2 and None not in c[:2]:
            b["close"] = c[:2]
        sc = r.get("score")
        if r.get("state") == "final" and sc and None not in sc[:2]:
            hs, as_ = sc[0], sc[1]
            b["res"] = "P" if hs == as_ else "W" if (hs > as_) == (b["side"] == "home") else "L"
    L["updated"] = now.isoformat(timespec="minutes")
    json.dump(L, open(DOGS, "w"), separators=(",", ":"))
    return len(B)


def main():
    now = datetime.now(ET)
    d0, d1 = now.date(), now.date() + timedelta(days=1)
    keep = {d0.isoformat(), d1.isoformat()}
    wide = {(now.date() + timedelta(days=i)).isoformat() for i in range(-2, 2)}   # finals from the last 2 days too
    sports, seen = {}, []
    for sp in ESPN:
        gs = espn_games(sp, [d0 - timedelta(days=2), d0 - timedelta(days=1), d0, d1])   # past 2 days: finals for grading
        seen += [g for g in gs if g["start"][:10] in wide or sp in WEEKLY]
        sports[sp] = gs if sp in WEEKLY else [g for g in gs if g["start"][:10] in keep]
    for sp in TENNIS:
        tg = tennis_games(sp, now)
        seen += [g for g in tg if g["start"][:10] in wide]
        sports[sp] = [g for g in tg if g["start"][:10] in keep]
    R = update_recent(seen, now)
    n_recent = len(R)
    for sp in sports:                                    # the Openers page shows opening lines only: the stored opener
        keep_g = []
        for g in sports[sp]:
            g["open"] = (R.get(g["id"]) or {}).get("open") or ({} if sp in WEEKLY else g.get("open") or {})
            if (R.get(g["id"]) or {}).get("late"):
                g["late"] = True
            g.pop("cur", None); g.pop("score", None)
            if sp in WEEKLY:
                show = g.pop("show", True); g.pop("stype", None)
                if not show or (not g["open"] and g["state"] == "pre" and g["start"][:10] > d1.isoformat()):
                    continue                             # next week's games appear once their real opener is out
            keep_g.append(g)
        sports[sp] = keep_g
    labels = {**{k: v[0] for k, v in ESPN.items()}, **TENNIS}
    for sp in sports:
        sports[sp].sort(key=lambda g: g["start"])
    elo = elo_tables()
    if elo is None and os.path.exists(OUT):          # keep the last good table if Cukey couldn't be read this run
        try:
            elo = json.load(open(OUT)).get("elo")
        except Exception:
            elo = None
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    try:
        print("elo dogs:", update_elodog(sports, R, elo, now))
    except Exception as e:
        print("elo dogs failed:", e)
    json.dump(dict(updated=now.isoformat(timespec="minutes"), labels=labels, sports=sports, elo=elo or {}), open(OUT, "w"), separators=(",", ":"))
    print({sp: len(v) for sp, v in sports.items()}, "recent:", n_recent)


if __name__ == "__main__":
    main()
