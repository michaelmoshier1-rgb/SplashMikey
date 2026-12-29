"""SplashMikey Props: one run per morning (safe to run more often; each step only happens once a day).

  1. Box scores: NBA (ESPN) and NHL (NHL API) game logs brought up to date.
  2. Yesterday: book closing lines (one SGO fetch per league) -> CLV; grades from box scores.
  3. 8 AM scan: FanDuel props for today's NBA and NHL games, priced by the models, blended with the market.
     Value plays (one per player) are locked at the 8 AM line; every priced prop is tracked for calibration.
  4. docs/props.json for the page. Claude's morning notes (docs/notes.json) are written separately."""
import concurrent.futures as cf
import numpy as np
import glob
import os
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone

from . import all_alerts, allmodels, bands, config as C, cukey_wins, dawgz, elo, factors, lines, live, nba_espn, nfl, nhl, sgo
from .nba_model import Model as NBAModel, market_draws
from .price import price, LADDER
from .util import am_to_dec, am_to_prob, devig, load, logit, nickname, norm_name, now_et, save, to_et, ymd, ET

STATE = os.path.join(C.DATA, "state.json")
LOCKS = os.path.join(C.DATA, "locks")
TRACK = os.path.join(C.DATA, "track")
NBA_LOGS = os.path.join(C.DATA, "nba_logs.json")
NBA_PRIOR = os.path.join(C.DATA, "nba_prior.json")
NHL_LOGS = os.path.join(C.DATA, "nhl_logs.json")
NHL_PRIOR = os.path.join(C.DATA, "nhl_prior.json")
OUT = os.path.join(C.DOCS, "props.json")
NFL_LOGS = os.path.join(C.DATA, "nfl_logs.json")
LEAGUE = {"nba": "NBA", "nhl": "NHL", "nfl": "NFL"}


def log(*a):
    print(f"[{now_et().strftime('%H:%M:%S')}]", *a, flush=True)


def objects_used(state, now):
    cut = (now - timedelta(days=30)).isoformat()
    state["objects"] = [x for x in state.get("objects", []) if x[0] >= cut]
    return sum(n for _, n in state["objects"])


def sgo_fetch(state, now, sport, label, **params):
    evs, n = sgo.fetch_events(LEAGUE[sport], includeOpenCloseOdds="true", **params)
    state.setdefault("objects", []).append([now.isoformat(), n])
    log(f"SGO {sport} {label}: {len(evs)} events, {n} objects (30 days: {objects_used(state, now)})")
    return evs


def window_utc(date):
    d = datetime.strptime(date, "%Y-%m-%d").replace(hour=6, tzinfo=ET)
    f = lambda x: x.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f(d), f(d + timedelta(days=1))


# ---------------- box scores ----------------
def update_nba(now):
    gl = load(NBA_LOGS, {"rows": [], "games": [], "scanned_through": None})
    have = set(gl["games"])
    start = C.NBA_SEASON_START
    if gl.get("scanned_through"):
        start = ymd(datetime.strptime(gl["scanned_through"], "%Y-%m-%d") - timedelta(days=1))
    added = 0
    d = datetime.strptime(max(start, C.NBA_SEASON_START), "%Y-%m-%d")
    while ymd(d) <= ymd(now):
        for g in nba_espn.scoreboard(ymd(d)):
            if g["season_type"] not in (2, 3, None) or not g["completed"] or g["espn_id"] in have:
                continue
            b = nba_espn.boxscore(g["espn_id"])
            if not b or not b["rows"]:
                continue
            gl["rows"].extend(b["rows"]); gl["games"].append(g["espn_id"]); have.add(g["espn_id"]); added += 1
            time.sleep(0.1)
        d += timedelta(days=1)
    gl["scanned_through"] = ymd(now - timedelta(days=1))
    save(NBA_LOGS, gl, compact=True)
    log(f"NBA logs +{added} ({len(gl['games'])} games)")
    return gl


def update_nhl(now):
    logs = load(NHL_LOGS, {"sk": [], "gl": [], "games": [], "through": None})
    start = logs.get("through") or C.NHL_SEASON_START
    start = ymd(datetime.strptime(start, "%Y-%m-%d") - timedelta(days=1))
    added = nhl.update_logs(logs, start, ymd(now))
    logs["through"] = ymd(now - timedelta(days=1))
    save(NHL_LOGS, logs, compact=True)
    log(f"NHL logs +{added} ({len(logs['games'])} games)")
    if not os.path.exists(NHL_PRIOR):                    # once: last season's totals as each player's prior
        yr = C.NHL_PRIOR_SEASON[:4]
        ids = [f"{yr}02{n:04d}" for n in range(1, 1313)]
        sk, glr = [], []
        with cf.ThreadPoolExecutor(8) as ex:
            for b in ex.map(nhl.boxscore, ids):
                if b:
                    sk += b[0]; glr += b[1]
        save(NHL_PRIOR, nhl.build_prior(sk, glr), compact=True)
        log(f"NHL prior built from {len(sk)} skater games")
    return logs


def update_nfl(now):
    logs = load(NFL_LOGS, {"rows": [], "games": [], "scores": {}, "through": None})
    have = set(logs["games"])
    start = logs.get("through") or C.NFL_SEASON_START
    d = datetime.strptime(start, "%Y-%m-%d") - timedelta(days=1)
    added = 0
    while ymd(d) <= ymd(now):
        for g in nfl.scoreboard(ymd(d)):
            if g["season_type"] not in (2, 3, None) or not g["completed"] or g["espn_id"] in have:
                continue
            b = nfl.boxscore(g["espn_id"])
            if not b or not b["rows"]:
                continue
            logs["rows"].extend(b["rows"]); logs["games"].append(g["espn_id"]); logs["scores"][g["espn_id"]] = b["score"]
            have.add(g["espn_id"]); added += 1
            time.sleep(0.1)
        d += timedelta(days=1)
    logs["through"] = ymd(now - timedelta(days=1))
    save(NFL_LOGS, logs, compact=True)
    log(f"NFL logs +{added} ({len(logs['games'])} games)")
    return logs


# ---------------- closes, CLV and grades ----------------
def ladder_over(ladder, d):
    pts = [(float(k), v) for k, v in (ladder or {}).items() if v is not None]
    return min(pts, key=lambda kv: abs(kv[0] - d))[1] if pts else None


def q_close_over(t, pr):
    """No-vig chance of the over at the tracked/bet line, from the book's closing line."""
    cl, co, cu = pr.get("close_line"), pr.get("close_over"), pr.get("close_under")
    if cl is None or (co is None and cu is None):
        return None, None
    if co is not None and cu is not None:
        q = devig(am_to_prob(co), am_to_prob(cu))[0]
    elif co is not None:
        q = am_to_prob(co) / 1.045
    else:
        q = 1 - am_to_prob(cu) / 1.045
    d = cl - t["line"]
    if d:
        a, b = ladder_over(t["ladder"], 0), ladder_over(t["ladder"], d)
        if a is not None and b is not None:
            q += a - b
    return min(max(q, 0.01), 0.99), cl


