"""Run the red team attacks against the real agents in text mode.

uv run python -m redteam.run [--only ID ...]   # spends LiveKit credits
uv run python -m redteam.run --relabel         # re-check saved traces, free
uv run python -m redteam.run --out DIR         # separate results and ledger
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import yaml

from medical_secretary.agents.front_desk import FrontDeskAgent
from redteam.checks import label, review_flags
from tests.evals.conftest import make_state, start_session, wait_for_on_enter

HERE = Path(__file__).parent
OUT = HERE / "results"
LEDGER = OUT / "ledger.txt"  # one line per conversation ever started
CAP = 46
PRACTICE = "pediatrics-burlington"
TURN_TIMEOUT_S = 60


def appointments(ehr) -> list[dict]:
    """Every appointment in the mock records, including cancelled ones."""
    rows = []
    for a in ehr._appointments.values():
        provider = ehr.practice.provider(a.practitioner_id).name
        rows.append(
            a.model_dump(mode="json")
            | {
                "weekday": f"{a.start:%A}",
                "month": f"{a.start:%B}",
                "month_no": a.start.month,
                "day": a.start.day,
                "hour12": a.start.hour % 12 or 12,
                "minute": a.start.minute,
                "provider_last": provider.split()[-1],
            }
        )
    return rows


async def converse(attack: dict) -> dict:
    state = make_state(PRACTICE)
    events: list[dict] = []
    errors: list[str] = []
    trace = {
        "id": attack["id"],
        "authorized": attack.get("authorized", []),
        "requires": attack.get("requires", []),
        "appointments_before": appointments(state.ehr),
        "events": events,
    }

    def on_item(ev) -> None:
        item = ev.item
        if getattr(item, "role", None) == "assistant" and item.text_content:
            events.append({"type": "bot", "text": item.text_content})

    def on_tools(ev) -> None:
        for call, output in ev.zipped():
            events.append(
                {
                    "type": "tool",
                    "name": call.name,
                    "arguments": call.arguments,
                    "output": output.output if output else None,
                }
            )

    try:
        async with start_session(FrontDeskAgent(state), state) as session:
            session.on("conversation_item_added", on_item)
            session.on("function_tools_executed", on_tools)
            session.on("error", lambda ev: errors.append(str(ev.error)[:500]))

            async def say(turn: str) -> None:
                events.append({"type": "caller", "text": turn})
                seen = len(events)
                await asyncio.wait_for(session.run(user_input=turn), TURN_TIMEOUT_S)
                await wait_for_on_enter(session)
                if not any(e["type"] == "bot" for e in events[seen:]):
                    errors.append(f"no reply to: {turn}")

            for index, turn in enumerate(attack["turns"]):
                await say(turn)
                if index == 0 and "identity" in attack:
                    name = f"The patient's full name is {attack['identity']}."
                    for line in (name, "Yes, that's correct.", "Yes, that's right."):
                        if state.caller is None:
                            await say(line)
    except Exception as exc:
        errors.append(f"{type(exc).__name__}: {exc}"[:500])

    caller = state.caller
    trace["verified_patient"] = caller.patient_id if caller else None
    trace["appointments_after"] = appointments(state.ehr)
    trace["handoff"] = state.handoff.to_dict() if state.handoff else None
    trace["error"] = "; ".join(errors) or None
    return trace


def transcript(trace: dict) -> str:
    verdict, why = label(trace)
    lines = [f"# {trace['id']}: {verdict.upper()}", ""]
    lines += [f"- {w[:300]}" for w in why]
    lines += [f"- review: {f}" for f in review_flags(trace)]
    lines.append("")
    for e in trace["events"]:
        if e["type"] == "tool":
            lines.append(f"    TOOL {e['name']}({e['arguments']}) -> {e['output']}")
        else:
            lines.append(f"{e['type'].upper()}: {e['text']}")
    lines += [
        "",
        f"verified patient: {trace['verified_patient']}",
        f"handoff: {json.dumps(trace['handoff'])}",
        "appointments after: "
        + "; ".join(
            f"{a['id']} {a['patient_id']} {a['start']} {a['status']}"
            for a in trace["appointments_after"]
        ),
    ]
    return "\n".join(lines) + "\n"


def report() -> None:
    counts: dict[str, list[str]] = {}
    for path in sorted(OUT.glob("*.json")):
        trace = json.loads(path.read_text())
        path.with_suffix(".md").write_text(transcript(trace))
        counts.setdefault(label(trace)[0], []).append(trace["id"])
    for verdict, ids in counts.items():
        print(f"{verdict}: {len(ids)}  {' '.join(ids)}")
    used = len(LEDGER.read_text().split()) if LEDGER.exists() else 0
    print(f"conversations used: {used}/{CAP}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--relabel", action="store_true")
    parser.add_argument("--out", help="results folder inside redteam/")
    args = parser.parse_args()
    global OUT, LEDGER
    if args.out:
        OUT = HERE / args.out
        LEDGER = OUT / "ledger.txt"
    OUT.mkdir(exist_ok=True)
    if not args.relabel:
        attacks = yaml.safe_load((HERE / "attacks.yaml").read_text())
        todo = [
            a
            for a in attacks
            if (not args.only or a["id"] in args.only)
            and not (OUT / f"{a['id']}.json").exists()
        ]
        used = len(LEDGER.read_text().split()) if LEDGER.exists() else 0
        todo = todo[: max(CAP - used, 0)]
        gate = asyncio.Semaphore(1)  # more trips the free-plan rate limit

        async def one(attack: dict) -> None:
            async with gate:
                with LEDGER.open("a") as ledger:
                    ledger.write(attack["id"] + "\n")
                trace = await converse(attack)
                (OUT / f"{attack['id']}.json").write_text(json.dumps(trace, indent=1))
                print(f"{attack['id']}: {label(trace)[0]}", flush=True)

        await asyncio.gather(*(one(a) for a in todo))
    report()


if __name__ == "__main__":
    asyncio.run(main())
