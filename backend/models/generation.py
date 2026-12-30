"""Repository classification used during overview planning."""
from enum import Enum
from pydantic import BaseModel, Field

class RepositoryCategory(str, Enum):
    """Evidence-backed classification of a repository's primary software type."""

    WEB_APPLICATION = "web_application"
    MOBILE_APPLICATION = "mobile_application"
    API_SERVICE = "api_service"
    CLI_TOOL = "cli_tool"
    LIBRARY_OR_FRAMEWORK = "library_or_framework"
    MACHINE_LEARNING_PROJECT = "machine_learning_project"
    DEVELOPER_TOOLING = "developer_tooling"
    INFRASTRUCTURE = "infrastructure"
    OTHER_OR_UNKNOWN = "other_or_unknown"


class RepositoryClassification(BaseModel):
    """Result of deterministic repository classification with supporting reasons."""

    category: RepositoryCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    has_deployed_app_evidence: bool = False
    reasons: list[str] = Field(default_factory=list)
