import test from 'node:test';
import assert from 'node:assert/strict';
import { buildCompositionHtml } from '../src/engine/CompositionBuilder.js';
import { renderArchitectureDiagram } from '../src/diagrams/DiagramRenderer.js';
import { renderShot } from '../src/shots/ShotRenderer.js';
import { narrationFocusCues, mergeFocusCues } from '../src/engine/NarrationFocus.js';

test('persistent teacher moves to rail across dense cuts and never fades out by default',()=>{
 const {html,manifest}=buildCompositionHtml({compositionId:'presenter',totalDurationSeconds:9,scenes:[
 {scene_id:'intro',template:'mascot_intro',title:'Intro',summary:'Start with an example',video_start_seconds:0,duration_seconds:3},
 {scene_id:'flow',template:'user_flow',title:'Flow',video_start_seconds:3,duration_seconds:3,shots:[{shot_id:'graph',title:'Graph',layout:'full_graph',duration_seconds:3,character:{visible:false},nodes:[{id:'x',label:'x',initial_visible:true},{id:'y',label:'y',initial_visible:true}],edges:[{id:'e',from_id:'x',to_id:'y',initial_visible:true}],animations:[{id:'p',action:'trace_edge',target_id:'e',offset_ratio:.4,duration_seconds:.5}]}]},
 {scene_id:'code',template:'code_walkthrough',title:'Code',video_start_seconds:6,duration_seconds:3,show_mascot:false,code_snippet:{path:'file.py',code:'def f():\n    return 2',start_line:1}}]});
 assert.equal((html.match(/id="rs-presenter"/g)||[]).length,1);
 assert.ok(manifest.scenes.every(s=>!s.hide_mascot));
 assert.equal(manifest.scenes[1].presenter_mode,'rail');
 assert.match(html,/rs-presenter',\s*\{opacity:1,scale:0\.68/);
 assert.doesNotMatch(html,/rs-presenter',\s*\{opacity:0/);
 assert.match(html,/Narration-targeted gesture/);
 assert.match(html,/svgOrigin:/);
});

test('focus matching prefers specific spoken labels and explicit target cues',()=>{
 const inferred=narrationFocusCues([{id:'router',label:'router'},{id:'handler',label:'request handler'}],[{start_seconds:1,text:'The router finds the'},{start_seconds:2,text:'request handler.'}],{duration:5});
 assert.ok(inferred.some(c=>c.id==='handler'));
 assert.equal(mergeFocusCues([{id:'router',at:1}], [{id:'handler',at:1.1}],5)[0].id,'router');
 const shot=renderShot({shot_id:'focused',title:'Flow',layout:'full_graph',duration_seconds:6,nodes:[{id:'x',label:'x',initial_visible:true},{id:'y',label:'y',initial_visible:true}],edges:[{id:'e',from_id:'x',to_id:'y',initial_visible:true}],animations:[{id:'a',action:'trace_edge',target_id:'e',offset_ratio:.4,duration_seconds:.5}]});
 assert.ok(shot.focusCues.some(c=>c.id==='y'));
 assert.match(shot.html,/focused-node-y-focus/);
 assert.match(shot.html,/focus-leader/);
 assert.match(shot.script,/focused-node-y-focus/);
});

test('GitDiagram quoted labels and circular actor map to original component IDs',()=>{
 const a={provider_name:'gitdiagram_mcp',mermaid_source:'flowchart TD\nsubgraph group_core["Core"]\nnode_engine["Value Engine<br/>[engine.py]"]\nend\nnode_user(("Library User"))\nnode_user -->|builds values| node_engine',components:[{id:'comp:value_engine',name:'Value Engine'},{id:'comp:library_user',name:'Library User'}]};
 const r=renderArchitectureDiagram(a);
 assert.equal(r.isFallback,false);
 assert.deepEqual(r.mapping.unmapped,[]);
 assert.equal(r.mapping.compToNode['comp:library_user'],'node_user');
 assert.equal(r.layout.nodeBoxes.node_engine.subLabel,'[engine.py]');
 assert.equal(r.layout.edges.length,1);
 assert.match(r.svg,/data-group-id="group_core"/);
});

test('architecture journey fills the stage, traces a real edge and drives a walking presenter',()=>{
 const a={provider_name:'gitdiagram_mcp',version_status:'unknown',mermaid_source:'flowchart TD\nsubgraph group_core["Core"]\nnode_engine["Value Engine"]\nend\nnode_user(("Library User"))\nnode_user -->|builds values| node_engine',components:[{id:'comp:engine',name:'Value Engine'},{id:'comp:user',name:'Library User'}]};
 const scene={scene_id:'journey',template:'diagram_overview',title:'How it works',video_start_seconds:0,duration_seconds:10,visual_beats:[{target_id:'comp:user',action:'highlight',resolved_time_seconds:1},{target_id:'comp:engine',action:'trace_edge',resolved_time_seconds:5,properties:{edge_from:'comp:user',edge_to:'comp:engine',edge_label:'builds values'}}],mouth_events:[{time_seconds:0,state:'rest',duration_seconds:.5},{time_seconds:.5,state:'wide_open',duration_seconds:.25},{time_seconds:.75,state:'closed',duration_seconds:.1}]};
 const {html,manifest}=buildCompositionHtml({compositionId:'journey',totalDurationSeconds:10,scenes:[scene],architectureArtifact:a});
 assert.equal(manifest.scenes[0].presenter_mode,'map');
 assert.equal(manifest.scenes[0].mouth_event_count,3);
 assert.equal(manifest.scenes[0].focus_count,2);
 assert.match(html,/data-map-layout="full-width"/);
 assert.match(html,/width:1792px/);
 assert.match(html,/journey-d-pulse-0/);
 assert.match(html,/sm-mouth-stretched/);
 assert.match(html,/sm-brow-focused/);
 assert.match(html,/sm-eye-left/);
 assert.doesNotMatch(html,/mouthCycle/);
});
