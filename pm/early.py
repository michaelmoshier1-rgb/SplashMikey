"""+Early: bets opening lines that our model expects to move before the close (from Dec 28 2026).

It doesn't predict the game. It predicts the CLOSING LINE from what's known when a line opens, and bets when that
makes the opening price worth MIN_CLV or more after the vig. NCAAB spreads, NCAAB totals and NHL totals.

Inputs (all as of the morning before the game, exactly as backtested): team strength read off this season's earlier closing
and opening lines, KenPom-style and points ratings, Elo, luck, schedule strength, how each team's lines have been
moving, covering and going over lately, regulars who sat last game, rest, slate size, and the gap between the opening
moneyline and the opening spread. A ridge regression and a gradient-boosted tree model are averaged, refit daily.

Cukey (read only) records the lines every 15 minutes; this checks it for a new reading about once a minute.
Lock rules: 8 AM-midnight ET, only while the line is still at its opening number with a price no more than 2% worse,
and only this long after it went up: NCAAB totals 20 min (their edge is gone by 30), NHL totals 2h, NCAAB spreads 4h.
1u flat, one side per game and market. Results start Dec 8 (Bet Slip's first day): games up to launch are a replay of these
rules at Cukey's recorded lines (replay=True, see backfill), live bets after that.

  python -m pm.early --loop MINUTES   |   python -m pm.early (one scan)"""
import collections
import json
import os
import subprocess
import sys
import time
import traceback
from datetime import date, datetime, timedelta

import numpy as np

from . import config as C
from .util import ET, load, save

CK = os.environ.get("CUKEY_DIR") or os.path.join(os.path.dirname(C.ROOT), "cukey")
sys.dont_write_bytecode = True
sys.path.insert(0, CK)
from vault import config as VC, ratings as RT, slip_ratings as SR      # noqa: E402  (Cukey's own code, read only)
from vault.model import _q_over, clv_of, clv_ev, cur_of, norm, pois_lam, side_q      # noqa: E402
from vault.util import am_dec, am_prob, ncdf, nppf, parse_t      # noqa: E402

DIR = os.path.join(C.DATA, "early")
P_BETS, P_CLV = os.path.join(DIR, "bets.json"), os.path.join(DIR, "clv_series.json")
OUT = os.path.join(C.DOCS, "early.json")
MARKETS = {"ncaab": ("spread", "total"), "nhl": ("total",)}
MIN_CLV = 0.01
MAX_AGE = {("ncaab", "total"): 20, ("nhl", "total"): 120, ("ncaab", "spread"): 240}     # minutes after the line went up
PRICE_TOL = 0.02
QUIET_BEFORE = 8
HCA = {"ncaab": 3.0, "nhl": 0.2}
MIN_PRIOR = {"ncaab": 300, "nhl": 40}
HALF_LIFE = 45.0
REPLAY_FROM = "2026-12-08"          # results start here: the first day Bet Slip had bets
# The walk-forward test this went live on (2025-26 and 2026-27 to Dec 28, never trained on).
# Shown on the Model tab next to the real record.
TEST = [dict(name="NCAAB Spreads", key=["ncaab", "spread"], n=720, clv=0.0384, roi=0.1011),
        dict(name="NCAAB Totals", key=["ncaab", "total"], n=1850, clv=0.0391, roi=0.0937),
        dict(name="NHL Totals", key=["nhl", "total"], n=284, clv=0.0383, roi=0.0320)]


def season(d):
    return int(d[:4]) + (int(d[5:7]) >= 8)


def games(sp):
    out, base = [], os.path.join(CK, "data", "games", sp)
    for f in sorted(os.listdir(base)):
        if f.endswith(".json"):
            with open(os.path.join(base, f)) as fh:
                d = json.load(fh)
            out += list(d.values() if isinstance(d, dict) else d)
    return sorted(out, key=lambda g: g["start"])


