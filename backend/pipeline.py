"""CPU video pipeline. All media is supplied as a local, authorized file."""
import json, logging, math, os, re, subprocess, threading, wave
from pathlib import Path

MAX_SECONDS = int(os.getenv("MAX_VIDEO_SECONDS", "1800"))
MODEL_LOCK = threading.Lock()
_whisper = _embed = None
log = logging.getLogger(__name__)

def run(args, timeout=900):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError("Media processing failed. Check that the input is a supported, intact video.")
    return p.stdout

def probe(path):
    data = json.loads(run(["ffprobe","-v","error","-protocol_whitelist","file,pipe","-show_format","-show_streams","-of","json",str(path)],30))
    streams = data.get("streams",[])
    duration = float(data.get("format",{}).get("duration",0))
    if not math.isfinite(duration) or not 2 <= duration <= MAX_SECONDS:
        raise ValueError(f"Video must be 2 seconds to {MAX_SECONDS//60} minutes long.")
    video = next((s for s in streams if s.get("codec_type")=="video" and not s.get("disposition",{}).get("attached_pic")),None)
    if not video or not 0 < video.get("width",0) <= 4096 or not 0 < video.get("height",0) <= 4096:
        raise ValueError("A video track up to 4096 × 4096 is required.")
    allowed_formats = {"mov","mp4","m4a","3gp","3g2","mj2","matroska","webm","avi","mpegts"}
    if not allowed_formats.intersection(data["format"].get("format_name","").split(",")):
        raise ValueError("Unsupported video container.")
    return duration, any(s.get("codec_type")=="audio" for s in streams)

def transcribe(path):
    # FFmpeg already extracted a mono, 16 kHz PCM WAV. Pass normalized samples
    # directly to faster-whisper, avoiding PyAV decoder version differences.
    import numpy as np
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth()) != (1, 16000, 2):
            raise ValueError("Expected mono 16 kHz PCM audio.")
        samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    global _whisper
    with MODEL_LOCK:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel(os.getenv("WHISPER_MODEL","base"),device="cpu",compute_type="int8",cpu_threads=2)
        segments, _ = _whisper.transcribe(samples,vad_filter=True,word_timestamps=True)
        return [{"start":float(s.start),"end":float(s.end),"text":s.text.strip(),
                 "words":[{"start":float(w.start),"end":float(w.end),"text":w.word.strip()} for w in (s.words or []) if w.start is not None and w.end is not None]} for s in segments]

def semantic_rank(texts):
    """Compare transcript windows with several highlight types and filler."""
    global _embed
    import numpy as np
    positive = [
        "A surprising reveal or unexpected reversal with a strong hook.",
        "A genuinely funny reaction, punchline, or playful conversation.",
        "An exciting gameplay clutch, intense competition, celebration, or close call.",
        "A compelling story, emotional payoff, useful insight, or memorable explanation.",
    ]
    negative = [
        "Routine setup, waiting, mundane introductions, housekeeping, and filler.",
        "Repeated instructions, disconnected background chatter, or unimportant small talk.",
    ]
    with MODEL_LOCK:
        if _embed is None:
            from fastembed import TextEmbedding
            _embed = TextEmbedding(model_name="BAAI/bge-small-en-v1.5",threads=2)
        vectors = np.array(list(_embed.embed(positive+negative+texts)))
    vectors /= np.maximum(np.linalg.norm(vectors,axis=1,keepdims=True),1e-8)
    n=len(positive)+len(negative)
    similarities=vectors[n:] @ vectors[:n].T
    return (similarities[:,:len(positive)].max(axis=1)-similarities[:,len(positive):].max(axis=1)).tolist()

REACTION = re.compile(r"\b(no way|oh my (?:god|gosh)|what just happened|are you serious|did you see|let'?s go|wait what|you won'?t believe|i can'?t believe|clutch|insane|unbelievable|plot twist|actually|watch this|here'?s why|imagine|the reason)\b",re.I)
FILLER = re.compile(r"\b(loading screen|be right back|thanks for (?:the )?(?:follow|sub)|testing (?:the )?(?:mic|audio)|starting soon|one second|just setting up)\b",re.I)

