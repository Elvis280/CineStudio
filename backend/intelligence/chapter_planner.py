"""Educational chapter planner backed by the configured LLMProvider."""

from __future__ import annotations

from pathlib import Path

from backend.intelligence.context_builder import GenerationContext
from backend.intelligence.provider import LLMProvider
from backend.models.generation import GenerationMode
from backend.models.storyboard import ChapterPlan

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_prompt(filename: str) -> str:
    path = _PROMPTS_DIR / filename
    return path.read_text(encoding="utf-8") if path.exists() else ""


class ChapterPlanner:
    """Produces an ordered educational ChapterPlan adapted to the repository type."""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    async def plan(self, context: GenerationContext) -> ChapterPlan:
        prompt_file = (
            "component_planner.md"
            if context.mode == GenerationMode.COMPONENT_DEEP_DIVE
            else "overview_planner.md"
        )
        system_prompt = _load_prompt(prompt_file)
        return await self._provider.generate_structured(
            task_name="plan_chapters",
            system_prompt=system_prompt,
            user_payload=context.payload,
            response_model=ChapterPlan,
        )
