# NFL props alerts

A few hours before each NFL game, this checks DraftKings and FanDuel's **alternate player lines** (the "30+ rush yds", "4+ catches" kind) and sends you a Telegram message with the legs whose real hit rate beats the price. It uses the same Odds API key and Telegram bot as your NHL alerts.

Nothing is ever bet automatically.

Example alert:

```
CHI@DET 1:00PM · CHI -2.5, total 55.5
Swift (CHI) 30+ rush yds · DK -330
   25/26 · this yr 10/10 · L5 5/5 · 91% vs needs 77%
Odunze (CHI) 25+ rec yds · FD -420
   20/22 · this yr 10/10 · L5 5/5 · 88% vs needs 81%
```

- **First line:** the game, kickoff (Eastern), the favorite and spread, the total. Outdoor games say `outdoors (check wind)`. Wind of 15+ mph hurt passing legs a lot in the 2025–26 logs.
- **Each leg:** last name, team, the line, and the best price between the two books. Tap the price to open that bet on your slip.
- **Second line:** how often he cleared it. `25/26` = last season + this season, `this yr`, `L5` = last 5 games. Then **our estimate vs what the price needs**.
- **Top players only.** Legs come only from each team's starting QB, lead running back, top three pass catchers and kicker (by how much they've been used the last 3 games). Backups and part-timers are left out: in 2026, a team's 4th-or-lower pass catcher fell 13 points short of his own record, versus 2–4 points for the top three.
- **Injuries are handled for you.** Any player on the injury report (questionable or worse) is skipped. If a team's starting QB, top receiver or top running back is on it, all of that team's legs are skipped. The alert just says `Skipped all DET legs (injury)`.
- `⚠️ big underdog` on passing and rushing legs when his team is getting 7+ points. In 2025–26, QB 175+ yards fell from 74% to 52% for big underdogs.
- If nothing beats its price, you get `No legs beat their price in your range. Skip this one.`

### Final check: ✅ or ❌

