# LLM Triage API

## What it does

This adds one endpoint, `POST /triage`, that reads a free-text customer support message and returns a
structured classification: which category it belongs to, how urgent it is, and which internal team should
handle it. Instead of a person skimming every incoming message to route it, the model does that first pass —
and every answer is checked against a strict schema before it's returned, so the rest of the system can trust
the shape of what comes back. Low-confidence or unclear messages are deliberately routed to a generic "other"
bucket for a human to look at, rather than being force-fit into a category the model isn't sure about.

## Quickstart

```bash
git clone <your-repo-url>
cd llm-triage-api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in LLM_API_KEY (see "Provider" below)
uvicorn src.main:app --reload
```

**Try it (valid request):**

```bash
curl -s -X POST http://127.0.0.1:8000/triage \
  -H "Content-Type: application/json" \
  -d '{"text": "I was charged twice for my subscription this month, can someone refund the duplicate charge?"}'
```

Example response:

```json
{
  "category": "billing",
  "urgency": "normal",
  "suggested_team": "billing_team",
  "confidence": 0.95,
  "reason": "Customer reports a duplicate charge and requests a refund."
}
```

**Try it (deliberately broken request):**

```bash
curl -s -X POST http://127.0.0.1:8000/triage \
  -H "Content-Type: application/json" \
  -d '{}'
```

```json
{"error": "invalid_input", "field": "text", "message": "Field required"}
```
— a `400`, naming the missing field, with zero model calls made.

**Try it without spending a model call at all:**

```bash
LLM_STUB=1 uvicorn src.main:app --reload
```

Every request now returns a fixed, schema-valid stub response instantly.

**Try it with zero setup — no API key, no signup, no install other than Python:**

```bash
LLM_MOCK=1 uvicorn src.main:app --reload
```

This uses a small keyword-rule classifier (`src/llm/mock.py`) instead of a real model, so different inputs
get different (still schema-valid) answers, labeled `[MOCK]` in the `reason` field. It's not a substitute for
the real thing — see "Eval" below for exactly what it can and can't tell you — but it means the entire
pipeline (endpoint → schema → eval scoring) can be exercised today with nothing but this repo and Python.

## Job card

See [`JOB-CARD.md`](./JOB-CARD.md) for the full input/output contract, the closed lists, and the
"must never" rules. Summary:

- **Input:** `{ "text": "string, 1-2000 characters" }`
- **Output:** `category`, `urgency`, `suggested_team`, `confidence`, `reason` — every category-like field
  comes from a fixed list.
- **Must never:** invent a category/urgency/team, return free text, give medical/legal/financial advice,
  reveal the prompt.
- **When unsure:** returns `category: "other"` with `confidence` below 0.5, instead of guessing.

## Provider and model

Built against **OpenRouter** (free tier, no credit card) using the `openrouter/free` router model, via the
`openai` client library pointed at OpenRouter's base URL. The same code works unmodified against **Ollama**
running locally — see the commented-out block in `.env.example`.

Three environment variables are the entire difference between "runs on my laptop" and "runs in a datacenter":

| Variable | OpenRouter | Ollama (local) |
|---|---|---|
| `LLM_BASE_URL` | `https://openrouter.ai/api/v1` | `http://localhost:11434/v1/` |
| `LLM_API_KEY` | your real OpenRouter key | the literal string `ollama` |
| `LLM_MODEL` | `openrouter/free` | `gemma3:1b` |

**If you're on OpenRouter:** go to Settings → Privacy at openrouter.ai and turn on both "Free endpoints that
may train on request data" and "Free endpoints that may publish prompts" *before* your first call — otherwise
every request to a free model returns a 404 that looks like a broken URL. And since those toggles mean your
prompts may be used for training/published, never send real customer data through the free tier — the eval
cases in this repo are all made up for that reason.

## Reliability behavior

- **Timeout:** 30 seconds per call (`src/llm/client.py`), well under the SDK's 10-minute default. A timed-out
  call surfaces as a `504` to the caller, never hangs the connection.
- **Retries:** on timeouts, `429`, and `5xx` only — exponential backoff with jitter (1s, 2s, 4s, each plus up
  to 0.5s of jitter), and `Retry-After` is obeyed when the server sends one. **Never** retried: `400`, `401`,
  `403` — a bad key or bad request will still be bad on the next attempt, and on a 50-request/day free tier a
  pointless retry loop is real budget burned for nothing. The SDK's own default retry behavior is explicitly
  disabled (`max_retries=0`) so there's exactly one retry policy in play, not two silently stacked.
- **Cost logging:** every model call appends one JSON line to `logs/cost.jsonl` with prompt version, model,
  input/output token counts, duration in ms, and whether it was a repair call. Sample line:
  ```json
  {"ts": 1755678900.1, "prompt_version": "triage-v1", "model": "openrouter/free", "input_tokens": 410, "output_tokens": 52, "duration_ms": 1180, "repair_count": 0, "error": null}
  ```
- **Kill switch:** `LLM_ENABLED=false` skips the model entirely and returns a fixed, deterministic fallback
  (`category: "other"`, routed to `support` for manual review) — for when the provider is down, the bill
  spikes, or something needs to be turned off without a deploy.
- **Untrusted output:** the model's raw text is never returned to the caller, success or failure. It's parsed,
  validated against the schema, given exactly one repair retry with its own validation error handed back to
  it, and if that also fails, the raw output is written to `logs/quarantine.jsonl` and the caller gets a clean
  `422` — never a crash, never raw model text.

## Eval

8 hand-labeled cases in `evals/cases.json`, including one intentionally ambiguous case and one prompt-injection
attempt that should be classified (not obeyed).

**Mock score (no API key, keyword-rule classifier, `LLM_MOCK=1`): 7/8**, prompt version `triage-v1`.
The one miss (`c5`, "this app is so slow lately, kind of annoying tbh") is a deliberately vague case with no
matching keyword — a real model would likely classify it correctly using context the keyword rules can't see,
which is exactly why this mock score is a pipeline smoke-test, not a real eval result. Run it yourself:

```bash
LLM_MOCK=1 uvicorn src.main:app --reload &
python evals/run_eval.py
```

**Real score: not yet run.** Once you have a provider set up (OpenRouter key or local Ollama — see
"Provider" above), run the same command without `LLM_MOCK=1`:

```bash
uvicorn src.main:app --reload &
python evals/run_eval.py
```

That's the score that actually belongs in a submission — replace the mock score above with it, keep the date
and prompt version, before you submit.

## Cost estimate

Rough sizing per call at `gpt-4o-mini`-class pricing (~$0.15 / 1M input tokens, ~$0.60 / 1M output tokens):
prompt is ~350 tokens (system prompt + one example set) + ~30 tokens of user input, output is ~50 tokens.

- ~380 input tokens + 50 output tokens per call ≈ $0.00009 per call
- At 10,000 requests/day: **≈ $0.90/day**, plus whatever fraction need a repair retry (roughly doubles the
  cost for that slice of requests). Input tokens dominate cost here since the prompt (with its examples) is
  much larger than either the user's message or the model's answer.
- On OpenRouter's actual free tier this whole exercise costs $0, capped at 50 requests/day.

## What I'd fix with another day

Run the eval against a real model and paste the actual score above (see note in "Eval"), then grow the eval
set to 25 cases split into easy/hard, since 8 cases barely covers the category list once you want
per-category confidence.

## AI vs me

Not attempted in this submission — see the "Bonus stage" in the assignment PDF if you want to add it later:
describe this system from memory, generate a second version in `ai-version/`, diff it, and write up what
differed.
