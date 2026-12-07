#!/usr/bin/env python3
"""Pull your own Garmin data into plain-English markdown notes + data.json.

Read-only: this script only ever reads from Garmin Connect. Built on the
open-source python-garminconnect library by cyberjunky:
https://github.com/cyberjunky/python-garminconnect

Usage:
    python sync_garmin.py --login            # one-time login (run in a real terminal)
    python sync_garmin.py --days 3           # pull last 3 days into ./garmin
    python sync_garmin.py --days 3 --dry-run # print only, write nothing

Security:
  * Your password is typed into a hidden prompt (getpass). It is never stored,
    never printed, never read from an environment variable or argument.
  * The login token is saved by the library to ~/.garminconnect (folder 0700,
    file 0600) and is never printed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, timedelta
from getpass import getpass
from pathlib import Path
from typing import Any

from garminconnect import Garmin

TOKENSTORE = os.path.expanduser("~/.garminconnect")
HERE = Path(__file__).resolve().parent

# Keep library debug output (which could mention auth details) off the screen.
logging.basicConfig(level=logging.WARNING)
logging.getLogger("garminconnect").setLevel(logging.ERROR)


# ---------------------------------------------------------------- login ----

def do_login() -> None:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Refusing to log in: run this in a real terminal so your "
                 "password can be hidden as you type.")
    email = input("Garmin email: ").strip()
    password = getpass("Garmin password (hidden, nothing shows as you type): ")
    if not email or not password:
        sys.exit("Email and password are both required.")

    api = Garmin(
        email=email,
        password=password,
        prompt_mfa=lambda: input("Garmin 2FA code (check your email/app): ").strip(),
    )
    try:
        api.login(TOKENSTORE)
    except Exception as e:  # noqa: BLE001
        # Show only the error type, never anything that could echo credentials.
        sys.exit(f"Login failed ({type(e).__name__}). Check your email/password "
                 "and try again.")
    finally:
        password = None  # drop our reference as soon as we're done
        api.password = None

    # Make sure tokens are on disk with private permissions.
    api.client.dump(TOKENSTORE)
    name = getattr(api, "full_name", None) or "your account"
    print(f"Logged in as {name}. Login token saved privately (not shown). "
          "You won't need to log in again for about a year.")


def get_api() -> Garmin:
    if not Path(TOKENSTORE).exists():
        sys.exit("No saved login found. Run:  python sync_garmin.py --login")
    api = Garmin()
    try:
        api.login(TOKENSTORE)
    except Exception as e:  # noqa: BLE001
        sys.exit(f"Saved login didn't work ({type(e).__name__}). "
                 "Re-run:  python sync_garmin.py --login")
    return api


# ------------------------------------------------------------- fetching ----

def safe(fn, *args) -> Any:
    """Call a Garmin endpoint; return None instead of crashing on a gap."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        print(f"  (skipped {fn.__name__} {' '.join(map(str, args))}: "
              f"{type(e).__name__})", file=sys.stderr)
        return None


def dig(d: Any, *keys: Any) -> Any:
    for k in keys:
        if isinstance(d, dict):
            d = d.get(k)
        elif isinstance(d, list) and isinstance(k, int) and len(d) > k:
            d = d[k]
        else:
            return None
    return d


def fetch_wellness(api: Garmin, day: str) -> dict[str, Any]:
    summary = safe(api.get_user_summary, day) or {}
    sleep = safe(api.get_sleep_data, day) or {}
    hrv = safe(api.get_hrv_data, day) or {}
    readiness = safe(api.get_training_readiness, day) or []
    if isinstance(readiness, dict):
        readiness = [readiness]

    sleep_s = dig(sleep, "dailySleepDTO", "sleepTimeSeconds")
    return {
        "date": day,
        "resting_hr": summary.get("restingHeartRate"),
        "hrv_overnight_ms": dig(hrv, "hrvSummary", "lastNightAvg"),
        "hrv_weekly_avg_ms": dig(hrv, "hrvSummary", "weeklyAvg"),
        "hrv_status": dig(hrv, "hrvSummary", "status"),
        "sleep_hours": round(sleep_s / 3600, 1) if sleep_s else None,
        "sleep_score": dig(sleep, "dailySleepDTO", "sleepScores", "overall", "value"),
        "body_battery_low": summary.get("bodyBatteryLowestValue"),
        "body_battery_high": summary.get("bodyBatteryHighestValue"),
        "stress_avg": summary.get("averageStressLevel"),
        "steps": summary.get("totalSteps"),
        "training_readiness": dig(readiness, 0, "score"),
        "training_readiness_level": dig(readiness, 0, "level"),
    }


def fetch_activities(api: Garmin, start: str, end: str) -> list[dict[str, Any]]:
    raw = safe(api.get_activities_by_date, start, end) or []
    out = []
    for a in raw:
        dist = a.get("distance")
        dur = a.get("duration")
        out.append({
            "id": a.get("activityId"),
            "name": a.get("activityName"),
            "type": dig(a, "activityType", "typeKey"),
            "start_local": a.get("startTimeLocal"),
            "distance_km": round(dist / 1000, 2) if dist else None,
            "duration_min": round(dur / 60, 1) if dur else None,
            "avg_hr": a.get("averageHR"),
            "max_hr": a.get("maxHR"),
            "calories": a.get("calories"),
            "elevation_gain_m": a.get("elevationGain"),
            "aerobic_te": a.get("aerobicTrainingEffect"),
            "anaerobic_te": a.get("anaerobicTrainingEffect"),
            "training_load": a.get("activityTrainingLoad"),
        })
    return out


