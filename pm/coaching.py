"""NFL coaching staff rankings, recomputed whenever a new game is final.

Score (50 = league average, 10 = one standard deviation):
  OC  = offense's opponent-adjusted points per game this season (ridge fit on every final score)
  DC  = defense's opponent-adjusted points allowed per game
  HC  = 60% team strength this season (offense + defense) + 40% 2023-25 head-coaching record (new HCs start at .500)
  All = 40% HC + 30% OC + 30% DC
Scores come from Cukey's NFL results (ESPN). Staff names live in data/coaching_staff.json (edit when a coach changes)."""
import json
import os
import statistics as st
import urllib.request
from datetime import datetime, timedelta

import numpy as np

from .util import ET, load, save

RAW = "https://raw.githubusercontent.com/michaelmoshier1-rgb/cukey/main/data/games/nfl/{}.json"
STAFF = "data/coaching_staff.json"
DIR = "data/coaching"
HIST = f"{DIR}/history.json"
OUT = "docs/coaching.json"
LAM = 4.0          # ridge strength (points): keeps early-season numbers from swinging on 2-3 games


def _months(now):
    y = now.year if now.month >= 3 else now.year - 1
    return y, [f"{y}-{m:02d}" for m in (9, 10, 11, 12)] + [f"{y + 1}-{m:02d}" for m in (1, 2)]


def _games(now):
    season, months = _months(now)
    out = []
    for m in months:
        try:
            with urllib.request.urlopen(urllib.request.Request(RAW.format(m), headers={"User-Agent": "splashmikey"}), timeout=60) as r:
                out += list(json.load(r).values())
        except Exception:
            continue
    reg = []
    for g in out:
        t, r = g.get("start") or "", g.get("result") or {}
        if r.get("hs") is None or (t[5:7] == "01" and int(t[8:10]) >= 10) or t[5:7] == "02":   # finals only, regular season
            continue
        reg.append(g)
    return season, sorted(reg, key=lambda g: g["start"])


def _fit(games):
    teams = sorted({g[s]["abbr"] for g in games for s in ("home", "away")})
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    X, y = [], []
    rec = {t: [0.0, 0, 0.0] for t in teams}              # wins, games, ties
    for g in games:
        h, a = g["home"]["abbr"], g["away"]["abbr"]
        hs, as_ = g["result"]["hs"], g["result"]["as"]
        side = 0 if g.get("neutral") else 1
        for o, d, pts, sgn in ((h, a, hs, side), (a, h, as_, -side)):
            row = np.zeros(2 * n + 1)
            row[ix[o]], row[n + ix[d]], row[2 * n] = 1, -1, sgn
            X.append(row)
            y.append(pts)
        rec[h][1] += 1
        rec[a][1] += 1
        if hs > as_:
            rec[h][0] += 1
        elif as_ > hs:
            rec[a][0] += 1
        else:
            for t in (h, a):
                rec[t][0] += .5
                rec[t][2] += 1
    X, y = np.array(X), np.array(y, float)
    I = np.eye(2 * n + 1)
    I[2 * n, 2 * n] = 0
    b = np.linalg.solve(X.T @ X + LAM * I, X.T @ (y - y.mean()))
    return {t: dict(off=float(b[ix[t]]), dfn=float(b[n + ix[t]]), rec=rec[t]) for t in teams}


def _z(d):
    m, s = st.mean(d.values()), st.pstdev(d.values()) or 1
    return {k: (v - m) / s for k, v in d.items()}


def _rec_txt(w, g, ties):
    wins, losses = int(w - ties / 2), int(g - w - ties / 2)
    return f"{wins}-{losses}" + (f"-{int(ties)}" if ties else "")


def run(now=None):
    now = now or datetime.now(ET)
    staff = (load(STAFF, {}) or {}).get("teams") or {}
    season, games = _games(now)
    if len(games) < 16 or not staff:
        return None
    last = games[-1]["start"][:10]
    hist = load(HIST, {})
    prev_out = load(OUT, {})
    if prev_out.get("n_games") == len(games) and prev_out.get("season") == season:
        return None                                       # nothing new since the last refresh
    U = _fit(games)
    T = sorted(t for t in U if t in staff)
    pw = {t: (staff[t]["prior"][0] + 8.5) / (staff[t]["prior"][1] + 17) for t in T}
    zo, zd = _z({t: U[t]["off"] for t in T}), _z({t: U[t]["dfn"] for t in T})
    zs, zp = _z({t: U[t]["off"] + U[t]["dfn"] for t in T}), _z(pw)
    rows = []
    for t in T:
        hc, oc, dc = 50 + 10 * (.6 * zs[t] + .4 * zp[t]), 50 + 10 * zo[t], 50 + 10 * zd[t]
        s, (w, g, ties) = staff[t], U[t]["rec"]
        pr = staff[t]["prior"]
        rows.append(dict(team=t, score=round(.4 * hc + .3 * oc + .3 * dc, 1), hc_s=round(hc), oc_s=round(oc), dc_s=round(dc),
                         hc=s["hc"], oc=s["oc"], dc=s["dc"], off_calls=s.get("off_calls"), def_calls=s.get("def_calls"),
                         off=round(U[t]["off"], 1), dfn=round(U[t]["dfn"], 1), record=_rec_txt(w, g, ties),
                         prior=f"{pr[0]:g}-{pr[1] - pr[0]:g}" if pr[1] else "first-time HC"))
    rows.sort(key=lambda r: -r["score"])
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    # movement vs the table as it stood a week ago (latest snapshot at least 5 days older than the newest game)
    cut = (datetime.strptime(last, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d")
    old = [d for d in hist if d.startswith(str(season) + "|") and d.split("|")[1] <= cut]
    base = hist[max(old)] if old else {}
    for r in rows:
        r["move"] = (base[r["team"]] - r["rank"]) if r["team"] in base else None
    hist[f"{season}|{last}"] = {r["team"]: r["rank"] for r in rows}
    os.makedirs(DIR, exist_ok=True)
    save(HIST, hist)
    save(OUT, dict(updated=now.isoformat(timespec="minutes"), season=season, n_games=len(games), through=last,
                   method="All = 40% HC + 30% OC + 30% DC. OC/DC = opponent-adjusted points scored/allowed per game this season. "
                          "HC = 60% team strength this season + 40% 2023-25 head-coaching record (new HCs start at .500). 50 = league average.",
                   rows=rows))
    return len(rows)


if __name__ == "__main__":
    print(run())