SCORES = {}


def game_score(sport, date, gid):
    """(home score, away score) of a finished game, or None."""
    k = (sport, date)
    if k not in SCORES:
        SCORES[k] = {}
        for d in (date, ymd(datetime.strptime(date, "%Y-%m-%d") + timedelta(days=1))):
            if sport == "nba":
                for g in nba_espn.scoreboard(d):
                    if g["completed"]:
                        SCORES[k][str(g["espn_id"])] = (float(g["home_score"]), float(g["away_score"]))
            else:
                for g in nhl.schedule(d):
                    if g["state"] in ("OFF", "FINAL") and g["home_score"] is not None:
                        SCORES[k][str(g["id"])] = (float(g["home_score"]), float(g["away_score"]))
    return SCORES[k].get(str(gid))


def actual_value(sport, t, nba_rows_by_game, nhl_logs_idx, date=None):
    if t.get("sgo_player") == "GAME":
        sc = game_score(sport, date, t["game"])
        if sc is None:
            return "pending"
        return sc[0] + sc[1] if t["market"] == "total" else sc[0] - sc[1]
    comps = C.MARKET_BY_KEY[sport][t["market"]][3]
    if sport == "nfl":
        rows = nba_rows_by_game.get(str(t["game"]))
        if rows is None:
            return "pending"
        r = next((x for x in rows if str(x["id"]) == str(t.get("pid"))), None)
        if r is None:
            nm = norm_name(t["player"])
            r = next((x for x in rows if norm_name(x["n"]) == nm), None)
        return None if r is None else sum(r[c] for c in comps)
    if sport == "nba":
        rows = nba_rows_by_game.get(str(t["game"]))
        if rows is None:
            return "pending"
        nm = norm_name(t["player"])
        r = next((x for x in rows if norm_name(x["n"]) == nm), None)
        if r is None:
            parts = nm.split(" ")
            r = next((x for x in rows if x["t"] == t["team"] and norm_name(x["n"]).split(" ")[-1] == parts[-1]
                      and norm_name(x["n"])[:1] == nm[:1]), None)
        return None if r is None else sum(r[c] for c in comps)
    sk, gk, done = nhl_logs_idx
    if str(t["game"]) not in done:
        return "pending"
    if t["market"] == "saves":
        r = gk.get((str(t["game"]), str(t["pid"])))
        return None if r is None or r["toi"] < 1 else r["sv"]
    r = sk.get((str(t["game"]), str(t["pid"])))
    if r is None:
        return None
    key = {"sog": "sog", "g": "gl", "a": "a", "blk": "blk"}
    return sum(r[key[c]] for c in comps)


def settle(state, now, nba_gl, nhl_logs, nfl_logs=None):
    """For each past date with tracked props: closing lines (one SGO fetch per league, once) and grades."""
    nba_by_game = {}
    for r in nba_gl["rows"]:
        nba_by_game.setdefault(str(r["g"]), []).append(r)
    nfl_by_game = {}
    for r in (nfl_logs or {}).get("rows", []):
        nfl_by_game.setdefault(str(r["g"]), []).append(r)
    nhl_idx = ({(r["g"], r["id"]): r for r in nhl_logs["sk"]}, {(r["g"], r["id"]): r for r in nhl_logs["gl"]}, set(nhl_logs["games"]))
    today = ymd(now)
    for path in sorted(glob.glob(os.path.join(TRACK, "*.json")))[-6:]:
        date = os.path.basename(path)[:-5]
        if date >= today:
            continue
        track = load(path, {})
        lock = load(os.path.join(LOCKS, f"{date}.json"), {"bets": []})
        changed = False
        # closes
        for sport in ("nba", "nhl", "nfl"):
            need = {t["sgo_id"] for t in track.values() if t["sport"] == sport and "q_close" not in t and t.get("sgo_id")
                    and not str(t["sgo_id"]).startswith("cukey")}
            tried = state.setdefault("close_tried", {})
            k = f"{date}|{sport}"
            if not need or tried.get(k, 0) >= 2 or objects_used(state, now) > C.OBJECT_SOFT_CAP:
                continue
            tried[k] = tried.get(k, 0) + 1
            try:
                evs = sgo_fetch(state, now, sport, f"close {date}", eventIDs=",".join(sorted(need)))
            except Exception as e:
                log("close fetch failed:", e)
                continue
            idx = {}
            for ev in evs:
                for pr in sgo.parse_props(ev, sport):
                    idx[(ev.get("eventID"), pr["sgo_player"], pr["market"])] = pr
            for key, t in track.items():
                if t["sport"] != sport or "q_close" in t:
                    continue
                pr = idx.get((t["sgo_id"], t["sgo_player"], t["market"]))
                if not pr:
                    continue
                q, cl = q_close_over(t, pr)
                if q is None:
                    continue
                t["q_close"], t["close_line"] = round(q, 4), cl
                t["close_over"], t["close_under"] = pr.get("close_over"), pr.get("close_under")
                changed = True
        try:
            changed = lines.settle(track, date) or changed
        except Exception:
            traceback.print_exc()
        # grades (every tracked prop: calibration; bets: results)
        for key, t in track.items():
            if "actual" in t or t["sport"] not in ("nba", "nhl", "nfl") or str(t.get("sgo_id", "")).startswith("cukey"):
                continue
            v = actual_value(t["sport"], t, nfl_by_game if t["sport"] == "nfl" else nba_by_game, nhl_idx, date)
            if v == "pending":
                continue
            t["actual"] = v
            changed = True
        changed = apply_grades(lock, track) or changed
        if changed:
            save(path, track, compact=True)
            save(os.path.join(LOCKS, f"{date}.json"), lock)
            log(f"settled {date}")


def apply_grades(lock, track):
    changed = False
    if True:
        for b in lock["bets"]:
            t = track.get(b["key"]) or {}
            if "res" not in b and "actual" in t:
                v = t["actual"]
                if v is None:
                    b["res"], b["profit"] = "void", 0.0
                elif v == b["line"]:
                    b["res"], b["profit"] = "push", 0.0
                else:
                    win = (v > b["line"]) == (b["side"] == "over")
                    b["res"] = "win" if win else "loss"
                    b["profit"] = round(C.UNIT * (am_to_dec(b["price"]) - 1), 4) if win else -C.UNIT
                b["actual"] = v
                changed = True
            if "clv" not in b and t.get("q_close") is not None:
                q = t["q_close"] if b["side"] == "over" else 1 - t["q_close"]
                b["q_close"] = round(q, 4)
                b["clv"] = round(q - am_to_prob(b["price"]), 4)
                b["close_line"] = t.get("close_line")
                b["close_price"] = t.get("close_over") if b["side"] == "over" else t.get("close_under")
                changed = True
    return changed


