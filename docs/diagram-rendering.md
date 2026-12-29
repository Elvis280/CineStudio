# Diagram Rendering & Sanitization (`docs/diagram-rendering.md`)

Implemented in `renderer/src/diagrams/mermaidSanitizer.js` and `renderer/src/diagrams/DiagramRenderer.js`.

## Untrusted Mermaid Sanitization
Before parsing or rendering, `sanitizeMermaidSource()` blocks:
- `click` directives
- `href` directives
- `%%{init:...}%%` configuration directives
- `<script>`, `<iframe>`, `<object>`, `<embed>` tags
- `javascript:`, `vbscript:`, `data:text/html` URIs
- Inline event handlers (`on*=`)
- External `<a>` tags (inner text preserved)

## Explicit Component ID Mapping
Knowledge graph component IDs (`comp:flask_application`) are never assumed to match Mermaid node IDs (`node_flask_application`). `mapComponentsToNodes()` resolves mappings in order:
1. `explicit_mermaid_id`
2. `exact_id`
3. `slug_match` (`comp:*` and `node_*` stripped)
4. `label_match`

Every mapping records `validated: true|false` and `matchType`.

## Large Diagrams & Camera Focus
Diagrams with more than 10 nodes set `isLargeDiagram: true`. `computeCameraTransform()` computes deterministic `(tx, ty, scale)` transforms clamped to `[0.55, 1.65]` so focused regions remain legible at `1920×1080`.

## Version Uncertainty & Fallback
- Rendered SVGs carry `data-version-status` (e.g., `unknown` when GitDiagram does not report a commit SHA).
- If Mermaid source is empty or unparseable, `renderArchitectureDiagram()` produces an explicit metadata-only fallback (`data-is-fallback="true"`) without fabricating relationships.

## Limitations
- The offline parser currently targets `flowchart` / `graph` (`TD`/`TB`/`LR`/`RL`/`BT`) syntax with subgraphs, node shapes, and standard edges rather than arbitrary Mermaid diagram families (sequence/gantt/mindmap).
