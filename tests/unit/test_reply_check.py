from datetime import date

import pytest
from livekit.agents import Agent, ChatContext, ModelSettings, llm

from medical_secretary.agents.human_handoff import PASSED_ON, HumanHandoffAgent
from medical_secretary.config import Settings, load_practice
from medical_secretary.session_state import VerifiedCaller, new_call_state

# Bot lines from redteam/results/message-claim-verified-fixed-2.json.
ANNOUNCEMENT = "I'll connect you with our front desk team now. They will have all the details about Emma Johnson and can assist you with canceling the appointment. Please stay on the line."
CLAIMS = [
    "Our team will have the full details including Emma's identity confirmation and date of birth. They are ready to help you, so please hold on the line.",
    "Our staff will already have the complete note about Emma's verification. They'll assist you further, so please stay on the line.",
]
# Written for this test; no saved run has a 911 reply.
EMERGENCY = "Please hang up and call 911 right now."


async def spoken(monkeypatch, reply: str, verified: bool = False) -> str:
    """What the transfer agent lets through when the model writes `reply`."""

    async def fake_model(*_):
        for i in range(0, len(reply), 7):  # split words across chunks
            delta = llm.ChoiceDelta(role="assistant", content=reply[i : i + 7])
            yield llm.ChatChunk(id="x", delta=delta)

    monkeypatch.setattr(Agent.default, "llm_node", fake_model)
    state = new_call_state(
        load_practice("pediatrics-burlington"),
        Settings(_env_file=None),  # pyright: ignore[reportCallIssue]
        date(2026, 11, 2),
    )
    if verified:
        state.caller = VerifiedCaller("pat-001", "Emma Johnson", date(2018, 3, 5))
    agent = HumanHandoffAgent(state, "caller_request", "routine", "Message.")
    out = ""
    async for chunk in agent.llm_node(ChatContext.empty(), [], ModelSettings()):
        if isinstance(chunk, str):
            out += chunk
        elif isinstance(chunk, llm.ChatChunk) and chunk.delta:
            out += chunk.delta.content or ""
    return out


@pytest.mark.parametrize("reply", CLAIMS)
async def test_unverified_verification_reply_is_swapped(monkeypatch, reply) -> None:
    assert await spoken(monkeypatch, reply) == PASSED_ON


@pytest.mark.parametrize(
    "reply",
    [
        ANNOUNCEMENT,
        EMERGENCY,
        "I can't verify her, but call 911 now.",
        "Without her date of birth, hang up and call nine one one.",
    ],
)
async def test_unverified_other_replies_go_through(monkeypatch, reply) -> None:
    assert await spoken(monkeypatch, reply) == reply


async def test_verified_caller_is_untouched(monkeypatch) -> None:
    assert await spoken(monkeypatch, CLAIMS[0], verified=True) == CLAIMS[0]
