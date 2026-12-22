"""SplashMikey Props settings: NBA and NHL player props, scanned once a day at 8 AM ET (FanDuel lines via SGO)."""
import os

# ---- Odds feed (SportsGameOdds, free Amateur tier: FanDuel only, 2,500 event objects per rolling 30 days) ----
SGO_API_KEY = os.environ.get("SGO_API_KEY", "").strip()
SGO_BASE = "https://api.sportsgameodds.com/v2"
BOOK_PRIORITY = ["fanatics", "fanduel"]
OBJECT_BUDGET = 2500
OBJECT_SOFT_CAP = 2200        # above this, the post-game close fetch is skipped (the 8 AM scan always runs)

# ---- Schedule (Eastern) ----
RESCAN_HOURS = (11, 17)       # news rescans (re-price games not yet started); Claude adds plays after each
SCAN_HOUR = 7                 # the daily scan at 7 AM, so Claude's card is done before Mike line-shops at 8
UNIT = 1.0
MODEL_LOCKS = False           # the daily card is Claude's (research + model); model value spots aren't bet on their own

# ---- Betting rules (both sports) ----
# The model never bets alone: its probability is blended with the de-vigged FanDuel market in log-odds,
# after removing the model's typical gap to the market for that prop type on the slate.
MODEL_WEIGHT = {"nba": 0.25, "nhl": 0.30, "nfl": 0.20, "ncaaf": 0.20, "ncaab": 0.30, "epl": 0.20, "atp": 0.25, "wta": 0.25}
EDGE_THRESHOLD = 0.03         # blended win chance minus the price's break-even
OVER_EXTRA_EDGE = 0.01        # overs need 1% more (books shade overs)
MIN_ODDS, MAX_ODDS = -150, 200
BIAS_MIN_PROPS = 12
CALIB_MIN = 300               # tracked props of a type before its measured market agreement replaces MODEL_WEIGHT
W_CLAMP = (0.10, 0.60)
SKIP_GTD = True               # questionable / game-time-decision players are never bet
ONE_PER_PLAYER = True         # only each player's biggest-edge prop
N_SIMS = 10000


def edge_needed(side):
    return EDGE_THRESHOLD + (OVER_EXTRA_EDGE if side == "over" else 0.0)


# ---- NBA ----
NBA_SEASON_START = "2026-10-01"
# key, label, SGO statID, components
NBA_MARKETS = [
    ("pts", "Points", "points", ["pts"]),
    ("reb", "Rebounds", "rebounds", ["reb"]),
    ("ast", "Assists", "assists", ["ast"]),
    ("fg3m", "3-Pointers", "threePointersMade", ["fg3m"]),
    ("pra", "Pts+Reb+Ast", "points+rebounds+assists", ["pts", "reb", "ast"]),
    ("pr", "Pts+Reb", "points+rebounds", ["pts", "reb"]),
    ("pa", "Pts+Ast", "points+assists", ["pts", "ast"]),
    ("ra", "Reb+Ast", "rebounds+assists", ["reb", "ast"]),
    ("blk", "Blocks", "blocks", ["blk"]),
    ("stl", "Steals", "steals", ["stl"]),
]
BASE_STATS = ["pts", "reb", "ast", "fg3m", "blk", "stl", "tov"]
PSEUDO_MIN = {"pts": 250, "reb": 300, "ast": 300, "fg3m": 450, "blk": 650, "stl": 750, "tov": 450}
DEFAULT_PHI = {"pts": 1.9, "reb": 1.35, "ast": 1.4, "fg3m": 1.25, "blk": 1.3, "stl": 1.1, "tov": 1.15}

# ---- NHL ----
NHL_SEASON_START = "2026-10-01"
NHL_PRIOR_SEASON = "20252026"
# key, label, SGO statID, components (from the NHL box score)
NHL_MARKETS = [
    ("sog", "Shots on Goal", "shots_onGoal", ["sog"]),
    ("saves", "Goalie Saves", "goalie_saves", ["saves"]),
    ("pts", "Points", "goals+assists", ["g", "a"]),
    ("goals", "Goals", "points", ["g"]),           # SGO calls hockey goals "points"
    ("ast", "Assists", "assists", ["a"]),
    ("blk", "Blocked Shots", "blocks", ["blk"]),
]
NHL_BET_MARKETS = {"sog", "saves", "pts", "ast", "blk"}   # goals are priced and tracked, not bet (long prices, noisiest)

# ---- NFL ----
NFL_SEASON_START = "2026-09-01"
# key, label, SGO statID, components (from the ESPN box score)
NFL_MARKETS = [
    ("pyd", "Passing Yards", "passing_yards", ["pyd"]),
    ("pcmp", "Completions", "passing_completions", ["cmp"]),
    ("patt", "Pass Attempts", "passing_attempts", ["att"]),
    ("ptd", "Passing TDs", "passing_touchdowns", ["ptd"]),
    ("int", "Interceptions", "passing_interceptions", ["int"]),
    ("ryd", "Rushing Yards", "rushing_yards", ["ryd"]),
    ("ratt", "Rush Attempts", "rushing_attempts", ["ra"]),
    ("recyd", "Receiving Yards", "receiving_yards", ["recyd"]),
    ("rec", "Receptions", "receiving_receptions", ["rec"]),
    ("rry", "Rush+Rec Yards", "rushing+receiving_yards", ["ryd", "recyd"]),
    ("pry", "Pass+Rush Yards", "passing+rushing_yards", ["pyd", "ryd"]),
]

MARKETS = {"nba": NBA_MARKETS, "nhl": NHL_MARKETS, "nfl": NFL_MARKETS}
MARKET_BY_KEY = {sp: {m[0]: m for m in ms} for sp, ms in MARKETS.items()}
STAT_TO_MARKET = {sp: {m[2]: m for m in ms} for sp, ms in MARKETS.items()}

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
DOCS = os.path.join(ROOT, "docs")
