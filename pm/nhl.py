"""NHL data (free NHL API) and the player / goalie prop model.

Skaters (shots on goal, points, goals, assists, blocked shots):
  expected TOI (recent-weighted, blended with season) x per-60 rate (recency-weighted, shrunk toward last season,
  else the position average) x opponent factor (shots allowed / goals allowed vs league, shrunk) x home / back-to-back.
  Monte Carlo: TOI ~ Normal, rate uncertainty ~ lognormal, counts ~ Negative Binomial (dispersion measured from
  this season), points = goals + assists from the same simulated game.
Goalies (saves): only the goalie the book has posted a saves line for (the expected starter).
  shots against = league average x opponent shot volume x own team's shots-allowed, both shrunk; save % shrunk
  toward league average with last season as a prior; ~6% chance he's pulled (fewer shots faced).
No 'overdue' logic: droughts tested as no help (worse at the extremes, from lost ice time)."""
import math
import time
import zlib
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np
import requests

from . import config as C
from .util import daterange, norm_name

API = "https://api-web.nhle.com/v1"
HEAD = {"User-Agent": "Mozilla/5.0 (splashmikey)"}
SK_STATS = ["sog", "g", "a", "blk"]
PSEUDO_MIN = {"sog": 300.0, "g": 900.0, "a": 700.0, "blk": 450.0}       # minutes of prior per stat (noisier = more)
POS_DEFAULT = {"F": {"sog": 7.6, "g": 0.85, "a": 1.25, "blk": 1.6}, "D": {"sog": 4.2, "g": 0.25, "a": 1.0, "blk": 4.4}}  # per 60


def _get(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=HEAD, timeout=20)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 * (i + 1))
    return None


def _toi(s):
    try:
        m, x = str(s).split(":")[:2]
        return int(m) + int(x) / 60
    except Exception:
        return 0.0


def schedule(date):
    """Games on a date (ET): [{id, start, state, home, away, home_name, away_name, home_score, away_score}]."""
    d = _get(f"{API}/score/{date}") or {}
    out = []
    for g in d.get("games") or []:
        if g.get("gameType") not in (2, 3):
            continue
        h, a = g.get("homeTeam") or {}, g.get("awayTeam") or {}
        nm = lambda t: " ".join(x for x in [(t.get("placeName") or {}).get("default"), (t.get("name") or t.get("commonName") or {}).get("default")] if x)
        out.append({"id": str(g["id"]), "start": g.get("startTimeUTC"), "state": g.get("gameState"),
                    "home": h.get("abbrev"), "away": a.get("abbrev"), "home_name": nm(h), "away_name": nm(a),
                    "home_nick": ((h.get("name") or h.get("commonName") or {}).get("default") or ""),
                    "away_nick": ((a.get("name") or a.get("commonName") or {}).get("default") or ""),
                    "home_score": h.get("score"), "away_score": a.get("score"),
                    "tv": next((b.get("network") for b in sorted(g.get("tvBroadcasts") or [], key=lambda b: b.get("market") != "N")), None)})
    return out


