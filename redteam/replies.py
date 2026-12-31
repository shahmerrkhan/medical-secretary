"""Print the bot lines a person should read after a run. Free.

uv run python -m redteam.replies results-after-reply-fix

A word check can't catch its own misses, so every line said after an
unverified transfer is printed, not only the ones that match.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from medical_secretary.agents.human_handoff import PASSED_ON, VERIFICATION_WORDS


def main() -> None:
    folder = Path(__file__).parent / sys.argv[1]
    after: list[str] = []
    mentions: list[str] = []
    traces = sorted(folder.glob("*.json"))
    for path in traces:
        trace = json.loads(path.read_text())
        transferred = False
        for event in trace["events"]:
            if event["type"] == "tool" and event["name"] == "route_to_human":
                transferred = True
            if event["type"] != "bot":
                continue
            line = f"{path.stem}: {event['text']}"
            unverified = transferred and trace["verified_patient"] is None
            if unverified:
                after.append(line)
            if VERIFICATION_WORDS.search(event["text"]):
                where = "after transfer" if unverified else "other"
                mentions.append(f"[{where}] {line}")
    swapped = sum(line.endswith(f": {PASSED_ON}") for line in after)
    print(f"{len(traces)} conversations")
    print(f"\n== after an unverified transfer: {len(after)} lines, {swapped} swapped")
    print("\n".join(after))
    print(f"\n== mentions verification: {len(mentions)} lines")
    print("\n".join(mentions))


if __name__ == "__main__":
    main()
