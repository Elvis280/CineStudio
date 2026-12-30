import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import { DoodleRegistry } from '../src/assets/DoodleRegistry.js';
import { TechnologyLogoRegistry } from '../src/assets/TechnologyLogoRegistry.js';
import { sanitizeMermaidSource, parseFlowchartGraph } from '../src/diagrams/mermaidSanitizer.js';
import { mapComponentsToNodes, renderArchitectureDiagram, computeCameraTransform } from '../src/diagrams/DiagramRenderer.js';
import { SUPPORTED_TEMPLATES, renderSceneTemplate } from '../src/templates/SceneTemplateRegistry.js';
import { buildCompositionHtml, resolveSafeOutputPath } from '../src/engine/CompositionBuilder.js';

const doodleManifest = JSON.parse(fs.readFileSync(path.resolve('renderer/assets/doodles/registry.json'), 'utf8'));
const techManifest = JSON.parse(fs.readFileSync(path.resolve('renderer/assets/technology/registry.json'), 'utf8'));

test('doodle registry resolves every teaching concept and falls back safely', () => {
  const reg = new DoodleRegistry(doodleManifest);
  const required = [
    'browser', 'server', 'database', 'cloud', 'user', 'document', 'folder',
    'code', 'terminal', 'ai_model', 'network', 'api', 'security', 'key',
    'container', 'search', 'process', 'pipeline', 'bug', 'success',
    'scalar_value','gradient','neuron','branch','merge','function_call','loop','stack','queue','memory','file_tree','request','response','timer','batch',
  ];
  for (const id of required) {
    const a = reg.resolve(id);
    assert.equal(a.isFallback, false, `Expected non-fallback for ${id}`);
    assert.ok(fs.existsSync(path.resolve('renderer', a.path)), `Missing SVG file for ${id}`);
    const svg=fs.readFileSync(path.resolve('renderer',a.path),'utf8');
    assert.match(svg,/<svg/); assert.doesNotMatch(svg,/<script|https?:\/\/(?!www\.w3\.org)/i);
  }
  const fb = reg.resolve('quantum_hyperdrive_widget', 'Custom Label');
  assert.equal(fb.isFallback, true);
  assert.equal(fb.id, 'generic_fallback');
  assert.equal(fb.label, 'Custom Label');
});

test('technology logo registry resolves 21 required logos, aliases, and partitions context', () => {
  const reg = new TechnologyLogoRegistry(techManifest);
  const required = [
    'Python', 'JavaScript', 'TypeScript', 'React', 'Next.js', 'Vue',
    'Flask', 'FastAPI', 'Django', 'Node.js', 'Express', 'PostgreSQL',
    'MySQL', 'MongoDB', 'Redis', 'Docker', 'Kubernetes', 'Git',
    'GitHub', 'PyTorch', 'TensorFlow', 'Jupyter Notebook',
  ];
  for (const name of required) {
    const logo = reg.resolve(name);
    assert.equal(logo.isFallback, false, `Expected local logo for ${name}`);
    assert.ok(fs.existsSync(path.resolve('renderer', logo.path)), `Missing logo file for ${name}`);
  }
  assert.equal(reg.resolve('k8s').id, 'kubernetes');
  assert.equal(reg.resolve('postgres').id, 'postgresql');
  assert.equal(reg.resolve('MysteryLibX').isFallback, true);

  const part = reg.partitionByContext([
    { name: 'Flask', context: 'core_runtime' },
    { name: 'Celery', context: 'example_or_demo' },
    { name: 'pytest', context: 'testing' },
  ]);
  assert.equal(part.core.length, 1);
  assert.equal(part.supporting.length, 2);
});

test('mermaid sanitizer strips click, init, script, and external links', () => {
  const dirty = `
%%{init: {"theme": "base"}}%%
flowchart TD
  A["<a href='https://evil.test'>Node A</a>"]
  B["Node B"]
  X["<script>alert(1)</script>"]
  A -->|calls| B
  click A "https://evil.test" "bad"
  href B "javascript:alert(1)"
`;
  const res = sanitizeMermaidSource(dirty);
  assert.equal(res.removedLines, 4);
  assert.ok(!res.sanitized.includes('<script>'));
  assert.ok(!res.sanitized.includes('click A'));
  assert.ok(!res.sanitized.includes('javascript:'));
  assert.ok(res.sanitized.includes('Node A'));
  assert.ok(res.warnings.length >= 4);
});

test('diagram renderer maps comp:* IDs to node_* IDs, computes bboxes, and flags large diagrams', () => {
  const lines = ['flowchart TD', 'subgraph g1["Core"]'];
  const comps = [];
  for (let i = 0; i < 12; i++) {
    lines.push(`  node_comp_${i}["Component ${i}<br/>[file_${i}.py]"]`);
    comps.push({ id: `comp:comp_${i}`, name: `Component ${i}`, group: 'Core', mermaid_node_id: null });
  }
  lines.push('end');
  lines.push('node_comp_0 -->|calls| node_comp_1');

  const art = {
    provider_name: 'gitdiagram_mcp',
    version_status: 'unknown',
    mermaid_source: lines.join('\n'),
    components: comps,
  };
  const rendered = renderArchitectureDiagram(art, {
    highlightComponentIds: ['comp:comp_0'],
    dimUnrelated: true,
    idPrefix: 't1',
  });
  assert.equal(rendered.isFallback, false);
  assert.equal(rendered.isLargeDiagram, true);
  assert.equal(rendered.versionStatus, 'unknown');
  assert.equal(rendered.mapping.compToNode['comp:comp_0'], 'node_comp_0');
  assert.equal(rendered.mapping.unmapped.length, 0);
  assert.ok(rendered.layout.nodeBoxes['node_comp_0'].width > 0);
  const cam = computeCameraTransform(rendered.layout, ['node_comp_0'], { width: 1760, height: 670 });
  assert.ok(cam.scale >= 0.55 && cam.scale <= 1.65);
  assert.ok(rendered.svg.includes('data-version-status="unknown"'));
  assert.match(rendered.svg, /<rect class="rs-arch-node-shape"[^>]*rx="18"/);
  assert.doesNotMatch(rendered.svg, /<ellipse class="rs-arch-node-shape"/);
  for (const edge of rendered.edgePaths) {
    const a=rendered.layout.nodeBoxes[edge.from], b=rendered.layout.nodeBoxes[edge.to];
    assert.ok(edge.start.x <= a.x || edge.start.x >= a.x+a.width || edge.start.y <= a.y || edge.start.y >= a.y+a.height);
    assert.ok(edge.end.x <= b.x || edge.end.x >= b.x+b.width || edge.end.y <= b.y || edge.end.y >= b.y+b.height);
  }
});

