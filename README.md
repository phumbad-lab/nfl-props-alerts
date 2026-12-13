# NFL props alerts

At **7 AM on every NFL game day**, this checks DraftKings and FanDuel's **alternate player lines** (the "30+ rush yds", "4+ catches" kind) for all of that day's games and sends one Telegram message of **anchors**: high-hit-rate legs at decent prices, grouped by kickoff, with links to add each one at either book. You build your own tickets from them.

After that it watches every anchor until its game kicks off and sends a **❌ the moment one goes bad** (he or a key teammate gets listed hurt, or his line gets pulled). No news means they're all still good. Results are graded the next day.

Nothing is ever bet automatically.

```
⚓ Sunday anchors · tap a price to add it to that book's slip

1:00PM · 6 games
1. Swift (CHI) 30+ rush yds · 25/26 · this yr 10/10 · L5 5/5 · 91%
   FD -360 · DK -330
2. Taylor (IND) 2+ catches · 26/28 · this yr 10/11 · L5 5/5 · 87%
   FD -260 · DK -250
Skipped (injury): all BAL legs · 2 players listed hurt

4:05PM · 3 games
1. McBride (ARI) 40+ rec yds · 25/28 · this yr 10/11 · L5 5/5 · 87%
   FD -380 · DK -385
```

If a game's lines aren't posted by 7 AM, its anchors follow later as `⚓ More Sunday anchors (these lines just posted)`.

- **Each anchor:** last name, team, the line, his record (last season + this season), this year, last 5, and **our estimate** of how often he'll hit it. Then each book's price; **tap a price to put that leg on that book's slip.**
- Ranked by chance of hitting, best first. One line per player.
- Under each kickoff time: **`DK All - FD All`**. Tap one to load every anchor in that time slot onto that book's slip at once.

## What makes an anchor (the bar is high on purpose)

1. **Top players only:** each team's starting QB, lead running back, top three pass catchers and kicker, by use over the last 3 games. In 2026, a team's 4th-or-lower pass catcher fell 13 points short of his own record; the top three, 2–4 points.
2. **Record of 85%+** at that number.
2b. **Gets the ball every week:** receivers and tight ends average **5+ targets a game**, running backs **10+ carries** (for rushing legs) or **3+ targets** (for catches legs). In 2026, pass catchers under 5 targets a game hit 82%; 5+ hit 88%.
3. **A cushion:** the line is at most **55% of his average this season** (a receiver averaging 60 yards qualifies at 30+, not 40+). In 2026, lines like that hit 85%; lines above 70% of the average hit 77%.
4. **Priced -150 to -500** at the better of the two books. (Shorter than about -500, even the steadiest lines can't beat what the price needs: -600 needs 86%, -800 needs 89%, and these lines really hit 85–91%.)
5. **The price undersells him, honestly:** a player's record overstates his real chance by about 5–7 points (the best-looking records are partly luck), so the estimate uses what lines like this actually hit in 2026 (83–88% by stat), pulled toward the book's price. It must at least match what the price needs. Legs that only match it (no real price edge, same chance of hitting) are marked **fair price**.
6. **Steady types only.** No tight-end or running-back receiving yards and no QB rushing yards; even with a cushion those hit only 71–81% in 2026. Everything that's left hit 85–96%.
7. **Healthy:** anyone on the injury report (questionable or worse) is out. If a team's starting QB, top receiver or top running back is on it, all of that team's legs are out, since their game logs come from games with him. ESPN's list is double-checked across runs so a glitch can't trigger this.

`⚠️ big underdog` marks passing and rushing anchors on a team getting 7+ points (in 2025–26, QB 175+ yards fell from 74% to 52% for big underdogs).

## ❌ when an anchor goes bad

From the morning list until kickoff, any anchor that goes bad gets its own message. Nothing is sent if all is well.

```
❌ 1:00PM anchor Henry (BAL) 40+ rush yds: listed questionable. Swap it out, or cash out if it's on a ticket.
```

An anchor goes bad when he gets listed hurt, a key teammate does (starting QB, top receiver, top running back), or the book pulls his line (books pull props for players who won't play). Injury lists are checked every 15 minutes (free). Lines are re-checked in the last 75 minutes before kickoff, after inactives come out.

## Results

The morning after (7 AM, never overnight):

```
NFL anchors: Sun Nov 29 · 5-1
✅ McBride (ARI) 40+ rec yds: 67
❌ Tucker (LV) 2+ catches: 1
Anchors season: 5-1 (83%) · the numbers expected 85%
```

If a player leaves early hurt (under about a third of the snaps), his anchor is graded **void**, like DraftKings' Early Exit, and doesn't count.

The **Anchors season** line is the honest check: if anchors keep hitting less often than the numbers expected, the bar goes up.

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

Then try a real one: **Run workflow**, type a team in **teams** (e.g. `DET`), tick **force**. You'll get that game's anchors right away, even if it's days off. Alt lines usually post a few days before the game.

From then on it runs on its own every 15 minutes.

## Settings (optional)

**Settings → Secrets and variables → Actions → Variables tab → New repository variable:**

| Variable | Default | What it does |
|---|---|---|
| `TEAMS` | every game | Only alert these teams, e.g. `DET,CHI` |
| `MORNING_HOUR` | `7` | Hour (ET) the day's anchors and the results go out |
| `PRICE_MIN` | `-500` | Anchors: shortest price (at the better book) |
| `PRICE_MAX` | `-150` | Anchors: longest price |
| `ANCHOR_HIT_MIN` | `85` | Anchors: the player's record must be at least this % |
| `EDGE` | `5` | How many points the estimate must beat the price by |
| `PRIOR_GAMES` | `10` | How hard a player's record is pulled toward the price |
| `MIN_GAMES` | `6` | Fewest games a player needs to be judged |
| `MAX_LEGS` | `0` (all) | Most anchors listed per batch |
| `TICKETS` | `0` (off) | Turn on auto-built tickets (see CLAUDE.md) |
| `TOP_ONLY` | `true` | `false` = allow backups and part-timers too |
| `CHECK_MINUTES` | `75` | When line re-checks start before kickoff |
| `TELEGRAM_SILENT` | `false` | `true` = no sound |

## Credits

Each game costs about **6 credits** for its anchors, plus 1–3 credits per final check (one per kind of line the books have posted). Listing games is free. A full Sunday slate is under 100 credits. Grading uses free nflverse data, so it costs nothing.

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
- `picks.csv` (anchors and results), `state.json`: written by the bot. (`tickets.csv` only if auto tickets are turned on.) Don't edit or upload them.
- `nicknames.csv`: name fixes (you edit this one)
- `CLAUDE.md`: working notes for Claude

Data: player game logs, schedules, spreads and injury reports from [nflverse](https://github.com/nflverse) (free), plus ESPN's injury report. Odds from [The Odds API](https://the-odds-api.com).
