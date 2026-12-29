# Application Discovery (`docs/application-discovery.md`)

Implemented in `backend/capture/discovery.py`.

## Sources
1. Explicit user-supplied URLs (`user_supplied`)
2. GitHub repository `homepage_url` (`github_homepage`)
3. Profile `deployment_urls` / GitHub Pages metadata (`github_pages`)
4. README Markdown links and bare URLs (`readme_link`, capped to prevent noisy crawling)

## Classifications
`live_application`, `interactive_playground`, `documentation`, `marketing_landing`, `repository_page`, `api_endpoint`, `static_screenshot`, `download_link`, `unrelated_website`.

## Ranking & Provenance
Candidates are validated against `backend/capture/security.py`, assigned deterministic scores based on classification + provenance + anchor hints, and sorted with allowed public candidates first. If no high-confidence application URL is discovered (common for libraries, frameworks, and CLI tools), `best_application_url` remains `None` so the storytelling engine falls back to documentation, architecture diagrams, or source walkthroughs.
