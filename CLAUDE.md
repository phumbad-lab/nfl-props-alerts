# NFL props alerts — working notes

Read this before changing anything. Keep it current.

## The owner
- Bets NFL props for fun, about one ticket a weekend, on DraftKings (DK) and FanDuel (FD) in Michigan. Same owner as `phumbad-lab/nhl-saves-alerts` (read its CLAUDE.md for his style). In hockey he bets goalie saves and shots on goal: "shooters shoot" volume legs.
- NFL goal: 2–3 leg parlays of volume legs that hit ~70–90%, usually priced -200 to -400, that add up to about even money. Cares about winning tickets but won't pay prices so short one miss wipes out several wins.
- **Don't build rules on hunches.** Every rule needs real hit rates with sample sizes. Model changes get tested on graded picks first, then he approves. Never change the math without his OK.
- Avoid one-play props (anytime TD, longest reception, first scorer). Avoid same-game legs unless he asks.
- Plain words, short messages. He reads on his iPhone. **Never place bets automatically.**
- Odds API: paid plan, 20,000 credits/month, shared with the NHL saves bot and the shots bot (`nhl-sog-hitlist`). This bot only **sends** Telegram messages; it never reads replies (`getUpdates`), so it can share the bot with the NHL saves app safely.

## How it runs
- GitHub Actions, every 15 min (`8,23,38,53 * * * *`). Public repo = free minutes. Manual runs: `teams` + `force` to alert a game now; `test_push`.
- Each run: (1) grade finished games from nflverse box scores and send results once per game day, (2) final ✅/❌ check on tickets kicking off within 75 min, (3) list events (free), (4) for each game within `LOOKAHEAD_HOURS` (6) not yet alerted, pull alt lines for 6 markets in one call (~6 credits), judge, send one message per game, then ticket messages per batch of kickoffs.
- A game with no alt lines posted yet isn't marked alerted; the next run tries again.
- The bot commits `state.json`, `picks.csv` and `tickets.csv`. Never edit or commit them by hand.