def sdof(sp, mk):
    return VC.SPORTS[sp]["sd" if mk == "spread" else "sd_tot"]


def quote(g, k, mk):
    x = (g.get(k) or {}).get(mk)
    return norm(mk, x) if x else None


def implied(sp, mk, cur):
    """Line and juice as one number: home margin, total (NHL: expected goals), or home win chance."""
    if not cur or cur[1] is None or cur[2] is None:
        return None
    q = side_q(mk, cur, "over" if mk == "total" else "home")
    if q is None or not 0.02 < q < 0.98:
        return None
    if mk == "ml":
        return q
    if cur[0] is None:
        return None
    if mk == "total" and sp == "nhl":
        return pois_lam(cur[0], q)
    return (-cur[0] if mk == "spread" else cur[0]) + sdof(sp, mk) * nppf(q)


# ---------------- inputs ----------------
def _solve(prev, d, hca, key):
    """Team strengths (margin and total) solved from earlier games' lines; recent games count more."""
    T = sorted({g[s]["id"] for g in prev for s in ("home", "away")})
    ix, n = {t: i for i, t in enumerate(T)}, len(T)
    h = np.array([ix[g["home"]["id"]] for g in prev])
    a = np.array([ix[g["away"]["id"]] for g in prev])
    w = np.array([0.5 ** ((d - g["_d"]) / HALF_LIFE) for g in prev])
    ym = np.array([g[key][0] - (0 if g.get("neutral") else hca) for g in prev])
    yt = np.array([g[key][1] for g in prev])
    A, B = np.eye(n) * 2.0, np.eye(n) * 2.0
    for M, s in ((A, -1), (B, 1)):
        np.add.at(M, (h, h), w); np.add.at(M, (a, a), w); np.add.at(M, (h, a), s * w); np.add.at(M, (a, h), s * w)
    b, c, lg = np.zeros(n), np.zeros(n), np.average(yt, weights=w)
    np.add.at(b, h, w * ym); np.add.at(b, a, -w * ym)
    np.add.at(c, h, w * (yt - lg)); np.add.at(c, a, w * (yt - lg))
    return ix, np.linalg.solve(A, b), np.linalg.solve(B, c), lg


