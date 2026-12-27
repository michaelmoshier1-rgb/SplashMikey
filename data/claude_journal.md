# Claude betting journal

One line per pick: date | key | side | angle | reason. CLV is graded in docs/props.json bets (src "claude").

## 2026-12-22

Record before today: 0 closed Claude bets (first card), so no angle weighting yet.

- 2026-12-22 | nba|CtfUWNjsRE0SVk6UQtWs|JAMISON_BATTLE_1_NBA|pr | over | injury usage bump (with market) | Barnes/Kawhi out; 19.4 P+R L5, line up but still short
- 2026-12-22 | nba|CtfUWNjsRE0SVk6UQtWs|ANTHONY_DAVIS_1_NBA|ra | over | depleted opponent frontcourt | TOR bigs out/questionable; 15.9 R+A L10
- 2026-12-22 | nba|vtdHTXPBtYUbxfVB33Po|NIKOLA_TOPIC_1_NBA|pra | under | model + market move agree | 7.4 PRA avg in ~13 min; line already cut 14.5 to 12.5
- 2026-12-22 | nba|06lY0j7DpfiCuhaR6zCD|SANTI_ALDAMA_1_NBA|pr | under | model + market move agree | 12.5 L10 P+R; line cut 16.5 to 15.5
- 2026-12-22 | nba|vtdHTXPBtYUbxfVB33Po|GAME|ml | over | star-out game line | DET without Cade, Duren, Prince; model 74%
- 2026-12-22 | nhl|8943mi6a5uPKUTrZX7p6|ARTEMI_PANARIN_1_NHL|ast | over | NHL assist model edge + rising total | assist in 7/10, total moved up to 6.5
- 2026-12-22 | nhl|3GfLjiaYRGzcSxMI34ia|NICK_SUZUKI_1_NHL|ast | over | NHL assist model edge + rising total | assist in 7/10, high-juice game over
- 2026-12-22 | nba|CtfUWNjsRE0SVk6UQtWs|GAME|total | under | depleted-roster under (vs move) | Raptors without Barnes/Kawhi/TJD; model 214

Second pass (college game lines added to board at 10:50 ET; NCAAB model fair lines diverge widely from market, so only taken where an outside model agreed):
- 2026-12-22 | ncaab|cukey401906813|GAME|spread | over | two-model consensus (CBB) | SMU -3.5 vs OU: Cukey fair SMU -8.5, RotoWire also on SMU
- 2026-12-22 | ncaab|cukey401911387|GAME|spread | under | two-model consensus (CBB) | Charleston Southern +4.5: Cukey fair 1.5, Dimers model also on CHSO +3.5
- 2026-12-22 | ncaab|cukey401920725|GAME|spread | over | two-model consensus (CBB) | Eastern Washington +5.5 vs WSU: Cukey fair EWU +3.5, Dimers also on EWU
- 2026-12-22 | ncaab|cukey401925635|GAME|total | over | two-model consensus (CBB) | Coppin St @ JMU over 137.5: Cukey fair 142.5, Dimers also over
- 2026-12-22 | ncaab|cukey401920574|GAME|spread | under | two-model consensus (CBB) | Creighton +3.5 @ Xavier: Cukey fair 2.5, RotoWire also on Creighton
- 2026-12-22 | ncaaf|cukey401874411|GAME|total | under | bowl opt-out under | ASU without QB Boley and WRs Harris/Miller; total only moved 49.5 to 48.5 while spread moved 5 pts
- 2026-12-22 | ncaaf|cukey401874410|GAME|total | under | bowl opt-out under | Toledo starting QB Richter out, untested backups; VSiN under 53, board 51.5

## 2026-12-22 revision (2026-12-22T12:46-05:00)
New card rules adopted (see data/card_rules.md). Dropped 11 picks with board edge below the bar; kept Topic U12.5 PRA, OKC ML, SMU -3.5; CHSO +4.5 already live. Added PAC ML -132, SJSU -7.5, UNLV -11.5, SEA -15.5, COLG +14.5, UMBC/GCU U151.5 (model edge 3-8%, lines unchanged since 8 AM). Angle 'two-model consensus' retired.
- Removed CHSO +4.5 (board edge -0.2%, fails rule 1) at Mike's request.

## 2026-12-23

