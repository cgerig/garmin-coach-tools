#!/usr/bin/env python3
"""Small Garmin Connect tool: push structured runs, list and unschedule calendar workouts.

Login: uses a saved token in ~/.config/garmin-tokens (no password is ever saved).
If there is no valid token, it asks for email/password/MFA in the terminal once and
saves the new token. Revoke by deleting ~/.config/garmin-tokens and changing the
Garmin password.

Usage:
  garmin_tool.py login                      # one-time interactive login, saves token
  garmin_tool.py day [YYYY-MM-DD]           # list workouts scheduled that day (default today)
  garmin_tool.py push SPEC.json [YYYY-MM-DD]  # create + schedule a run workout
  garmin_tool.py unschedule SCHEDULE_ID [--yes]  # take one item off the calendar (stays in library)

SPEC.json format (paces are [fast, slow] seconds per km):
  {"name": "...", "notes": "...", "steps": [
     {"kind": "warmup", "sec": 1200, "pace": [340, 370], "desc": "..."},
     {"repeat": 4, "steps": [{"kind": "interval", "sec": 20}, {"kind": "recovery", "sec": 40}]},
     {"kind": "interval", "m": 1200, "pace": [275, 292]},
     {"kind": "cooldown", "sec": 600}
  ]}
  kind is warmup | cooldown | interval | recovery | rest. Omit "pace" for no target.
"""
import datetime as dt
import getpass
import json
import os
import sys
from pathlib import Path

from garminconnect import Garmin
from garminconnect.exceptions import GarminConnectAuthenticationError

TOKENSTORE = str(Path("~/.config/garmin-tokens").expanduser())


# ---------- login ----------

def connect(interactive: bool = True) -> Garmin:
    try:
        api = Garmin()
        api.login(TOKENSTORE)
        return api
    except Exception as e:
        if not interactive or not sys.stdin.isatty():
            sys.exit(f"No valid saved Garmin token ({e.__class__.__name__}). "
                     f"Run `garmin_tool.py login` in a terminal first.")
    email = input("Garmin Connect email: ").strip()
    password = getpass.getpass("Garmin Connect password (hidden): ")
    api = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
    api.login(TOKENSTORE)  # credential login, then saves the token to TOKENSTORE
    del password
    if not any(Path(TOKENSTORE).glob("*")):
        print("WARNING: logged in, but no token was saved; you'll be asked again next time.")
    else:
        os.chmod(TOKENSTORE, 0o700)
        print(f"Logged in. Token saved in {TOKENSTORE}")
    return api


# ---------- workout building ----------

RUN = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
STEP = {
    "warmup": (1, "warmup"), "cooldown": (2, "cooldown"), "interval": (3, "interval"),
    "recovery": (4, "recovery"), "rest": (5, "rest"), "repeat": (6, "repeat"),
}
TIME = {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True}
DIST = {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True}
ITER = {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False}
NO_TARGET = {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1}
PACE = {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6}


def _step_type(kind):
    sid, key = STEP[kind]
    return {"stepTypeId": sid, "stepTypeKey": key, "displayOrder": sid}


def build_steps(spec_steps, counter):
    out = []
    for s in spec_steps:
        counter[0] += 1
        if "repeat" in s:
            n = int(s["repeat"])
            g = {"type": "RepeatGroupDTO", "stepOrder": counter[0], "stepType": _step_type("repeat"),
                 "numberOfIterations": n, "endCondition": ITER, "endConditionValue": float(n),
                 "smartRepeat": False}
            g["workoutSteps"] = build_steps(s["steps"], counter)
            out.append(g)
            continue
        if ("sec" in s) == ("m" in s):
            raise ValueError(f"step needs exactly one of sec or m: {s}")
        e = {"type": "ExecutableStepDTO", "stepOrder": counter[0], "stepType": _step_type(s["kind"]),
             "endCondition": TIME if "sec" in s else DIST,
             "endConditionValue": float(s.get("sec", s.get("m"))), "targetType": NO_TARGET}
        if "m" in s:
            e["preferredEndConditionUnit"] = {"unitKey": "meter"}
        if s.get("pace"):
            fast, slow = sorted(s["pace"])
            if slow - fast < 10:
                raise ValueError(f"pace range too narrow (use a band): {s['pace']}")
            e["targetType"] = PACE
            e["targetValueOne"] = 1000 / slow   # slower pace = lower speed first
            e["targetValueTwo"] = 1000 / fast
        if s.get("desc"):
            e["description"] = s["desc"]
        out.append(e)
    return out