test('scene template registry supports all 9 templates and validates inputs', () => {
  assert.equal(SUPPORTED_TEMPLATES.length, 9);
  const doodleRegistry = new DoodleRegistry(doodleManifest);
  const techRegistry = new TechnologyLogoRegistry(techManifest);

  const bad = renderSceneTemplate({ scene_id: 's0', template: 'invalid_tpl', duration_seconds: 3 });
  assert.equal(bad.ok, false);

  const missingCode = renderSceneTemplate({
    scene_id: 's_code',
    template: 'code_walkthrough',
    title: 'Missing Code',
    duration_seconds: 4,
  });
  assert.equal(missingCode.ok, true);
  assert.ok(missingCode.html.includes('Source excerpt unavailable'));
  assert.ok(missingCode.warnings.length > 0);

  const techScene = renderSceneTemplate(
    {
      scene_id: 's_tech',
      template: 'tech_stack',
      title: 'Tech Stack',
      duration_seconds: 5,
      technologies: [
        { name: 'Python', context: 'core_runtime', version: '>=3.11', role: 'Language' },
        { name: 'Flask', context: 'core_runtime', role: 'Framework' },
        { name: 'Celery', context: 'example_or_demo', role: 'Example only' },
      ],
    },
    { doodleRegistry, techRegistry }
  );
  assert.equal(techScene.ok, true);
  assert.ok(techScene.html.includes('Flask'));
  assert.ok(techScene.warnings.some((w) => w.includes('non-core')));
});

test('composition builder rejects unsafe output paths and produces deterministic manifest', () => {
  assert.throws(() => resolveSafeOutputPath('renderer/compositions', '../../evil.html'), /Unsafe|invalid/i || Error);
  const safe = resolveSafeOutputPath('renderer/compositions', 'My Demo Scene');
  assert.ok(safe.endsWith('my_demo_scene.html'));

  const out = buildCompositionHtml({
    compositionId: 'test-comp',
    title: 'Test',
    scenes: [
      { scene_id: 's1', template: 'mascot_intro', title: 'Intro', video_start_seconds: 0, duration_seconds: 3.5, summary: 'Hi', subtitles: [{ start_seconds: 0.2, end_seconds: 1.5, text: 'HTTP API' }] },
      { scene_id: 's2', template: 'mascot_outro', title: 'Bye', video_start_seconds: 3.5, duration_seconds: 2.5, summary: 'Done' },
    ],
    totalDurationSeconds: 6.0,
    doodleRegistry: new DoodleRegistry(doodleManifest),
    techRegistry: new TechnologyLogoRegistry(techManifest),
  });
  assert.equal(out.manifest.scene_count, 2);
  assert.equal(out.manifest.total_duration_seconds, 6.0);
  assert.ok(out.html.includes('HTTP API'));
  assert.ok(out.html.includes('class="rs-bg-dot-grid"'));
});


test('preview renders inline Mermaid edges and preserves normalized fallback relationships', () => {
  const components=[{id:'comp:a',name:'Client',mermaid_node_id:'A',group:'Public'},{id:'comp:b',name:'Server',mermaid_node_id:'B',group:'Backend'}];
  const connections=[{source_component_id:'comp:a',target_component_id:'comp:b',label:'calls'}];
  const inline=renderArchitectureDiagram({components,connections,mermaid_source:'flowchart TD\nA["Client"] -->|calls| B["Server"]'});
  assert.equal(inline.isFallback,false);
  assert.equal(inline.layout.edges.length,1);
  assert.equal(inline.mapping.unmapped.length,0);
  const fallback=renderArchitectureDiagram({components,connections,mermaid_source:'unsupported syntax'});
  assert.equal(fallback.isFallback,true);
  assert.equal(fallback.mapping.unmapped.length,0);
  assert.equal(fallback.layout.edges.length,1);
});

test('technology animation targets only rendered technology tiles, not missing beat cards', () => {
  const scene = {
    scene_id:'tech_test', template:'tech_stack', title:'Technology choices',
    video_start_seconds:0, duration_seconds:15,
    technologies:[{name:'Python',context:'core_runtime',role:'Runs the source logic.'},{name:'React',context:'core_runtime',role:'Renders the views.'}],
    visual_beats:[{target_id:'Python',title:'Python',detail:'Runs the source logic.',resolved_time_seconds:1},{target_id:'React',title:'React',detail:'Renders the views.',resolved_time_seconds:7}],
  };
  const result=renderSceneTemplate(scene,{techRegistry:new TechnologyLogoRegistry(techManifest)});
  assert.equal(result.ok,true);
  assert.match(result.script,/tech_test-tech-0/);
  assert.match(result.script,/tech_test-tech-1/);
  assert.doesNotMatch(result.script,/beat-card-/);
});
