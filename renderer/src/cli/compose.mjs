/** Shared composition entry point for the pipeline and local renderer demo. */
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {DoodleRegistry} from '../assets/DoodleRegistry.js';
import {TechnologyLogoRegistry} from '../assets/TechnologyLogoRegistry.js';
import {buildCompositionHtml} from '../engine/CompositionBuilder.js';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const read=p=>JSON.parse(fs.readFileSync(p,'utf8'));
export function compose(payload,compDir,manifestPath){
  fs.mkdirSync(compDir,{recursive:true});
  fs.copyFileSync(path.join(root,'vendor/gsap.min.js'),path.join(compDir,'gsap.min.js'));
  for(const name of ['doodles','technology']){
    fs.mkdirSync(path.join(compDir,'assets'),{recursive:true});
    fs.cpSync(path.join(root,'assets',name),path.join(compDir,'assets',name),{recursive:true,force:true});
  }
  const {html,manifest}=buildCompositionHtml({
    compositionId:payload.composition_id,title:payload.title,brandLabel:payload.brand_label,
    designTokensCss:fs.readFileSync(path.join(root,'src/design/designTokens.css'),'utf8'),
    totalDurationSeconds:payload.total_duration_seconds,audioSrc:payload.audio_src||null,
    audioStartSeconds:payload.audio_start_seconds||0,audioDurationSeconds:payload.audio_duration_seconds||0,
    doodleRegistry:new DoodleRegistry(read(path.join(root,'assets/doodles/registry.json'))),
    techRegistry:new TechnologyLogoRegistry(read(path.join(root,'assets/technology/registry.json'))),
    architectureArtifact:payload.architecture_artifact||null,scenes:payload.scenes||[],
  });
  fs.writeFileSync(path.join(compDir,'index.html'),html,'utf8');
  fs.writeFileSync(manifestPath,JSON.stringify(manifest,null,2),'utf8');
  return manifest;
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
const args=process.argv.slice(2);
if(args[0]==='--demo'){
  const dir=path.join(root,'../outputs/renderer-demo/composition');
  const payload={composition_id:'renderer-demo',title:'RepoSketch renderer demo',brand_label:'RepoSketch demo',character_style:'stickman',total_duration_seconds:7,
    scenes:[{scene_id:'demo_intro',template:'mascot_intro',title:'A small teaching demo',summary:'One presenter, reusable diagrams, and local assets.',video_start_seconds:0,duration_seconds:7}]};
  const manifest=compose(payload,dir,path.join(dir,'composition_manifest.json'));
  console.log(JSON.stringify({ok:true,scenes:manifest.scene_count,duration:manifest.total_duration_seconds,path:dir}));
}else{
  if(args.length!==3)throw new Error('Usage: node renderer/src/cli/compose.mjs PAYLOAD COMP_DIR MANIFEST');
  const [payloadPath,compDir,manifestPath]=args.map(v=>path.resolve(v));
  const manifest=compose(read(payloadPath),compDir,manifestPath);
  console.log(JSON.stringify({ok:true,scenes:manifest.scene_count,duration:manifest.total_duration_seconds}));
}
}
