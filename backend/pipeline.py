"""CPU video pipeline. All media is supplied as a local, authorized file."""
import json, logging, math, os, re, subprocess, threading, wave
from pathlib import Path
from bisect import bisect_left, bisect_right

MAX_SECONDS = int(os.getenv("MAX_VIDEO_SECONDS", "7200"))
CHUNK_SECONDS = 180
CHUNK_OVERLAP = 2.0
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

def transcribe(path,progress=None,chunk_seconds=CHUNK_SECONDS):
    """Transcribe overlapping PCM slices, keeping timestamps in source time.
    Only one slice is in memory; overlap supplies context at chunk edges.
    """
    import numpy as np
    global _whisper
    result=[]
    with wave.open(str(path),"rb") as audio:
        if (audio.getnchannels(),audio.getframerate(),audio.getsampwidth()) != (1,16000,2):
            raise ValueError("Expected mono 16 kHz PCM audio.")
        rate=audio.getframerate()
        total=audio.getnframes()
        core_frames=max(1,round(chunk_seconds*rate))
        overlap_frames=round(CHUNK_OVERLAP*rate)
        chunks=max(1,math.ceil(total/core_frames))
        with MODEL_LOCK:
            if _whisper is None:
                from faster_whisper import WhisperModel
                _whisper=WhisperModel(os.getenv("WHISPER_MODEL","base"),device="cpu",compute_type="int8",cpu_threads=2)
            for index in range(chunks):
                core_start=index*core_frames
                core_end=min(total,core_start+core_frames)
                read_start=max(0,core_start-overlap_frames)
                read_end=min(total,core_end+overlap_frames)
                if read_end<=read_start: continue
                audio.setpos(read_start)
                samples=np.frombuffer(audio.readframes(read_end-read_start),dtype="<i2").astype(np.float32)/32768.0
                segments,_=_whisper.transcribe(samples,vad_filter=True,word_timestamps=True)
                offset=read_start/rate
                low,high=core_start/rate,core_end/rate
                for seg in segments:
                    words=[]
                    # Assign each word to its core interval by midpoint. This removes
                    # duplicate overlap while retaining the real start/end timestamps.
                    for w in (seg.words or []):
                        if w.start is None or w.end is None: continue
                        a,b=offset+float(w.start),offset+float(w.end)
                        if math.isfinite(a) and math.isfinite(b) and low <= (a+b)/2 < high and b>a:
                            words.append({"start":max(0.,a),"end":min(total/rate,b),"text":w.word.strip()})
                    if words:
                        result.append({"start":words[0]["start"],"end":words[-1]["end"],"text":" ".join(w["text"] for w in words),"words":words})
                    elif not seg.words:
                        a,b=offset+float(seg.start),offset+float(seg.end)
                        if math.isfinite(a) and math.isfinite(b) and low <= (a+b)/2 < high and b>a:
                            result.append({"start":max(low,a),"end":min(high,b),"text":seg.text.strip(),"words":[]})
                if progress: progress(index+1,chunks)
    return sorted(result,key=lambda x:(x["start"],x["end"]))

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

class TranscriptIndex:
    """Index ordered segments for fast overlapping-window lookup on long recordings."""
    def __init__(self,segments):
        self.segments=sorted(segments,key=lambda s:s["start"])
        self.starts=[s["start"] for s in self.segments]
        self.max_ends=[]
        end=-math.inf
        for seg in self.segments:
            end=max(end,seg["end"]); self.max_ends.append(end)

    def between(self,start,end):
        lo=bisect_right(self.max_ends,start)
        hi=bisect_left(self.starts,end)
        return [s for s in self.segments[lo:hi] if s["end"]>start and s["start"]<end]

def window_text(segments,start,end):
    lookup=segments if isinstance(segments,TranscriptIndex) else TranscriptIndex(segments)
    texts=[]
    for s in lookup.between(start,end):
        words=s.get("words") or []
        if words:
            texts.append(" ".join(w["text"] for w in words if w["end"]>start and w["start"]<end))
        else: texts.append(s["text"])
    return " ".join(t.strip() for t in texts if t.strip())[:1800]

def choose_windows(segments,duration,length,count,ranker=semantic_rank,profile=None):
    length=min(length,duration)
    lookup=TranscriptIndex(segments)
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
    # Shortlist within time buckets, preserving late as well as early highlights.
    # Uniform coverage helps retain quieter stories; local scores favor reactions and audio.
    cap=480 if duration>1800 else 320
    if len(candidates)>cap:
        buckets=min(16,max(4,math.ceil(duration/300)))
        priority=[]
        for j in range(buckets):
            group=[t for t in candidates if min(buckets-1,int(t/max(duration,1)*buckets))==j]
            def prescore(t):
                text=window_text(lookup,t,t+length)
                energy,burst=acoustic_features(profile,t,t+length)
                return .4*min(len(REACTION.findall(text)),3)+.2*energy+.2*burst+.08*(t in boundary)-.1*min(len(FILLER.findall(text)),2)
            quota=max(1,int(cap*.55/buckets))
            priority.extend(sorted(group,key=lambda t:(-prescore(t),t))[:quota])
        coverage_count=cap-len(priority)
        coverage=[candidates[round(i*(len(candidates)-1)/max(1,coverage_count-1))] for i in range(coverage_count)]
        candidates=sorted(set(priority+coverage))
    texts=[window_text(lookup,t,t+length) for t in candidates]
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
        cut_start=any(s["start"]+.4<start<s["end"]-.4 for s in lookup.between(start-.01,start+.01))
        cut_end=any(s["start"]+.4<end<s["end"]-.4 for s in lookup.between(end-.01,end+.01))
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
    update("Extracting audio",10)
    segments=[]
    profile=[]
    if audio:
        wav=folder/"audio.wav"
        run(["ffmpeg","-nostdin","-y","-v","error","-protocol_whitelist","file,pipe","-i",str(path),"-vn","-ac","1","-ar","16000","-c:a","pcm_s16le",str(wav)],timeout=max(900,math.ceil(duration/4)))
        update("Analyzing audio energy",13)
        profile=audio_profile(wav)
        update("Transcribing speech",15)
        if transcriber is transcribe:
            segments=transcriber(wav,progress=lambda done,total:update(f"Transcribing section {done} of {total}",15+round(28*done/total)))
        else:
            segments=transcriber(wav)
        wav.unlink(missing_ok=True)
    update("Ranking speech and audio highlights",45)
    windows=choose_windows(segments,duration,length,count,ranker,profile)
    clips=[]
    for i,w in enumerate(windows,1):
        update(f"Rendering clip {i} of {len(windows)}",50+int(45*(i-1)/len(windows)))
        clips.append(render(path,folder,w,segments,caption,framing,i))
    return clips