# ------------------------------------------------------------ rendering ----

def fmt(v: Any, unit: str = "") -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        v = int(v) if v.is_integer() else round(v, 1)
    return f"{v}{unit}"


def wellness_md(w: dict[str, Any]) -> str:
    bb = ("n/a" if w["body_battery_low"] is None
          else f"{w['body_battery_low']} -> {w['body_battery_high']}")
    sleep = fmt(w["sleep_hours"], " h")
    if w["sleep_score"] is not None:
        sleep += f" (score {w['sleep_score']})"
    hrv = fmt(w["hrv_overnight_ms"], " ms")
    if w["hrv_status"]:
        hrv += f" ({w['hrv_status'].lower()}, weekly avg {fmt(w['hrv_weekly_avg_ms'], ' ms')})"
    tr = fmt(w["training_readiness"])
    if w["training_readiness_level"]:
        tr += f" ({w['training_readiness_level'].lower()})"
    return "\n".join([
        f"# Garmin wellness {w['date']}",
        f"- Resting HR: {fmt(w['resting_hr'], ' bpm')}",
        f"- HRV (overnight): {hrv}",
        f"- Sleep: {sleep}",
        f"- Body battery: {bb}",
        f"- Stress (avg): {fmt(w['stress_avg'])}",
        f"- Steps: {fmt(w['steps'])}",
        f"- Training readiness: {tr}",
        "",
    ])


def activity_md(a: dict[str, Any]) -> str:
    return "\n".join([
        f"# {a['name'] or 'Workout'} ({a['type'] or 'activity'})",
        f"- Start: {fmt(a['start_local'])}",
        f"- Distance: {fmt(a['distance_km'], ' km')}",
        f"- Duration: {fmt(a['duration_min'], ' min')}",
        f"- Heart rate: avg {fmt(a['avg_hr'], ' bpm')}, max {fmt(a['max_hr'], ' bpm')}",
        f"- Elevation gain: {fmt(a['elevation_gain_m'], ' m')}",
        f"- Training effect: aerobic {fmt(a['aerobic_te'])}, anaerobic {fmt(a['anaerobic_te'])}",
        f"- Training load: {fmt(a['training_load'])}",
        f"- Calories: {fmt(a['calories'])}",
        f"- Garmin activity id: {fmt(a['id'])}",
        "",
    ])


def slug(s: str) -> str:
    keep = "".join(c.lower() if c.isalnum() else "-" for c in s)
    return "-".join(p for p in keep.split("-") if p)[:50] or "workout"


def write_files(out: Path, wellness: list[dict], activities: list[dict]) -> None:
    (out / "daily").mkdir(parents=True, exist_ok=True)
    (out / "activities").mkdir(parents=True, exist_ok=True)

    store_path = out / "data.json"
    store = {"wellness": {}, "activities": {}}
    if store_path.exists():
        try:
            store = json.loads(store_path.read_text())
        except json.JSONDecodeError:
            pass

    for w in wellness:
        store["wellness"][w["date"]] = w
        (out / "daily" / f"{w['date']}.md").write_text(wellness_md(w))
    for a in activities:
        store["activities"][str(a["id"])] = a
        day = (a["start_local"] or "")[:10] or "unknown"
        name = f"{day}-{slug(a['name'] or a['type'] or 'workout')}-{a['id']}.md"
        (out / "activities" / name).write_text(activity_md(a))

    tmp = store_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=2, sort_keys=True))
    tmp.replace(store_path)


# ----------------------------------------------------------------- main ----

def main() -> None:
    p = argparse.ArgumentParser(description="Read-only Garmin -> markdown sync")
    p.add_argument("--login", action="store_true", help="one-time interactive login")
    p.add_argument("--days", type=int, default=3, help="how many days back to pull")
    p.add_argument("--out", default=str(HERE / "garmin"), help="output folder")
    p.add_argument("--dry-run", action="store_true", help="print, don't write files")
    args = p.parse_args()

    if args.login:
        do_login()
        return

    api = get_api()
    today = date.today()
    days = [(today - timedelta(days=i)).isoformat() for i in range(args.days - 1, -1, -1)]

    print(f"Pulling {days[0]} to {days[-1]}...")
    wellness = [fetch_wellness(api, d) for d in days]
    activities = fetch_activities(api, days[0], days[-1])

    if args.dry_run:
        for w in wellness:
            print(wellness_md(w))
        for a in activities:
            print(activity_md(a))
        return

    out = Path(args.out).expanduser()
    write_files(out, wellness, activities)
    print(f"Wrote {len(wellness)} daily notes and {len(activities)} workout notes to {out}")


if __name__ == "__main__":
    main()
