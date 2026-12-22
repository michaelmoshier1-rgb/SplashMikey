"""Price props against simulated draws, blended with the market. Shared by NBA and NHL."""
import numpy as np

from . import config as C
from .util import am_to_dec, am_to_prob, devig, inv_logit, logit

LADDER = [-3, -2, -1.5, -1, -0.5, 0, 0.5, 1, 1.5, 2, 3]


def line_probs(x, line):
    over = float((x > line).mean())
    under = float((x < line).mean())
    return over, under, max(0.0, 1 - over - under)


def fair_line(x):
    med = float(np.median(x))
    cands = [np.floor(med) - 0.5 + i for i in range(0, 3)]
    return float(min(cands, key=lambda L: abs((x > L).mean() - 0.5)))


def market_q(pr, line):
    """De-vigged market chance of the over at this line: cross-book fair price if at the same line, else FanDuel's two prices."""
    if pr.get("fair_over") and pr.get("fair_under") and pr.get("fair_line") == line:
        return devig(am_to_prob(pr["fair_over"]), am_to_prob(pr["fair_under"]))[0]
    if pr.get("over") is not None and pr.get("under") is not None:
        return devig(am_to_prob(pr["over"]), am_to_prob(pr["under"]))[0]
    return None


def price(sport, items, weights):
    """items: [{key, pr (prop), x (draws for this market), base (dict of extra fields)}]. Returns priced rows."""
    pend = []
    for it in items:
        pr, x, line = it["pr"], it["x"], it["pr"]["line"]
        po, pu, push = line_probs(x, line)
        if po + pu <= 0:
            continue
        q = market_q(pr, line)
        if not q:
            continue
        it.update(raw=min(max(po / (po + pu), 0.005), 0.995), q=min(max(q, 0.005), 0.995), push=push)
        pend.append(it)
    gaps = {}
    for it in pend:
        gaps.setdefault(it["pr"]["market"], []).append(logit(it["raw"]) - logit(it["q"]))
    game_mk = {it["pr"]["market"] for it in pend if it["base"].get("game_line")}
    bias = {m: (sorted(v)[len(v) // 2] if len(v) >= (6 if m in game_mk else C.BIAS_MIN_PROPS) else 0.0) for m, v in gaps.items()}
    rows = []
    for it in pend:
        pr, x, line, q = it["pr"], it["x"], it["pr"]["line"], it["q"]
        mk = pr["market"]
        wm = weights.get(mk, C.MODEL_WEIGHT[sport])
        adj = inv_logit(logit(it["raw"]) - bias.get(mk, 0.0))
        blend = inv_logit(wm * logit(adj) + (1 - wm) * logit(q))
        sides = []
        for side, pz, pw in (("over", pr.get("over"), blend), ("under", pr.get("under"), 1 - blend)):
            if pz is None:
                continue
            be = am_to_prob(pz)
            sides.append({"side": side, "price": pz, "p": pw, "edge": pw - be, "ev": pw * (am_to_dec(pz) - 1) - (1 - pw)})
        if not sides:
            continue
        best = max(sides, key=lambda s: s["edge"])
        ladder = {}
        for d in LADDER:
            o, u, _ = line_probs(x, line + d)
            ladder[str(d)] = round(o / (o + u), 4) if (o + u) > 0 else None
        ok_mkt = it["base"].get("game_line") or sport != "nhl" or mk in C.NHL_BET_MARKETS
        rows.append(dict(it["base"], sport=sport, market=mk, book=pr["book"], line=line, over=pr.get("over"), under=pr.get("under"),
                         open_line=pr.get("open_line"), open_over=pr.get("open_over"), open_under=pr.get("open_under"),
                         sgo_player=pr["sgo_player"], proj=round(float(np.mean(x)), 2), fair_line=fair_line(x),
                         p_over=round(blend, 4), p_over_model=round(adj, 4), p_over_raw=round(it["raw"], 4), p_over_mkt=round(q, 4),
                         bias=round(bias.get(mk, 0.0), 3), w_model=wm, push=round(it["push"], 3),
                         side=best["side"], price=best["price"], edge=round(best["edge"], 4), ev=round(best["ev"], 4), p_side=round(best["p"], 4),
                         value=bool(ok_mkt and best["edge"] >= C.edge_needed("under" if it["base"].get("game_line") and mk != "total" else best["side"]) and C.MIN_ODDS <= best["price"] <= C.MAX_ODDS),
                         ladder=ladder))
    rows.sort(key=lambda r: -r["edge"])
    return rows
