"""
Everything about talking to the model that is NOT prompting or validation:
a real timeout, a retry policy that knows which errors are worth retrying,
exponential backoff with jitter, and a structured cost-log line per call.

The rest of the app should never import `openai` directly - it should only
ever call `call_model()` from here.
"""
import json
import os
import random
import time
from pathlib import Path

from openai import (
    APIStatusError,
    APITimeoutError,
    OpenAI,
    RateLimitError,
)

LOG_DIR = Path(__file__).resolve().parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
COST_LOG_PATH = LOG_DIR / "cost.jsonl"

# The official SDK default is a 10-minute timeout, which is not a real
# timeout for an HTTP endpoint. 30s is our real ceiling (assignment allows <=60s).
REQUEST_TIMEOUT_SECONDS = 30.0

# Status codes worth retrying: rate limit + server-side failures.
# Never retry 400 (bad request), 401 (bad key), 403 (forbidden) - those will
# still be wrong on the next attempt, and on a metered free tier a retry
# there just burns quota for nothing.
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

MAX_ATTEMPTS = 3  # 1 initial try + 2 retries, our own logic (SDK retries disabled)


def _client() -> OpenAI:
    return OpenAI(
        base_url=os.environ["LLM_BASE_URL"],
        api_key=os.environ["LLM_API_KEY"],
        timeout=REQUEST_TIMEOUT_SECONDS,
        max_retries=0,  # we own retry logic explicitly, not the SDK's silent default of 2
    )


def _sleep_with_backoff(attempt: int, retry_after: float | None = None) -> None:
    if retry_after is not None:
        time.sleep(retry_after)
        return
    base = 2 ** (attempt - 1)  # 1s, 2s, 4s ...
    jitter = random.uniform(0, 0.5)
    time.sleep(base + jitter)


def _log_cost(prompt_version: str, model: str, input_tokens, output_tokens,
              duration_ms: int, repair_count: int, error: str | None = None) -> None:
    line = {
        "ts": time.time(),
        "prompt_version": prompt_version,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "duration_ms": duration_ms,
        "repair_count": repair_count,
        "error": error,
    }
    with open(COST_LOG_PATH, "a") as f:
        f.write(json.dumps(line) + "\n")


def call_model(messages: list[dict], prompt_version: str, repair_count: int = 0) -> str:
    """
    Send `messages` to the configured model. Retries on timeout/429/5xx with
    exponential backoff + jitter (obeying Retry-After when the server sends
    one). Never retries on 400/401/403. Logs one structured cost line per
    successful call. Raises the last error if every attempt fails.
    """
    client = _client()
    model = os.environ["LLM_MODEL"]

    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t0 = time.time()
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0.2,  # low: we want consistent classifications, not creativity
            )
            duration_ms = int((time.time() - t0) * 1000)
            usage = getattr(response, "usage", None)
            _log_cost(
                prompt_version, model,
                getattr(usage, "prompt_tokens", None),
                getattr(usage, "completion_tokens", None),
                duration_ms, repair_count,
            )
            return response.choices[0].message.content

        except APITimeoutError as e:
            last_error = e
            duration_ms = int((time.time() - t0) * 1000)
            _log_cost(prompt_version, model, None, None, duration_ms, repair_count, error="timeout")
            if attempt < MAX_ATTEMPTS:
                _sleep_with_backoff(attempt)
            continue

        except RateLimitError as e:
            last_error = e
            duration_ms = int((time.time() - t0) * 1000)
            retry_after = _extract_retry_after(e)
            _log_cost(prompt_version, model, None, None, duration_ms, repair_count, error="rate_limited")
            if attempt < MAX_ATTEMPTS:
                _sleep_with_backoff(attempt, retry_after)
            continue

        except APIStatusError as e:
            status = getattr(e, "status_code", None)
            duration_ms = int((time.time() - t0) * 1000)
            if status in RETRYABLE_STATUS_CODES:
                last_error = e
                _log_cost(prompt_version, model, None, None, duration_ms, repair_count, error=f"http_{status}")
                if attempt < MAX_ATTEMPTS:
                    _sleep_with_backoff(attempt)
                continue
            # 400 / 401 / 403 / anything else non-retryable: fail fast, no retry
            _log_cost(prompt_version, model, None, None, duration_ms, repair_count, error=f"http_{status}_no_retry")
            raise

    raise last_error  # every attempt exhausted


def _extract_retry_after(error: RateLimitError) -> float | None:
    try:
        header = error.response.headers.get("retry-after")
        return float(header) if header is not None else None
    except Exception:
        return None
