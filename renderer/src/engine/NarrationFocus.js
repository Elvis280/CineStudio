/** Narration-led focus cues. No model calls or repository-code execution.
 * Matches literal viewer-facing labels against transcript spans. Explicit
 * storyboard targets take precedence; vague or unmatched labels stay unfocused.
 */
const normalize = (value) => String(value ?? '').normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{M}\p{N}_]+/gu,' ').trim();
const words = (v) => normalize(v).split(' ').filter(Boolean);
const STOP = new Set(['the','a','an','of','and','or','to','in','is','for','from','it','this','that','with','on','by','as','node','step','group','module','component']);
export function narrationFocusCues(targets, subtitles, {duration=1, minGap=0.75, maxCues=24}={}) {
  const caps=(subtitles||[]).filter(s=>Number.isFinite(Number(s.start_seconds ?? s.start))).map(s=>({text:String(s.text||''),t:Number(s.start_seconds ?? s.start)}));
  const aliases=(targets||[]).flatMap(t=>([t.label,...(t.aliases||[])].filter(Boolean)).map(a=>({id:t.id,phrase:normalize(a)}))).filter(a=>a.phrase && !STOP.has(a.phrase));
  const candidates=[];
  for(let i=0;i<caps.length;i++){
    const full=' '+normalize(caps.slice(i,i+2).map(s=>s.text).join(' '))+' ';
    const current=' '+normalize(caps[i].text)+' ';
    const matched=aliases.filter(a=>full.includes(' '+a.phrase+' ')&&(current.includes(' '+a.phrase+' ')||words(a.phrase).length>1));
    if(!matched.length)continue;
    // More specific phrases win; ambiguous equal-specificity aliases are ignored.
    matched.sort((a,b)=>b.phrase.length-a.phrase.length);
    const best=matched[0];
    if(matched.some(m=>m.id!==best.id&&m.phrase.length===best.phrase.length))continue;
    const at=Math.max(.12,Math.min(duration-.12,caps[i].t));
    if(!Number.isFinite(at)||at<0)continue;
    const previous=candidates.at(-1);
    if(previous&&at-previous.at<minGap)continue;
    if(previous?.id===best.id&&at-previous.at<2.2)continue;
    candidates.push({id:best.id,at,phrase:best.phrase,origin:'narration'});
    if(candidates.length>=maxCues)break;
  }
  return candidates;
}
export function mergeFocusCues(explicit, inferred, duration, minGap=.45) {
  const clean=(items)=>items.filter(x=>x&&x.id&&Number.isFinite(x.at)&&x.at>=0&&x.at<duration);
  const written=clean(explicit||[]).map(c=>({...c,origin:c.origin||'storyboard'}));
  const extras=clean(inferred||[]).filter(c=>!written.some(e=>Math.abs(e.at-c.at)<minGap));
  return [...written,...extras].sort((a,b)=>a.at-b.at).filter((c,i,all)=>!i||c.id!==all[i-1].id||c.at-all[i-1].at>minGap);
}
