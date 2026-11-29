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
- `❓Q` = questionable on the injury report. Players listed Out or Doubtful are skipped.
- `⚠️ big underdog` on passing and rushing legs when his team is getting 7+ points. In 2025–26, QB 175+ yards fell from 74% to 52% for big underdogs.
- If nothing beats its price, you get `No legs beat their price in your range. Skip this one.`

After all the games in a run, you get a **Ticket idea**: the best leg from each of up to three games, what it pays and how often it should win. If you only follow one game, it picks that game's top three players and warns that same-game legs can miss together.

The morning after (once nflverse posts the box scores, usually within a day), you get results:

```
NFL results: Thu Nov 26 · 2-1
✅ Swift (CHI) 30+ rush yds: 65
✅ Odunze (CHI) 25+ rec yds: 87
❌ Goedert (PHI) 20+ rec yds: 9
Season: 2-1 (67%) · the numbers expected 86%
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

From then on it runs on its own every hour.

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
- `.github/workflows/nfl-props.yml`: runs it every hour
- `picks.csv`, `state.json`: written by the bot. Don't edit or upload them.
- `nicknames.csv`: name fixes (you edit this one)
- `CLAUDE.md`: working notes for Claude

Data: player game logs, schedules, spreads and injury reports from [nflverse](https://github.com/nflverse) (free). Odds from [The Odds API](https://the-odds-api.com).