def features(sp, G, now=None):
    """One row per game with an opening line. Every rating and trend is frozen the morning of the day before."""
    G = [dict(g) for g in G]
    clones = []
    for g in G:                         # an unplayed copy dated a day earlier picks up the ratings as they stood then
        k = {x: g[x] for x in ("sport", "home", "away", "neutral")}
        k.update(id=g["id"] + "_L", start=(datetime.fromisoformat(g["start"]) - timedelta(days=1)).isoformat())
        clones.append(k)
    # known_before: a team's game today counts toward tomorrow's rest even though it hasn't finished
    now_r, lag_r = RT.build(G, sp, known_before=now or datetime.now(ET)), RT.build(G + clones, sp)
    rt = {g["id"]: dict(lag_r[g["id"] + "_L"], **{k: now_r[g["id"]].get(k) for k in ("rest", "b2b_h", "b2b_a", "absent")}) for g in G}
    sr = {}
    if sp == "ncaab":
        s1 = SR.build(G + clones)[0]
        sr = {g["id"]: s1[g["id"] + "_L"] for g in G}
    hca = HCA[sp]
    by = collections.defaultdict(list)
    for g in G:
        g["_d"] = date.fromisoformat(g["start"][:10]).toordinal()
        for k, src in (("_c", "close"), ("_o", "espn_open")):
            g[k] = [implied(sp, m, quote(g, src, m)) for m in ("spread", "total", "ml")]
            if sp == "nhl":             # the puck line is always 1.5, so the moneyline is the margin
                g[k][0] = None if g[k][2] is None else VC.SPORTS["nhl"]["sd"] * nppf(g[k][2])
        by[g["_d"]].append(g)
    hist, prev, pend, moves, sea, rows = collections.defaultdict(list), [], [], [], None, []
    neg = lambda x: None if x is None else -x
    for d in sorted(by):
        s = season(by[d][0]["start"])
        if s != sea:
            sea, prev, pend = s, [], []
            hist.clear()
        for g in [x for x in pend if x["_d"] < d - 1]:
            res = g.get("result") or {}
            if res.get("hs") is None:
                continue
            o, c = g["_o"], g["_c"]
            ab = (rt.get(g["id"]) or {}).get("absent") or [0, 0, 0, 0]
            mv = c[0] - o[0] if None not in (c[0], o[0]) else None
            tm = c[1] - o[1] if None not in (c[1], o[1]) else None
            cv = res["hs"] - res["as"] - c[0] if c[0] is not None else None
            ou = res["hs"] + res["as"] - c[1] if c[1] is not None else None
            hist[g["home"]["id"]].append(dict(mv=mv, tmv=tm, cov=cv, ou=ou, ab=ab[0]))
            hist[g["away"]["id"]].append(dict(mv=neg(mv), tmv=tm, cov=neg(cv), ou=ou, ab=ab[1]))
            if mv is not None and tm is not None:
                moves.append((mv, tm))
            if None not in (c[0], c[1], o[0], o[1]):
                prev.append(g)
        pend = [x for x in pend if x["_d"] >= d - 1]
        K = (_solve(prev, d, hca, "_c"), _solve(prev, d, hca, "_o")) if len(prev) >= MIN_PRIOR[sp] else None
        for g in by[d]:
            if None in g["_o"][:2]:
                continue
            r, q = rt.get(g["id"]) or {}, sr.get(g["id"]) or {}
            h, a = g["home"]["id"], g["away"]["id"]
            H, A = hist[h], hist[a]
            om, ot, oq = g["_o"]
            hc = 0 if g.get("neutral") else hca
            tv = g.get("tv") or ""
            f = dict(neutral=float(bool(g.get("neutral"))), om=om, ot=ot, oq=oq, absm=abs(om), hour=int(g["start"][11:13]), dow=(d - 1) % 7,
                     month=(int(g["start"][5:7]) - 8) % 12, slate=len(by[d]), tv=float(bool(tv) and "ESPN+" not in tv), n=min(len(H), len(A)),
                     g_pts=None if r.get("line") is None else -r["line"] - om, g_eff=None if r.get("eff_line") is None else -r["eff_line"] - om,
                     g_elo=-r.get("elo_line", 0) - om, t_pts=None if r.get("total") is None else r["total"] - ot,
                     t_eff=None if r.get("eff_total") is None else r["eff_total"] - ot, eff=r.get("eff"), eff_sum=r.get("eff_sum"), tempo=r.get("tempo"),
                     form=r.get("form"), rest=r.get("rest"), b2bh=r.get("b2b_h"), b2ba=r.get("b2b_a"), rgames=r.get("games", 0))
            if sp == "ncaab":
                f.update(g_kp=q["kp_margin"] + (0 if g.get("neutral") else q["hca"]) - om, t_kp=q["kp_total"] - ot, thca=q["hca"], luck=q["luck"],
                         sos=q["sos"], tform=q["form"], d1=float(q["d1"]))
            for i, nm in enumerate("co"):
                f["g_mk" + nm] = f["t_mk" + nm] = None
                if K:
                    ix, R, S, lg = K[i]
                    x, y = ix.get(h), ix.get(a)
                    if x is not None and y is not None:
                        f["g_mk" + nm], f["t_mk" + nm] = R[x] - R[y] + hc - om, lg + S[x] + S[y] - ot
            f["mlgap"] = None if oq is None else sdof(sp, "spread") * nppf(oq) - om if sp != "nhl" else 0.0
            for nm, X in (("h", H), ("a", A)):
                L = X[-5:]
                for k in ("mv", "tmv", "cov", "ou"):
                    v = [x[k] for x in L if x[k] is not None]
                    f[f"{k}_{nm}"] = float(np.mean(v)) if v else None
                f[f"last_{nm}"], f[f"lmv_{nm}"] = (X[-1]["cov"], X[-1]["mv"]) if X else (None, None)
                f[f"abs_{nm}"] = X[-1]["ab"] if X else None
                f[f"absd_{nm}"] = X[-1]["ab"] - np.mean([x["ab"] for x in L]) if X else None
            for k in ("mv", "tmv", "cov", "ou", "last", "lmv", "abs", "absd"):
                x, y = f[k + "_h"], f[k + "_a"]
                f[k + "_d"] = None if x is None or y is None else x - y
                f[k + "_s"] = None if x is None or y is None else x + y
            L = moves[-150:]
            f["mkt_tmv"] = np.mean([x[1] for x in L]) if len(L) > 50 else 0.0
            f["mkt_mv"] = np.mean([x[0] for x in L]) if len(L) > 50 else 0.0
            y = {mk: g["_c"][i] - g["_o"][i] for i, mk in enumerate(("spread", "total")) if g["_c"][i] is not None}
            rows.append(dict(id=g["id"], d=g["start"][:10], f=f, y=y, done=(g.get("result") or {}).get("hs") is not None))
        pend += by[d]
    return rows


