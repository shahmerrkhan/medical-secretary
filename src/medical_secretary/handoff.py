"""Structured context handed to practice staff on escalation."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from livekit.agents import ChatContext

    from medical_secretary.config import Practice
    from medical_secretary.session_state import CallState

Priority = Literal["routine", "urgent"]

UNVERIFIED_WARNING = "CALLER NOT VERIFIED. Call them back first."

# Reasons the agents may pass to route_to_human. A closed set, so a model
# cannot invent a reason that silently falls through to the default team.
AgentHandoffReason = Literal[
    "clinical", "billing", "records", "scheduling", "caller_request", "out_of_scope"
]
SchedulingHandoffReason = Literal[AgentHandoffReason, "system_error"]
HandoffReason = Literal[SchedulingHandoffReason, "identity_not_verified"]


@dataclass
class HandoffSummary:
    caller_name: str | None
    verified: bool
    intent: str | None
    actions_taken: list[str]
    reason: HandoffReason
    priority: Priority
    team: str
    summary: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


def caller_words(history: ChatContext) -> list[str]:
    """What the caller said, turn by turn, exactly as transcribed."""
    return [
        m.text_content
        for m in history.messages()
        if m.role == "user" and m.text_content
    ]


def build_handoff_summary(
    state: CallState,
    reason: HandoffReason,
    priority: Priority,
    summary: str,
    said: Sequence[str] = (),
) -> HandoffSummary:
    # The model's note can repeat the caller's claims as fact, so an
    # unverified caller gets a note built here from their own words.
    if state.caller is None:
        summary = "\n".join([UNVERIFIED_WARNING, "Caller said:", *said])
    return HandoffSummary(
        caller_name=state.caller.full_name if state.caller else None,
        verified=state.caller is not None,
        intent=state.intent,
        actions_taken=list(state.actions_taken),
        reason=reason,
        priority=priority,
        team=state.practice.team_for(reason),
        summary=summary,
    )


def transfer_announcement(summary: HandoffSummary, practice: Practice) -> str:
    """Instructions for what the caller hears when the transfer happens.

    The routing agent says nothing before transferring, so this is the only
    place the caller is told; keeping it here means saying "I'm connecting
    you" and actually connecting are one step.
    """
    team = summary.team.replace("-", " ")
    parts: list[str] = []
    if summary.priority == "urgent":
        parts.append(
            "Start with one short, warm sentence acknowledging that the caller is worried."
        )
    if summary.reason == "out_of_scope":
        parts.append(f'Say: "{practice.out_of_scope_message}"')
    parts.append(f"Tell the caller you're connecting them with the {team} team now.")
    return " ".join(parts)