## The model (v1, Nov 29 2026)
- Markets: `player_receptions_alternate`, `player_reception_yds_alternate`, `player_rush_yds_alternate`, `player_rush_attempts_alternate`, `player_pass_yds_alternate`, `player_kicking_points_alternate`. Over only; point 29.5 → "30+".
- Game logs: nflverse `stats_player_week_{season}.csv`, regular season, last season + this season. Kicking points = 3×FG made + PAT made. Every game the player has a stat row counts (in-game injuries count as misses; inactive games aren't in the file).
- `needs` = breakeven of the best price across DK/FD. `est = (hits + PRIOR_GAMES×needs)/(games + PRIOR_GAMES)`, `PRIOR_GAMES` = 10 (shrinks toward the market). Alert if `est − needs ≥ EDGE` (0.05) and `PRICE_MIN` (−500) ≤ price ≤ `PRICE_MAX` (−150), games ≥ `MIN_GAMES` (6). Best threshold per player+stat only; top `MAX_LEGS` (6) by edge.
- **Injuries (owner Nov 29: "sending me a name and an injury is practically meaningless"; he wants the bot to decide and give a green light / X):**
  - Listed = on ESPN's NFL injury feed (`site.api.espn.com/.../football/nfl/injuries`, any status but Active; feed < 60 entries = bad fetch, ignored) or nflverse's weekly report (any status). Matched by name + team.
  - A listed player's legs are skipped. A team whose **key player** is listed has **all** its legs skipped (`blocked_teams()`): key = QB with most attempts in the team's latest game (≥10), top WR/TE by targets over its last 3 games, top RB by carries over its last 3 games (`key_players()`). Reason: his game logs come from games with that player. Blunt on purpose; to be measured.
  - Skipped legs are logged to picks.csv with `skip` = reason and graded; results show `Skipped for injuries: W-L (would have)`; they're excluded from the main record. Review after a few weeks whether skipping helps.
  - The game alert ends with `Skipped all DET legs (injury)` / `Skipped 2 players listed hurt` (no names).
  - **Final check** (`final_check()`): from `CHECK_MINUTES` (75) before a batch's first kickoff until kickoff, each run re-pulls the ticket legs' markets (only those markets, ~1–3 credits per game) and the injury lists. First pass sends one message: `✅ 1:00PM tickets: all good…` or `1:00PM tickets · final check` with `❌ Ticket 2 (FD +125): <reason>. Skip it, or cash out if you're in.` / `✅ Ticket 1 …: good`. Later passes only send new ❌ (`Cash out if you're in.`); tickets already ❌ aren't re-pulled. ❌ reasons: leg player listed; a key teammate listed; the book has **no** line left for that player in that stat ("line pulled, he may be out"; inactives come ~90 min before kickoff and books pull props). `state['checks']`. Cron is every 15 min for this.
  - **Blink smoothing (owner Nov 29):** `injury_book()` fetches ESPN every run (free) into `state['injury_book']` (`TEAM|namekey` → status, first, last seen). A listing counts once it's been seen in good fetches ≥ `INJURY_CONFIRM` (10 min) apart (one blink never counts); it's dropped only after ≥ `INJURY_CLEAR` (30 min) unseen in good fetches (`state['injury_fetch']` = last good fetch, so an ESPN outage doesn't clear anyone). The very first fetch seeds everyone as confirmed. Cost: a real new listing shows ~15 min (one run) later.
  - `TEST_PUSH` also prints the ESPN feed size and a sample to the Actions log.
- `⚠️ big underdog` (info only) on pass yds / rush yds / carries when the team is a 7+ point underdog (nflverse `spread_line`, + = home favored).
- **Tickets (owner Nov 29, 1:06 PM):** per batch of kickoffs (games within `BATCH_MINUTES` = 90 of the batch's first kickoff), up to `TICKETS` (3) tickets paying up to +`TICKET_MAX` (300, +0.2 decimal slack; floor `TICKET_MIN`, default any — see near-lock legs below), then one fun ticket ≥ +`FUN_MIN` (300) with **3–4 legs** (owner Nov 29: "for those tickets I want 3 legs minimum"; the first one was 2 near-coin-flip legs, Horton 5+ rec yds 10/14 and Stevenson 15+ rec yds 14/24, +332, 34%). His words: 2–3 legs, "prioritize winning over odds", "each ticket to not have a leg on the other ticket (if one leg misses, the tickets sinks)", fun ticket min +300 from either book. Each ticket is one book (one slip). Greedy: best ticket by (product of estimates, sum of edges), then remove its players, repeat. Legs from different games unless the batch is one game (then a same-game note). Pool = every book's own price for every line where the same estimate beats that book's price by `EDGE`, price −500 to −150 (fun: up to +`FUN_PRICE_MAX` = +200). `best_ticket()`, `build_tickets()`. Each ticket is its own message; legs linked individually plus `➕ Add all to slip` (`multi_link()`: FD `addToBetslip?marketId[i]=…&selectionId[i]=…`, DK `?outcomes=a+b`; **not yet confirmed on his phone**). Logged to `tickets.csv` and graded in the results message (`Tickets: W-L`, `Tickets season … expected …`). A leg with no stats (didn't play) is treated as voided; ticket graded on the rest.
- **Near-lock legs (owner Nov 29, 1:40 PM, picked "90%+ legs, 2–3 legs, any payout" over a 4-leg +100 option and an 85% option):** regular-ticket legs need a raw record ≥ `LEG_HIT_MIN` (90%) and still `EDGE` over that book's price; leg prices `TICKET_LEG_MIN` (−800) to `PRICE_MAX` (−150); ticket payout floor `TICKET_MIN` = any (set e.g. `-200` or `100` to add one), cap +`TICKET_MAX` (300). Ranking by win chance means 2-leg tickets around −190 to −250 winning ~80% are typical. Fun ticket unchanged (3–4 legs, ≥ +300, legs −500 to +200, no 90% floor). Told him: 90% legs cost −500 to −900, so 2 legs pay ~−150, 3 ~−137, 4 ~+107.
- Nov 29 1 PM (by hand from the bot's legs): he played FD Henry 40+ rush + Olave 40+ rec yds, and DK Taylor 2+ catches + Schultz 20+ rec yds + Penix 170+ pass yds.

- **Top players only (owner Nov 29: "I like top players to play and hit. Not secondary or third… are some of these legs players that only play the last few minutes?"):** `TOP_ONLY` (default true) keeps legs only for each team's starting QB, lead RB, top **three** WR/TE by targets, and kicker, ranked by use over the team's last 3 games (`top_players()`). Others are logged as `skip` = `not a top player` and graded (`Skipped, not top players: W-L (would have)`). Why 3 pass catchers: backtest on 2026 games (≥8 prior games, line = ~80% from his own history): pass catchers ranked 1 / 2 / 3 hit 4 / 4 / 2 pts under their history (n=472/435/387), 4th or lower 13 under (n=677). RBs: RB1 −4 (465), RB2 −7 (252), RB3 −8 (86), RB4+ −15 (58). Nov 29's 1 PM/4 PM alerts had ~a third of legs on 4th+ options (Schultz TE rank 5, 9% of targets; Harrison Jr. 4%; Boerkircher 6%).

## Evidence behind the rules (2025 + 2026 wk 1–11 logs, measured Nov 24–29)
- Role base rates: WR1 3+ catches 84% (n=396), 4+ 71%; top TE 3+ 72% (314); workhorse RB 10+ carries 90% (92), 40+ yds 85%; starting QB 150+ 84% (552), 175+ 74%; kicker 1+ FG 84% (792), 2+ FG 53%.
- Big underdog (7+): QB 150+ 65% (n=65), 175+ 52%. Wind 15+ mph: QB 175+ 48% (n=29). Freezing: kicker 1+ FG 64% (n=25). Practice status: samples too small to use.
- Matchups (Nov 29): QB 175+ top offense vs bad defense 93% (n=53) vs bad-vs-bad 62% (52). Kicker 1+ FG bad-vs-bad 91% (66) vs top O vs bad D 75% (57). Bad offense vs good defense was the worst spot for every leg. Not in the model yet: candidate for a marker once graded picks exist.

## Ideas not built (ask first)
- Wind at kickoff for outdoor games (Open-Meteo is free, needs stadium coordinates).
- Matchup marker from the Nov 29 study.
- Logging which legs he actually bet.

## History
- Nov 26 (by hand, before the bot): Swift 30+ rush yds (−333), Odunze 25+ rec yds (−385), J. Williams 30+ rec yds (−427), 3-leg +102, $50. Won. The v1 math picks Swift and Odunze in that game; Williams fell just short of the 5-point edge (84% vs 82%).
