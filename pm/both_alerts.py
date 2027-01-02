"""The only phone alert (ntfy) from any of Mike's betting sites: Bet Slip's +Cukey tab (the plays on Cukey_: early.json ->
bets, 3u and up) locked a play ("+Cukey Play Locked") or one of them won ("Play Won"), or its +VIP tab
(early.json -> both) locked one ("⭐ +VIP Play Locked ⭐"). A play that's +VIP only ever
alerts as +VIP, with the stars and its VIP size, for the lock and the win; the +Cukey copy stays quiet (Mike, Jan 1). Body = the plays, one per line.
Tapping a win opens the Posts tab, where its winner post is ready to copy. Losses and pushes never alert.
Lives here because this repo has the NTFY_TOPIC secret. Watches bet-slip's docs/early.json about twice a minute.
Each lock and each win alerts once (data/both_alerted.json); started games, locks over 3 hours old and wins graded over 12 hours
ago never do. Also sends the VIP purchases Whop reports: the Cloudflare Worker at SALES saves them, this picks them up and clears each one once
ntfy has taken it (Mike, Dec 30). They are never logged or saved here."""
import base64
import hashlib
import hmac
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
SALES = "https://sales.cukey.workers.dev"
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


def gid(b):
    return b["key"].split("|", 1)[1]                  # sport|game|market: the same for a play's +Cukey and +VIP copies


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


def post(msg):
    msg = {"topic": os.environ["NTFY_TOPIC"].strip(), **msg}
    urllib.request.urlopen(urllib.request.Request("https://ntfy.sh/", data=json.dumps(msg).encode(), method="POST",
                                                  headers={"Content-Type": "application/json"}), timeout=15)


def ask(path, body=""):
    ts = str(int(time.time()))
    sign = hmac.new(os.environ["NTFY_TOPIC"].strip().encode(), f"{path}.{ts}.{body}".encode(), hashlib.sha256).digest()
    req = urllib.request.Request(SALES + path, data=body.encode(), method="POST", headers={
        "x-time": ts, "x-sign": base64.b64encode(sign).decode(), "Content-Type": "application/json", "User-Agent": "cukey-alerts"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()


def sales(sent):
    for s in json.loads(ask("/queue")):
        if s["id"] not in sent:                      # sent already, only the clearing failed
            post({"title": s["title"], "message": s["message"], "click": "https://whop.com/dashboard", "priority": 4})
            sent.add(s["id"])
        ask("/done", json.dumps({"id": s["id"]}))
        sent.discard(s["id"])


def send(bets, win=False, tab="+Cukey"):
    star = "⭐" if tab == "+VIP" else ""              # +VIP (VIP) locks stand out (Mike, Dec 30)
    title = (tab + " " if tab == "+VIP" or not win else "") + ("Play" if len(bets) == 1 else "Plays") + (" Won ✅" if win else " Locked")
    post({"title": f"{star} {title} {star}".strip(),
           "message": "\n".join(map(text, bets)), "click": PAGE + ("#posts" if win else ""), "priority": 4})


def loop(minutes):
    if not os.environ.get("NTFY_TOPIC", "").strip():
        sys.exit("NTFY_TOPIC isn't set")
    end, seen = time.time() + minutes * 60, set(load(SEEN, []) or [])
    sold, said = set(), None
    while time.time() < end:
        try:
            sales(sold)
            err = "ok"
        except Exception as e:
            err = str(e)
        if err != said:
            print("purchases:", err, flush=True)
            said = err
        try:
            with urllib.request.urlopen(f"{SRC}?t={int(time.time())}", timeout=30) as r:
                X = json.load(r)
            bets, clv = X.get("bets") or [], (X.get("both") or {}).get("bets") or []
            sent = 0
            now = datetime.now(ET)
            vip = {gid(b) for b in clv if b.get("result") != "void"}
            told = {k[4:].split("|", 1)[1] for k in seen if k.startswith("win|")}              # wins already sent, under either name
            free = [b for b in bets if gid(b) not in vip]
            for new, win, tab in ((due(free, seen, now), False, "+Cukey"), (due(clv, seen, now), False, "+VIP"), (won(free, seen, now), True, "+Cukey"),
                                  ([b for b in won(clv, seen, now) if gid(b) not in told], True, "+VIP")):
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