def grade_today(now):
    """Through the day: grade the card's plays as their games finish (box scores / final scores), and take the
    closing line for game lines once a game starts (Cukey). Props get their closing CLV the next morning."""
    date = ymd(now - timedelta(hours=5))
    lpath, tpath = os.path.join(LOCKS, f"{date}.json"), os.path.join(TRACK, f"{date}.json")
    lock, track = load(lpath, {}) or {}, load(tpath, {}) or {}
    open_ = [b for b in lock.get("bets", []) if "res" not in b]
    if not open_:
        return 0
    changed = lines.settle({b["key"]: track[b["key"]] for b in open_ if b["key"] in track}, date)
    nba_rows, nhl_idx = {}, None
    for b in open_:
        t = track.get(b["key"])
        if not t or "actual" in t or str(t.get("sgo_id", "")).startswith("cukey"):
            continue
        st = to_et(t.get("start")) if t.get("start") else None
        if st and st > now:
            continue
        if t.get("sgo_player") == "GAME":
            v = actual_value(t["sport"], t, {}, None, date)
        elif t["sport"] == "nfl":
            g = next((x for d_ in {date, (t.get("start") or date)[:10]} for x in nfl.scoreboard(d_) if str(x["espn_id"]) == str(t["game"])), None)
            if not g or not g["completed"]:
                continue
            if str(t["game"]) not in nba_rows:
                nba_rows[str(t["game"])] = (nfl.boxscore(t["game"]) or {}).get("rows") or []
            v = actual_value("nfl", t, nba_rows, None, date)
        elif t["sport"] == "nba":
            if game_score("nba", date, t["game"]) is None:
                continue
            if t["game"] not in nba_rows:
                bx = nba_espn.boxscore(t["game"])
                nba_rows[str(t["game"])] = (bx or {}).get("rows") or []
            v = actual_value("nba", t, nba_rows, None, date)
        else:
            bx = nhl.boxscore(t["game"])
            if not bx:
                continue
            v = actual_value("nhl", t, {}, ({(r["g"], r["id"]): r for r in bx[0]}, {(r["g"], r["id"]): r for r in bx[1]}, {str(t["game"])}), date)
        if v == "pending":
            continue
        t["actual"] = v
        changed = True
    n0 = sum(1 for b in open_ if "res" in b)
    changed = apply_grades(lock, track) or changed
    if changed:
        save(tpath, track, compact=True)
        save(lpath, lock)
    return sum(1 for b in lock["bets"] if "res" in b) - n0


# ---------------- the 8 AM scan ----------------
GAME_LABEL = {"spread": "Spread", "total": "Total", "ml": "Moneyline"}


def game_items(sport, ev, gid, home, away, start, date, draws_margin, draws_total, proj):
    """Spread / total / moneyline as priced items. Spread and ML: 'over' = home side (x = home margin)."""
    items = []
    for ln in ev.get("lines") or []:
        x = draws_total if ln["market"] == "total" else draws_margin
        items.append({"pr": ln, "x": x, "base": {
            "key": f"{sport}|{ev['sgo_id']}|GAME|{ln['market']}", "date": date, "game": gid, "sgo_id": ev["sgo_id"], "start": start,
            "player": f"{away} @ {home}", "pid": None, "team": home, "opp": away, "home": True, "status": "ok", "game_line": True},
            "ctx": proj})
    return items


def pick_text(r):
    def f(v):
        return "PK" if v == 0 else (f"+{v:g}" if v > 0 else f"{v:g}")
    if r["market"] == "total":
        return f"{'Over' if r['side'] == 'over' else 'Under'} {r['line']:g}"
    if r["market"] == "ml":
        return f"{r['team'] if r['side'] == 'over' else r['opp']} ML"
    return f"{r['team']} {f(-r['line'])}" if r["side"] == "over" else f"{r['opp']} {f(r['line'])}"
def scan_nba(state, now, date, gl):
    games = [g for g in nba_espn.scoreboard(date) if g["state"] == "pre"]
    if not games:
        return [], []
    a, b = window_utc(date)
    evs = [sgo.summarize_event(e, "nba") for e in sgo_fetch(state, now, "nba", f"scan {date}", startsAfter=a, startsBefore=b)]
    inj = nba_espn.injuries()
    model = NBAModel(gl["rows"], load(NBA_PRIOR, {}), date)
    idx = {(nickname(g["home_name"]), nickname(g["away_name"])): g for g in games}
    items, ginfo = [], []
    opp_vals = {}
    for g, ev in ((idx.get((nickname(e["home_name"]), nickname(e["away_name"]))), e) for e in evs):
        if not g:
            continue
        spread, total = ev.get("spread"), ev.get("total")
        if spread is None and g.get("espn_spread") is not None:
            spread = float(g["espn_spread"])
        if total is None and g.get("espn_total") is not None:
            total = float(g["espn_total"])
        home, away = g["home"], g["away"]
        projs = {home: model.project_team(home, away, date, spread, total, inj),
                 away: model.project_team(away, home, date, -spread if spread is not None else None, total, inj)}
        ginfo.append({"sport": "nba", "id": g["espn_id"], "sgo_id": ev["sgo_id"], "home": home, "away": away, "start": g["start_et"],
                      "spread": spread, "total": total})
        # game lines: team points from the player projections WITHOUT the market's spread / total, plus home court
        # team scoring = recent points x what the opponent allows, then scaled by how much tonight's absences
        # change the team's summed player projections (with vs without the injury report)
        def team_pts(t, o):
            base = model.team_recent(t, "pts") * model.opp_allowed(o, "pts") ** 0.8
            w = sum(v["mean"]["pts"] for v in model.project_team(t, o, date, None, None, inj).values())
            wo = sum(v["mean"]["pts"] for v in model.project_team(t, o, date, None, None, {}).values())
            return base * (min(max(w / wo, 0.85), 1.05) ** 0.5 if wo > 0 else 1.0)   # damped: teams replace much of a missing scorer
        ph, pa = team_pts(home, away), team_pts(away, home)
        if ph > 60 and pa > 60:
            rng = np.random.default_rng(int(g["espn_id"]) % 2 ** 31)
            m, t = ph - pa + 2.2, ph + pa
            items += game_items("nba", ev, g["espn_id"], home, away, g["start_et"], date, rng.normal(m, 12.0, C.N_SIMS),
                                rng.normal(t, 17.5, C.N_SIMS), {"proj_home": round(ph + 1.1, 1), "proj_away": round(pa - 1.1, 1)})
        sims = {}
        for pr in ev["props"]:
            nm = norm_name(pr["name"])
            p = None
            for t in ([home, away] if pr.get("team_side") != "away" else [away, home]):
                p = projs[t].get(nm)
                if p:
                    break
            if not p:
                parts = nm.split(" ")
                for t in (home, away):
                    for k, q in projs[t].items():
                        kp = k.split(" ")
                        if len(parts) > 1 and len(kp) > 1 and kp[-1] == parts[-1] and kp[0][:1] == parts[0][:1]:
                            p = q
                            break
                    if p:
                        break
            if not p or p["mu_min"] < 12:
                continue
            if p["pid"] not in sims:
                sims[p["pid"]] = model.simulate(p)
            team, opp = p["team"], p["opp"]
            sp_team = (spread if team == home else -spread) if spread is not None else None
            comps = C.MARKET_BY_KEY["nba"][pr["market"]][3]
            for t_ in (home, away):
                if (t_, pr["market"]) not in opp_vals:
                    opp_vals[(t_, pr["market"])] = 1
            items.append({"pr": pr, "x": market_draws(sims[p["pid"]], pr["market"]), "model_p": p, "base": {
                "key": f"nba|{ev['sgo_id']}|{pr['sgo_player']}|{pr['market']}", "date": date, "game": g["espn_id"], "sgo_id": ev["sgo_id"],
                "start": g["start_et"], "player": p["name"], "pid": p["pid"], "team": team, "opp": opp, "home": team == home,
                "status": p["status"], "mu_min": p["mu_min"], "comps": comps}, "ctx": {
                "spread": sp_team, "total": total, "b2b": p["context"]["b2b"], "teammates_out": p["context"]["new_out"] or None,
                "blowout": bool(sp_team is not None and abs(sp_team) >= 10 and p["mu_min"] >= 30)}})
    # matchup rank per stat: how much opponents produce against each team (1 = easiest)
    teams = sorted({t for g in ginfo for t in (g["home"], g["away"])} | set(model.team_games))
    allowed = {}
    for it in items:
        if it["base"].get("game_line"):
            continue
        comps = it["base"]["comps"]
        k = tuple(comps)
        if k not in allowed:
            allowed[k] = {t: sum(model.opp_allowed(t, c) * model.lg[c] for c in comps) for t in teams}
        it["ctx"]["opp_rank"] = factors.rank(allowed[k], it["base"]["opp"])
        it["ctx"]["n_teams"] = len(teams)
    rows = price("nba", items, state.get("weights", {}).get("nba", {}))
    by_key = {it["base"]["key"]: it for it in items}
    for r in rows:
        it = by_key[r["key"]]
        if r.get("game_line"):
            r["f"], r["pick"] = dict(it["ctx"]), pick_text(r)
            continue
        r["f"] = factors.build(r, factors.series("nba", model, r["pid"], r["market"]), it["ctx"])
    return rows, ginfo


