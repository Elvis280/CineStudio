import test from 'node:test';
import assert from 'node:assert/strict';

import { layoutDirectedGraph, renderShot } from '../src/shots/ShotRenderer.js';
import { buildCompositionHtml } from '../src/engine/CompositionBuilder.js';

test('layoutDirectedGraph preserves branching DAG depth layers', () => {
  const nodes = [
    { id: 'a', label: 'a', node_kind: 'input' },
    { id: 'b', label: 'b', node_kind: 'input' },
    { id: 'mul', label: '*', node_kind: 'op' },
    { id: 'c', label: 'c', node_kind: 'input' },
    { id: 'add', label: '+', node_kind: 'op' },
    { id: 'L', label: 'L', node_kind: 'output' },
  ];
  const edges = [
    { id: 'e1', from_id: 'a', to_id: 'mul' },
    { id: 'e2', from_id: 'b', to_id: 'mul' },
    { id: 'e3', from_id: 'mul', to_id: 'add' },
    { id: 'e4', from_id: 'c', to_id: 'add' },
    { id: 'e5', from_id: 'add', to_id: 'L' },
  ];
  const pos = layoutDirectedGraph(nodes, edges);
  assert.ok(pos.get('a').cx < pos.get('mul').cx);
  assert.ok(pos.get('b').cx < pos.get('mul').cx);
  assert.ok(pos.get('mul').cx < pos.get('add').cx);
  assert.ok(pos.get('add').cx < pos.get('L').cx);
  assert.notEqual(pos.get('a').cy, pos.get('b').cy);
});

test('renderShot emits forward/backward edge pulses, value updates, and hides character on full_graph', () => {
  const res = renderShot({
    shot_id: 's1',
    title: 'Scalar Computation Graph',
    layout: 'full_graph',
    provenance: 'illustrative_example',
    start_seconds: 0,
    duration_seconds: 12,
    character: { visible: false },
    nodes: [
      { id: 'a', label: 'a', node_kind: 'input', value_text: 'data: 2.0', secondary_text: 'grad: 0.0', initial_visible: true },
      { id: 'b', label: 'b', node_kind: 'input', value_text: 'data: -3.0', secondary_text: 'grad: 0.0', initial_visible: true },
      { id: 'out', label: 'out', node_kind: 'output', value_text: 'data: ?', secondary_text: 'grad: 0.0', initial_visible: false },
    ],
    edges: [
      { id: 'e_a', from_id: 'a', to_id: 'out', initial_visible: false },
      { id: 'e_b', from_id: 'b', to_id: 'out', initial_visible: false },
    ],
    animations: [
      { id: 'd1', action: 'draw', target_id: 'e_a', offset_ratio: 0.1 },
      { id: 'r1', action: 'reveal', target_id: 'out', offset_ratio: 0.2 },
      { id: 'f1', action: 'trace_edge', target_id: 'e_a', offset_ratio: 0.35, pulse_label: '-6.0' },
      { id: 'u1', action: 'update_value', target_id: 'out', offset_ratio: 0.5, new_value: 'data: -6.0', new_secondary_value: 'grad: 1.0' },
      { id: 'b1', action: 'reverse_trace', target_id: 'e_a', offset_ratio: 0.7, pulse_label: '-3.0' },
      { id: 'z1', action: 'zoom_to', target_id: 'camera', offset_ratio: 0.85, zoom: 1.12 },
    ],
  });
  assert.equal(res.ok, true);
  assert.equal(res.hideMascot, true);
  assert.match(res.html, /data-node-id="out"/);
  assert.match(res.html, /data-edge-id="e_a"/);
  assert.match(res.html, /-6\.0/);
  assert.match(res.html, /-3\.0/);
  assert.match(res.script, /strokeDashoffset: 0/);
  assert.match(res.script, /textContent: "data: -6\.0"/);
  assert.match(res.script, /textContent: "grad: 1\.0"/);
  assert.match(res.script, /scale: 1\.12/);
});

test('CompositionBuilder renders multiple shots within one scene without breaking legacy templates', () => {
  const { html, manifest } = buildCompositionHtml({
    compositionId: 'shot-comp',
    title: 'Shot Test',
    totalDurationSeconds: 18,
    scenes: [
      {
        scene_id: 'ch1_s1',
        video_start_seconds: 0,
        duration_seconds: 18,
        shots: [
          {
            shot_id: 'sh1',
            title: 'Graph',
            layout: 'full_graph',
            duration_seconds: 10,
            character: { visible: false },
            nodes: [{ id: 'x', label: 'x', initial_visible: true }, { id: 'y', label: 'y', initial_visible: true }],
            edges: [{ id: 'e1', from_id: 'x', to_id: 'y', initial_visible: true }],
            animations: [{ id: 't1', action: 'trace_edge', target_id: 'e1', offset_ratio: 0.3, pulse_label: 'x' }],
          },
          {
            shot_id: 'sh2',
            title: 'Code + Graph',
            layout: 'code_with_graph',
            duration_seconds: 8,
            character: { visible: false },
            code_snippet: { path: 'engine.py', start_line: 1, code: 'def back():\n    self.grad += 1' },
            nodes: [{ id: 'x', label: 'x', initial_visible: true }, { id: 'y', label: 'y', initial_visible: true }],
            edges: [{ id: 'e1', from_id: 'x', to_id: 'y', initial_visible: true }],
            animations: [{ id: 'c1', action: 'highlight_code_lines', target_id: 'code', offset_ratio: 0.2, highlight_lines: [2] }],
          },
        ],
      },
    ],
  });
  assert.equal(manifest.scenes[0].shot_count, 2);
  assert.match(html, /id="sh1"/);
  assert.match(html, /id="sh2"/);
  assert.match(html, /data-layout="code_with_graph"/);
  assert.match(html, /#sh2-line-2/);
});

test('shot pipeline keeps untrusted subtitle text inside encoded script strings', () => {
  const dangerous='</script><script>unexpected()</script>';
  const { html }=buildCompositionHtml({compositionId:'safe-comp',title:'Safe',totalDurationSeconds:3,scenes:[{
    scene_id:'safe_scene',video_start_seconds:0,duration_seconds:3,subtitles:[{start_seconds:0,end_seconds:2,text:dangerous}],
    shots:[{shot_id:'safe_shot',title:'Safe graph',layout:'full_graph',duration_seconds:3,nodes:[{id:'x',label:'x',initial_visible:true},{id:'y',label:'y',initial_visible:true}],edges:[{id:'e',from_id:'x',to_id:'y',initial_visible:true}],animations:[]}]
  }]});
  assert.ok(!html.includes(dangerous));
  assert.ok(html.includes('\\u003c/script'));
});

test('full graph uses rounded rectangular boxes and no decorative container card', () => {
  const result=renderShot({shot_id:'organic',title:'Flow',layout:'full_graph',duration_seconds:8,nodes:[{id:'x',label:'x',initial_visible:true},{id:'y',label:'y',initial_visible:true}],edges:[{id:'e',from_id:'x',to_id:'y',initial_visible:true}],animations:[]});
  assert.equal(result.ok,true);
  assert.match(result.html,/rs-graph-plane/);
  assert.match(result.html,/<rect id="organic-node-x-shape"[^>]*rx="16"/);
  assert.doesNotMatch(result.html,/<ellipse/);
  assert.doesNotMatch(result.html,/class="rs-card"/);
});
