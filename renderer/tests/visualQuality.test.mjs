import test from 'node:test';
import assert from 'node:assert/strict';

import { renderSceneTemplate } from '../src/templates/SceneTemplateRegistry.js';
import { buildCompositionHtml } from '../src/engine/CompositionBuilder.js';

test('invalid problem and flow templates fail instead of rendering placeholders', () => {
  {
  const res = renderSceneTemplate({
    scene_id: 'ps1',
    template: 'problem_solution',
    title: 'Test',
    duration_seconds: 12,
    problem_text: 'Problem',
    solution_text: 'Solution',
  });
  assert.equal(res.ok, false);
  assert.match(res.errors.join(' '), /non-placeholder/i);
  }
  {
  const res = renderSceneTemplate({
    scene_id: 'uf1',
    template: 'user_flow',
    title: 'Forward Pass',
    duration_seconds: 18,
    flow_steps: [],
  });
  assert.equal(res.ok, false);
  assert.match(res.errors.join(' '), /at least 2 project-specific/i);
  }
});


test('user_flow renders project-specific steps, value examples, and beat transitions', () => {
  const res = renderSceneTemplate({
    scene_id: 'uf2',
    template: 'user_flow',
    title: 'Computational Graph',
    duration_seconds: 30,
    flow_steps: [
      { label: 'Scalar Wrap', doodle: 'code', description: 'Create Value node', value_example: 'a=2.0' },
      { label: 'Multiply', doodle: 'process', description: 'Record child op', value_example: 'c=a*b' },
      { label: 'Backprop', doodle: 'network', description: 'Accumulate grad', value_example: 'a.grad=b' },
    ],
    visual_beats: [
      { beat_id: 'b1', title: 'Step 1', detail: 'Wrap floats', target_step_index: 0, resolved_time_seconds: 1.0 },
      { beat_id: 'b2', title: 'Step 2', detail: 'Build DAG', target_step_index: 1, resolved_time_seconds: 10.0 },
      { beat_id: 'b3', title: 'Step 3', detail: 'Reverse mode', equation: 'dL/da', target_step_index: 2, resolved_time_seconds: 20.0 },
    ],
  });
  assert.equal(res.ok, true);
  assert.match(res.html, /Scalar Wrap/);
  assert.match(res.html, /a=2\.0/);
  assert.match(res.html, /dL\/da/);
  assert.doesNotMatch(res.html, /WSGI Server/i);
  assert.match(res.script, /#uf2-step-2/);
  assert.match(res.script, /#uf2-beat-card-2/);
});

test('code_walkthrough renders split explanation panel and progressive line highlights', () => {
  const res = renderSceneTemplate({
    scene_id: 'cw1',
    template: 'code_walkthrough',
    title: 'Value Class',
    duration_seconds: 28,
    code_snippet: {
      path: 'micrograd/engine.py',
      commit_sha: '7bc720e951fe',
      language: 'python',
      start_line: 2,
      code: 'class Value:\n    def __init__(self, data, _children=()):\n        self.data = data\n        self.grad = 0',
      highlight_lines: [2, 3],
    },
    visual_beats: [
      { beat_id: 'b1', title: 'Value node', detail: 'Stores scalar data', highlight_lines: [4], resolved_time_seconds: 2.0 },
      { beat_id: 'b2', title: 'Gradient slot', detail: 'Initialized to zero', highlight_lines: [5], resolved_time_seconds: 14.0 },
    ],
  });
  assert.equal(res.ok, true);
  assert.match(res.html, /cw1-note-0/);
  assert.match(res.html, /cw1-note-1/);
  assert.match(res.script, /#cw1-line-5/);
});

test('CompositionBuilder emits stickman gesture rotation tweens with svgOrigin per beat', () => {
  const { html } = buildCompositionHtml({
    compositionId: 'vis-test',
    title: 'Visual Test',
    totalDurationSeconds: 20,
    scenes: [
      {
        scene_id: 's1',
        template: 'mascot_intro',
        title: 'Intro',
        summary: 'Test summary',
        video_start_seconds: 0,
        duration_seconds: 20,
        character: { gesture: 'present' },
        visual_beats: [
          { beat_id: 'b1', title: 'Think', detail: 'Why?', character_gesture: 'think', resolved_time_seconds: 6.0 },
          { beat_id: 'b2', title: 'Point', detail: 'Look here', character_gesture: 'pointRight', resolved_time_seconds: 13.0 },
        ],
      },
    ],
  });
  assert.match(html, /\/\/ Entrance & initial gesture: present/);
  assert.match(html, /\/\/ Beat gesture: think/);
  assert.match(html, /\/\/ Beat gesture: pointRight/);
  assert.match(html, /\/\/ Periodic teaching gesture:/);
  assert.doesNotMatch(html, /<div id="caption-bar"/);
  assert.match(html, /svgOrigin:/);
});

test('opening scene uses open canvas notes rather than bordered cards', () => {
  const result=renderSceneTemplate({scene_id:'open_intro',template:'mascot_intro',title:'How a computation learns',summary:'A value moves through operations, then its gradient travels backwards.',duration_seconds:12,
    visual_beats:[{title:'Forward pass',detail:'Values move toward the result'},{title:'Backward pass',detail:'Gradients return to inputs'}]});
  assert.equal(result.ok,true);
  assert.match(result.html,/rs-open-hero/);
  assert.match(result.html,/rs-open-note/);
  assert.doesNotMatch(result.html,/class="rs-card"/);
  assert.match(result.script,/hero-line/);
});


test('placeholder vocabulary matches the backend contract', async () => {
  const { readFile } = await import('node:fs/promises');
  const fixture = JSON.parse(await readFile(new URL('../../tests/fixtures/placeholder_labels.json', import.meta.url), 'utf8'));
  for (const [kind, labels] of Object.entries(fixture)) {
    for (const label of labels) {
      const result = renderSceneTemplate({
        scene_id: 'contract',
        template: 'problem_solution',
        title: 'Test',
        duration_seconds: 12,
        problem_text: label,
        solution_text: 'Validate and process the request',
      });
      assert.equal(result.ok, kind === 'concrete', String(label));
    }
  }
});