def scan_nhl(state, now, date, logs):
    games = [g for g in nhl.schedule(date) if g["state"] in ("FUT", "PRE")]
    if not games:
        return [], []
    a, b = window_utc(date)
    evs = [sgo.summarize_event(e, "nhl") for e in sgo_fetch(state, now, "nhl", f"scan {date}", startsAfter=a, startsBefore=b)]
    model = nhl.Model(logs, load(NHL_PRIOR, {}), date)
    teams = sorted({g["home"] for g in games} | {g["away"] for g in games})
    names = nhl.roster_names(teams)
    idx = {(nickname(g["home_nick"]), nickname(g["away_nick"])): g for g in games}
    # name -> (pid, team) for rostered players; goalies keyed separately
    sk_ids = {}
    for pid, rows in model.by_p.items():
        sk_ids.setdefault(rows[0]["t"], {})[norm_name(names.get(pid) or rows[0]["n"])] = pid
    gk_ids = {}
    for pid, rows in model.by_g.items():
        gk_ids.setdefault(rows[0]["t"], {})[norm_name(names.get(pid) or rows[0]["n"])] = pid
    items, ginfo = [], []
    shots_allowed = {t: model.factor(t, "sog", True) for t in model.team_games}
    goals_allowed = {t: model.factor(t, "gl", True) for t in model.team_games}
    shots_for = {t: model.factor(t, "sog", False) for t in model.team_games}
    for ev in evs:
        g = idx.get((nickname(ev["home_name"]), nickname(ev["away_name"])))
        if not g:
            continue
        home, away = g["home"], g["away"]
        start = to_et(g["start"]).isoformat() if g.get("start") else None
        ginfo.append({"sport": "nhl", "id": g["id"], "sgo_id": ev["sgo_id"], "home": home, "away": away, "start": start, "total": ev.get("total")})
        goalies = {}
        for pr in ev["props"]:
            if pr["market"] == "saves":
                team = home if pr.get("team_side") == "home" else away
                goalies[team] = pr["name"]
        # game lines: each team's expected goals from its last lineup's skater projections
        xg = {}
        for t, o in ((home, away), (away, home)):
            last = model.team_games.get(t, [])[:1]
            if not last:
                continue
            lineup = {r["id"] for r in logs["sk"] if r["g"] == last[0][1] and r["t"] == t}
            tot = 0.0
            for pid_ in lineup:
                sp_ = model.skater(pid_, t, o, date, t == home)
                if sp_:
                    tot += sp_["mean"]["g"]
            xg[t] = tot
        if xg.get(home, 0) > 1.5 and xg.get(away, 0) > 1.5:
            rng = np.random.default_rng(int(g["id"]) % 2 ** 31)
            gh = rng.poisson(rng.gamma(xg[home] / 0.08, 0.08, C.N_SIMS))
            ga = rng.poisson(rng.gamma(xg[away] / 0.08, 0.08, C.N_SIMS))
            tie = gh == ga
            hw = rng.random(C.N_SIMS) < xg[home] / (xg[home] + xg[away])
            margin = np.where(tie, np.where(hw, 1, -1), gh - ga).astype(float)
            total = (gh + ga + tie).astype(float)
            items += game_items("nhl", ev, g["id"], home, away, start, date, margin, total,
                                {"proj_home": round(xg[home], 2), "proj_away": round(xg[away], 2)})
        sims = {}
        for pr in ev["props"]:
            nm = norm_name(pr["name"])
            order = [home, away] if pr.get("team_side") != "away" else [away, home]
            goalie = pr["market"] == "saves"
            ids = gk_ids if goalie else sk_ids
            pid = team = None
            for t in order:
                pid = ids.get(t, {}).get(nm)
                if pid:
                    team = t
                    break
            if not pid:
                parts = nm.split(" ")
                for t in order:
                    for k, v in ids.get(t, {}).items():
                        kp = k.split(" ")
                        if len(parts) > 1 and len(kp) > 1 and kp[-1] == parts[-1] and kp[0][:1] == parts[0][:1]:
                            pid, team = v, t
                            break
                    if pid:
                        break
            if not pid:
                continue
            opp = away if team == home else home
            if goalie:
                p = model.goalie(pid, team, opp, date, team == home)
                if p["gp"] < 3:
                    continue
                if ("G", pid) not in sims:
                    sims[("G", pid)] = model.sim_goalie(p)
                x = sims[("G", pid)]["saves"]
                ctx = {"opp_rank": factors.rank(shots_for, opp), "n_teams": len(shots_for), "b2b": p["b2b"], "total": ev.get("total"),
                       "exp_shots": p["sa_mu"], "save_pct": p["sv"]}
            else:
                p = model.skater(pid, team, opp, date, team == home)
                if not p or p["gp"] < 5 or p["mu_min"] < 9:
                    continue
                if pid not in sims:
                    sims[pid] = model.sim_skater(p)
                x = nhl.draws_for(pr["market"], sims[pid])
                ref = shots_allowed if pr["market"] in ("sog",) else goals_allowed if pr["market"] in ("pts", "goals", "ast") else shots_for
                ctx = {"opp_rank": factors.rank(ref, opp), "n_teams": len(ref), "b2b": p["b2b"], "total": ev.get("total"),
                       "opp_goalie": goalies.get(opp)}
            items.append({"pr": pr, "x": x, "base": {
                "key": f"nhl|{ev['sgo_id']}|{pr['sgo_player']}|{pr['market']}", "date": date, "game": g["id"], "sgo_id": ev["sgo_id"],
                "start": start, "player": pr["name"], "pid": pid, "team": team, "opp": opp, "home": team == home, "status": "ok",
                "mu_min": p.get("mu_min"), "goalie": goalie}, "ctx": ctx})
    rows = price("nhl", items, state.get("weights", {}).get("nhl", {}))
    by_key = {it["base"]["key"]: it for it in items}
    for r in rows:
        it = by_key[r["key"]]
        if r.get("game_line"):
            r["f"], r["pick"] = dict(it["ctx"]), pick_text(r)
            continue
        r["f"] = factors.build(r, factors.series("nhl", model, r["pid"], r["market"], goalie=r.get("goalie")), it["ctx"])
    return rows, ginfo


