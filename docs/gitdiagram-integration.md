# GitDiagram Integration Contract

This document records the **verified** live interfaces exposed by GitDiagram (`https://github.com/ahmedkhaleel2004/gitdiagram` / `https://gitdiagram.com`), probed directly during Milestone 2 development.

## 1. Remote MCP Server (`https://gitdiagram.com/mcp`)

- **Transport:** Read-only Streamable HTTP (JSON-RPC 2.0, responds with `text/event-stream` `data: {...}` frames).
- **Authentication:** None required for querying pre-generated public diagrams. **RepoSketch never sends `GITHUB_TOKEN` to GitDiagram.**
- **MCP protocol version negotiated:** `2025-03-26` (`serverInfo.name = "gitdiagram"`, `version = "1.0.0"`).
- **Observed tools:**
  1. `get_repository_diagram` — read-only, returns a pre-generated diagram if one exists.
     - **Input schema:**
       ```json
       {
         "type": "object",
         "properties": {
           "repository": { "type": "string", "minLength": 1, "maxLength": 500 }
         },
         "required": ["repository"]
       }
       ```
     - **Observed output structure (found):**
       - `result._meta["com.gitdiagram/diagram"]`: `{ status: "found", repository, diagramUrl, githubUrl, stars, mermaid }`
       - `result.content[0].text`: Structured Markdown containing:
         - `# Architecture of <owner>/<repo> (GitDiagram)`
         - `## Explanation`
         - `## Components (N)` grouped under `### <Group Name>`
         - `## Connections (N)`
         - `## Mermaid diagram` (fenced ```` ```mermaid ```` block)
     - **Observed output structure (missing):**
       - `result._meta["com.gitdiagram/diagram"]`: `{ status: "missing", repository, diagramUrl, githubUrl, stars: null, mermaid: null }`
       - `result.content[0].text`: Message instructing the user to open `diagramUrl` in a browser to generate one.
  2. `find_repository_diagrams` — searches GitDiagram's library by owner/repo substring (not currently required by RepoSketch ingestion).

## 2. Markdown Endpoint (`https://gitdiagram.com/{owner}/{repo}.md`)

- **Found:** HTTP `200`, `Content-Type: text/markdown; charset=utf-8`. Contains a metadata header with `(last updated YYYY-MM-DD)`, Overview prose, and Mermaid diagram source.
- **Missing:** HTTP `404`, `Content-Type: text/markdown; charset=utf-8`, body states `"GitDiagram has no stored diagram of <owner>/<repo> yet."`.

## 3. Version & Commit Verification Limitations

- Neither the MCP tool nor the `.md` endpoint returns a **Git commit SHA**.
- Because the source commit cannot be verified, RepoSketch **always** marks hosted GitDiagram artifacts with `version_status = "unknown"` and `provider_commit_sha = null`.
- All Mermaid source is treated as **untrusted input**: `<script>` blocks and `click` directives are stripped/ignored before storage.

## 4. Provider Selection Strategy

Configured via `GITDIAGRAM_PROVIDER`:
- `auto` (default): calls MCP first; falls back to `.md` on transport/HTTP/parse errors (not when MCP explicitly reports `status = "missing"`).
- `mcp`: uses only `https://gitdiagram.com/mcp`.
- `markdown`: uses only `https://gitdiagram.com/{owner}/{repo}.md`.
- `disabled`: returns an explicit `unavailable` artifact without making network requests.

## 5. Manual Import & Future Local Generation

When hosted GitDiagram has no diagram, is rate-limited, or when a verified commit-pinned artifact is required, use `POST /api/repositories/{owner}/{repo}/architecture/import` with Mermaid source and/or structured components.

The `ArchitectureProvider` ABC (`backend/architecture/provider.py`) is designed so a future local GitDiagram generation backend can be plugged in without changing graph construction or API routes.
