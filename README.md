# garmin-coach-tools

Two small command-line tools that connect **Garmin Connect** to an AI running coach (or to you):

| Tool | What it does | Writes to Garmin? |
|---|---|---|
| `sync_garmin.py` | Pulls your recent runs, sleep, HRV, Body Battery, stress and Training Readiness into plain-English markdown notes plus a `data.json` file | No, read-only |
| `garmin_tool.py` (run as `./garmin`) | Builds structured run workouts (warm-up, repeats, pace targets, cool-down) from a small JSON file, schedules them on your Garmin calendar, lists a day's workouts, and unschedules them | Yes: workouts and calendar only |

I built these to let Claude Code coach my marathon training: every week it reads my Garmin data, adjusts the plan, and pushes the next week's workouts to my watch. They work just as well on their own from a terminal.

## Why it's built this way

Most training plans are a fixed PDF: week 7 says 13 miles whether you slept 4 hours, picked up a cold, or crushed last week's workouts. This project started as my own marathon build (a hybrid athlete going from ~15 to ~40 miles a week while still lifting) and was designed around two ideas.

### 1. The workouts come from proven coaching methods, not invented ones

Each session type is borrowed from a coach whose method has been tested on thousands of runners:

| Idea | Where it comes from | How it shows up |
|---|---|---|
| Mostly easy running, a moderate dose of threshold and marathon pace, very little all-out work | Pyramidal / 80-20 intensity distribution (Seiler, Fitzgerald) | ~75–80% of miles easy, heart-rate capped; one or two quality sessions a week |
| Threshold that's "comfortably hard", never a race | **Jack Daniels**: cruise intervals (5–6 min at threshold, 1 min jog) and steady 20-min threshold runs | The weekly threshold session alternates between the two; total time at threshold stays around 20–35 min |
| Long runs that start slow and finish stronger, tempo inside a longer run, tune-up race, 2–3 week taper | **Pete Pfitzinger** (*Advanced Marathoning*) | Long runs carry marathon-pace miles late in the block; LT tempos in the specific phase; a half marathon as a fitness test |
| Get comfortable at race pace by extending it, not by racing it | **Renato Canova**: "extension" of specific pace | Steady running at ~90% of marathon pace first, then marathon-pace blocks that grow, then 2×2–3 mi at MP with a steady float |
| Don't run a full marathon plan and a full lifting plan at once | **Alex Viada** (hybrid training): minimum effective dose | Upper body keeps hypertrophy volume; legs get one heavy, low-volume session stacked on a hard day; lifting is cut before running when fatigue builds |
| Speed without much risk | Strides instead of hard VO2 max work for a newer runner | 6×20 s fast-relaxed strides on easy days; a 5K time trial as the only all-out effort |

That's also why the workout format looks the way it does: real warm-ups (10–20 min easy plus strides before anything hard), recoveries that are jogs rather than standing still, and pace targets as **bands** (at least 10 s/km wide), not single numbers to chase.

### 2. The plan adapts to your body week by week

A plan is only a starting point. Once a week (Sunday evening in my setup), an AI coach such as Claude Code runs a check-in:

```
sync_garmin.py  ->  last 7 days of runs + recovery data
      |
compare with the plan: what was done, missed, how key sessions went (pace AND heart rate)
      |
decide: PUSH / HOLD / PULL BACK  (using fixed rules, below)
      |
rewrite next week  ->  ./garmin push  ->  workouts on the watch
```

The decision uses the recovery signals your Garmin already measures, so training follows how your body is actually handling the stress, not just the calendar:

- **Pull back** (next week 10–20% lighter, the hard session shortened, lifting trimmed first) when two or more show up: HRV status Low/Unbalanced for 3+ days, Training Readiness under 33 for 3+ days, sleep averaging under 6.5 h, a key workout missing its pace by more than 10 s/mi or running 5+ bpm higher heart rate at the same pace, easy runs feeling hard, or training load jumping more than ~40% in a week.
- **Push** (a little more volume, or faster pace targets) only when key sessions hit their targets at a controlled effort, heart rate at those paces is steady or dropping, readiness is mostly good, and nothing hurts. Threshold pace can move as far as a well-recovered, on-target session proves; other paces move gradually.
- **Hold** otherwise, which is most weeks.
- **Stop** running for 2–3 days for any pain that changes your stride or lasts into the next morning. The coach never trains through pain.

Guardrails keep it from getting carried away: weekly volume rises ~10% at most outside planned jumps, the long run grows ≤ 2 mi a week, missed runs aren't "made up", and two fitness tests (a 5K and a half marathon) reset paces from real results instead of guesses. Your own notes (effort 1–10, niggles, sleep, a big night out) go into a `notes.md` file so the coach doesn't mistake a hangover for overtraining.

The coaching rulebook is in [`coach/CLAUDE.template.md`](coach/CLAUDE.template.md): copy it into your own training folder as `CLAUDE.md`, fill in your race and starting fitness, and save [`coach/checkin.md`](coach/checkin.md) as `.claude/commands/checkin.md` so `/checkin` runs the weekly review.

### Why two tools instead of one

Reading and writing are kept apart on purpose. The sync is read-only, so it's safe to run on a schedule. Anything that changes your Garmin calendar goes through `./garmin`, which only creates, schedules and unschedules workouts, prints exactly what it stored, and asks before removing anything.

> Not affiliated with or endorsed by Garmin. Both tools use Garmin Connect's unofficial API through the open-source [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) library by cyberjunky. Garmin can change that API at any time, which can break things until the library is updated.

