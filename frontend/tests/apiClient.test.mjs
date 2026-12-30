import test from 'node:test';
import assert from 'node:assert/strict';
import ts from 'typescript';
import { readFileSync } from 'node:fs';
const source = readFileSync(new URL('../src/api/client.ts', import.meta.url), 'utf8');
const {outputText} = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2020}});
const {requestJson, ApiError} = await import('data:text/javascript;base64,'+Buffer.from(outputText).toString('base64'));

test('API errors retain safe status and retry metadata', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({detail:'Wait for provider quota.'}), {status:429,headers:{'Retry-After':'60'}}));
  await assert.rejects(requestJson('/api/test'), e => e instanceof ApiError && e.status===429 && e.retryable && e.retryAfterSeconds===60 && e.message==='Wait for provider quota.');
});

test('non-JSON server failure or malformed response remains actionable', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('<html>proxy error</html>', {status:503}));
  await assert.rejects(requestJson('/api/test'), e => e instanceof ApiError && e.status===503 && e.retryable);
  t.mock.method(globalThis, 'fetch', async () => new Response('not JSON', {status:200}));
  await assert.rejects(requestJson('/api/test'), e => e instanceof ApiError && e.status===502 && e.message.includes('invalid response'));
});

test('offline connection and caller cancellation are distinguished', async t => {
  t.mock.method(globalThis, 'fetch', async (_url, init) => {
    if (init.signal.aborted) throw new DOMException('aborted','AbortError');
    throw new TypeError('offline');
  });
  await assert.rejects(requestJson('/api/test'), e => e instanceof ApiError && e.status===0 && e.retryable);
  const controller=new AbortController(); controller.abort();
  await assert.rejects(requestJson('/api/test',{signal:controller.signal}), e => e.name==='AbortError');
});