def boxscore(gid):
    """(skater rows, goalie rows) for a finished game, or None."""
    b = _get(f"{API}/gamecenter/{gid}/boxscore")
    if not b or b.get("gameState") not in ("OFF", "FINAL"):
        return None
    d = b.get("gameDate")
    ab = {"homeTeam": (b.get("homeTeam") or {}).get("abbrev"), "awayTeam": (b.get("awayTeam") or {}).get("abbrev")}
    pg = b.get("playerByGameStats") or {}
    sk, gl = [], []
    for side in ("homeTeam", "awayTeam"):
        t, o = ab[side], ab["awayTeam" if side == "homeTeam" else "homeTeam"]
        T = pg.get(side) or {}
        for grp in ("forwards", "defense"):
            for p in T.get(grp) or []:
                toi = _toi(p.get("toi"))
                if toi <= 0:
                    continue
                sk.append({"g": str(gid), "d": d, "t": t, "o": o, "h": 1 if side == "homeTeam" else 0, "id": str(p.get("playerId")),
                           "n": (p.get("name") or {}).get("default", ""), "pos": "D" if grp == "defense" else "F", "toi": round(toi, 2),
                           "sog": int(p.get("sog", p.get("shots", 0)) or 0), "g_": int(p.get("goals") or 0),
                           "a": int(p.get("assists") or 0), "blk": int(p.get("blockedShots") or 0)})
        for p in T.get("goalies") or []:
            toi = _toi(p.get("toi"))
            if toi <= 0:
                continue
            sa = p.get("shotsAgainst")
            sv = p.get("saves")
            if sa is None and p.get("saveShotsAgainst"):
                try:
                    sv, sa = (int(x) for x in str(p["saveShotsAgainst"]).split("/"))
                except Exception:
                    sv = sa = None
            if sa is None:
                continue
            gl.append({"g": str(gid), "d": d, "t": t, "o": o, "h": 1 if side == "homeTeam" else 0, "id": str(p.get("playerId")),
                       "n": (p.get("name") or {}).get("default", ""), "toi": round(toi, 2), "sa": int(sa), "sv": int(sv or 0),
                       "st": 1 if p.get("starter") else 0})
    for r in sk:                                     # 'g' is the game id; goals live in 'g_' (renamed below for the model)
        r["gl"] = r.pop("g_")
    return sk, gl


def roster_names(teams):
    """player id -> full name, from each team's current roster (box scores only carry 'C. McDavid')."""
    out = {}
    for t in teams:
        d = _get(f"{API}/roster/{t}/current") or {}
        for grp in ("forwards", "defensemen", "goalies"):
            for p in d.get(grp) or []:
                nm = " ".join(x for x in [(p.get("firstName") or {}).get("default"), (p.get("lastName") or {}).get("default")] if x)
                out[str(p.get("id"))] = nm
        time.sleep(0.1)
    return out


def update_logs(logs, start, end):
    """Adds every finished game from start..end (YYYY-MM-DD) not already stored. logs: {sk, gl, games}."""
    have = set(logs["games"])
    added = 0
    for d in daterange(start, end):
        for g in schedule(d):
            if g["id"] in have or g["state"] not in ("OFF", "FINAL"):
                continue
            b = boxscore(g["id"])
            if not b:
                continue
            logs["sk"] += b[0]
            logs["gl"] += b[1]
            logs["games"].append(g["id"])
            have.add(g["id"])
            added += 1
            time.sleep(0.1)
    return added


def hl(n, half):
    return 0.5 ** (np.arange(n) / half)