## Safety

- **Your password is never stored.** You type it once into a hidden prompt; the library saves a login *token* on your computer, and the tools reuse it.
- **Tokens stay private on your machine:** `sync_garmin.py` uses `~/.garminconnect`, `garmin_tool.py` uses `~/.config/garmin-tokens` (folders are `0700`). They are outside this repo, and `.gitignore` also blocks token files, your synced data (`garmin/`) and your own workout files (`workouts/`).
- **To revoke access:** delete those two folders and change your Garmin password.
- `garmin_tool.py` never deletes workouts from your library or touches activities. `unschedule` only takes a workout off the calendar, and asks first unless you pass `--yes`.

## Install

Requires Python 3.10+ (3.12 recommended) on macOS or Linux.

```bash
git clone https://github.com/cgerig/garmin-coach-tools.git
cd garmin-coach-tools
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Log in (once per tool)

Run these in a real terminal; they ask for your Garmin email, password (hidden) and 2FA code if you use one.

```bash
.venv/bin/python sync_garmin.py --login
./garmin login
```

Tokens last for months. If a command later says the saved login didn't work, run the login again.

## Read your data: `sync_garmin.py`

```bash
.venv/bin/python sync_garmin.py --days 7            # last 7 days into ./garmin
.venv/bin/python sync_garmin.py --days 3 --dry-run  # print only, write nothing
.venv/bin/python sync_garmin.py --days 14 --out ~/training/garmin
```

Output:

```
garmin/
  daily/2026-11-12.md          # resting HR, HRV, sleep, Body Battery, stress, steps, Training Readiness
  activities/2026-11-11-threshold-1234567890.md   # distance, time, avg/max HR, training effect, load
  data.json                    # everything above as JSON, merged across runs
```

Example activity note:

```
# Threshold (running)
- Distance: 8.1 km
- Duration: 40.2 min
- Heart rate: avg 154 bpm, max 175 bpm
- Training effect: aerobic 3.6, anaerobic 0
- Training load: 110.2
```

## Push workouts: `./garmin`

```bash
./garmin push examples/threshold-cruise-intervals.json 2026-12-14   # create + schedule
./garmin day 2026-12-14                                              # list that day's calendar
./garmin unschedule 123456789                                        # take one off the calendar
./garmin --help
```

`push` prints the workout as Garmin stored it, so you can check the steps before you run it. It syncs to your watch on the next Garmin Connect sync.

### Workout file format

```json
{
  "name": "Threshold: 4x6 min cruise intervals",
  "notes": "Shown on the watch and in Garmin Connect.",
  "steps": [
    {"kind": "warmup", "sec": 1200, "pace": [354, 382], "desc": "Easy"},
    {"repeat": 4, "steps": [
      {"kind": "interval", "sec": 360, "pace": [292, 304], "desc": "Threshold"},
      {"kind": "recovery", "sec": 60, "desc": "Easy jog"}
    ]},
    {"kind": "cooldown", "sec": 600}
  ]
}
```

- `kind`: `warmup`, `cooldown`, `interval`, `recovery` or `rest`.
- Each step ends by **time** (`"sec"`) or **distance in meters** (`"m"`), never both.
- `"repeat": N` wraps a list of steps; repeats can nest.
- `"pace"` is `[fast, slow]` in **seconds per kilometer**. The band must be at least 10 s wide so the watch doesn't beep constantly. Leave it out for no target.
- `"desc"` is optional text shown for that step.

Pace conversion: seconds per km = (minutes × 60 + seconds per mile) ÷ 1.609. For example 8:00/mi = 480 ÷ 1.609 ≈ 298 s/km. Common miles: 1 mi = 1609 m, 3 mi = 4828 m, 10 mi = 16093 m.

Ready-made examples are in [`examples/`](examples/): threshold cruise intervals, an easy run with strides, and a long run with a marathon-pace finish.

## Using it with Claude Code as a running coach

Put the repo somewhere Claude Code can run it, then tell Claude in your project's `CLAUDE.md`:

```markdown
## Garmin
- Read my data: `.venv/bin/python sync_garmin.py --days 7`, then read garmin/daily/*.md and garmin/activities/*.md.
- Push a workout: write a spec to workouts/<date>-<name>.json in the format from the README, then `./garmin push workouts/<file>.json <YYYY-MM-DD>`. Show me the printed steps.
- Check a day: `./garmin day <YYYY-MM-DD>`. Remove one: `./garmin unschedule <schedule_id>` (ask me first).
- Never run the login commands yourself; ask me to run them in a terminal.
- Warm-ups for hard sessions are 10-20 min easy; pace targets are bands (>= 10 s/km wide).
```

A weekly check-in prompt might be: *"Sync my last 7 days, compare them with plan.md, decide whether to push, hold or pull back, then build and push next week's runs."*

## Troubleshooting

- **"No valid saved Garmin token" / "Saved login didn't work":** run the login command for that tool again.
- **Login fails right away:** Garmin sometimes rate-limits logins. Wait 15-30 minutes, and update the library: `.venv/bin/pip install -U garminconnect`.
- **`pace range too narrow`:** widen the `[fast, slow]` band to at least 10 seconds.
- **Workout isn't on the watch:** sync the watch with the Garmin Connect app; scheduled workouts appear under Training > Workouts or on the calendar day.

## License

MIT. See [LICENSE](LICENSE).
