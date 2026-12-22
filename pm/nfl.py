"""NFL player props: ESPN box scores -> per-player game logs, and a projection model.

Each prop is projected from the player's recent and season production (recent games weighted more), adjusted for
the opponent's defense against that kind of stat, the game environment the market implies (team total from the
spread and total) and game script (favorites run more, underdogs throw more). Yardage is drawn from a gamma
distribution (right-skewed, player's own spread shrunk to a league norm), volume counts from a gamma-Poisson,
touchdowns and interceptions from a Poisson."""
import time

import numpy as np
import requests

from . import config as C
from .util import to_et

SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUMMARY = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary"
HEADERS = {"User-Agent": "Mozilla/5.0 (splashmikey)"}
STATS = ["pyd", "cmp", "att", "ptd", "int", "ryd", "ra", "rtd", "recyd", "rec", "tgt", "rectd"]
PASS_CLASS = {"pyd", "cmp", "att", "ptd", "int", "recyd", "rec", "tgt", "rectd"}
RUSH_CLASS = {"ryd", "ra", "rtd"}
YARDS = {"pyd": 0.30, "ryd": 0.55, "recyd": 0.65}           # league-norm coefficient of variation
COUNTS = {"cmp": 1.15, "att": 1.10, "ra": 1.5, "rec": 1.35}  # variance / mean
POIS = {"ptd", "int", "rtd", "rectd"}


def _get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=20)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1.5 * (i + 1))
    return None


def scoreboard(date_ymd):
    data = _get(SCOREBOARD, {"dates": date_ymd.replace("-", ""), "limit": 50}) or {}
    games = []
    for e in data.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        teams = {}
        for c in comp.get("competitors", []):
            t = c.get("team", {})
            teams[c.get("homeAway")] = {"abbr": t.get("abbreviation"), "name": t.get("displayName"), "score": c.get("score")}
        if "home" not in teams or "away" not in teams:
            continue
        st = e.get("status", {}).get("type", {})
        games.append({"espn_id": e.get("id"), "start": e.get("date"),
                      "start_et": to_et(e.get("date")).isoformat() if e.get("date") else None,
                      "season_type": (e.get("season") or {}).get("type"), "state": st.get("state"),
                      "completed": bool(st.get("completed")),
                      "home": teams["home"]["abbr"], "away": teams["away"]["abbr"],
                      "home_name": teams["home"]["name"], "away_name": teams["away"]["name"],
                      "home_score": teams["home"]["score"], "away_score": teams["away"]["score"]})
    return games


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


KEYMAP = {
    "passing": {"passingYards": "pyd", "passingTouchdowns": "ptd", "interceptions": "int"},
    "rushing": {"rushingAttempts": "ra", "rushingYards": "ryd", "rushingTouchdowns": "rtd"},
    "receiving": {"receptions": "rec", "receivingYards": "recyd", "receivingTouchdowns": "rectd", "receivingTargets": "tgt"},
}
LABELMAP = {
    "passing": {"YDS": "pyd", "TD": "ptd", "INT": "int"},
    "rushing": {"CAR": "ra", "YDS": "ryd", "TD": "rtd"},
    "receiving": {"REC": "rec", "YDS": "recyd", "TD": "rectd", "TGTS": "tgt"},
}


def boxscore(gid):
    """{'rows': [player rows], 'score': {abbr: pts}} or None."""
    d = _get(SUMMARY, {"event": gid})
    if not d:
        return None
    comp = ((d.get("header") or {}).get("competitions") or [{}])[0]
    side, score = {}, {}
    for c in comp.get("competitors", []):
        ab = (c.get("team") or {}).get("abbreviation")
        side[ab] = c.get("homeAway")
        score[ab] = _num(c.get("score"))
    date = (to_et(comp.get("date")) or to_et(d.get("header", {}).get("date") or "")).strftime("%Y-%m-%d") if comp.get("date") else None
    abbrs = list(side)
    players = {}
    for team in (d.get("boxscore") or {}).get("players") or []:
        ab = (team.get("team") or {}).get("abbreviation")
        opp = next((x for x in abbrs if x != ab), None)
        for cat in team.get("statistics") or []:
            nm = cat.get("name")
            if nm not in KEYMAP:
                continue
            keys, labels = cat.get("keys") or [], cat.get("labels") or []
            for a in cat.get("athletes") or []:
                ath, vals = a.get("athlete") or {}, a.get("stats") or []
                pid = str(ath.get("id"))
                r = players.setdefault(pid, dict({s: 0.0 for s in STATS}, g=str(gid), d=date, id=pid, n=ath.get("displayName"),
                                                 t=ab, o=opp, h=side.get(ab) == "home"))
                for i, v in enumerate(vals):
                    k = keys[i] if i < len(keys) else None
                    lab = labels[i] if i < len(labels) else None
                    if k == "completions/passingAttempts" or lab == "C/ATT":
                        p = str(v).split("/")
                        if len(p) == 2:
                            r["cmp"], r["att"] = _num(p[0]), _num(p[1])
                        continue
                    s = KEYMAP[nm].get(k) or LABELMAP[nm].get(lab)
                    if s:
                        r[s] = _num(v)
    return {"rows": list(players.values()), "score": score}