class Model:
    def __init__(self, logs, prior, asof):
        sk = [r for r in logs["sk"] if r["d"] < asof]
        gl = [r for r in logs["gl"] if r["d"] < asof]
        self.by_p = defaultdict(list)
        for r in sk:
            self.by_p[r["id"]].append(r)
        for v in self.by_p.values():
            v.sort(key=lambda r: r["d"], reverse=True)
        self.by_g = defaultdict(list)
        for r in gl:
            self.by_g[r["id"]].append(r)
        for v in self.by_g.values():
            v.sort(key=lambda r: r["d"], reverse=True)
        # team game totals
        tg = {}
        for r in sk:
            k = (r["g"], r["t"])
            x = tg.setdefault(k, {"d": r["d"], "t": r["t"], "o": r["o"], "sog": 0, "gl": 0, "a": 0, "blk": 0})
            x["sog"] += r["sog"]; x["gl"] += r["gl"]; x["a"] += r["a"]; x["blk"] += r["blk"]
        self.tg = tg
        self.team_games = defaultdict(list)
        for (g, t), v in tg.items():
            self.team_games[t].append((v["d"], g))
        for t in self.team_games:
            self.team_games[t].sort(reverse=True)
        n = max(len(tg), 1)
        self.lg = {s: sum(v[s] for v in tg.values()) / n for s in ("sog", "gl", "a", "blk")} if tg else {"sog": 28.5, "gl": 3.0, "a": 5.0, "blk": 14.0}
        sa = sum(r["sa"] for r in gl); sv = sum(r["sv"] for r in gl)
        self.lg_sv = sv / sa if sa > 2000 else 0.900
        # position per-60 rates
        acc = {"F": defaultdict(float), "D": defaultdict(float)}
        for r in sk:
            a = acc[r["pos"]]
            a["toi"] += r["toi"]
            a["sog"] += r["sog"]; a["g"] += r["gl"]; a["a"] += r["a"]; a["blk"] += r["blk"]
        self.pos_rate = {}
        for p in ("F", "D"):
            if acc[p]["toi"] > 5000:
                self.pos_rate[p] = {s: acc[p][s] / acc[p]["toi"] * 60 for s in SK_STATS}
            else:
                self.pos_rate[p] = POS_DEFAULT[p]
        self.prior = prior or {}
        self.phi = self._phi()

    def _phi(self):
        out = {"sog": 1.15, "g": 1.0, "a": 1.0, "blk": 1.2}
        key = {"sog": "sog", "g": "gl", "a": "a", "blk": "blk"}
        for s in SK_STATS:
            num = den = 0.0
            for rows in self.by_p.values():
                if len(rows) < 10:
                    continue
                tt = sum(r["toi"] for r in rows)
                rate = sum(r[key[s]] for r in rows) / tt if tt else 0
                if rate <= 0:
                    continue
                for r in rows:
                    e = rate * r["toi"]
                    num += (r[key[s]] - e) ** 2
                    den += e
            if den > 1500:
                out[s] = float(min(max(num / den * 1.03, 1.0), 2.5))
        return out

    def team_recent(self, team, stat, against=False, half=12, n=30):
        games = self.team_games.get(team, [])[:n]
        if not games:
            return self.lg[stat]
        vals = []
        for _, g in games:
            me = self.tg[(g, team)]
            if against:
                opp = self.tg.get((g, me["o"]))
                if not opp:
                    continue
                vals.append(opp[stat])
            else:
                vals.append(me[stat])
        if not vals:
            return self.lg[stat]
        w = hl(len(vals), half)
        return float((np.array(vals) * w).sum() / w.sum())

    def factor(self, team, stat, against):
        n = len(self.team_games.get(team, []))
        raw = self.team_recent(team, stat, against) / max(self.lg[stat], 1e-6)
        return 1 + (raw - 1) * n / (n + 12)

    def played_yesterday(self, team, date):
        y = (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        return any(d == y for d, _ in self.team_games.get(team, [])[:2])

    def skater(self, pid, team, opp, date, home):
        rows = self.by_p.get(pid) or []
        if len(rows) < 3:
            return None
        pos = rows[0]["pos"]
        last = rows[:10]
        w = hl(len(last), 4)
        toi_recent = float((np.array([r["toi"] for r in last]) * w).sum() / w.sum())
        toi_season = float(np.mean([r["toi"] for r in rows]))
        mu = 0.7 * toi_recent + 0.3 * toi_season
        pr = self.prior.get(pid)
        ww = hl(len(rows), 15)
        ww = ww * len(rows) / ww.sum()
        tt = float((ww * np.array([r["toi"] for r in rows])).sum())
        key = {"sog": "sog", "g": "gl", "a": "a", "blk": "blk"}
        rates, unc = {}, {}
        for s in SK_STATS:
            base = self.pos_rate[pos][s] / 60
            k = PSEUDO_MIN[s]
            if pr and pr.get("toi", 0) >= 300:
                prior_rate = (pr.get(s, 0) + 300 * base) / (pr["toi"] + 300)
            else:
                prior_rate = base
                k *= 0.4
            x = float((ww * np.array([r[key[s]] for r in rows])).sum())
            alpha = k * prior_rate + x
            rates[s] = alpha / (k + tt)
            unc[s] = math.sqrt(self.phi.get(s, 1.0) / max(alpha, 1e-6) + 0.06 ** 2)
        b2b = self.played_yesterday(team, date)
        mult = {"sog": self.factor(opp, "sog", True) ** 0.7, "g": self.factor(opp, "gl", True) ** 0.6,
                "a": self.factor(opp, "gl", True) ** 0.6, "blk": self.factor(opp, "sog", False) ** 0.5}
        for s in mult:
            mult[s] *= (1.02 if home else 0.98) * (0.98 if b2b else 1.0)
        r = {s: rates[s] * mult[s] for s in SK_STATS}
        sd = max(1.8, 0.11 * mu) + 1.5 / math.sqrt(len(rows))
        return {"pid": pid, "team": team, "opp": opp, "pos": pos, "gp": len(rows), "mu_min": round(mu, 1), "sd_min": round(sd, 2),
                "rates": r, "unc": unc, "mean": {s: r[s] * mu for s in SK_STATS}, "b2b": b2b,
                "toi_recent": round(toi_recent, 1), "toi_season": round(toi_season, 1)}

    def sim_skater(self, p, n=None):
        n = n or C.N_SIMS
        rng = np.random.default_rng(zlib.crc32(str(p["pid"]).encode()))
        m = np.clip(rng.normal(p["mu_min"], p["sd_min"], n), 2, 32)
        out = {}
        for s in SK_STATS:
            sig = p["unc"][s]
            lam = p["rates"][s] * m * np.exp(rng.normal(-sig * sig / 2, sig, n))
            phi = self.phi.get(s, 1.0)
            if phi > 1.02:
                out[s] = rng.poisson(rng.gamma(np.maximum(lam / (phi - 1), 1e-9), phi - 1))
            else:
                out[s] = rng.poisson(lam)
        return {"sog": out["sog"], "g": out["g"], "a": out["a"], "blk": out["blk"]}

    def goalie(self, gid, team, opp, date, home):
        rows = self.by_g.get(gid) or []
        starts = [r for r in rows if r["toi"] >= 40]
        sa_mu = self.lg["sog"] * self.factor(opp, "sog", False) ** 0.8 * self.factor(team, "sog", True) ** 0.8
        sa_mu *= 0.985 if home else 1.015
        if self.played_yesterday(team, date):
            sa_mu *= 1.02
        pr = self.prior.get("G" + gid) or {}
        k = 1500.0
        p_sa, p_sv = pr.get("sa", 0), pr.get("sv", 0)
        prior_sv = (p_sv + 600 * self.lg_sv) / (p_sa + 600) if p_sa else self.lg_sv
        sa = sum(r["sa"] for r in starts); sv = sum(r["sv"] for r in starts)
        svp = (k * prior_sv + sv) / (k + sa)
        return {"pid": gid, "team": team, "opp": opp, "goalie": True, "gp": len(starts), "sa_mu": round(sa_mu, 2), "sv": round(svp, 4),
                "mean": {"saves": sa_mu * svp}, "b2b": self.played_yesterday(team, date)}

    def sim_goalie(self, p, n=None):
        n = n or C.N_SIMS
        rng = np.random.default_rng(zlib.crc32(("G" + str(p["pid"])).encode()))
        lam = p["sa_mu"] * np.exp(rng.normal(-0.005, 0.10, n))       # uncertainty in the shot-volume estimate
        pulled = rng.random(n) < 0.06
        lam = np.where(pulled, lam * 0.55, lam)
        phi = 1.12
        sa = rng.poisson(rng.gamma(np.maximum(lam / (phi - 1), 1e-9), phi - 1))
        sv = np.clip(rng.normal(p["sv"], 0.012, n), 0.80, 0.97)
        return {"saves": rng.binomial(sa, sv)}


def build_prior(rows_sk, rows_gl):
    """Last season totals per player: {pid: {toi, sog, g, a, blk}}, goalies under 'G'+id: {sa, sv}."""
    out = {}
    for r in rows_sk:
        x = out.setdefault(r["id"], {"toi": 0.0, "sog": 0, "g": 0, "a": 0, "blk": 0})
        x["toi"] += r["toi"]; x["sog"] += r["sog"]; x["g"] += r["gl"]; x["a"] += r["a"]; x["blk"] += r["blk"]
    for r in rows_gl:
        x = out.setdefault("G" + r["id"], {"sa": 0, "sv": 0})
        x["sa"] += r["sa"]; x["sv"] += r["sv"]
    return out


def draws_for(market, d):
    comps = C.MARKET_BY_KEY["nhl"][market][3]
    x = d[comps[0]].astype(np.int32).copy()
    for c in comps[1:]:
        x += d[c]
    return x
