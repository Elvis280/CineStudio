import test from 'node:test';
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../src/utils/validation.ts', import.meta.url), 'utf8');
const { outputText: code } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } });
const { validateGitHubRepoUrl } = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));

test('normalizes valid GitHub URLs and rejects non-repository URLs', () => {
  assert.equal(validateGitHubRepoUrl('https://github.com/pallets/flask.git').normalized, 'https://github.com/pallets/flask');
  assert.equal(validateGitHubRepoUrl('https://github.com/pallets/flask/').valid, true);
  for (const url of ['', 'https://gitlab.com/pallets/flask', 'https://github.com/pallets/flask/issues',
    'http://127.0.0.1:8000/secret', 'https://github.com/topics/python', 'https://github.com/owner/..']) {
    assert.equal(validateGitHubRepoUrl(url).valid, false, url);
  }
});
