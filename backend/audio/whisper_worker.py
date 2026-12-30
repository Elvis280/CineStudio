"""Forced alignment for code-switched narration using local multilingual Whisper."""
import json
import os
import sys
from pathlib import Path

def select_cuts(audio, lengths, *, sr=16000):
    """Select scene/chunk boundaries from actual quiet gaps with a monotone DP."""
    import numpy as np
    duration = len(audio)/sr
    if len(lengths) == 1:
        if duration > 29.5:
            raise RuntimeError("Alignment chunk is too long.")
        return [0.0, duration]
    hop = sr//50
    n = len(audio)//hop
    if n == 0:
        raise RuntimeError("Empty audio")
    rms = np.sqrt(np.mean(audio[:n*hop].reshape(n, hop)**2,axis=1))
    threshold = max(.0015, min(.018,float(np.percentile(rms,80))*.12))
    quiet = rms < threshold
    candidates = []
    begin = None
    for i,q in enumerate(list(quiet)+[False]):
        if q and begin is None:
            begin = i
        elif not q and begin is not None:
            gap = (i-begin)*hop/sr
            center = (i+begin)*hop/(2*sr)
            if gap >= .13 and .8 < center < duration-.8:
                candidates.append((center,gap))
            begin = None
    # Each section must remain inside Whisper's 30-second acoustic window.
    positions = [(0.0,0.0)]+candidates+[(duration,0.0)]
    total = sum(lengths)
    best = {0:(0.0,[])}
    cumulative = 0
    for idx,length in enumerate(lengths):
        cumulative += length
        estimate = duration*cumulative/total
        expected = duration*length/total
        nxt = {}
        ends = [len(positions)-1] if idx == len(lengths)-1 else range(1,len(positions)-1)
        for end in ends:
            t,gap = positions[end]
            for prev,(score,path) in best.items():
                dt=t-positions[prev][0]
                if end<=prev or not .6 <= dt <= 29.5 or dt < expected*.40 or dt > expected*2.1+1.5:
                    continue
                # Prefer long, quiet section pauses near the expected boundary.
                penalty=((dt-expected)/max(2,expected))**2*4
                if idx != len(lengths)-1:
                    penalty+=((t-estimate)/max(2,expected))**2*2-min(gap,1.4)*1.3
                candidate=score+penalty
                if end not in nxt or candidate<nxt[end][0]:
                    nxt[end]=(candidate,path+[t])
        best=nxt
    if len(positions)-1 not in best:
        raise RuntimeError("Could not locate safe narration section boundaries.")
    return [0.0]+best[len(positions)-1][1]


def main():
    import numpy as np
    import torch
    import whisper
    from whisper.audio import N_FRAMES,HOP_LENGTH,log_mel_spectrogram,pad_or_trim
    from whisper.timing import find_alignment
    from whisper.tokenizer import get_tokenizer

    torch.set_num_threads(min(6, os.cpu_count() or 1))
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    cached = Path(request["model_path"]) if request.get("model_path") else Path.home()/".cache"/"whisper"/"base.pt"
    if not cached.is_file():
        raise RuntimeError("Download multilingual Whisper base before using Gemini TTS.")
    model = whisper.load_model(str(cached), device="cpu")
    transcript = request["transcript"]
    hindi = any("\u0900" <= c <= "\u097f" for c in transcript)
    tokenizer=get_tokenizer(model.is_multilingual,num_languages=model.num_languages,
                            language="hi" if hindi else "en",task="transcribe")
    audio=whisper.load_audio(request["audio"])
    parts=request.get("parts") or [transcript]
    # Align a genuinely short recording in one pass; no need to guess internal cuts.
    full_tokens=tokenizer.encode(" "+transcript)
    if len(audio)/16000 < 29.5 and len(full_tokens) < 420:
        parts=[transcript]
    lengths=[len(tokenizer.encode(" "+part)) for part in parts]
    cuts=select_cuts(audio,lengths)
    rows=[]
    for part,start,end in zip(parts,cuts,cuts[1:]):
        clip=audio[round(start*16000):round(end*16000)]
        tokens=tokenizer.encode(" "+part)
        if len(tokens)>420:
            raise RuntimeError("Narration chunk exceeds Whisper's text window.")
        mel=log_mel_spectrogram(pad_or_trim(clip),n_mels=model.dims.n_mels)
        alignment=find_alignment(model,tokenizer,tokens,mel,min(N_FRAMES,len(clip)//HOP_LENGTH))
        # Attention-derived timestamps are estimates; reject audio that cannot be
        # aligned instead of manufacturing a sequence of equally spaced words.
        if not alignment or np.mean([w.probability for w in alignment]) < .12:
            raise RuntimeError("Narration and detected audio do not align confidently.")
        for w in alignment:
            rows.append({"word":w.word,"start":float(w.start)+start,
                         "end":min(end,float(w.end)+start),"probability":float(w.probability)})
    Path(sys.argv[2]).write_text(json.dumps(rows,ensure_ascii=False),encoding="utf8")

if __name__ == "__main__":
    main()
