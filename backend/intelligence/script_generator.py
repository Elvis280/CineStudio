"""Scene-level grounded script generator (delegated through shared VideoScene schema)."""

from __future__ import annotations

from pathlib import Path

from backend.intelligence.context_builder import GenerationContext
from backend.intelligence.provider import LLMProvider
from backend.models.storyboard import PlannedChapter, SceneTemplate, VideoScene

_PROMPTS_DIR = Path(__file__).parent / "prompts"


def _load_combined_prompt() -> str:
    sw = (_PROMPTS_DIR / "scriptwriter.md").read_text(encoding="utf-8")
    vd = (_PROMPTS_DIR / "visual_director.md").read_text(encoding="utf-8")
    return f"{sw}\n\n{vd}"


class ScriptGenerator:
    """Generates narration and declarative visual direction for a single scene."""

    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider
        self._system_prompt = _load_combined_prompt()

    async def generate_scene(
        self,
        context: GenerationContext,
        chapter: PlannedChapter,
        *,
        scene_id: str,
        template: SceneTemplate,
    ) -> VideoScene:
        scene_payload = dict(context.payload)
        scene_payload.update(
            {
                "scene_id": scene_id,
                "chapter_id": chapter.chapter_id,
                "chapter_title": chapter.title,
                "learning_objective": chapter.learning_objective,
                "explanation_scope": chapter.explanation_scope,
                "template": template.value,
                "chapter_component_ids": chapter.component_ids,
            }
        )
        return await self._provider.generate_structured(
            task_name="generate_scene",
            system_prompt=self._system_prompt,
            user_payload=scene_payload,
            response_model=VideoScene,
        )
