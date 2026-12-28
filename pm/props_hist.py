"""One-off: pull finished NBA/NHL events of this season from SportsGameOdds with each player prop's opening and
closing line/price (Fanatics, else FanDuel), for a props backtest. Saves data/props_hist/<sport>.json.
Run from GitHub Actions only (the SGO key lives in the repo's secrets)."""
import json
import os
import sys
from datetime import datetime, timedelta

from . import config as C, sgo

LEAGUE = {"nba": "NBA", "nhl": "NHL"}


def main(sport, start, end):
    out_p = os.path.join(C.DATA, "props_hist", f"{sport}.json")
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    have = json.load(open(out_p)) if os.path.exists(out_p) else {}
    used_total = 0
    d0 = datetime.fromisoformat(start)
    d1 = datetime.fromisoformat(end)
    while d0 < d1:                                  # one week per request window, to stay under 10 pages
        w1 = min(d0 + timedelta(days=7), d1)
        try:
            evs, used = sgo.fetch_events(LEAGUE[sport], startsAfter=d0.strftime("%Y-%m-%dT00:00:00Z"),
                                         startsBefore=w1.strftime("%Y-%m-%dT00:00:00Z"), finalized="true")
        except sgo.BudgetError as e:
            print("stopped:", e)
            break
        used_total += used
        for ev in evs:
            st = ev.get("status") or {}
            teams = ev.get("teams") or {}
            have[ev.get("eventID")] = {
                "starts": st.get("startsAt"), "home": ((teams.get("home") or {}).get("names") or {}).get("short"),
                "away": ((teams.get("away") or {}).get("names") or {}).get("short"), "props": sgo.parse_props(ev, sport)}
        print(f"{sport} {d0:%Y-%m-%d}..{w1:%Y-%m-%d}: {len(evs)} events (objects so far {used_total})")
        json.dump(have, open(out_p, "w"))
        d0 = w1
    print("total events saved:", len(have), "objects used:", used_total)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