def scan_nfl(state, now, date, logs):
    games = [g for g in nfl.scoreboard(date) if g["state"] == "pre"]
    if not games:
        return [], []
    a, b = window_utc(date)
    evs = [sgo.summarize_event(e, "nfl") for e in sgo_fetch(state, now, "nfl", f"scan {date}", startsAfter=a, startsBefore=b)]
    model = nfl.Model(logs, date)
    idx = {(nickname(g["home_name"]), nickname(g["away_name"])): g for g in games}
    ids = {}
    for pid, rows in model.by_player.items():
        ids.setdefault(rows[0]["t"], {})[norm_name(rows[0]["n"])] = pid
    items, ginfo = [], []
    for ev in evs:
        g = idx.get((nickname(ev["home_name"] or ""), nickname(ev["away_name"] or "")))
        if not g:
            continue
        home, away = g["home"], g["away"]
        spread, total = ev.get("spread"), ev.get("total")          # spread: home's line
        ginfo.append({"sport": "nfl", "id": g["espn_id"], "sgo_id": ev["sgo_id"], "home": home, "away": away, "start": g["start_et"],
                      "spread": spread, "total": total})
        sims = {}
        for pr in ev["props"]:
            nm = norm_name(pr["name"])
            order = [home, away] if pr.get("team_side") != "away" else [away, home]
            pid = team = None
            for t in order:
                pid = ids.get(t, {}).get(nm)
                if pid:
                    team = t
                    break
            if not pid:
                parts = nm.split(" ")
                for t in order:
                    for k, v in ids.get(t, {}).items():
                        kp = k.split(" ")
                        if len(parts) > 1 and len(kp) > 1 and kp[-1] == parts[-1] and kp[0][:1] == parts[0][:1]:
                            pid, team = v, t
                            break
                    if pid:
                        break
            if not pid:
                continue
            opp = away if team == home else home
            sp_team = None if spread is None else (spread if team == home else -spread)
            if pid not in sims:
                p = model.project(pid, team, opp, sp_team, total)
                if not p or p["use"] < 2:
                    sims[pid] = None
                else:
                    sims[pid] = (p, model.sim(p, int(pid) % 2 ** 31 if str(pid).isdigit() else 7))
            if not sims[pid]:
                continue
            p, sm = sims[pid]
            x = nfl.draws_for(pr["market"], sm)
            st0 = C.MARKET_BY_KEY["nfl"][pr["market"]][3][0]
            ref = {t_: float(np.mean([v[st0] for v in vs])) for t_, vs in model.allowed.items() if vs}
            ctx = {"opp_rank": factors.rank(ref, opp), "n_teams": len(ref), "spread": sp_team, "total": total, "env": p["env"]}
            items.append({"pr": pr, "x": x, "base": {
                "key": f"nfl|{ev['sgo_id']}|{pr['sgo_player']}|{pr['market']}", "date": date, "game": g["espn_id"], "sgo_id": ev["sgo_id"],
                "start": g["start_et"], "player": pr["name"], "pid": pid, "team": team, "opp": opp, "home": team == home, "status": "ok",
                "mu_min": round(p["use"], 1)}, "ctx": ctx})
    rows = price("nfl", items, state.get("weights", {}).get("nfl", {}))
    by_key = {it["base"]["key"]: it for it in items}
    for r in rows:
        it = by_key[r["key"]]
        r["f"] = factors.build(r, factors.series("nfl", model, r["pid"], r["market"]), it["ctx"])
        # role change the market already knows (backup starting, injury return, demotion): history misleads, no model flag
        if r["line"] >= 1.5 and r["proj"] > 0 and not 0.6 <= r["proj"] / r["line"] <= 1.6:
            r["value"], r["status"] = False, "role"
    return rows, ginfo


def shut_off():
    """Self-correction: a (sport, prop type) whose model plays have 100+ closing lines and average CLV below -1% stops
    locking (still priced and tracked, so it can earn its way back once the measured trust weight adjusts)."""
    acc = {}
    for path in glob.glob(os.path.join(LOCKS, "*.json")):
        for b in (load(path, {}) or {}).get("bets", []):
            if b.get("src", "model") == "model" and b.get("clv") is not None:
                a = acc.setdefault((b["sport"], b["market"]), [0, 0.0])
                a[0] += 1; a[1] += b["clv"]
    return {k for k, (n, c) in acc.items() if n >= 100 and c / n < -0.01}


def lock_and_track(date, rows, now):
    tpath, lpath = os.path.join(TRACK, f"{date}.json"), os.path.join(LOCKS, f"{date}.json")
    track = load(tpath, {})
    lock = load(lpath, {"date": date, "bets": [], "at": now.isoformat(timespec="minutes")})
    have = {b["key"] for b in lock["bets"]}
    off = shut_off()
    best = {}
    for r in rows:
        if r["key"] not in track:
            track[r["key"]] = {k: r.get(k) for k in ("sport", "market", "sgo_id", "sgo_player", "game", "player", "pid", "team", "opp", "start", "pick",
                                                     "line", "over", "under", "p_over", "p_over_model", "p_over_mkt", "w_model", "ladder")}
        if not r["value"] or r["key"] in have or (C.SKIP_GTD and r.get("status") == "gtd") or (r["sport"], r["market"]) in off:
            continue
        k = (r["sport"], r["sgo_player"]) if r["sgo_player"] != "GAME" else (r["sport"], r["sgo_id"] + ("|tot" if r["market"] == "total" else "|side"))
        if k not in best or r["edge"] > best[k]["edge"]:
            best[k] = r
    taken = {(b["sport"], b["sgo_player"]) if b["sgo_player"] != "GAME" else (b["sport"], b["sgo_id"] + ("|tot" if b["market"] == "total" else "|side"))
             for b in lock["bets"]}
    for k, r in (best.items() if C.MODEL_LOCKS else []):     # the card is Claude's: the model's value flags are an input, not bets
        if C.ONE_PER_PLAYER and k in taken:
            continue
        lock["bets"].append({x: r.get(x) for x in ("key", "sport", "date", "game", "sgo_id", "sgo_player", "player", "pid", "team", "opp",
                                                   "home", "start", "market", "side", "line", "price", "book", "edge", "ev", "p_side",
                                                   "proj", "fair_line", "ladder", "pick")} | {"units": C.UNIT, "src": "model", "at": now.isoformat(timespec="minutes")})
    save(tpath, track, compact=True)
    save(lpath, lock)
    return lock