# ---------------- model ----------------
def _scale(sp, mk):
    return 0.15 if sp == "nhl" else 1.0


def _X(rows, cols):
    return np.array([[np.nan if r["f"].get(c) is None else float(r["f"][c]) for c in cols] for r in rows])


def fit(rows, sp, mk, asof):
    import lightgbm as lgb
    from sklearn.linear_model import Ridge
    tr = [r for r in rows if r["done"] and mk in r["y"] and r["d"] < asof]
    cols, s = list(tr[0]["f"]), _scale(sp, mk)
    X, y = _X(tr, cols), np.clip([r["y"][mk] / s for r in tr], -6, 6)
    age = np.array([(date.fromisoformat(asof) - date.fromisoformat(r["d"])).days for r in tr])
    w = 0.5 ** (age / 500)
    X = np.where(np.isnan(X).all(0), 0.0, X)          # inputs this sport doesn't have
    mu = np.nan_to_num(np.nanmean(X, 0))
    sd = np.nanstd(X, 0, ddof=1)
    sd = np.where((sd > 0) & np.isfinite(sd), sd, 1.0)
    Z = lambda M: np.nan_to_num(np.clip((M - mu) / sd, -5, 5))
    rd = Ridge(alpha=300).fit(Z(X), y, sample_weight=w)
    big = len(tr) > 4000
    gb = lgb.LGBMRegressor(n_estimators=250 if big else 120, learning_rate=0.03, num_leaves=15 if big else 7, min_child_samples=80 if big else 40,
                           subsample=0.7, subsample_freq=1, colsample_bytree=0.5, reg_lambda=20, objective="huber", alpha=2.0, verbose=-1, n_jobs=2,
                           random_state=1).fit(X, y, sample_weight=w)
    return lambda R: (rd.predict(Z(_X(R, cols))) + gb.predict(_X(R, cols))) / 2 * s


def edges(sp, mk, cur, target):
    """[(expected CLV after vig, side, price)] at a line, if it closes at `target`."""
    out, now = [], implied(sp, mk, cur)
    if now is None:
        return out
    for i, sd in enumerate(("home", "away") if mk == "spread" else ("over", "under")):
        be = am_prob(cur[1 + i])
        if be is None:
            continue
        if sp == "nhl":
            qo = _q_over(max(0.5, target), cur[0])
            q = qo if i == 0 else 1 - qo
        else:
            q = ncdf(nppf(side_q(mk, cur, sd)) + (1 if i == 0 else -1) * (target - now) / sdof(sp, mk))
        out.append((q - be, sd, cur[1 + i]))
    return out


# ---------------- live ----------------
FITS = {}         # {(sport, market): (day fit, predict)}: refit once a day


