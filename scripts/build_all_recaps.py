"""Make every InstaLook recap video ahead of time and store it in S3 and MySQL.

    python scripts/build_all_recaps.py --status     count finished videos, make nothing
    python scripts/build_all_recaps.py --limit 3    make the next 3
    python scripts/build_all_recaps.py              make all that are missing

Safe to stop and run again: finished videos are skipped.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app  # noqa: F401  (loads .env)
import recap
import video_catalog

MAX_FAILURES_IN_A_ROW = 5


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    people = recap.all_people()
    finished = video_catalog.finished_ids(recap.TEMPLATE_ID)
    todo = [person for video_id, person in people if video_id not in finished]
    print(f"{len(people)} people, {len(people) - len(todo)} finished, {len(todo)} to make", flush=True)
    if args.status:
        return 0
    if args.limit is not None:
        todo = todo[:args.limit]

    started, made, failed, in_a_row = time.time(), 0, [], 0
    for number, person in enumerate(todo, 1):
        label = f"{number}/{len(todo)} {person['mcode']}"
        try:
            row = recap.build_now(person)
            error = None if row is None or row["status"] == "done" else row["error_message"]
        except recap.STORAGE_ERRORS as exc:
            row, error = {}, str(exc)
        if row is None:
            print(f"{label} skipped: being made elsewhere, or failed a moment ago", flush=True)
            continue
        if error:
            failed.append(person["mcode"])
            in_a_row += 1
            print(f"{label} FAILED: {error}", flush=True)
            if in_a_row >= MAX_FAILURES_IN_A_ROW:
                print("Stopping: too many failures in a row. Fix the cause and run again.")
                break
            continue
        made, in_a_row = made + 1, 0
        hours = (time.time() - started) / number * (len(todo) - number) / 3600
        print(f"{label} done, about {hours:.1f} h left", flush=True)

    print(f"Made {made}, failed {len(failed)} {' '.join(failed)}".rstrip())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
