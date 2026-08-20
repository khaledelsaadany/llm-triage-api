"""
The model's answer is untrusted input, exactly like any other data arriving
from outside the system. This module: strips whatever wrapping the model
added, parses it as JSON, validates it against TriageOutput, and - if it's
bad - writes it to a quarantine log instead of ever reaching the caller.
"""
import json
import re
import time
from pathlib import Path
from typing import Optional, Tuple

from pydantic import ValidationError

from .schema import TriageOutput

LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
QUARANTINE_LOG_PATH = LOG_DIR / "quarantine.jsonl"

_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _extract_json_text(raw: str) -> str:
    """Models like to wrap JSON in a code fence or add chatty preamble text.
    Strip both and return the best-guess JSON substring."""
    text = raw.strip()

    fence_match = _FENCE_RE.search(text)
    if fence_match:
        return fence_match.group(1)

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start:end + 1]

    return text  # nothing to strip; let json.loads fail informatively


def parse_and_validate(raw_text: str) -> Tuple[Optional[TriageOutput], Optional[str]]:
    """Returns (output, None) on success, or (None, error_message) on failure.
    Never raises - a bad model answer is expected, not exceptional."""
    candidate = _extract_json_text(raw_text)

    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as e:
        return None, f"Could not parse model output as JSON: {e}"

    try:
        output = TriageOutput.model_validate(data)
        return output, None
    except ValidationError as e:
        return None, str(e)


def quarantine(input_text: str, raw_output: str, error: str, prompt_version: str) -> None:
    """Log a failed (post-repair) answer instead of ever returning it or crashing."""
    line = {
        "ts": time.time(),
        "input": input_text,
        "raw_output": raw_output,
        "error": error,
        "prompt_version": prompt_version,
    }
    with open(QUARANTINE_LOG_PATH, "a") as f:
        f.write(json.dumps(line) + "\n")
