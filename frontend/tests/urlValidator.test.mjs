import test from 'node:test';
import assert from 'node:assert/strict';

// Inline mirror check so Node runs with zero TS compilation step
const GITHUB_REPO_RE = /^https?:\/\/(?:www\.)?github\.com\/([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\/([A-Za-z0-9._-]+?)(?:\.git)?\/?$/i;

test('validates public GitHub repo URLs and rejects invalid ones', () => {
  assert.ok(GITHUB_REPO_RE.test('https://github.com/pallets/flask'));
  assert.ok(GITHUB_REPO_RE.test('https://github.com/pallets/flask.git'));
  assert.ok(!GITHUB_REPO_RE.test('https://gitlab.com/pallets/flask'));
  assert.ok(!GITHUB_REPO_RE.test('https://github.com/pallets/flask/issues'));
  assert.ok(!GITHUB_REPO_RE.test('http://127.0.0.1:8000/secret'));
});
