"""+Unders backfill (one-off, Dec 28): the plays the rules would have locked
  - Dec 21-27, from the stored SGO history (data/props_hist/nba.json)
  - today's morning scans (10:30 / 12:30) that didn't run, from today's events' opening lines (one SGO fetch)
Price = SGO's consensus opening line/price (what a morning scan would roughly have seen), flagged backfill: true.
Graded by the normal +Unders grading (ESPN box scores)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from . import config as C, sgo, unders as U
from .props_hist import props as hist_props
from .run import update_nba
from .util import ET, load, now_et, save, to_et


def _add(bets, ev_id, start, home, away, props, idx, src, now):
    day = to_et(start).strftime("%Y-%m-%d")
    cands = {}
    for p in props:
        m = p["market"]
        if m not in U.COMP or p.get("open_line") is None or p.get("open_under") is None or p["open_under"] < U.MIN_PRICE:
            continue
        f = U._form(idx.get(U.nk(p["name"])) or [], day, m)
        q = U._qualifies(m, p["open_line"], f)
        if not q:
            continue
        k = f"nba|{ev_id}|{p['sgo_player']}"
        if k in bets:
            continue
        if k not in cands or q[1] > cands[k][1]:
            cands[k] = (p, q[1], q[0], f)
    for k, (p, gap, rule, f) in cands.items():
        m = p["market"]
        bets[k] = dict(key=k, sport="nba", event=ev_id, start=start, date=day, player=p["name"], team=f.get("team"),
                       game=f"{away} @ {home}", market=m, pick=f"{p['name']} U {p['open_line']:g} {U.LABEL[m]}",
                       line=p["open_line"], price=p["open_under"], book="consensus open", rule=rule, avg=round(f["avg"], 2),
                       mpg=round(f["mpg"], 1), gap=round(gap, 3), gp=f["gp"], locked_at=f"{day}T10:30-05:00", units=1.0,
                       res=None, profit=None, actual=None, close_line=p.get("close_line"), close_under=p.get("close_under"),
                       clv=None, clv_pts=(round(p["open_line"] - p["close_line"], 2) if p.get("close_line") is not None else None),
                       clv_tried=p.get("close_line") is not None, backfill=True, price_src=src)
    return len(cands)


def main():
    now = now_et()
    update_nba(now)                                     # box scores through yesterday
    idx = U._index(load(U.NBA_LOGS, {"rows": []}))
    bets, state = load(U.P_BETS, {}), load(U.P_STATE, {})
    hist = load(os.path.join(C.DATA, "props_hist", "nba.json"), {})
    n_week = 0
    for ev_id, ev in hist.items():
        d = to_et(ev["starts"]).strftime("%Y-%m-%d") if ev.get("starts") else ""
        if "2026-12-21" <= d <= "2026-12-27":
            n_week += _add(bets, ev_id, ev["starts"], ev.get("home"), ev.get("away"), ev["props"], idx, "consensus open (backfill)", now)
    n_today = 0
    if C.SGO_API_KEY:
        today = now.strftime("%Y-%m-%d")
        a_ = datetime.strptime(today, "%Y-%m-%d").replace(hour=6, tzinfo=ET).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        b_ = (datetime.strptime(today, "%Y-%m-%d").replace(tzinfo=ET) + timedelta(days=1, hours=5)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        evs, used = sgo.fetch_events("NBA", startsAfter=a_, startsBefore=b_)
        state["objects"] = state.get("objects", 0) + used
        for ev in evs:
            st = ev.get("status") or {}
            teams = ev.get("teams") or {}
            n_today += _add(bets, ev.get("eventID"), st.get("startsAt"), ((teams.get("home") or {}).get("names") or {}).get("short"),
                            ((teams.get("away") or {}).get("names") or {}).get("short"), hist_props(ev, "nba"), idx,
                            "consensus open (morning scan backfill)", now)
    U.grade(now, state, bets)
    save(U.P_BETS, bets)
    save(U.P_STATE, state)
    U.export(now, bets, state)
    print(f"backfill: week {n_week}, today morning {n_today}, total bets {len(bets)}")


if __name__ == "__main__":
    main()
