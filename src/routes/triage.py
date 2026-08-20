import os
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ..llm.client import call_model
from ..llm.mock import mock_classify
from ..llm.parse import parse_and_validate, quarantine
from ..llm.schema import Category, Team, TriageInput, TriageOutput, Urgency

router = APIRouter()

PROMPT_VERSION = "triage-v1"
PROMPT_PATH = Path(__file__).resolve().parent.parent.parent / "prompts" / "triage-v1.md"


def _load_system_prompt() -> str:
    return PROMPT_PATH.read_text()


# Kill-switch fallback: deterministic, safe, no model call. Routes everything
# to a human for manual triage rather than guessing.
KILL_SWITCH_FALLBACK = TriageOutput(
    category=Category.other,
    urgency=Urgency.normal,
    suggested_team=Team.support,
    confidence=0.0,
    reason="LLM triage is disabled; routed to support for manual review.",
)

# Stub mode: a fixed, schema-valid answer so the endpoint, validation and
# wiring can be developed and re-tested without spending a single model call.
STUB_RESPONSE = TriageOutput(
    category=Category.bug,
    urgency=Urgency.high,
    suggested_team=Team.engineering,
    confidence=0.87,
    reason="Stub response returned because LLM_STUB=1; no model was called.",
)


@router.post("/triage", response_model=TriageOutput)
def triage(payload: TriageInput) -> TriageOutput:
    # Kill switch: skip the model entirely, return a safe deterministic answer.
    if os.environ.get("LLM_ENABLED", "true").lower() == "false":
        return KILL_SWITCH_FALLBACK

    # Stub mode: skip the model entirely, return a fixed valid answer.
    if os.environ.get("LLM_STUB") == "1":
        return STUB_RESPONSE

    # Mock mode: skip the real model, but use keyword rules so different
    # inputs get different (still schema-valid) answers - lets the eval
    # script produce a real-looking score with zero network access and no
    # API key. Every mock answer is labeled as a mock in its `reason` field.
    if os.environ.get("LLM_MOCK") == "1":
        return mock_classify(payload.text)

    system_prompt = _load_system_prompt()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": payload.text},  # untrusted content stays in the user turn
    ]

    try:
        raw = call_model(messages, PROMPT_VERSION, repair_count=0)
    except Exception as e:
        raise HTTPException(status_code=504, detail=f"Model call failed or timed out: {e}")

    output, error = parse_and_validate(raw)
    if output is not None:
        return output

    # One repair retry: hand the model its own broken output and the exact error.
    repair_messages = messages + [
        {"role": "assistant", "content": raw},
        {
            "role": "user",
            "content": (
                f"Your previous answer was rejected for this reason: {error}. "
                "Return only corrected JSON matching the schema above. "
                "No prose, no code fences, no extra fields."
            ),
        },
    ]

    try:
        raw_repaired = call_model(repair_messages, PROMPT_VERSION, repair_count=1)
    except Exception as e:
        quarantine(payload.text, raw, f"repair call failed: {e}", PROMPT_VERSION)
        raise HTTPException(status_code=422, detail="Model output invalid; repair attempt also failed.")

    output, error = parse_and_validate(raw_repaired)
    if output is not None:
        return output

    quarantine(payload.text, raw_repaired, error, PROMPT_VERSION)
    raise HTTPException(status_code=422, detail=f"Model output still invalid after repair: {error}")