def _american(q):
    return round(-100 * q / (1 - q)) if q >= 0.5 else round(100 * (1 - q) / q)


def _due(g, sp, mk, now, have):
    """This game's current line if it's a fresh opener we may still bet, else None."""
    if f"early|{sp}|{g['id']}|{mk}" in have or g.get("state") != "pre" or parse_t(g["start"]) <= now + timedelta(minutes=5):
        return None
    S = [x for x in g.get("snaps") or [] if cur_of(x, mk)]
    o = quote(g, "espn_open", mk)
    if not S or not o or o[0] is None or not g.get("first_seen") or g["first_seen"] >= S[0][0]:
        return None                       # not up yet, or it was already up when Cukey first saw the game
    if (now - parse_t(S[0][0])).total_seconds() / 60 > MAX_AGE[(sp, mk)]:
        return None
    cur = cur_of(S[-1], mk)
    return (cur, o) if cur[0] == o[0] and None not in (cur[1], cur[2], o[1], o[2]) else None


def decide(sp, mk, g, cur, o, move, now, replay=False):
    """The bet at this line (cur), given its opener (o) and the predicted move to the close; None if it isn't worth it."""
    E = edges(sp, mk, cur, implied(sp, mk, o) + move) if implied(sp, mk, o) is not None else []
    if not E:
        return None
    e, side, price = max(E)
    i = 1 if side in ("home", "over") else 2
    if e < MIN_CLV or am_prob(cur[i]) - am_prob(o[i]) > PRICE_TOL:
        return None
    h, a = g["home"], g["away"]
    team, target = h if side == "home" else a, implied(sp, mk, o) + move
    return dict(key=f"early|{sp}|{g['id']}|{mk}", sport=sp, game=g["id"], date=g["start"][:10], start=g["start"], market=mk, side="over" if i == 1 else "under",
                line=-cur[0] if mk == "spread" else cur[0], price=price, min=_american(am_prob(price) + e), cur=list(cur), exp=round(e, 4),
                target=round(-target if mk == "spread" else target, 2), player=f"{a.get('abbr')} @ {h.get('abbr')}", team=h.get("abbr"), opp=a.get("abbr"),
                logos=[u for u in ([team.get("logo")] if mk == "spread" else [a.get("logo"), h.get("logo")]) if u], tv=g.get("tv"),
                at=now.isoformat(timespec="minutes"), replay=replay, res=None, profit=None, clv=None, live_clv=None)


def backfill(now, bets, G):
    """One time, at launch: the bets these exact rules would have locked for games from REPLAY_FROM (the first day Bet
    Slip had bets), at the lines Cukey recorded, with the model refit each day on only the games finished before it.
    Marked replay=True. Ratings and trends are frozen the day before each game, so nothing later leaks in."""
    n = 0
    for sp, mks in MARKETS.items():
        rows = features(sp, G[sp], now)
        by = {r["id"]: r for r in rows}
        for mk in mks:
            jobs = collections.defaultdict(list)
            for g in G[sp]:
                S = [x for x in g.get("snaps") or [] if cur_of(x, mk)]
                o = quote(g, "espn_open", mk)
                if (g["start"][:10] < REPLAY_FROM or not S or not o or g["id"] not in by or not g.get("first_seen") or g["first_seen"] >= S[0][0]
                        or f"early|{sp}|{g['id']}|{mk}" in bets):
                    continue
                for x in S:                                       # the first reading, then any change inside the window
                    t, cur = parse_t(x[0]), cur_of(x, mk)
                    if (t - parse_t(S[0][0])).total_seconds() / 60 > MAX_AGE[(sp, mk)] or cur[0] != o[0] or t > now:
                        break
                    if t.hour >= QUIET_BEFORE and t < parse_t(g["start"]) - timedelta(minutes=5) and None not in (cur[1], cur[2], o[1], o[2]):
                        jobs[t.strftime("%Y-%m-%d")].append((t, g, cur, o))
            for d in sorted(jobs):
                pred = fit(rows, sp, mk, d)
                for t, g, cur, o in sorted(jobs[d], key=lambda j: j[0]):
                    b = decide(sp, mk, g, cur, o, float(pred([by[g["id"]]])[0]), t, True)
                    if b and b["key"] not in bets:
                        bets[b["key"]] = b
                        n += 1
    return n


