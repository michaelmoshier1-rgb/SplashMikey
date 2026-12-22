"""End-to-end test without an odds key: fake FanDuel props at each regular's season average, then the normal scan."""
import random
import sys

from . import run, nba_espn, nhl, config as C
from .util import norm_name

random.seed(3)


def fake_events(sport, date, data):
    evs = []
    if sport == "nba":
        games = [g for g in nba_espn.scoreboard(date) if g["state"] == "pre"]
        rows = data["rows"]
        mk = [("points", "pts"), ("rebounds", "reb"), ("assists", "ast"), ("threePointersMade", "fg3m")]
    else:
        games = [g for g in nhl.schedule(date) if g["state"] in ("FUT", "PRE")]
        rows = data["sk"]
        mk = [("shots_onGoal", "sog"), ("goals+assists", "pts"), ("blocks", "blk")]
    names = nhl.roster_names(sorted({g["home"] for g in games} | {g["away"] for g in games})) if sport == "nhl" else {}
    by = {}
    for r in rows:
        by.setdefault(r["t"], {}).setdefault(r["id"], []).append(r)
    for g in games:
        teams = {"home": {"teamID": g["home"], "names": {"long": g["home_name"] if sport == "nba" else f"X {g['home_nick']}"}},
                 "away": {"teamID": g["away"], "names": {"long": g["away_name"] if sport == "nba" else f"X {g['away_nick']}"}}}
        odds, players = {}, {}
        for side in ("home", "away"):
            t = g[side]
            pl = sorted(by.get(t, {}).items(), key=lambda kv: -len(kv[1]))[:6]
            for pid, rs in pl:
                ent = f"P{pid}"
                players[ent] = {"name": names.get(pid) or rs[-1]["n"], "teamID": t}
                for stat, k in mk:
                    if sport == "nba":
                        avg = sum(sum(r[c] for c in C.MARKET_BY_KEY["nba"][k][3]) for r in rs) / len(rs)
                    else:
                        key = {"sog": "sog", "g": "gl", "a": "a", "blk": "blk"}
                        avg = sum(sum(r[key[c]] for c in C.MARKET_BY_KEY["nhl"][k][3]) for r in rs) / len(rs)
                    line = max(0.5, round(avg * 2) / 2 + (0.5 if round(avg * 2) % 2 == 0 else 0))
                    o, u = random.choice([(-115, -105), (-110, -110), (-125, 100), (105, -130)])
                    for sid, pz in (("over", o), ("under", u)):
                        odds[f"{stat}-{ent}-game-ou-{sid}"] = {"betTypeID": "ou", "periodID": "game", "statID": stat, "statEntityID": ent,
                                                               "sideID": sid, "byBookmaker": {"fanduel": {"odds": str(pz), "overUnder": str(line),
                                                               "openOdds": str(pz), "openOverUnder": str(line + random.choice([0, 0, 0.5, -0.5]))}}}
        if sport == "nhl":
            for side in ("home", "away"):
                gs = [r for r in data["gl"] if r["t"] == g[side] and r["toi"] > 40]
                if gs:
                    gid = max(gs, key=lambda r: r["d"])["id"]
                    ent = f"G{gid}"
                    players[ent] = {"name": gs[-1]["n"], "teamID": g[side]}
                    for sid, pz in (("over", -115), ("under", -105)):
                        odds[f"sv-{ent}-{sid}"] = {"betTypeID": "ou", "periodID": "game", "statID": "goalie_saves", "statEntityID": ent, "sideID": sid,
                                                    "byBookmaker": {"fanduel": {"odds": str(pz), "overUnder": "25.5"}}}
        evs.append({"eventID": f"T{g.get('espn_id') or g['id']}", "teams": teams, "players": players, "odds": odds, "status": {}})
    return evs


def main():
    now = run.now_et()
    date = run.ymd(now)
    nba_gl = run.update_nba(now)
    nhl_logs = run.update_nhl(now)
    data = {"nba": nba_gl, "nhl": nhl_logs}
    run.sgo_fetch = lambda state, now, sport, label, **p: fake_events(sport, date, data[sport])
    state = {}
    rows, gi = [], []
    for sport, fn in (("nba", run.scan_nba), ("nhl", run.scan_nhl)):
        r, g = fn(state, now, date, data[sport])
        print(sport, "games", len(g), "priced", len(r), "value", sum(x["value"] for x in r))
        for x in r[:4]:
            print("  ", x["player"], x["market"], x["side"], x["line"], x["price"], "proj", x["proj"], "edge", x["edge"], x["f"].get("signals"))
        rows += r; gi += g
    if "--write" in sys.argv:
        run.TRACK = "/tmp/st_track"; run.LOCKS = "/tmp/st_locks"
        run.lock_and_track(date, rows, now)
        run.write_site(state, now, date, rows, gi)


if __name__ == "__main__":
    main()
