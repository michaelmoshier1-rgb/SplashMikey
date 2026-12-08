"""SplashMikey: today's and tomorrow's games with the current sportsbook lines, every 15 minutes (GitHub Actions).

NFL, NBA, NHL, MLB, NCAAF, NCAAB: ESPN's free scoreboard (DraftKings lines, team logos, neutral sites, MLB probable
pitchers with ERA). ATP and WTA: Cukey's recorded Kalshi match prices (read from the cukey repo, never written to).
Writes docs/games.json. Your predictions live in your browser; this file only carries games and lines."""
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


def odds(comp, home_ab):
    """DraftKings (else the first book): home spread [line, home price, away price] and moneyline [home, away]."""
    lst = comp.get("odds") or []
    if not lst:
        return {}
    o = next((x for x in lst if "draft" in str(dget(x, "provider", "name") or "").lower()), lst[0])
    out = {}
    hl = num(dget(o, "pointSpread", "home", "close", "line"))
    if hl is None:
        al = num(dget(o, "pointSpread", "away", "close", "line"))
        hl = -al if al is not None else None
    if hl is None and o.get("details") and o.get("spread") is not None:
        det = str(o["details"]).split()
        v = num(det[-1]) if det else None
        if v is not None:
            hl = v if det[0].upper() == home_ab else -v
    if hl is not None:
        out["spread"] = [hl, num(dget(o, "pointSpread", "home", "close", "odds")) or num(dget(o, "homeTeamOdds", "spreadOdds")) or -110,
                         num(dget(o, "pointSpread", "away", "close", "odds")) or num(dget(o, "awayTeamOdds", "spreadOdds")) or -110]
    h = num(dget(o, "moneyline", "home", "close", "odds")) or num(dget(o, "homeTeamOdds", "moneyLine"))
    a = num(dget(o, "moneyline", "away", "close", "odds")) or num(dget(o, "awayTeamOdds", "moneyLine"))
    if h and a:
        out["ml"] = [h, a]
        if "spread" in out:   # ESPN sometimes flips a spread's sign: trust the moneyline's favorite
            p = lambda x: -x / (-x + 100) if x < 0 else 100 / (x + 100)
            ph = p(h) / (p(h) + p(a))
            if abs(ph - 0.5) >= 0.12 and abs(out["spread"][0]) >= 2.5 and ((out["spread"][0] < 0) != (ph > 0.5)):
                out["spread"][0] = -out["spread"][0]
    return out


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
    weeks = sorted([w for w in weeks if w[3] > now and str(w[1]) != "999"], key=lambda w: w[2])
    for stype, wk, ws, we in weeks[:2]:
        try:
            evs = get(SB_WEEK.format(path=path, q=q, w=f"&seasontype={stype}&week={wk}")).get("events") or []
        except Exception as e:
            print(sp, "week fetch failed:", e)
            continue
        cut = max(ws, now) + timedelta(days=7)
        evs = [ev for ev in evs if iso(ev["date"]) <= cut]
        live = [ev for ev in evs if not dget(ev, "status", "type", "completed")]
        if live:
            return evs
    return []


def espn_games(sp, d0, d1):
    mk = ESPN[sp][3]
    out = []
    evs = week_events(sp, datetime.now(ET)) if sp in WEEKLY else espn_events(sp, [d0, d1])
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
        g = dict(id=f"{sp}-{ev['id']}", sport=sp, market=mk, start=start.isoformat(timespec="minutes"), state=state,
                 detail=st.get("shortDetail") or "", neutral=bool(comp.get("neutralSite")), tv=tv, home=h, away=a,
                 lines=odds(comp, h["abbr"]))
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
            s = (g.get("snaps") or [None])[-1]
            ml = [s[7], s[8]] if s and len(s) > 8 and s[7] is not None and s[8] is not None else None
            pl = lambda t: dict(abbr=t.get("short") or t.get("abbr") or "", name=t.get("name") or "", short=t.get("short") or t.get("name") or "", logo="")
            out.append(dict(id=f"{sp}-{g['id']}", sport=sp, market="ml", start=g["start"], state=g.get("state") or "pre", detail=g.get("detail") or "",
                            neutral=False, tv=None, home=pl(g["home"]), away=pl(g["away"]), lines=({"ml": ml} if ml else {})))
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


def main():
    now = datetime.now(ET)
    d0, d1 = now.date(), now.date() + timedelta(days=1)
    keep = {d0.isoformat(), d1.isoformat()}
    sports = {}
    for sp in ESPN:
        gs = espn_games(sp, d0, d1)
        sports[sp] = gs if sp in WEEKLY else [g for g in gs if g["start"][:10] in keep]
    for sp in TENNIS:
        sports[sp] = [g for g in tennis_games(sp, now) if g["start"][:10] in keep]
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
    json.dump(dict(updated=now.isoformat(timespec="minutes"), labels=labels, sports=sports, elo=elo or {}), open(OUT, "w"), separators=(",", ":"))
    print({sp: len(v) for sp, v in sports.items()})


if __name__ == "__main__":
    main()