def scan(now, bets, G):
    if now.hour < QUIET_BEFORE:
        return 0
    n, today = 0, now.strftime("%Y-%m-%d")
    for sp, mks in MARKETS.items():
        due = [(g, mk, *x) for g in G[sp] for mk in mks for x in [_due(g, sp, mk, now, bets)] if x]
        if not due:
            continue
        rows = features(sp, G[sp], now)
        by = {r["id"]: r for r in rows}
        for g, mk, cur, o in due:
            r = by.get(g["id"])
            if not r:
                continue
            if (FITS.get((sp, mk)) or [None])[0] != today:
                FITS[(sp, mk)] = (today, fit(rows, sp, mk, today))
            b = decide(sp, mk, g, cur, o, float(FITS[(sp, mk)][1]([r])[0]), now)
            if not b:
                continue
            key = b["key"]
            bets[key] = b
            n += 1
            print("early lock:", sp, bets[key]["player"], mk, side, b["side"], cur, f"exp {b['exp']:+.3f}")
    return n


def refresh(now, bets, G):
    """Live CLV, closing CLV and results."""
    ix = {(sp, g["id"]): g for sp in MARKETS for g in G[sp]}
    for b in bets.values():
        g = ix.get((b["sport"], b["game"]))
        if not g or (b["res"] and b["clv"] is not None):
            continue
        b["tv"] = g.get("tv") or b.get("tv")
        mk, first = b["market"], b["side"] == "over"
        side = ("home" if first else "away") if mk == "spread" else b["side"]
        c = quote(g, "close", mk)
        res = g.get("result") or {}
        if c and b["clv"] is None and (g.get("state") != "pre" or parse_t(g["start"]) <= now):
            v = clv_of(mk, b["sport"], side, b["cur"], c)
            b["clv"] = None if v is None else round(v, 4)
        if b["clv"] is None:
            S = [x for x in g.get("snaps") or [] if cur_of(x, mk)]
            v = clv_of(mk, b["sport"], side, b["cur"], cur_of(S[-1], mk)) if S else None
            b["live_clv"] = b["live_clv"] if v is None else round(v, 4)
        if b["res"] is None and g.get("state") == "final" and res.get("hs") is not None:
            m = res["hs"] - res["as"] - b["line"] if mk == "spread" else res["hs"] + res["as"] - b["line"]
            m = m if first else -m
            b["res"], b["profit"] = ("push", 0.0) if m == 0 else ("win", round(am_dec(b["price"]) - 1, 3)) if m > 0 else ("loss", -1.0)
        elif b["res"] is None and str(g.get("state")) in ("postponed", "canceled", "cancelled"):
            b["res"], b["profit"] = "void", 0.0


def _group(bs):
    c = [b["clv"] for b in bs if b.get("clv") is not None]
    g = [b for b in bs if b.get("res") in ("win", "loss")]
    return dict(n=len(bs), closed=len(c), clv=round(float(np.mean(c)), 4) if c else None, w=sum(b["res"] == "win" for b in g), l=sum(b["res"] == "loss" for b in g),
                roi=round(sum(b["profit"] for b in g) / len(g), 4) if g else None)


def bet_slip():
    """Bet Slip's NCAAB bets over the same dates, at 1u flat, for the side-by-side on the Model tab (read only)."""
    out = {}
    raw = load(os.path.join(CK, "data", "slip", "bets.json"), {}) or {}
    for b in raw.values():
        if b.get("sport") != "ncaab" or b.get("track") or b["date"] < REPLAY_FROM:
            continue
        r = b.get("result")
        p = am_dec(b["price"]) - 1 if r == "win" else -1.0 if r == "loss" else 0.0
        out.setdefault(b["mkt"], []).append(dict(res=r, profit=p, clv=b.get("clv") if b.get("close_final") else None))
    return out