def audio_profile(path):
    """Half-second loudness and sudden rises from the existing PCM WAV.
    Normalize against this recording, so quiet and loud recordings compare fairly.
    This is an acoustic signal, not recognition of laughter or game events.
    """
    import numpy as np
    db=[]
    with wave.open(str(path),"rb") as w:
        if (w.getnchannels(),w.getframerate(),w.getsampwidth()) != (1,16000,2):
            raise ValueError("Expected mono 16 kHz PCM audio.")
        while True:
            raw=w.readframes(8000)
            if not raw: break
            x=np.frombuffer(raw,dtype="<i2").astype(np.float32)/32768.
            rms=float(np.sqrt(np.mean(x*x)))
            db.append(20*math.log10(max(rms,1e-6)))
    if len(db)<2: return []
    values=np.array(db)
    baseline=float(np.percentile(values,30))
    upper=float(np.percentile(values,95))
    peak=float(values.max())
    if peak < -48 or peak-baseline<6: return []
    span=max(upper-baseline,8)
    energy=np.clip((values-baseline)/span,0,1)
    rises=[]
    for i,v in enumerate(values):
        prior=values[max(0,i-4):i]
        reference=float(np.median(prior)) if len(prior) else baseline
        rises.append(float(np.clip((v-reference)/18,0,1))*float(energy[i]))
    return [(float(e),r) for e,r in zip(energy,rises)]

def acoustic_features(profile,start,end):
    if not profile: return (0.,0.)
    lo=max(0,int(start*2)); hi=min(len(profile),max(lo+1,math.ceil(end*2)))
    chunk=profile[lo:hi]
    if not chunk: return (0.,0.)
    # A transient alone is not enough; combine peak contrast and sustained activity.
    e=sorted(x[0] for x in chunk)
    return (.55*e[int(.85*(len(e)-1))]+.45*sum(e)/len(e),max(x[1] for x in chunk))

def window_text(segments,start,end):
    texts=[]
    for s in segments:
        if s["end"]<=start or s["start"]>=end: continue
        words=s.get("words") or []
        if words:
            texts.append(" ".join(w["text"] for w in words if w["end"]>start and w["start"]<end))
        else: texts.append(s["text"])
    return " ".join(t.strip() for t in texts if t.strip())[:1800]

def choose_windows(segments,duration,length,count,ranker=semantic_rank,profile=None):
    length=min(length,duration)
    limit=max(0.,duration-length)
    def clamp(t): return round(max(0.,min(limit,t)),3)
    # Uniform coverage PLUS boundaries and the strongest acoustic events.
    # Include exact non-overlapping grid positions even for long sources.
    grid={clamp(i) for i in range(0,max(1,int(limit)+1),max(3,int(length/3)))}
    grid.update((0.,clamp(limit)))
    grid.update(clamp(i*length) for i in range(int(duration/length)+1))
    boundary=set()
    for s in segments:
        boundary.update((clamp(s["start"]-.35),clamp(s["end"]+.2-length)))
    events=set()
    if profile:
        for i,(energy,rise) in sorted(enumerate(profile),key=lambda x: .45*x[1][0]+.55*x[1][1],reverse=True)[:120]:
            if energy>.5: events.add(clamp(i*.5-length*.35))
    candidates=sorted(grid|boundary|events)
    # Keep a representative spread plus highest-signal points, cap model workload.
    if len(candidates)>320:
        priority=sorted(candidates,key=lambda t:(t in events, bool(REACTION.search(window_text(segments,t,t+length))),t in boundary),reverse=True)[:110]
        coverage=[candidates[round(i*(len(candidates)-1)/209)] for i in range(210)]
        candidates=sorted(set(priority+coverage))
    texts=[window_text(segments,t,t+length) for t in candidates]
    active=[i for i,t in enumerate(texts) if t.strip()]
    semantic={}
    if active:
        try:
            ranked=ranker([texts[i] for i in active])
            if len(ranked)!=len(active) or not all(math.isfinite(float(x)) for x in ranked):
                raise ValueError("Invalid semantic model scores")
            semantic={i:float(score) for i,score in zip(active,ranked)}
        except Exception:
            log.warning("Semantic model temporarily unavailable; using speech and audio cues",exc_info=True)
    scored=[]
    for i,start in enumerate(candidates):
        end=min(duration,start+length)
        text=texts[i]; words=text.split()
        hook=min(len(REACTION.findall(text)),3)/3
        filler=min(len(FILLER.findall(text)),2)/2
        density=min(len(words)/max(length*2.4,1),1)
        energy,burst=acoustic_features(profile,start,end)
        meaningful=bool(text)
        # Penalize cuts through spoken phrases, favor a short lead-in and payoff.
        cut_start=any(s["start"]+.4<start<s["end"]-.4 for s in segments)
        cut_end=any(s["start"]+.4<end<s["end"]-.4 for s in segments)
        boundary_penalty=.07*cut_start+.07*cut_end
        meaning=math.tanh(4*semantic[i]) if i in semantic else 0.
        score=(.48*meaning+.19*hook+.10*density-.13*filler+
               .19*energy+.16*burst-boundary_penalty+(.05 if meaningful else 0.))
        # Explicitly distinguish speech, acoustic-only, and true fallback.
        if meaningful:
            method="AI semantic ranking" if i in semantic else "Speech cue ranking (AI model unavailable)"
            if energy>.20: method+=" + audio"
            if hook>.0: method+=" + reaction cues"
        elif energy>.01 or burst>.01:
            method="Audio energy ranking (no speech)"
        else:
            method="Evenly spaced fallback (no speech)"
        # The first few words are a preview label, not an AI-written headline.
        title=" ".join(words[:9]).strip(" ,.!?") or f"Highlight at {int(start)//60}:{int(start)%60:02}"
        scored.append((score,{"start":start,"end":end,"title":title,"transcript":text,"method":method}))
    scored.sort(key=lambda item:(-item[0],item[1]["start"]))
    chosen=[]
    for _,clip in scored:
        # No overlapping clips from the same job; fewer if the source cannot fit them.
        if any(clip["start"]<c["end"]-.002 and clip["end"]>c["start"]+.002 for c in chosen):
            continue
        chosen.append(clip)
        if len(chosen)>=count: break
    return chosen

