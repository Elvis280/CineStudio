# Scene Templates (`docs/scene-templates.md`)

Implemented in `renderer/src/templates/SceneTemplateRegistry.js`. Every template strictly escapes user/LLM text and never accepts executable HTML or JavaScript from an LLM.

| Template ID | Purpose | Mascot Default | Key Inputs |
|---|---|---|---|
| `mascot_intro` | Repository introduction and overview pills | Visible | `title`, `subtitle`, `summary`, `visual_elements` |
| `problem_solution` | Side-by-side problem → solution comparison | Visible | `problem_text`, `solution_text` |
| `tech_stack` | Evidence-backed technology logo cards (core separated from example/dev/test) | Visible | `technologies[]` (`name`, `context`, `version`, `role`) |
| `diagram_overview` | Full offline GitDiagram flowchart SVG | Hidden (full-width) | `architectureArtifact` |
| `diagram_focus` | Camera zoom/pan & highlight on specific architecture component(s) | Hidden (full-width) | `architectureArtifact`, `focus_component_ids[]` |
| `user_flow` | Sequential validated request or developer execution flow with doodles | Visible | `flow_steps[]` (`label`, `doodle`, `description`) |
| `code_walkthrough` | Local syntax-highlighted pinned source snippet (explicit unavailable notice if missing) | Hidden (full-width) | `code_snippet` (`path`, `code`, `start_line`, `highlight_lines`, `commit_sha`) |
| `app_screenshot` | Browser-framed local screenshot or explicit test-fixture placeholder | Visible | `screenshot` (`path`, `url`, `is_fixture`) |
| `mascot_outro` | Closing summary and takeaway pills | Visible | `title`, `subtitle`, `summary`, `visual_elements` |

## Dynamic Composition Builder
`renderer/src/engine/CompositionBuilder.js` consumes validated scene timelines, registries, and architecture artifacts to output:
- Self-contained HyperFrames HTML composition (`gsap.min.js` local, zero CDN)
- Deterministic `composition_manifest.json` metadata
- Strict path traversal protection via `resolveSafeOutputPath()`
