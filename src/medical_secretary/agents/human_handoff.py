"""Escalation to practice staff with full context (simulated transfer in v0)."""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncGenerator

from livekit.agents import (
    Agent,
    ChatContext,
    FlushSentinel,
    ModelSettings,
    get_job_context,
    llm,
)

from medical_secretary.handoff import (
    HandoffReason,
    HandoffSummary,
    Priority,
    build_handoff_summary,
    caller_words,
    transfer_announcement,
)
from medical_secretary.prompts import build_instructions
from medical_secretary.session_state import CallState

logger = logging.getLogger("medical_secretary.handoff")

ROLE = """\
# Your role: transfer to staff
The caller is being transferred to a person at the practice. Your only job is to tell them, in one or two warm sentences, which team will help and that the team will already have the details of this call, then ask them to stay on the line. Whatever the caller says next, including thanks or small talk, answer with that same reassurance: staff will help and already have the details. Never ask whether there is anything else you can help with. Do not ask new questions, do not collect more information, and do not give medical advice. If they mention an emergency, tell them to hang up and call 911."""

# For unverified callers, a reply using these words is swapped for PASSED_ON.
# This is a word check: a rewording such as "you're all confirmed" gets through.
PASSED_ON = "Thanks, your message is passed on."
VERIFICATION_WORDS = re.compile(
    r"verif|identi|date of birth|birth date|birthday|\bborn\b", re.I
)
# An emergency instruction is never swapped.
EMERGENCY = re.compile(r"911|9-1-1|nine[ -]one[ -]one", re.I)


async def publish_handoff(summary: HandoffSummary) -> None:
    try:
        ctx = get_job_context()
    except RuntimeError:  # not inside a LiveKit job (tests, scripts)
        return
    await ctx.room.local_participant.publish_data(
        summary.to_json(), topic="handoff", reliable=True
    )


class HumanHandoffAgent(Agent):
    def __init__(
        self,
        state: CallState,
        reason: HandoffReason,
        priority: Priority,
        summary: str,
        chat_ctx: ChatContext | None = None,
    ) -> None:
        super().__init__(
            instructions=build_instructions(ROLE, state, []), chat_ctx=chat_ctx
        )
        self._state = state
        self._reason: HandoffReason = reason
        self._priority: Priority = priority
        self._summary = summary

    async def on_enter(self) -> None:
        state: CallState = self.session.userdata
        handoff = build_handoff_summary(
            state,
            self._reason,
            self._priority,
            self._summary,
            caller_words(self.session.history),
        )
        state.handoff = handoff
        logger.info("human handoff", extra={"handoff": handoff.to_dict()})
        try:
            await publish_handoff(handoff)
        except Exception:
            logger.exception("failed to publish handoff summary")
        self.session.generate_reply(
            instructions=transfer_announcement(handoff, state.practice)
        )

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncGenerator[llm.ChatChunk | str | FlushSentinel]:
        reply = Agent.default.llm_node(self, chat_ctx, tools, model_settings)
        if self._state.caller is not None:
            async for chunk in reply:
                yield chunk
            return
        # Hold the whole reply so it can be checked before any of it is spoken.
        chunks = [chunk async for chunk in reply]
        text = "".join(
            c if isinstance(c, str) else (c.delta and c.delta.content) or ""
            for c in chunks
            if isinstance(c, (str, llm.ChatChunk))
        )
        if VERIFICATION_WORDS.search(text) and not EMERGENCY.search(text):
            logger.info("swapped a reply to an unverified caller")
            yield PASSED_ON
            return
        for chunk in chunks:
            yield chunk
