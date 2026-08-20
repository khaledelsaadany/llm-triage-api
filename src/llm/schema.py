"""
Output schema for the /triage endpoint.

This file is the single source of truth for "what a valid answer looks like".
It is written BEFORE any model call is made (Stage 1), and every model
response is validated against it (Stage 3) before it is allowed to leave
the service.
"""
from enum import Enum
from pydantic import BaseModel, Field


class Category(str, Enum):
    billing = "billing"
    bug = "bug"
    feature = "feature"
    access = "access"
    other = "other"


class Urgency(str, Enum):
    low = "low"
    normal = "normal"
    high = "high"
    critical = "critical"


class Team(str, Enum):
    support = "support"
    engineering = "engineering"
    billing_team = "billing_team"
    security = "security"


class TriageInput(BaseModel):
    """What the caller sends us. Validated before any model call happens."""
    text: str = Field(..., min_length=1, max_length=2000)


class TriageOutput(BaseModel):
    """What the model must produce, and what we guarantee to the caller."""
    category: Category
    urgency: Urgency
    suggested_team: Team
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str = Field(..., min_length=1, max_length=300)

    class Config:
        extra = "forbid"  # a model adding surprise fields is a validation failure, not a feature