LIVE_FROM = {}


def export(now, bets):
    B = sorted(bets.values(), key=lambda b: (b["date"], b["start"], b["key"]))
    day = (now - timedelta(hours=5)).strftime("%Y-%m-%d")
    hist = load(P_CLV, {}) or {}
    v = [(b["clv"] if b["clv"] is not None else b["live_clv"], b["price"]) for b in B if b["date"] == day and b["res"] != "void"]
    v = [x for x in v if x[0] is not None]
    if v:
        hist.setdefault(day, []).append([now.isoformat(timespec="minutes"), round(float(np.mean([c for c, _ in v])), 4), round(sum(clv_ev(c, p) for c, p in v), 3), len(v)])
        hist = {k: x for k, x in hist.items() if k >= (now - timedelta(days=3)).strftime("%Y-%m-%d")}
        save(P_CLV, hist, compact=True)
    bs = bet_slip()
    comp = [dict(t, live=_group([b for b in B if [b["sport"], b["market"]] == t["key"]]),
                 slip=_group(bs.get(t["key"][1], [])) if t["key"][0] == "ncaab" else None) for t in TEST]
    save(OUT, dict(updated=now.isoformat(timespec="minutes"), card_day=day, slate=day, scan_hours=[QUIET_BEFORE], labels={}, board=[], stats={}, model="early",
                   since=REPLAY_FROM, live_from=LIVE_FROM.get("at"), replayed=sum(bool(b.get("replay")) for b in B), today_clv=hist.get(day, []), compare=comp, bets=B), compact=True)


def run(now=None):
    now = now or datetime.now(ET)
    os.makedirs(DIR, exist_ok=True)
    st = load(os.path.join(DIR, "state.json"), {}) or {}
    if not st.get("at"):
        st["at"] = now.isoformat(timespec="minutes")
        save(os.path.join(DIR, "state.json"), st)
    LIVE_FROM.update(st)
    bets = load(P_BETS, {}) or {}
    G = {sp: games(sp) for sp in MARKETS}
    if not st.get("replayed"):
        print("early: replayed", backfill(now, bets, G), "bets since", REPLAY_FROM)
        st["replayed"] = now.isoformat(timespec="minutes")
        save(os.path.join(DIR, "state.json"), st)
    n = scan(now, bets, G)
    refresh(now, bets, G)
    save(P_BETS, bets)
    export(now, bets)
    print(f"early {now:%H:%M}: {n} locked, {len(bets)} bets", flush=True)
    return n


def _sh(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=300)


def _push():
    _sh("git add data/early docs/early.json", C.ROOT)
    if _sh('git commit -qm "+Early"', C.ROOT).returncode:
        return
    for _ in range(4):
        if _sh("git pull -q --rebase -X theirs && git push -q", C.ROOT).returncode == 0:
            return
        _sh("git rebase --abort", C.ROOT)
        time.sleep(5)
    print("early: push failed, will retry with the next run", flush=True)


def loop(minutes):
    end, last = time.time() + minutes * 60, None
    while time.time() < end:
        try:
            if datetime.now(ET).hour >= QUIET_BEFORE or datetime.now(ET).hour < 2:      # to 2 AM: late games still grade
                _sh("git fetch -q --depth 1 origin main && git reset -q --hard origin/main", CK)
                head = _sh("git rev-parse HEAD", CK).stdout.strip()
                if head and head != last:
                    run()
                    _push()
                    last = head
        except Exception:
            traceback.print_exc()
        time.sleep(45)


if __name__ == "__main__":
    if "--loop" in sys.argv:
        loop(float(sys.argv[sys.argv.index("--loop") + 1]))
    else:
        run()
