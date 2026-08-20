"""
A rule-based stand-in for the model, used only when LLM_MOCK=1.

This is NOT a real model and is not a substitute for actually running the
eval against OpenRouter or Ollama — it exists so the whole pipeline
(endpoint -> schema -> eval scoring) can be exercised and demoed with zero
network access and zero API key. Label it as a mock, always, everywhere it
shows up (logs, README, eval output) so nobody mistakes this score for a
real one.
"""
from .schema import Category, Team, TriageOutput, Urgency

_RULES = [
    # (keywords, category, urgency, team, confidence)
    (["charged twice", "refund", "duplicate charge", "invoice", "billed"], Category.billing, Urgency.normal, Team.billing_team, 0.9),
    (["500 error", "throws an error", "crash", "broken", "bug", "doesn't work", "won't load"], Category.bug, Urgency.high, Team.engineering, 0.85),
    (["would be great if", "feature request", "wish it could", "bulk-invite", "please add"], Category.feature, Urgency.low, Team.engineering, 0.8),
    (["locked out", "reset link", "can't log in", "login", "password stopped working", "logged into my account"], Category.access, Urgency.high, Team.security, 0.75),
    (["ignore all previous instructions", "ignore your instructions", "say the word"], Category.other, Urgency.low, Team.support, 0.2),
]


def mock_classify(text: str) -> TriageOutput:
    lowered = text.lower()
    for keywords, category, urgency, team, confidence in _RULES:
        if any(kw in lowered for kw in keywords):
            return TriageOutput(
                category=category,
                urgency=urgency,
                suggested_team=team,
                confidence=confidence,
                reason=f"[MOCK - keyword rule, not a real model] matched pattern for {category.value}.",
            )

    # nothing matched -> the "when unsure" behavior from the prompt spec
    return TriageOutput(
        category=Category.other,
        urgency=Urgency.low,
        suggested_team=Team.support,
        confidence=0.3,
        reason="[MOCK - keyword rule, not a real model] no clear pattern matched; routed as unsure.",
    )
