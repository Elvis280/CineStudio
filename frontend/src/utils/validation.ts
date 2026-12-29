/**
 * Client-side public GitHub URL validation (mirrors backend/ingestion/url_parser.py)
 * plus display formatting utilities.
 */

const GITHUB_REPO_RE = /^https?:\/\/(?:www\.)?github\.com\/([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\/([A-Za-z0-9._-]+?)(?:\.git)?\/?$/i;
const RESERVED = new Set(['issues', 'pulls', 'settings', 'marketplace', 'explore', 'topics', 'login', 'signup']);

export function validateGitHubRepoUrl(raw: string): { valid: boolean; normalized?: string; owner?: string; repo?: string; error?: string } {
  const value = (raw || '').trim();
  if (!value) {
    return { valid: false, error: 'Please enter a public GitHub repository URL.' };
  }
  if (/\s/.test(value)) {
    return { valid: false, error: 'URL must not contain spaces.' };
  }
  const match = value.match(GITHUB_REPO_RE);
  if (!match) {
    return { valid: false, error: 'Enter a valid public GitHub repository URL like https://github.com/owner/repo.' };
  }
  const owner = match[1];
  const repo = match[2];
  if (RESERVED.has(owner.toLowerCase()) || repo === '.' || repo === '..') {
    return { valid: false, error: 'That GitHub path is not a repository URL.' };
  }
  return {
    valid: true,
    owner,
    repo,
    normalized: `https://github.com/${owner}/${repo}`,
  };
}

export function formatDuration(seconds?: number): string {
  const s = Math.max(0, Math.round(seconds || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}:${String(rem).padStart(2, '0')}`;
}

export function formatBytes(bytes?: number): string {
  const b = bytes || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso?: string): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}