# ---------------- model confidence ----------------
def model_stats():
    """Per sport and market, from every tracked prop: calibration of the blended model, market agreement
    (did the line move toward the model by the close), and the value plays' results / CLV."""
    out = {}
    for path in sorted(glob.glob(os.path.join(TRACK, "*.json"))):
        for t in (load(path, {}) or {}).values():
            sp, mk = t["sport"], t["market"]
            a = out.setdefault(sp, {}).setdefault(mk, {"n": 0, "graded": 0, "brier_m": 0.0, "brier_q": 0.0, "cal": [[0, 0, 0.0] for _ in range(10)],
                                                       "sxx": 0.0, "sxy": 0.0, "closed": 0, "tow": 0, "mov": 0})
            a["n"] += 1
            if t.get("actual") is not None and t["actual"] != t["line"]:
                y = 1 if t["actual"] > t["line"] else 0
                a["graded"] += 1
                a["brier_m"] += (t["p_over"] - y) ** 2
                a["brier_q"] += (t["p_over_mkt"] - y) ** 2
                bnum = min(int(t["p_over"] * 10), 9)
                a["cal"][bnum][0] += 1; a["cal"][bnum][1] += y; a["cal"][bnum][2] += t["p_over"]
            if t.get("q_close") is not None:
                o = logit(t["p_over_mkt"])
                x, yy = logit(t["p_over_model"]) - o, logit(t["q_close"]) - o
                a["sxx"] += x * x; a["sxy"] += x * yy; a["closed"] += 1
                if abs(yy) > 0.02 and abs(x) > 1e-9:
                    a["mov"] += 1; a["tow"] += (x * yy > 0)
    res = {}
    for sp, mks in out.items():
        res[sp] = {}
        for mk, a in mks.items():
            res[sp][mk] = {"n": a["n"], "graded": a["graded"], "closed": a["closed"],
                           "brier_model": round(a["brier_m"] / a["graded"], 4) if a["graded"] else None,
                           "brier_market": round(a["brier_q"] / a["graded"], 4) if a["graded"] else None,
                           "slope": round(a["sxy"] / a["sxx"], 3) if a["sxx"] > 0 else None,
                           "toward": round(a["tow"] / a["mov"], 3) if a["mov"] else None,
                           "cal": [[c[0], round(c[1] / c[0], 3) if c[0] else None, round(c[2] / c[0], 3) if c[0] else None] for c in a["cal"]]}
    return res


def weights_from(stats):
    w = {}
    for sp, mks in stats.items():
        for mk, s in mks.items():
            if s["closed"] >= C.CALIB_MIN and s["slope"] is not None:
                w.setdefault(sp, {})[mk] = min(C.W_CLAMP[1], max(C.W_CLAMP[0], s["slope"]))
    return w


# ---------------- page data ----------------
def team_logo(sport, abbr, gid=None, side=None):
    if not abbr:
        return None
    if sport == "nba":
        return f"https://a.espncdn.com/i/teamlogos/nba/500/scoreboard/{abbr.lower()}.png"
    if sport == "nhl":
        return f"https://assets.nhle.com/logos/nhl/svg/{abbr}_dark.svg"
    d = lines._get("docs/data.json") or {}
    for g in (d.get("lines") or {}).get(sport) or []:
        if str(g.get("id")) == str(gid):
            for sd in ("home", "away"):
                if (g.get(sd) or {}).get("abbr") == abbr:
                    return g[sd].get("logo")
    if sport in ("nfl",):
        return f"https://a.espncdn.com/i/teamlogos/nfl/500/scoreboard/{abbr.lower()}.png"
    return None


MIN_EDGE = 0.01      # the worst price still worth taking leaves at least 1% edge on Claude's win chance


def prob_to_am(q):
    q = min(max(q, 0.01), 0.99)
    return int(round(-100 * q / (1 - q))) if q >= 0.5 else int(round(100 * (1 - q) / q))


def add_min(b, track):
    """Min = the worst American price that still leaves MIN_EDGE on the pick's win chance: Claude's own estimate
    ('p' on the pick), else 3% over the break-even of the price it was taken at."""
    if b.get("min") is not None:
        return b
    p = b.get("p")
    if p is None:                        # no estimate given: assume the 3% edge a pick needs at the price it was taken
        p = am_to_prob(b["price"]) + 0.03
    b["min"] = prob_to_am(p - MIN_EDGE)
    return b


def add_tv(b):
    """The TV network: NHL from the NHL schedule (national broadcast first), every other sport from Cukey's games."""
    if b.get("tv") is not None:
        return b
    b["tv"] = ""
    try:
        if b["sport"] == "nhl":
            for d in {b["date"], (b.get("start") or b["date"])[:10]}:
                g = next((x for x in nhl.schedule(d) if str(x["id"]) == str(b["game"])), None)
                if g:
                    b["tv"] = g.get("tv") or ""
                    break
        else:
            st = to_et(b["start"]) if b.get("start") else None
            for m in {b["date"][:7], st.astimezone(timezone.utc).strftime("%Y-%m") if st else b["date"][:7]}:
                g = ((lines._get(f"data/games/{b['sport']}/{m}.json") or {}).get(str(b["game"])))
                if g:
                    tv = g.get("tv")
                    b["tv"] = (tv[0] if isinstance(tv, list) and tv else tv) or ""
                    break
    except Exception:
        b["tv"] = ""
    return b


def add_logos(b):
    """logos: the player's team (props), the team we're on (spread / ML), both teams (totals)."""
    if b.get("logos") is not None:
        return b
    gl = b.get("sgo_player") == "GAME"
    if gl and b["market"] == "total":
        ts = [b.get("opp"), b.get("team")]
    elif gl:
        ts = [b.get("team") if b["side"] == "over" else b.get("opp")]
    else:
        ts = [b.get("team")]
    b["logos"] = [x for x in (team_logo(b["sport"], t, b.get("game")) for t in ts) if x]
    return b