About 75 minutes before each batch kicks off (after teams announce who's inactive), the bot re-checks every ticket:

```
✅ 1:00PM tickets: all good. Nobody's listed hurt and every line is still up.
```
```
1:00PM tickets · final check
✅ Ticket 1 (FD +125): good
❌ Ticket 2 (DK +140): Henry (BAL) line pulled, he may be out. Skip it, or cash out if you're in.
```

If something changes after that and before kickoff, you get one more `❌ … Cash out if you're in.` A ticket goes ❌ when a player on it gets listed hurt, a key teammate does, or the book pulls his line (books pull props for players who won't play).

### Tickets

After the game alerts, each **batch of kickoffs** (1 PM games, 4 PM games, a night game) gets ready-made tickets, one Telegram message each:

```
1:00PM games · Ticket 1 · FD · pays about +125 · wins about 67%
• Swift (CHI) 30+ rush yds -360
• Goedert (PHI) 15+ rec yds -470
• Rice (KC) 4+ catches -220
➕ Add all to slip
```

- Up to **3 tickets** built only from **near-lock legs**: the player cleared that number in **90%+** of his games, and the price still undersells it. Usually 2 legs paying around -200, winning about 80%.
- Plus one **Fun ticket 🎲** paying **+300 or more**, always **3–4 legs** (these can't all be 90% legs; the math doesn't allow it).
- **No player is on two tickets**, so one miss only sinks one ticket.
- Each ticket is **2–3 legs from one book**, picked for the best chance to win first, then payout.
- Legs come from **different games** (a single night game is the exception, and that ticket says it's same-game, which the book pays less on).
- Tap a leg to add just that leg, or **➕ Add all to slip** to add the whole ticket at once.
- "Pays about" multiplies the legs' prices. Your slip will show the exact payout.
- If nothing fits: `1:00PM games: no tickets today. Not enough 90%+ legs that also beat their price.`

The morning after (once nflverse posts the box scores, usually within a day), you get results:

```
NFL results: Thu Nov 26 · 2-1
✅ Swift (CHI) 30+ rush yds: 65
✅ Odunze (CHI) 25+ rec yds: 87
❌ Goedert (PHI) 20+ rec yds: 9
Season: 2-1 (67%) · the numbers expected 86%

Tickets: 1-0
✅ 1:00PM T1 FD +125: Swift 30+ (65), Odunze 25+ (87)
Tickets season: 1-0 (100%) · expected 67%
```

The **Season** line is the honest check: if the legs keep hitting less often than the numbers expected, the estimate is too generous and we tighten it.

## How a leg is judged

1. **Needs:** the win rate the price requires. -300 needs 75%, -400 needs 80%.
2. **Hits:** how often the player reached that number in his regular-season games last season and this season.
3. **Estimate:** his record, pulled toward the book's price as if he'd also played 10 more games exactly at the price. A 25-of-26 player barely moves; a 5-of-5 player gets pulled most of the way back to the price. This keeps short hot streaks from looking like sure things.
4. A leg alerts when the estimate beats what the price needs by **5 points or more**, and the price is between **-150 and -500**. Only the best number per player and stat is shown, up to 6 legs per game.

Every setting can be changed (see below) without touching the code.

## Setup (about 10 minutes, one time)

### 1. Create the repo
1. On GitHub, tap **+ → New repository**. Name it `nfl-props-alerts`, set it to **Public** (free Actions minutes), and create it.
2. Upload these files with **Add file → Upload files**: `nfl_props.py`, `README.md`, `CLAUDE.md`, `nicknames.csv`, `.gitignore`.
3. The workflow file has to sit in a folder. Tap **Add file → Create new file**, type the name `.github/workflows/nfl-props.yml` (the slashes make the folders), paste in the contents of `nfl-props.yml`, and commit.

### 2. Add the secrets
Secrets don't carry over from the NHL repo, so add them again here.
**Settings → Secrets and variables → Actions → New repository secret:**
- `ODDS_API_KEY`: the same key as the NHL repo
- `TELEGRAM_BOT_TOKEN`: the same bot token
- `TELEGRAM_CHAT_ID`: the same chat id

### 3. Test it
**Actions → NFL props alerts → Run workflow**, tick **test_push**, run. You should get `NFL props bot is connected ✅` in Telegram.

Then try a real one: **Run workflow**, type a team in **teams** (e.g. `DET`), tick **force**. You'll get that game's alert right away, even if it's days off. Alt lines usually post a few days before the game.

From then on it runs on its own every 15 minutes.

## Settings (optional)

**Settings → Secrets and variables → Actions → Variables tab → New repository variable:**

| Variable | Default | What it does |
|---|---|---|
| `TEAMS` | every game | Only alert these teams, e.g. `DET,CHI` |
| `LOOKAHEAD_HOURS` | `6` | How long before kickoff a game alerts |
| `PRICE_MIN` | `-500` | Shortest price shown |
| `PRICE_MAX` | `-150` | Longest price shown |
| `EDGE` | `5` | How many points the estimate must beat the price by |
| `PRIOR_GAMES` | `10` | How hard a player's record is pulled toward the price |
| `MIN_GAMES` | `6` | Fewest games a player needs to be judged |
| `MAX_LEGS` | `6` | Most legs listed per game |
| `TICKETS` | `3` | Tickets per batch of kickoffs |
| `TICKET_MIN` | any | Shortest ticket payout, e.g. `-200` or `100` |
| `LEG_HIT_MIN` | `90` | Ticket legs need a record of at least this % |
| `TICKET_LEG_MIN` | `-800` | Shortest price a ticket leg may have |
| `TICKET_MAX` | `300` | Longest ticket payout (+300) |
| `FUN_MIN` | `300` | Fun ticket pays at least this; `0` = no fun ticket |
| `FUN_PRICE_MAX` | `200` | Longest single leg allowed on the fun ticket (+200) |
| `TOP_ONLY` | `true` | `false` = allow backups and part-timers too |
| `CHECK_MINUTES` | `75` | When the final ✅/❌ check starts before kickoff |
| `TELEGRAM_SILENT` | `false` | `true` = no sound |

## Credits

Each alerted game costs about **6 credits** (one per kind of line the books have posted). Listing games is free. A full Sunday slate is under 100 credits. Grading uses free nflverse data, so it costs nothing.

## If a player is missing

Players are matched to nflverse game logs by name. If the Actions log says `Not matched to game logs: ...`, add a row to `nicknames.csv`:

```
odds_name,nflverse_name
Hollywood Brown,Marquise Brown
```

A player traded this week shows as not matched until he's played a game for his new team.

## Files

- `nfl_props.py`: the bot
- `.github/workflows/nfl-props.yml`: runs it every 15 minutes
- `picks.csv`, `tickets.csv`, `state.json`: written by the bot. Don't edit or upload them.
- `nicknames.csv`: name fixes (you edit this one)
- `CLAUDE.md`: working notes for Claude

Data: player game logs, schedules, spreads and injury reports from [nflverse](https://github.com/nflverse) (free), plus ESPN's injury report. Odds from [The Odds API](https://the-odds-api.com).
