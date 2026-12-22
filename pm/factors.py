"""What the page shows under each play: recent form, hit rates, role, matchup, game context, line move.
Everything here is display / sanity context. The bet decision itself is the blended model edge."""
import numpy as np

from . import config as C

NBA_KEY = {"pts": "pts", "reb": "reb", "ast": "ast", "fg3m": "fg3m", "blk": "blk", "stl": "stl", "tov": "tov"}


def series(sport, model, pid, market, goalie=False):
    """[(date, value, minutes, opp)] most recent first."""
    if sport == "nba":
        rows = model.by_player.get(pid) or []
        comps = C.MARKET_BY_KEY["nba"][market][3]
        return [(r["d"], sum(r[c] for c in comps), r["min"], r["o"]) for r in rows]
    if sport == "nfl":
        rows = model.by_player.get(pid) or []
        comps = C.MARKET_BY_KEY["nfl"][market][3]
        return [(r["d"], sum(r[c] for c in comps), r["att"] + r["ra"] + r["tgt"], r["o"]) for r in rows]
    if goalie:
        rows = [r for r in (model.by_g.get(pid) or []) if r["toi"] >= 40]
        return [(r["d"], r["sv"], r["toi"], r["o"]) for r in rows]
    rows = model.by_p.get(pid) or []
    comps = C.MARKET_BY_KEY["nhl"][market][3]
    key = {"sog": "sog", "g": "gl", "a": "a", "blk": "blk"}
    return [(r["d"], sum(r[key[c]] for c in comps), r["toi"], r["o"]) for r in rows]


def rank(vals, team, high_is_easy=True):
    """1 = easiest matchup for the stat."""
    order = sorted(vals, key=lambda t: -vals[t] if high_is_easy else vals[t])
    return order.index(team) + 1 if team in order else None


def build(row, s, ctx):
    """row: priced row. s: series. ctx: {opp_rank, n_teams, spread, total, b2b, new_out, opp_goalie, ...}."""
    line, side = row["line"], row["side"]
    hit = (lambda v: v > line) if side == "over" else (lambda v: v < line)
    vals = [v for _, v, _, _ in s]
    f = {}
    if vals:
        f["season_avg"] = round(float(np.mean(vals)), 1)
        f["l5_avg"] = round(float(np.mean(vals[:5])), 1)
        f["l10_avg"] = round(float(np.mean(vals[:10])), 1)
        f["l10_hit"] = [sum(hit(v) for v in vals[:10]), min(10, len(vals))]
        f["season_hit"] = [sum(hit(v) for v in vals), len(vals)]
        f["last10"] = vals[:10][::-1]                       # oldest -> newest, for the sparkline
        p = f["season_hit"][0] / len(vals)
        k = 0
        for v in vals:
            if hit(v):
                break
            k += 1
        f["drought"] = [k, round(1 / p, 1) if p > 0 else None]   # games since it last cashed vs usual gap
        mins = [m for _, _, m, _ in s]
        f["min_l5"] = round(float(np.mean(mins[:5])), 1)
        f["min_season"] = round(float(np.mean(mins)), 1)
        vs = [v for _, v, _, o in s if o == row["opp"]]
        if vs:
            f["vs_opp"] = [round(float(np.mean(vs)), 1), len(vs)]
    f.update({k: v for k, v in ctx.items() if v is not None})
    if row.get("open_line") is not None and row["open_line"] != line:
        f["line_move"] = [row["open_line"], line]
    # signals that agree with the bet's side (shown as "x/5 agree")
    sig = []
    if vals:
        sig.append(("Last 10", f["l10_hit"][0] / max(f["l10_hit"][1], 1) >= 0.55))
        sig.append(("Season", f["season_hit"][0] / len(vals) >= 0.55))
        up = f["min_l5"] >= f["min_season"] * 1.04
        down = f["min_l5"] <= f["min_season"] * 0.96
        sig.append(("Role", up if side == "over" else down if side == "under" else False))
    if ctx.get("opp_rank") and ctx.get("n_teams"):
        easy = ctx["opp_rank"] <= ctx["n_teams"] / 3
        hard = ctx["opp_rank"] > 2 * ctx["n_teams"] / 3
        sig.append(("Matchup", easy if side == "over" else hard))
    if row.get("open_line") is not None:
        moved = (line - row["open_line"]) * (1 if side == "over" else -1)
        sig.append(("Market move", moved > 0))         # since it opened, the line moved the way we're betting
    f["signals"] = [[n, bool(v)] for n, v in sig]
    return f
