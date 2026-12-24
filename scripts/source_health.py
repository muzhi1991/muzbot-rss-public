"""Track uninterrupted source outages across serialized publishing runs."""
import json
import os
from pathlib import Path
import sys
import time

GRACE_SECONDS = 72 * 3600
# EX_TEMPFAIL from the paired feed generators. Other failures stay fatal.
SOURCE_UNAVAILABLE = os.EX_TEMPFAIL


def output(name, value):
    if "GITHUB_OUTPUT" in os.environ:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            print(f"{name}={value}", file=stream)


def record(path, failed, now=None):
    """Keep first-failure times only for sources still unavailable."""
    if now is None:
        now = time.time()
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    current = {name: previous.get(name, now) for name in sorted(failed)}
    if current != previous:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current), encoding="utf-8")
        output("state_changed", "true")
    overdue = []
    for name, start in current.items():
        elapsed = now - start
        print(f"{name}: unavailable for {elapsed / 3600:.2f}h; retaining previous XML.")
        if elapsed >= GRACE_SECONDS:
            overdue.append(name)
    return overdue


def report(path, failed, ready):
    overdue = record(path, failed)
    output("ready", "true" if ready else "false")
    # Let healthy lifestyle feeds publish before failing the job.
    if overdue:
        output("overdue", ", ".join(overdue))


def pair_status(path, code):
    if code not in (0, SOURCE_UNAVAILABLE):
        raise SystemExit(code)
    report(path, ["rss-pair"] if code else [], ready=code == 0)


if __name__ == "__main__":
    pair_status(Path(sys.argv[1]), int(sys.argv[2]))
