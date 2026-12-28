"""Visual director helpers constraining templates and architecture/asset grounding."""

from __future__ import annotations

from backend.models.storyboard import SceneTemplate

ALLOWED_TEMPLATES: frozenset[SceneTemplate] = frozenset(SceneTemplate)


def resolve_scene_templates(
    suggested: list[SceneTemplate],
    *,
    architecture_available: bool,
    has_deployed_app_evidence: bool,
) -> list[SceneTemplate]:
    """Filter or adapt suggested templates so unsupported assets are never fabricated."""
    resolved: list[SceneTemplate] = []
    for tmpl in suggested:
        if tmpl in {SceneTemplate.DIAGRAM_OVERVIEW, SceneTemplate.DIAGRAM_FOCUS} and not architecture_available:
            resolved.append(SceneTemplate.PROBLEM_SOLUTION)
            continue
        if tmpl == SceneTemplate.APP_SCREENSHOT and not has_deployed_app_evidence:
            continue
        if tmpl in ALLOWED_TEMPLATES:
            resolved.append(tmpl)

    if not resolved:
        resolved.append(SceneTemplate.PROBLEM_SOLUTION)
    return resolved
