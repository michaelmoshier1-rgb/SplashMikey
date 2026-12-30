"""The only phone alert (ntfy) from any of Mike's betting sites: Bet Slip's +Cukey tab (the plays on Cukey_: early.json ->
bets, 3u and up) locked a play ("+Cukey Play Locked") or one of them won ("Play Won"), or its +CLV tab
(early.json -> both) locked one ("+CLV Play Locked"). +CLV wins don't alert on their own (Mike, Dec 29). Body = the plays, one per line.
Tapping a win opens the Posts tab, where its winner post is ready to copy. Losses and pushes never alert.
Lives here because this repo has the NTFY_TOPIC secret. Watches bet-slip's docs/early.json about twice a minute.
Each lock and each win alerts once (data/both_alerted.json); started games, locks over 3 hours old and wins graded over 12 hours
ago never do."""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime

from .util import ET, load, save

SRC = "https://raw.githubusercontent.com/michaelmoshier1-rgb/bet-slip/main/docs/early.json"
PAGE = "https://michaelmoshier1-rgb.github.io/bet-slip/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEEN = os.path.join(ROOT, "data", "both_alerted.json")


def text(b):
    if b["mkt"] == "total":
        what = f"{b['away']}/{b['home']} {'o' if b['side'] == 'over' else 'u'}{b['line']:g}"
    else:
        n = b["line"] if b["side"] == "home" else -b["line"]
        what = f"{b[b['side']]} {'PK' if n == 0 else f'{n:+g}'}"
    end = f"{b['profit']:+.1f}u" if b.get("result") == "win" else f"{b['units']:g}u"          # won: the units it paid
    return f"{b['sport'].upper()} · {what} ({b['price']:+.0f}) · {end}"


def due(bets, seen, now):
    out = []
    for b in bets:
        if b["key"] in seen or b.get("result") != "pending":
            continue
        age = (now - datetime.fromisoformat(b["locked_at"])).total_seconds()
        if datetime.fromisoformat(b["start"]) > now and age < 3 * 3600:
            out.append(b)
    return sorted(out, key=lambda b: b["start"])


def won(bets, seen, now):
    return sorted([b for b in bets if b.get("result") == "win" and "win|" + b["key"] not in seen and b.get("graded_at")
                   and (now - datetime.fromisoformat(b["graded_at"])).total_seconds() < 12 * 3600], key=lambda b: b["start"])


def send(bets, win=False, tab="+Cukey"):
    msg = {"topic": os.environ["NTFY_TOPIC"].strip(), "title": ("" if win else tab + " ") + ("Play" if len(bets) == 1 else "Plays") + (" Won ✅" if win else " Locked"),
           "message": "\n".join(map(text, bets)), "click": PAGE + ("#posts" if win else ""), "priority": 4}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode(), method="POST",
                                                  headers={"Content-Type": "application/json"}), timeout=15)


def loop(minutes):
    if not os.environ.get("NTFY_TOPIC", "").strip():
        sys.exit("NTFY_TOPIC isn't set")
    end, seen = time.time() + minutes * 60, set(load(SEEN, []) or [])
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{SRC}?t={int(time.time())}", timeout=30) as r:
                X = json.load(r)
            bets, clv = X.get("bets") or [], (X.get("both") or {}).get("bets") or []
            sent = 0
            now = datetime.now(ET)
            for new, win, tab in ((due(bets, seen, now), False, "+Cukey"), (due(clv, seen, now), False, "+CLV"), (won(bets, seen, now), True, "")):
                if new:
                    send(new, win, tab)
                    seen |= {("win|" if win else "") + b["key"] for b in new}
                    sent += len(new)
                    print("won:" if win else tab + " locked:", len(new), flush=True)
            if sent:
                save(SEEN, sorted(seen))
                subprocess.run('git add data/both_alerted.json && git commit -qm "Alerts sent" && for i in 1 2 3; do '
                               'git pull -q --rebase -X theirs && git push -q && break; sleep 5; done', shell=True, cwd=ROOT, timeout=180)
        except Exception as e:
            print("alerts:", e, flush=True)
        time.sleep(30)


if __name__ == "__main__":
    loop(float(sys.argv[1]))