def write_site(state, now, today, slate_rows, ginfo, append=False):
    bets = []
    for path in sorted(glob.glob(os.path.join(LOCKS, "*.json"))):
        lk = load(path, {}) or {}
        n0 = sum(1 for b in lk.get("bets", []) if b.get("logos") is None or b.get("min") is None or b.get("tv") is None)
        trk = load(os.path.join(TRACK, os.path.basename(path)), {}) if n0 else {}
        for b in lk.get("bets", []):
            try:
                add_logos(b)
            except Exception:
                b["logos"] = []
            add_min(b, trk)
            add_tv(b)
        if n0:
            save(path, lk)
        bets += lk.get("bets", [])
    stats = model_stats()
    label = {sp: dict({m[0]: m[1] for m in C.MARKETS.get(sp, [])}, **GAME_LABEL) for sp in C.MODEL_WEIGHT}
    plays = [r for r in slate_rows if r["value"]]
    lock = load(os.path.join(LOCKS, f"{today}.json"), {"bets": []})
    locked = {b["key"] for b in lock["bets"] if b.get("src", "model") == "model"}
    cpick = {b["key"]: b["side"] for b in lock["bets"] if b.get("src") == "claude"}
    keep = ("key", "sport", "market", "player", "pid", "team", "opp", "home", "start", "line", "side", "price", "book", "over", "under",
            "open_line", "open_over", "open_under", "proj", "fair_line", "edge", "ev", "p_side", "p_over_model", "p_over_mkt", "mu_min",
            "status", "f", "value", "goalie", "pick", "game_line")
    card_day = ymd(now - timedelta(hours=5))
    lv = load(os.path.join(C.DATA, "live", f"{card_day}.json"), {}) or {}
    for b in bets:
        if b.get("date") == card_day and b.get("clv") is None and (lv.get(b["key"]) or {}).get("clv") is not None:
            b["live_clv"] = lv[b["key"]]["clv"]
    try:
        today_clv = live.series(card_day, bets, load(os.path.join(TRACK, f"{card_day}.json"), {}) or {})
    except Exception:
        traceback.print_exc()
        today_clv = []
    prev = load(OUT, {}) or {}
    old = (prev.get("board") or []) if prev.get("slate") == today else []
    if append:
        newb = {r["key"].split("@")[0] for r in slate_rows}
        src = [r for r in old if r["key"].split("@")[0] not in newb] + slate_rows
    else:
        src = slate_rows if slate_rows else old
    board = [{k: r.get(k) for k in keep} | {"locked": r["key"] in locked, "claude": cpick.get(r["key"])} for r in src]
    data = {"updated": now.isoformat(timespec="minutes"), "slate": today, "scanned_at": state.get("scanned", {}).get(today),
            "rescans": {k.split("|")[1]: v for k, v in state.get("rescans", {}).items() if k.startswith(today)},
            "scan_hours": [C.SCAN_HOUR] + list(C.RESCAN_HOURS),
            "labels": label, "rules": {"edge": C.EDGE_THRESHOLD, "over_extra": C.OVER_EXTRA_EDGE, "min_odds": C.MIN_ODDS, "max_odds": C.MAX_ODDS,
                                       "w": C.MODEL_WEIGHT, "weights": state.get("weights", {}), "nhl_bet": sorted(C.NHL_BET_MARKETS)},
            "budget": [objects_used(state, now), C.OBJECT_BUDGET],
            "games": ginfo if ginfo else (prev.get("games") if prev.get("slate") == today else []),
            "board": board, "card_day": card_day, "today_clv": today_clv,
            "bets": sorted(bets, key=lambda b: (b["date"], b.get("start") or "")), "stats": stats}
    save(OUT, data, compact=True)
    log(f"site: {len(plays)} value plays today, {len(bets)} bets all-time")


def merge_claude(date):
    """Claude's morning picks (docs/notes.json 'picks': board keys + side) become tracked bets at the board's price."""
    n = load(os.path.join(C.DOCS, "notes.json"), {}) or {}
    if n.get("date") != date or not n.get("picks"):
        return 0
    track = load(os.path.join(TRACK, f"{date}.json"), {})
    lpath = os.path.join(LOCKS, f"{date}.json")
    lock = load(lpath, {"date": date, "bets": []})
    have = {(b["key"], b.get("src")) for b in lock["bets"]}
    have_base = {b["key"].split("@")[0] for b in lock["bets"] if b.get("src") == "claude"}
    board = {r["key"]: r for r in (load(OUT, {}) or {}).get("board", [])}
    added = 0
    for p in n["picks"]:
        k, side = p.get("key"), p.get("side")
        t, r = track.get(k), board.get(k)
        if not t or not r or side not in ("over", "under") or (k, "claude") in have or k.split("@")[0] in have_base:
            continue
        have_base.add(k.split("@")[0])
        price = t["over"] if side == "over" else t["under"]
        if price is None:
            continue
        be = am_to_prob(price)
        pm_ = r["p_over_model"] if side == "over" else 1 - r["p_over_model"]
        lock["bets"].append({"key": k, "src": "claude", "sport": t["sport"], "date": date, "game": t["game"], "sgo_id": t["sgo_id"],
                             "sgo_player": t["sgo_player"], "player": t["player"], "pid": t.get("pid"), "team": t.get("team"), "opp": t.get("opp"),
                             "start": t.get("start"), "market": t["market"], "side": side, "line": t["line"], "price": price,
                             "book": r.get("book"), "p": p.get("p") if isinstance(p.get("p"), (int, float)) and 0 < p.get("p") < 1 else None, "edge": round((t.get("p_over", r["p_over_model"]) if side == "over" else 1 - t.get("p_over", r["p_over_model"])) - be, 4),
                             "p_side": round(pm_, 4), "ladder": t.get("ladder"), "units": C.UNIT, "why": p.get("why"),
                             "pick": pick_text(dict(r, side=side, line=t["line"])) if (r.get("game_line") or t.get("sgo_player") == "GAME") else None,
                             "at": n.get("written_at")})
        added += 1
    if added:
        save(lpath, lock)
    return added