class Model:
    def __init__(self, logs, date):
        rows = [r for r in logs["rows"] if (r.get("d") or "") < date]
        rows.sort(key=lambda r: r["d"], reverse=True)
        self.by_player = {}
        for r in rows:
            self.by_player.setdefault(r["id"], []).append(r)
        # team-game totals: what each defense allowed, and each offense's points
        tg = {}
        for r in rows:
            a = tg.setdefault((r["g"], r["o"]), {s: 0.0 for s in STATS})   # allowed BY r["o"]
            for s in STATS:
                a[s] += r[s]
        self.allowed = {}
        for (g, team), v in tg.items():
            self.allowed.setdefault(team, []).append(v)
        self.lg = {s: float(np.mean([v[s] for vs in self.allowed.values() for v in vs])) if self.allowed else 0.0 for s in STATS}
        self.pts = {}
        for g, sc in (logs.get("scores") or {}).items():
            for t, p in sc.items():
                self.pts.setdefault(t, []).append(p)

    def opp_factor(self, opp, stat):
        vs = self.allowed.get(opp) or []
        if len(vs) < 4 or not self.lg.get(stat):
            return 1.0
        f = (np.mean([v[stat] for v in vs]) / self.lg[stat]) ** 0.5
        return float(min(max(f, 0.88), 1.12))

    def team_avg_pts(self, team):
        v = self.pts.get(team) or []
        return float(np.mean(v)) if len(v) >= 3 else None

    def project(self, pid, team, opp, spread_team=None, total=None):
        """spread_team: the team's own spread (negative = favored). Returns {'mean': {stat: mu}, 'cv': {...}, 'gp', 'use'} or None."""
        rows = self.by_player.get(pid) or []
        if len(rows) < 3:
            return None
        w = np.array([0.85 ** k for k in range(min(len(rows), 10))])
        rec = rows[:len(w)]
        env = 1.0
        if spread_team is not None and total:
            imp = total / 2 - spread_team / 2
            avg = self.team_avg_pts(team)
            if avg:
                env = float(min(max((imp / avg) ** 0.4, 0.85), 1.15))
        fav = -(spread_team or 0.0)                                  # points favored by
        script = {"pass": float(min(max(1 - 0.008 * fav, 0.9), 1.1)), "rush": float(min(max(1 + 0.012 * fav, 0.88), 1.15))}
        mean, cv = {}, {}
        for s in STATS:
            vals = np.array([r[s] for r in rec])
            recent = float((vals * w).sum() / w.sum())
            season = float(np.mean([r[s] for r in rows]))
            mu = 0.6 * recent + 0.4 * season
            cls = "rush" if s in RUSH_CLASS else "pass"
            mu *= self.opp_factor(opp, s) * script[cls]
            if s not in ("att", "cmp", "ra", "tgt"):                # volume is script-driven; production also scales with the environment
                mu *= env
            mean[s] = max(mu, 0.0)
            allv = np.array([r[s] for r in rows[:16]])
            if s in YARDS and allv.mean() > 0:
                own = float(allv.std() / allv.mean())
                cv[s] = float(np.sqrt(0.5 * own ** 2 + 0.5 * YARDS[s] ** 2))
        use = float(np.mean([r["att"] + r["ra"] + r["tgt"] for r in rows[:5]]))
        return {"mean": mean, "cv": cv, "gp": len(rows), "use": use, "env": round(env, 3)}

    def sim(self, p, seed):
        rng = np.random.default_rng(seed)
        n = C.N_SIMS
        out = {}
        for s, mu in p["mean"].items():
            if mu <= 0:
                out[s] = np.zeros(n)
            elif s in YARDS:
                cv = p["cv"].get(s, YARDS[s])
                k = 1 / cv ** 2
                out[s] = np.round(rng.gamma(k, mu / k, n))
            elif s in COUNTS:
                r = COUNTS[s]
                out[s] = rng.poisson(rng.gamma(mu / (r - 1), r - 1, n)).astype(float)
            else:
                out[s] = rng.poisson(mu, n).astype(float)
        return out


def draws_for(market, sims):
    comps = C.MARKET_BY_KEY["nfl"][market][3]
    return sum(sims[c] for c in comps)
