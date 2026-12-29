"""Phone alert (ntfy) when Bet Slip's +Early model locks a bet. Only +Early: Bet Slip's original model stays silent.
Lives here because this repo has the NTFY_TOPIC secret. Watches bet-slip's docs/early.json about twice a minute.
Each bet alerts once (data/early_alerted.json); replayed bets, started games and locks over an hour old never do."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

from .util import ET, am_to_prob, load, save

SRC = "https://raw.githubusercontent.com/michaelmoshier1-rgb/bet-slip/main/docs/early.json"
PAGE = "https://michaelmoshier1-rgb.github.io/bet-slip/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEN = os.path.join(ROOT, "data", "early_alerted.json")


def text(b):
    if b["mkt"] == "total":
        what = f"{b['away']}/{b['home']} {'o' if b['side'] == 'over' else 'u'}{b['line']:g}"
    else:
        n = b["line"] if b["side"] == "home" else -b["line"]
        what = f"{b[b['side']]} {'PK' if n == 0 else f'{n:+g}'}"
    q = am_to_prob(b["price"]) + b["edge"]
    worst = round(-100 * q / (1 - q)) if q >= 0.5 else round(100 * (1 - q) / q)
    return f"{b['sport'].upper()} · {what} ({b['price']:+.0f}) · {b.get('units', 1):g}u · min {worst:+d}"


def due(bets, seen, now):
    out = []
    for b in bets:
        if b["key"] in seen or b.get("replay") or b.get("result") != "pending":
            continue
        age = (now - datetime.fromisoformat(b["locked_at"])).total_seconds()
        if datetime.fromisoformat(b["start"]) > now and age < 3600:
            out.append(b)
    return sorted(out, key=lambda b: b["start"])


def send(bets):
    msg = {"topic": os.environ["NTFY_TOPIC"].strip(), "title": f"+Early: {'Play' if len(bets) == 1 else 'Plays'} Locked",
           "message": "\n".join(map(text, bets)), "click": PAGE, "priority": 4}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode(), method="POST",
                                                  headers={"Content-Type": "application/json"}), timeout=15)


def loop(minutes):
    if not os.environ.get("NTFY_TOPIC", "").strip():
        sys.exit("NTFY_TOPIC isn't set")
    end, seen = time.time() + minutes * 60, set(load(SEEN, []) or [])
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{SRC}?t={int(time.time())}", timeout=30) as r:
                new = due(json.load(r)["bets"], seen, datetime.now(ET))
            if new:
                send(new)
                seen |= {b["key"] for b in new}
                print("alert:", len(new), flush=True)
                save(SEEN, sorted(seen))
                subprocess.run('git add data/early_alerted.json && git commit -qm "+Early alerts sent" && for i in 1 2 3; do '
                               'git pull -q --rebase -X theirs && git push -q && break; sleep 5; done', shell=True, cwd=ROOT, timeout=180)
        except Exception as e:
            print("early alerts:", e, flush=True)
        time.sleep(30)


if __name__ == "__main__":
    loop(float(sys.argv[1]))