def stamp(seconds):
    ms=max(0,round(seconds*1000)); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def captions_for(segments,start,end,out):
    cues=[]
    for seg in segments:
        words=seg.get("words",[])
        if words:
            for i in range(0,len(words),5):
                group=words[i:i+5]
                a,b=group[0]["start"],group[-1]["end"]
                txt=" ".join(w["text"] for w in group if w["end"]>start and w["start"]<end)
                if txt and b>start and a<end: cues.append((max(a,start)-start,min(b,end)-start,txt))
        elif seg["end"]>start and seg["start"]<end:
            cues.append((max(seg["start"],start)-start,min(seg["end"],end)-start,seg["text"]))
    lines=[]
    for a,b,t in sorted(cues):
        if b<=a: continue
        t=re.sub(r"[\r\n<>]", " ",t)
        lines.append(f"{len(lines)+1}\n{stamp(a)} --> {stamp(b)}\n{t}\n")
    out.write_text("\n".join(lines),encoding="utf-8")
    return bool(lines)

def render(path,folder,clip,segments,caption,framing,index):
    out=folder/f"clip-{index}.mp4"
    srt=folder/f"clip-{index}.srt"
    start,end=clip["start"],clip["end"]
    has_captions=captions_for(segments,start,end,srt) if caption else False
    if not has_captions: srt.unlink(missing_ok=True)
    filt=("scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280" if framing=="crop" else
          "scale=720:1280:force_original_aspect_ratio=decrease,pad=720:1280:(ow-iw)/2:(oh-ih)/2:color=0x111111")
    filt+=",setsar=1"
    if has_captions:
        # Path is generated server-side inside a UUID directory.
        filt+=f",subtitles={srt}:force_style='FontName=DejaVu Sans,FontSize=19,Bold=1,Outline=2,Shadow=0,Alignment=2,MarginV=55,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000'"
    run(["ffmpeg","-nostdin","-y","-v","error","-protocol_whitelist","file,pipe","-ss",str(start),"-i",str(path),"-t",str(end-start),
         "-map","0:v:0","-map","0:a:0?","-vf",filt,"-c:v","libx264","-preset","veryfast","-crf","23","-pix_fmt","yuv420p","-r","30","-threads","2","-c:a","aac","-b:a","128k","-movflags","+faststart",str(out)])
    return {**clip,"file":out.name,"captions":srt.name if has_captions else None,"duration":round(end-start,2)}

def process(path,folder,length,count,caption,framing,update,transcriber=transcribe,ranker=semantic_rank):
    duration,audio=probe(path)
    update("Transcribing speech",15)
    segments=[]
    profile=[]
    if audio:
        wav=folder/"audio.wav"
        run(["ffmpeg","-nostdin","-y","-v","error","-protocol_whitelist","file,pipe","-i",str(path),"-vn","-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)])
        profile=audio_profile(wav)
        segments=transcriber(wav)
        wav.unlink(missing_ok=True)
    update("Ranking speech and audio highlights",45)
    windows=choose_windows(segments,duration,length,count,ranker,profile)
    clips=[]
    for i,w in enumerate(windows,1):
        update(f"Rendering clip {i} of {len(windows)}",50+int(45*(i-1)/len(windows)))
        clips.append(render(path,folder,w,segments,caption,framing,i))
    return clips