def build_workout(spec):
    steps = build_steps(spec["steps"], [0])
    w = {"workoutName": spec["name"], "sportType": RUN,
         "workoutSegments": [{"segmentOrder": 1, "sportType": RUN, "workoutSteps": steps}]}
    if spec.get("notes"):
        w["description"] = spec["notes"]
    return w


def fmt_pace(mps):
    secs = round(1000 / mps)
    return f"{secs // 60}:{secs % 60:02d}"


def show_steps(steps, indent="  "):
    for s in steps:
        if s.get("type") == "RepeatGroupDTO":
            print(f"{indent}Repeat {s['numberOfIterations']}x:")
            show_steps(s["workoutSteps"], indent + "  ")
            continue
        cond = s["endCondition"]["conditionTypeKey"]
        val = s["endConditionValue"]
        extent = f"{val / 60:g} min" if cond == "time" and val >= 60 else (
            f"{val:g} s" if cond == "time" else f"{val:g} m")
        pace = ""
        if (s.get("targetType") or {}).get("workoutTargetTypeKey") == "pace.zone":
            pace = f"  pace {fmt_pace(s['targetValueTwo'])}-{fmt_pace(s['targetValueOne'])} /km"
        print(f"{indent}{s['stepType']['stepTypeKey']}: {extent}{pace}")


# ---------- commands ----------

def day_items(api, date):
    d = dt.date.fromisoformat(date)
    cal = api.get_scheduled_workouts(d.year, d.month) or {}
    return [i for i in cal.get("calendarItems", []) if i.get("date") == date]


def cmd_day(api, date):
    items = day_items(api, date)
    if not items:
        print(f"No calendar items on {date}.")
    for i in items:
        print(f"[{i.get('itemType')}] {i.get('title')!r}  schedule_id={i.get('id')}  workout_id={i.get('workoutId')}")


def cmd_push(api, spec_path, date):
    spec = json.loads(Path(spec_path).read_text())
    created = api.upload_workout(build_workout(spec))
    wid = created.get("workoutId")
    if not wid:
        sys.exit(f"Upload failed: {created}")
    sched = api.schedule_workout(wid, date)
    print(f"Created workout {wid}: {spec['name']}")
    print(f"Scheduled for {date}: schedule_id={sched.get('workoutScheduleId') or sched}")
    show_steps(api.get_workout_by_id(wid)["workoutSegments"][0]["workoutSteps"])


def cmd_unschedule(api, schedule_id, yes):
    item = api.get_scheduled_workout_by_id(schedule_id)
    title = (item.get("workout") or {}).get("workoutName") or item.get("title") or "?"
    date = item.get("calendarDate") or item.get("date") or "?"
    if not yes:
        ans = input(f"Unschedule {title!r} on {date}? (stays in workout library) [y/N]: ")
        if ans.strip().lower() != "y":
            print("Skipped.")
            return
    api.unschedule_workout(schedule_id)
    print(f"Unscheduled {title!r} on {date} (schedule_id={schedule_id}).")


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, args = argv[0], argv[1:]
    today = dt.date.today().isoformat()
    if cmd == "login":
        connect(interactive=True)
        return
    api = connect(interactive=sys.stdin.isatty())
    if cmd == "day":
        cmd_day(api, args[0] if args else today)
    elif cmd == "push":
        cmd_push(api, args[0], args[1] if len(args) > 1 else today)
    elif cmd == "unschedule":
        cmd_unschedule(api, int(args[0]), "--yes" in args)
    else:
        sys.exit(f"Unknown command {cmd!r}. Try --help.")


if __name__ == "__main__":
    main(sys.argv[1:])
