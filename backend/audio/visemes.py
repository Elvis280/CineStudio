"""Word-boundary driven approximate visemes, with weighted speech-sound units.

Edge TTS provides measured word starts and ends. In the absence of phoneme
alignment we divide each word into estimated speech sounds, not a fixed mouth
cycle. Gaps rest, and closures/rounded vowels follow the actual spoken word.
"""
from __future__ import annotations
import re
from backend.models.audio import MouthEvent, WordTiming

_CLUSTERS=re.compile(r"ch|sh|th|ph|ng|ck|oo|ou|ow|oy|oi|ee|ea|ai|ay|au|aw|er|ir|ur|[a-z]")
def _speech_units(word):
    clean=re.sub(r"[^a-z\u0900-\u097f]","",word.lower())
    units=re.findall(r"ch|sh|th|ph|ng|ck|oo|ou|ow|oy|oi|ee|ea|ai|ay|au|aw|er|ir|ur|[a-z\u0900-\u097f]",clean)
    if len(units)>2 and units[-1]=="e" and units[-2] not in "aeiouy": units.pop()
    shapes=[]
    for token in units:
        if token in {"m","b","p","म","ब","प","भ","फ"}: state,weight="closed",.70
        elif token in {"f","v","ph","th","व"}: state,weight="teeth_visible",.65
        elif token in {"o","oo","ou","ow","oy","oi","u","au","aw","w","उ","ऊ","ओ","औ","ु","ू","ो","ौ"}: state,weight="rounded",1.35
        elif token in {"a","ai","ay","अ","आ","ा","ऐ","ै"}: state,weight="wide_open",1.45
        elif token in {"e","ee","ea","i","y","इ","ई","ए","ि","ी","े"}: state,weight="stretched",1.25
        elif token in {"ch","sh","s","z","j"}: state,weight="teeth_visible",.60
        else: state,weight="small_open",.70
        if shapes and shapes[-1][0]==state: shapes[-1]=(state,shapes[-1][1]+weight)
        else: shapes.append((state,weight))
    return shapes or [("small_open",1)]

def build_mouth_events(timings: list[WordTiming], *, total_duration_seconds=None, silence_gap_seconds=.11, offset_seconds=0.0):
    events=[]; prev=0.0
    duration=float(total_duration_seconds) if total_duration_seconds is not None else None
    def emit(start,end,state,word=None):
        if duration is not None: start=min(duration,start); end=min(duration,end)
        if end-start<.006: return
        events.append(MouthEvent(time_seconds=round(start,4),duration_seconds=round(end-start,4),state=state,word=word,method="approximate_heuristic"))
    for wt in sorted(timings,key=lambda w:w.start_seconds):
        start=max(prev,wt.start_seconds+offset_seconds)
        end=max(start,wt.end_seconds+offset_seconds)
        if duration is not None: end=min(duration,end)
        if end<=start: continue
        if start-prev>=silence_gap_seconds or not events: emit(prev,start,"rest")
        if not events: events.append(MouthEvent(time_seconds=0,duration_seconds=0,state="rest",method="approximate_heuristic"))
        shapes=_speech_units(wt.word)
        # Rapid words use only their salient visemes; do not flash below 45ms.
        while len(shapes)>1 and (end-start)/len(shapes)<.055:
            k=min(range(len(shapes)),key=lambda i:shapes[i][1] + (1.0 if shapes[i][0]=="closed" else 0))
            shape,weight=shapes.pop(k)
            neighbor=min(k,len(shapes)-1); a,b=shapes[neighbor]; shapes[neighbor]=(a,b+weight)
        total=sum(w for _,w in shapes)
        cursor=start
        for i,(state,w) in enumerate(shapes):
            stop=end if i==len(shapes)-1 else cursor+(end-start)*w/total
            emit(cursor,stop,state,wt.word); cursor=stop
        prev=end
    emit(prev,max(prev,duration if duration is not None else prev+.25),"rest")
    return events
