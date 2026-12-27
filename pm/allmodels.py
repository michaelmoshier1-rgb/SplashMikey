"""+All: one bet log combining +Dawgz (8 AM card), +Median (+200 dogs, now inside +Dawgz), Cukey's NHL totals model
and ATS Tally (NBA spreads). Read-only: it copies each model's bets into one list; nothing is placed or changed."""
import json
import os
from datetime import timedelta

import requests

from . import config as C, lines
from .util import am_to_prob

OUT = os.path.join(C.DOCS, "all.json")
SERIES = os.path.join(C.DATA, "all_clv.json")
ATS = "https://raw.githubusercontent.com/michaelmoshier1-rgb/ats-tally/main/docs/nba.json"
MODELS = ["Dawgz", "Median", "NHL Totals", "ATS Tally"]


def _load(p, d):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return d


def _res(r):
    return r if r in ("win", "loss", "push") else None


def dawgz_bets():
    out = []
    for b in _load(os.path.join(C.DOCS, "dawgz.json"), {}).get("bets", []):
        b = dict(b)
        b["mname"] = "Median" if b.get("rule") == "median" else "Dawgz"
        out.append(b)
    return out


def nhl_totals():
    cd = lines._get("docs/data.json")
    if not cd or not cd.get("bets"):
        return None                                 # Cukey unreachable (or empty) this run: caller keeps last copy
    out = []
    for b in cd.get("bets") or []:
        if b.get("sport") != "nhl" or b.get("mkt") != "total" or b.get("result") == "void":
            continue
        out.append({"key": "cukey|" + b["key"], "date": b["date"], "sport": "nhl", "game": b.get("gid"), "start": b["start"],
                    "player": f"{b['away']} @ {b['home']}", "market": "total", "side": b["side"], "line": b["line"], "price": b["price"],
                    "team": b["home"], "opp": b["away"], "logos": [u for u in (b.get("away_logo"), b.get("home_logo")) if u],
                    "tv": b.get("tv"), "res": _res(b.get("result")), "profit": b.get("profit"),
                    "clv": b.get("clv") if b.get("close_final") else None, "live_clv": b.get("live_clv"),
                    "at": b.get("locked_at"), "backfill": bool(b.get("backfilled")), "mname": "NHL Totals"})
    return out


def ats_bets():
    try:
        d = requests.get(ATS, timeout=20).json()
    except Exception:
        return None
    out = []
    for b in d.get("bets") or []:
        home = b["side"] == "home"
        team = b["home"] if home else b["away"]
        out.append({"key": "ats|" + str(b["gid"]), "date": b["date"], "sport": "nba", "game": b["gid"], "start": b["start"],
                    "player": f"{b['away']['abbr']} @ {b['home']['abbr']}", "market": "spread", "side": "over" if home else "under",
                    "line": -b["hline"], "price": b["price"], "team": b["home"]["abbr"], "opp": b["away"]["abbr"],
                    "logos": [team.get("logo")] if team.get("logo") else [], "tv": b.get("tv"), "res": _res(b.get("result")),
                    "profit": b.get("units"), "clv": None, "live_clv": None, "at": b.get("locked_at"),
                    "backfill": bool(b.get("backfilled")), "mname": "ATS Tally"})
    return out


def build(now):
    old = _load(OUT, {}).get("bets", [])
    ats = ats_bets()
    if ats is None:                                 # ATS Tally unreachable this run: keep its last copy
        ats = [b for b in old if b.get("mname") == "ATS Tally"]
    nhl = nhl_totals()
    if nhl is None:                                 # Cukey fetch failed: keep last NHL Totals copy instead of dropping them
        nhl = [b for b in old if b.get("mname") == "NHL Totals"]
    bets = dawgz_bets() + nhl + ats
    bets.sort(key=lambda b: (b["date"], b.get("start") or ""))
    card_day = (now - timedelta(hours=5)).strftime("%Y-%m-%d")
    today = [b for b in bets if b["date"] == card_day]
    vals = [(b.get("clv") if b.get("clv") is not None else b.get("live_clv"), b) for b in today]
    vals = [(v, b) for v, b in vals if v is not None]
    hist = _load(SERIES, {})
    if vals:
        avg = sum(v for v, _ in vals) / len(vals)
        exp = sum((v + am_to_prob(b["price"])) * ((b["price"] / 100) if b["price"] > 0 else (100 / -b["price"])) - (1 - v - am_to_prob(b["price"]))
                  for v, b in vals)
        hist.setdefault(card_day, []).append([now.isoformat(timespec="minutes"), round(avg, 4), round(exp, 3), len(vals)])
        hist = {k: v for k, v in hist.items() if k >= (now - timedelta(days=3)).strftime("%Y-%m-%d")}
        with open(SERIES, "w") as f:
            json.dump(hist, f, separators=(",", ":"))
    data = {"updated": now.isoformat(timespec="minutes"), "slate": card_day, "card_day": card_day, "scan_hours": [8],
            "labels": {}, "board": [], "today_clv": hist.get(card_day, []), "bets": bets, "stats": {}, "model": "all", "models": MODELS}
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"all: {len(bets)} bets", {m: sum(b['mname'] == m for b in bets) for m in MODELS})
