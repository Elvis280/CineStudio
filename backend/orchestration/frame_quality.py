"""Bounded post-render pixel sampling: detect blank frames and export previews."""
from __future__ import annotations
import statistics, subprocess
from pathlib import Path
from typing import Any
from backend.audio.audio_processor import sanitize_filename_segment


def inspect_rendered_frames(video:Path, timeline:dict[str,Any], previews:Path,max_frames:int=12)->dict:
    previews.mkdir(parents=True,exist_ok=True)
    scenes=timeline.get("scenes",[])
    samples=[]
    # Evenly sample scene midpoints across long jobs; avoid transition boundaries.
    indexes=sorted(set(round(i*(len(scenes)-1)/max(1,min(max_frames,len(scenes))-1)) for i in range(min(max_frames,len(scenes)))))
    for index in indexes:
        scene=scenes[index]
        mid=float(scene.get("video_start_seconds",0))+float(scene.get("duration_seconds",0))*0.55
        sid=sanitize_filename_segment(str(scene.get("scene_id") or f"scene{index}"))
        target=previews/f"{sid}.png"
        try:
            frame=subprocess.run(["ffmpeg","-v","error","-ss",f"{mid:.3f}","-i",str(video),
               "-frames:v","1","-vf","scale=96:54,format=gray","-f","rawvideo","pipe:1"],capture_output=True,timeout=12)
            if frame.returncode or len(frame.stdout)!=96*54:
                samples.append({"scene_id":sid,"time":round(mid,3),"status":"unavailable"});continue
            vals=frame.stdout
            spread=round(statistics.pstdev(vals),2)
            blank=spread<2.0 or max(vals)-min(vals)<10
            png=subprocess.run(["ffmpeg","-v","error","-y","-ss",f"{mid:.3f}","-i",str(video),"-frames:v","1",
                "-vf","scale=480:-1",str(target)],capture_output=True,timeout=12)
            samples.append({"scene_id":sid,"time":round(mid,3),"status":"blank" if blank else "nonblank",
                            "luminance_stddev":spread,"preview":target.name if png.returncode==0 and target.exists() else None})
        except (OSError,subprocess.TimeoutExpired):
            samples.append({"scene_id":sid,"time":round(mid,3),"status":"unavailable"})
    return {"sampled":len(samples),"blank":sum(x["status"]=="blank" for x in samples),
            "unavailable":sum(x["status"]=="unavailable" for x in samples),"samples":samples,
            "limitations":"Midpoint pixel variance detects uniform frames only; does not prove text legibility or layout correctness."}