Record before today: 9 Claude picks (all 12-22), 6-3. Closing CLV on the 7 graded college lines averaged -2.4% (only one positive), so the college game-line picks beat the result but not the close. Average p 0.59 vs 67% hit rate on 9 picks: too few to judge calibration. No angle has 30 closed picks, so nothing new retired under rule 8 ("two-model consensus" stays retired). Note: the lock files don't store "angle", so per-angle CLV has to be joined from this journal by key.
Board: NBA only (1373 rows, scan rerun by force at 07:23 ET because the 7 AM scan hadn't landed). Skipped NJIT@WAG (11% ML edge, rule 4) and SA@BKN spread (3.6%, no research reason, NBA spread model trails market Brier).
Dropped against news: Vucevic U18.5 P+R (7.2%, but he starts at C with Banchero/Wagner/Bitadze out), Bona unders (Embiid, LeBron out), Achiuwa unders (Murray out, lines moved up).
- 2026-12-23 | nba|eCOHBUxOB8HEtSGHj81l|BRANDIN_PODZIEMSKI_1_NBA|pra | over | 0.56 | injury usage bump (board edge) | edge 6.2%; Butler/Moody/Porzingis out, Curry/Green/Horford/Melton pending; GS B2B
- 2026-12-23 | nba|LZdQtAbSzjQnvbttNKw4|DEMAR_DEROZAN_1_NBA|pra | over | 0.57 | line below baseline (board edge) | edge 4.7%; 14.7 season / 15.4 L10 vs 10.5
- 2026-12-23 | nba|oPMLiuzHc6v93hXysPz0|ISAIAH_HARTENSTEIN_1_NBA|reb | over | 0.53 | injury usage bump (board edge) | edge 4.0% at +106; 12.0 L10; OKC B2B

## 2026-12-24

Record before today: 12 Claude picks, 7-5 (+ about 1.4u). Closing CLV is only graded on the 7 college game lines from 12-22 (average -2.4%, only one positive). The NBA prop locks carry no clv field yet. Average p was 0.58 against a 58% hit rate, so p looks reasonable but 12 picks is too few to judge. No angle has 30 closed picks, so nothing new is retired under rule 8 ("two-model consensus" stays retired). Lock files still don't store "angle".
Board: the 7 AM scan hadn't run (scanned_at null, empty board), so the force scan was dispatched at 07:23 ET. It returned 53 rows: HOU @ PHI NFL props plus GB @ CHI game lines. No NBA/NHL/NCAA games on Christmas Eve.
No plays. HOU @ PHI skipped under rule 4: Bigsby unders at 17-22% edge are a role error (Saquon out, model still uses his backup usage). The McKee unders (patt 7.9%, pyd/pry ~4.8%, ptd 4.1%) use a projection averaging in relief games (8 and 6 attempts). In his 3 full starts he threw 45, 35 and 34 attempts. His start was announced 12-22 and the opening lines already priced it. GB @ CHI: all edges negative, and Caleb Williams and Jordan Love both play. Lesson: NFL backup-QB/RB role changes break the prop model's per-game averages. Treat 'role'-status rows and QB rows with relief games in their logs as suspect.

## 2026-12-25

Record before today: 12 Claude picks, 7-5 (no 12-24 picks). Closing CLV is still graded only on the 7 college game lines from 12-22 (average -2.4%). Average p 0.58 vs 58% hit rate. No angle has 30 closed picks, so nothing new is retired under rule 8 ("two-model consensus" stays retired).
Board: the 7 AM scan hadn't run (scanned_at null), so the force scan was dispatched at 07:22 ET and finished with 603 rows: 5 NBA, 3 NFL, Pinstripe-type bowl UVA @ NU.
Skipped:
- OKC +5.5/ML (6.9%): OKC is without J. Williams, Holmgren, Wallace and Mitchell; MIN is without Edwards. The market moved MIN from +136 to -205 on roster health, and the model doesn't model those absences.
- PHI @ LAL side, LAL ML/-1.5 (4.2%) and Sexton/Grimes unders (3.4-5.4%): Luka out (quad), Grimes starts, Embiid out, LeBron probable. The lines rose because of Luka's absence, and the model averages assume he plays.
- NY ML +180: SA moved from pick'em to -5.5 with no explanation found; skipped.
- Bona unders: probable, and he starts at C with Embiid/Hukporti out.
- Kyren Williams ratt/ryd overs: role rows, turf toe, Corum now lead back.
- Mumpfield recyd under: Adams out, so his target share rises.
- Horton, Roush and Coleman overs: role rows.
- Swift ratt over (+110, 4.4%): model 74% on carries but negative edge on his yards; Monangai healthy, split backfield.
- E. Wilson ratt under: Charbonnet OUT, so Wilson is RB1.
- 2026-12-25 | nba|4CTIQY2R6xun4PpbpEpR|DERRICK_JONES_JR_1_NBA|reb | over | 0.55 | line below baseline (board edge) | edge 4.3% at +102; 5.3 L10, 7/10 over; DEN fully healthy; GS short-handed, Curry questionable
Lesson: holiday slates with heavy injury lists turn most board edges into stale-average errors. When the market has moved a line 3+ points (or flipped a favorite) since open, treat the row as priced news unless research shows otherwise.

## 2026-12-26

Record before today: 13 Claude picks, 7-5 graded (DJJ 12-25 ungraded). CLV is graded only on the 7 college lines from 12-22 (avg -2.4%). NBA prop locks still carry no clv. Average p 0.58 vs 58% hit rate. No angle has 30 closed picks, so nothing new is retired under rule 8 ("two-model consensus" stays retired).
Board: the 7 AM scan hadn't run (scanned_at null), so the force scan was dispatched at 07:22 ET. It returned 1495 rows: 8 NBA, 11 NHL, CIN @ IND and WSH @ MIN NFL, plus NE @ NYJ (12-27) lines. No college or EPL rows.
Skipped:
- CIN @ IND and WSH @ MIN props (rule 4): Richardson patt/pcmp unders at 10-14% and R. White ryd/rry overs at 12-15% ('role'). Burrow pcmp under (4.2%) and Iosivas are in the same game.
- Vucevic PR under 18.5 (3.7%): starts with Banchero, Wagner and Bitadze out; 25-33 min and 17/12/25/24 PR in his last 4. The season average is stale.
- NE ML +128 (4.0%): the line flipped from NE -285 to NYJ -152, which is priced news.
- POR @ WSH U223.5 (3.9%): Morant (POR) and A. Davis (WSH) are day-to-day and the line rose 1 point. My p of 0.54 fails rule 3 (0.558 needed).
- 2026-12-26 | nba|xBXSORN8zK1RRxDRyEVt|CAMERON_BOOZER_1_NBA|ra | over | 0.55 | line below baseline (board edge) | edge 5.3% at +100; back from ankle sprain 12-21 (20 and 21 min, 8 and 11 R+A); ~0.47 R+A/min, so ~23 min clears 9.5; blowout risk vs 6-23 LAC caps p
Lesson: the model's mu_min uses the season average for players returning from injury (Boozer 27.8 vs 20-21 actual). Discount those projections to the ramp minutes.

## 2026-12-27

Record before today: 13 graded Claude picks, 8-5 (about +2.2u); Boozer 12-26 ungraded. Closing CLV is still graded only on the 7 college lines from 12-22 (avg -2.4%); NBA prop locks carry no clv. Average p 0.58 vs 62% hit rate. No angle has 30 closed picks, so nothing new is retired under rule 8 ("two-model consensus" stays retired).
Board: the 7 AM scan hadn't run again (scanned_at null); this run fired late and the force scan was dispatched at 10:06 ET (1797 rows). Card written after the 8 AM line-shop window.
Skipped:
- Rule 4 games: TB @ ATL (Tucker/Blair, 20.6% max), CLE @ BAL (15.5%), PIT game (11.3%), JAX game (10.1%), OKC @ HOU (Topic 10.1%; SGA + 8 others out, Topic projected to start at PG so the lines rose 2-5).
- Kornet unders (8.8%): starts at C with Wemby doubtful (ankle). Harper unders: Fox out, Wemby doubtful.
- CHA unders (Schroder, B. Miller, Kalkbrenner): B2B, Knueppel out, White/Allen/Diabate likely out, so usage rises.
- Grimes unders: Luka doubtful, line rose. Wagler/Baba Miller unders: projected new LAC starters (Garland Q, Beal out). PHI -8.5: Embiid doubtful, LAC B2B.
- MIN @ GS side/total: Edwards out, Curry probable; total moved 223.5 to 228.5 and the spread moved against MIN (priced news). Kuminga over: questionable (foot).
- Kittle unders: Evans and Deebo ruled out, line 51.5 to 68.5. Restrepo under: Tate out. Rattler patt/pcmp unders: model averages in a 1-attempt relief game; starts were 24/35/35 attempts. Breece Hall ratt over: timeshare with Allen (24 carries last week), 11/11/13 last 3.
- 2026-12-27 | nfl|FZlR6veIP1Cxd0brlYVI|FERNANDO_MENDOZA_1_NFL|pcmp | under | 0.6 | starts-only QB baseline (board edge) | edge 7.0%; Mendoza's 5 starts: 17, 18, 11, 17, 17 completions (17/24 last week), sacked 5+ every start; line rose 19.5 to 21.5 on the TEN matchup (worst pass D), still 3.5 above his best start
- 2026-12-27 | nba|cUH5inTafZnTqu2wMuIL|DESMOND_BANE_1_NBA|ra | under | 0.55 | line above baseline (board edge) | edge 3.0% at +100; R+A 6,4,8,7,6,9,6,4,7,8 L10 (8/10 under) with Banchero and Wagner already out in that sample; ORL on B2B
- 2026-12-27 | nba|6SZnCvGmvpYQd4aZOKDu|DEANDRE_HUNTER_1_NBA|pra | over | 0.54 | injury usage bump (board edge) | edge 4.1% (clears 4% over bar); starts at F with Keegan Murray out; 31.8 min L5, 6/10 over 20.5; UTA on B2B without Peterson and Nurkic
Lesson: when the scan runs late, nearly every flagged under is a player whose role grew on that day's injury news; check the starting lineup before trusting any under on a depleted team.