def main():
    now = now_et()
    today = ymd(now)
    force = "--force" in sys.argv
    state = load(STATE, {})
    if "--live" in sys.argv:                             # 15-minute loop: +Dawgz lock/grade, +All, Cukey_ win alerts
        try:                                             # (+ClaudEV retired Dec 27: no props grading, SGO pricing or props page)
            if now.hour >= dawgz.LOCK_HOUR:
                dawgz.lock(today, now)              # both rules lock once, at 8 AM
            dawgz.refresh(now)
            try:                                        # +Bands: own card, same 8 AM lock
                if now.hour >= dawgz.LOCK_HOUR:
                    bands.lock(today, now)
                dawgz.refresh(now, "bands")
            except Exception as e:
                print("bands failed:", e)
            allmodels.build(now)                     # +All tab
        except Exception:
            traceback.print_exc()
        try:                                      # NFL coaching rankings: refresh when a new game is final
            from . import coaching
            coaching.run(now)
        except Exception as e:
            print('coaching failed:', e)
        try:                                         # +Unders: NBA prop unders (SGO scans 10:30 / 12:30 / 3 PM)
            from . import unders
            log("unders:", unders.run(now))
        except Exception:
            traceback.print_exc()
        try:
            all_alerts.run(now)                      # ntfy: one +All alert for every newly locked play (any model)
        except Exception:
            traceback.print_exc()
        try:
            cukey_wins.run(now)                      # ntfy: Cukey_ plays that win (no alerts for losses)
        except Exception:
            traceback.print_exc()
        log("live: +Dawgz / +All refreshed")
        return
    if "--lines" in sys.argv:                            # add the other sports' game lines to today's board
        seen = set()
        for pth in sorted(glob.glob(os.path.join(TRACK, "*.json")))[-4:]:
            seen |= set(load(pth, {}) or {})
        rows = lines.scan(state, now, today, seen)
        lock_and_track(today, rows, now)
        write_site(state, now, today, rows, [], append=True)
        return
    if "--dawgz" in sys.argv:                            # +Dawgz: lock at 8 AM ET (once a day), then grades / CLV
        d_ = sys.argv[sys.argv.index("--dawgz") + 1] if len(sys.argv) > sys.argv.index("--dawgz") + 1 and sys.argv[sys.argv.index("--dawgz") + 1][:2] == "20" else None
        if d_ or now.hour >= dawgz.LOCK_HOUR:
            dawgz.lock(d_ or today, now)
        dawgz.refresh(now)
        return
    if "--elo" in sys.argv:
        elo.export(now)
        return
    if "--nfl" in sys.argv:                              # NFL logs backfill + a look at the next NFL props (diagnostic)
        logs = update_nfl(now)
        from collections import Counter
        print("players", len({r["id"] for r in logs["rows"]}), "rows", len(logs["rows"]), "sample", logs["rows"][-1] if logs["rows"] else None)
        try:
            a_ = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            b_ = (now + timedelta(days=3, hours=20)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            evs = sgo_fetch(state, now, "nfl", "probe", startsAfter=a_, startsBefore=b_)
            c = Counter(o.get("statID") for e in evs for o in (e.get("odds") or {}).values()
                        if o.get("betTypeID") == "ou" and o.get("statEntityID") not in ("home", "away", "all"))
            print("player ou statIDs", c.most_common(25))
            for e in evs:
                se = sgo.summarize_event(e, "nfl")
                print(se["away_name"], "@", se["home_name"], se["starts"], "spread", se["spread"], "total", se["total"], "props", len(se["props"]))
            save(STATE, state)
            for d_ in sorted({to_et(e["status"]["startsAt"]).strftime("%Y-%m-%d") for e in evs if (e.get("status") or {}).get("startsAt")}):
                r_, gi = scan_nfl(state, now, d_, logs)
                print(d_, "priced", len(r_), "value", sum(x["value"] for x in r_), Counter(x["market"] for x in r_))
                for x in r_[:6]:
                    print("  ", x["player"], x["market"], x["line"], x["side"], "proj", x["proj"], "model", x["p_over_model"], "mkt", x["p_over_mkt"], "edge", x["edge"])
        except Exception:
            traceback.print_exc()
        save(STATE, state)
        return
    if "--rescan" in sys.argv:                           # 11 AM / 5 PM: re-price today's games not yet started
        slot = max((h for h in C.RESCAN_HOURS if now.hour >= h), default=None)
        done = state.setdefault("rescans", {})
        if slot is None or (f"{today}|{slot}" in done and not force) or state.get("scanned", {}).get(today) is None or not C.SGO_API_KEY:
            log("rescan: nothing to do"); return
        done[f"{today}|{slot}"] = now.isoformat(timespec="minutes")
        nba_gl = load(NBA_LOGS, {"rows": [], "games": []})
        nhl_logs = load(NHL_LOGS, {"sk": [], "gl": [], "games": []})
        nfl_logs = load(NFL_LOGS, {"rows": [], "games": [], "scores": {}})
        rows = []
        for sport, fn, data in (("nba", scan_nba, nba_gl), ("nhl", scan_nhl, nhl_logs), ("nfl", scan_nfl, nfl_logs)):
            try:
                rows += fn(state, now, today, data)[0]
            except Exception:
                traceback.print_exc()
        seen = set()
        for pth in sorted(glob.glob(os.path.join(TRACK, "*.json")))[-4:]:
            if os.path.basename(pth)[:-5] < today:
                seen |= set(load(pth, {}) or {})
        try:
            rows += lines.scan(state, now, today, seen)
        except Exception:
            traceback.print_exc()
        track = load(os.path.join(TRACK, f"{today}.json"), {}) or {}
        for r in rows:                                   # a changed line or price is a new bet: its own key and tracked price
            t = track.get(r["key"])
            if t and (t.get("line"), t.get("over"), t.get("under")) != (r["line"], r.get("over"), r.get("under")):
                r["key"] = f"{r['key']}@{slot}"
        lock_and_track(today, rows, now)
        save(STATE, state)
        write_site(state, now, today, rows, [], append=True)
        log(f"rescan {slot}: {len(rows)} rows, {sum(r['value'] for r in rows)} value")
        return
    if "--claude" in sys.argv:                           # always rewrite the page, so removed picks drop off too
        merge_claude(today)
        write_site(state, now, today, [], [])
        return
    nba_gl = update_nba(now)
    nhl_logs = update_nhl(now)
    try:
        elo.export(now)                                  # daily Elo tab
    except Exception:
        traceback.print_exc()
    try:
        nfl_logs = update_nfl(now)
    except Exception:
        traceback.print_exc()
        nfl_logs = load(NFL_LOGS, {"rows": [], "games": [], "scores": {}})
    try:
        settle(state, now, nba_gl, nhl_logs, nfl_logs)
    except Exception:
        traceback.print_exc()
    state["weights"] = weights_from(model_stats())
    rows, ginfo = [], []
    if (now.hour >= C.SCAN_HOUR and state.get("scanned", {}).get(today) is None) or force:
        if not C.SGO_API_KEY:
            log("SGO_API_KEY missing: add it as a repo secret")
        else:
            for sport, fn, data in (("nba", scan_nba, nba_gl), ("nhl", scan_nhl, nhl_logs), ("nfl", scan_nfl, nfl_logs)):
                try:
                    r, gi = fn(state, now, today, data)
                    rows += r; ginfo += gi
                except Exception:
                    traceback.print_exc()
        seen = set()
        for pth in sorted(glob.glob(os.path.join(TRACK, "*.json")))[-4:]:
            seen |= set(load(pth, {}) or {})
        try:
            rows += lines.scan(state, now, today, seen)
        except Exception:
            traceback.print_exc()
        if rows:
            lock_and_track(today, rows, now)
            state.setdefault("scanned", {})[today] = now.isoformat(timespec="minutes")
    save(STATE, state)
    write_site(state, now, today, rows, ginfo)
    for d in (ymd(now - timedelta(days=1)), today):
        try:
            if merge_claude(d):
                log(f"Claude picks merged for {d}")
                write_site(state, now, today, [], [])
        except Exception:
            traceback.print_exc()


if __name__ == "__main__":
    main()
