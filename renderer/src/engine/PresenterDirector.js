/** Persistent teaching presenter choreography. Layout rail is a deliberate safe zone.
 * The same character stays mounted, scales between headline and dense views,
 * and reacts to the active content instead of restarting at every cut.
 */
import { narrationFocusCues, mergeFocusCues } from './NarrationFocus.js';

const denseTemplates=new Set(['code_walkthrough','user_flow']);
const denseLayouts=new Set(['full_graph','code_with_graph','full_code','centered_equation','comparison']);
export function presenterModeFor(scene,shot=null) {
  if(scene?.presenter_policy==='hidden'||shot?.presenter_policy==='hidden')return 'hidden';
  if(['diagram_overview','diagram_focus'].includes(scene?.template))return 'map';
  return denseTemplates.has(scene?.template)||denseLayouts.has(shot?.layout)||scene?.show_mascot===false||shot?.character?.visible===false?'rail':'main';
}
export function presenterPoseFor(action) {
  const a=String(action||'').toLowerCase();
  if(['trace_edge','reverse_trace','highlight','point','point_at','focus'].includes(a))return 'pointRight';
  if(['draw','reveal_equation_term','highlight_code_lines','code_focus','write'].includes(a))return 'write';
  if(['update_value','emphasize','realize'].includes(a))return 'emphasize';
  if(a==='compare')return 'compare';
  if(a==='think')return 'think';
  return 'explain';
}
export function planPresenterCues({duration, beats=[], focusCues=[], subtitles=[], initial='present'}) {
  const cues=[{at:.12,pose:initial,origin:'entry'}];
  for(const b of beats) {
    const at= b.resolved_time_seconds != null ? Number(b.resolved_time_seconds) :
      b.start_offset_ratio != null ? duration*Number(b.start_offset_ratio):null;
    if(at!==null&&Number.isFinite(at))cues.push({at:Math.min(duration-.25,Math.max(.25,at)),pose:b.character_gesture||presenterPoseFor(b.action),expression:b.character_expression,origin:'beat'});
  }
  for(const f of focusCues)if(f.at>=0&&f.at<duration)cues.push({...f,at:Math.max(.18,Math.min(duration-.22,f.at)),pose:presenterPoseFor(f.action||'focus'),origin:'focus'});
  const ranked=cues.sort((a,b)=>a.at-b.at||Number(a.origin==='focus')-Number(b.origin==='focus'));
  const dedup=[];
  for(const cue of ranked){
    const prev=dedup.at(-1);
    if(prev&&cue.at-prev.at<.45){
      if(cue.origin==='focus')dedup[dedup.length-1]=cue;
    } else dedup.push(cue);
  }
  // A quiet pose change on long speech spans; not a repetitive fixed timer at cuts.
  const fillers=['explain','think','present','compare'];
  const all=[...dedup];
  for(let t=3.8,i=0;t<duration-.75;t+=4.6,i++){
    if(!dedup.some(c=>Math.abs(c.at-t)<1.4))all.push({at:t,pose:fillers[i%fillers.length],origin:'idle-teaching'});
  }
  return all.sort((a,b)=>a.at-b.at);
}

export function expressionForCue(cue,scene){
  if(cue.expression)return cue.expression;
  if(cue.origin==='entry'&&scene?.character?.expression)return scene.character.expression;
  if(cue.origin==='focus')return cue.action==='reverse_trace'?'thinking':'focused';
  const pose=cue.pose;
  if(['realize','celebrate','emphasize'].includes(pose))return 'excited';
  if(['think','compare','shrug'].includes(pose))return 'thinking';
  if(pose==='warn')return 'concerned';
  if(['present','wave','signOff'].includes(pose))return 'happy';
  return 'confident';
}
export function presenterPlacement(mode,scene,cue,index=0){
  if(mode==='map'){
    const overview=scene.template==='diagram_overview';
    // Overview: walk along the footer beneath the node currently being
    // discussed. Component notes reserve the right side of the footer.
    const x=Number.isFinite(cue.x)?Math.max(0,Math.min(overview?1560:160,cue.x-95)):overview?180:0;
    return {scale:overview?.30:.32,x,y:overview?42:5};
  }
  if(mode==='rail')return {scale:.68,x:cue.origin==='focus'?18:index%2?8:0,y:cue.origin==='focus'?-8:0};
  const open=['mascot_intro','mascot_outro'].includes(scene.template);
  const close=open&&(cue.origin==='entry'||['realize','emphasize','think'].includes(cue.pose));
  // Deliberate close-up within the reserved left area: zoom into the face
  // and upper body without covering the title or diagram.
  return {scale:close?1.62:1,x:close?-80:index%2?25:0,y:close?335:0};
}
