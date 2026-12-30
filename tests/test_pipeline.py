import json, os, subprocess, tempfile, unittest, wave
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
from backend import pipeline
from pathlib import Path
from backend.pipeline import process, choose_windows, probe

class PipelineTest(unittest.TestCase):
    def test_transcription_uses_pcm_array_not_pyav(self):
        with tempfile.TemporaryDirectory() as d:
            wav=Path(d)/"audio.wav"
            original=np.array([-32768,0,16384,32767],dtype="<i2")
            with wave.open(str(wav),"wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(16000)
                out.writeframes(original.tobytes())
            class FakeWhisper:
                def transcribe(self,samples,**kwargs):
                    assert isinstance(samples,np.ndarray)
                    assert samples.dtype==np.float32
                    np.testing.assert_allclose(samples,original.astype(np.float32)/32768)
                    return iter([]),None
            with patch.object(pipeline,"_whisper",FakeWhisper()):
                self.assertEqual(pipeline.transcribe(wav),[])
    def test_chunked_transcription_keeps_source_timestamps_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as d:
            wav=Path(d)/"audio.wav"
            with wave.open(str(wav),"wb") as out:
                out.setnchannels(1);out.setsampwidth(2);out.setframerate(16000)
                out.writeframes(bytes(10*16000*2))
            # These three words occur at absolute times across chunk boundaries.
            events=[(1.,1.3,"one"),(3.8,4.4,"two"),(7.8,8.6,"three"),(9.1,9.4,"four")]
            read_ranges=[(0,6),(2,10),(6,10)]
            class FakeWhisper:
                calls=0
                def transcribe(self,samples,**kwargs):
                    offset,end=read_ranges[self.calls];self.calls+=1
                    assert len(samples)==(end-offset)*16000
                    words=[SimpleNamespace(start=a-offset,end=b-offset,word=text) for a,b,text in events if a>=offset and b<=end]
                    return iter([SimpleNamespace(start=0.,end=end-offset,text="words",words=words)]),None
            model=FakeWhisper(); progress=[]
            with patch.object(pipeline,"_whisper",model):
                result=pipeline.transcribe(wav,chunk_seconds=4,progress=lambda *x:progress.append(x))
            words=[w for seg in result for w in seg["words"]]
            self.assertEqual([w["text"] for w in words],["one","two","three","four"])
            np.testing.assert_allclose([w["start"] for w in words],[1,3.8,7.8,9.1])
            self.assertEqual(progress,[(1,3),(2,3),(3,3)])
    def test_two_hour_ranking_preserves_late_event(self):
        segments=[{"start":i,"end":i+2,"text":"routine conversation"} for i in range(0,7100,6)]
        segments.append({"start":7140,"end":7148,"text":"No way! What just happened? A HUGE SURPRISE!"})
        seen=[]
        def ranker(texts):
            seen.extend(texts)
            return [1 if "HUGE SURPRISE" in x else 0 for x in texts]
        c=choose_windows(segments,7200,30,1,ranker)[0]
        self.assertLessEqual(len(seen),480)
        self.assertIn("HUGE SURPRISE",c["transcript"])
        self.assertGreater(c["start"],7100)
    def test_two_hour_duration_limit(self):
        def metadata(duration):
            return json.dumps({"format":{"duration":str(duration),"format_name":"mov,mp4"},"streams":[{"codec_type":"video","width":1920,"height":1080}]})
        with patch.object(pipeline,"run",return_value=metadata(7200)):
            self.assertEqual(probe("file")[0],7200)
        with patch.object(pipeline,"run",return_value=metadata(7201)):
            with self.assertRaises(ValueError): probe("file")
    def test_real_mp4_and_captions(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d); source=folder/"source.mp4"
            subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=12:duration=4","-f","lavfi","-i","anullsrc=r=16000:cl=mono","-t","4","-c:v","libx264","-c:a","aac",str(source)],check=True)
            seg=[{"start":0.2,"end":2.5,"text":"A surprising moment","words":[{"start":0.2,"end":0.8,"text":"A"},{"start":0.8,"end":1.6,"text":"surprising"},{"start":1.6,"end":2.5,"text":"moment"}]}]
            updates=[]
            clips=process(source,folder,15,3,True,"fit",lambda *x:updates.append(x),lambda _:seg,lambda texts:[.7]*len(texts))
            self.assertEqual(len(clips),1)
            self.assertTrue((folder/clips[0]["captions"]).exists())
            self.assertIn("surprising", (folder/clips[0]["captions"]).read_text())
            out=folder/clips[0]["file"]
            data=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(out)]))
            v=next(s for s in data["streams"] if s["codec_type"]=="video")
            self.assertEqual((v["width"],v["height"],v["codec_name"]),(720,1280,"h264"))
            self.assertTrue(any(s["codec_name"]=="aac" for s in data["streams"]))
    def test_silent_fallback(self):
        c=choose_windows([],90,30,3)
        self.assertEqual(len(c),3)
        self.assertTrue(all("fallback" in x["method"] for x in c))
        self.assertTrue(all(0<=x["start"]<x["end"]<=90 for x in c))
    def test_audio_energy_targets_speechless_event(self):
        with tempfile.TemporaryDirectory() as d:
            wav=Path(d)/"audio.wav"
            rng=np.random.default_rng(73)
            samples=np.zeros(90*16000,dtype="<i2")
            samples[52*16000:59*16000]=rng.integers(-18000,18000,size=7*16000,dtype=np.int16)
            with wave.open(str(wav),"wb") as out:
                out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
                out.writeframes(samples.tobytes())
            profile=pipeline.audio_profile(wav)
            self.assertTrue(profile)
            result=choose_windows([],90,15,1,profile=profile)[0]
            self.assertLess(result["start"],59)
            self.assertGreater(result["end"],52)
            self.assertIn("Audio energy",result["method"])
    def test_flat_audio_does_not_create_fake_events(self):
        with tempfile.TemporaryDirectory() as d:
            wav=Path(d)/"audio.wav"
            with wave.open(str(wav),"wb") as out:
                out.setnchannels(1); out.setsampwidth(2); out.setframerate(16000)
                out.writeframes(bytes(16000*2*4))
            self.assertEqual(pipeline.audio_profile(wav),[])
    def test_semantic_failure_has_honest_fallback(self):
        seg=[{"start":3,"end":7,"text":"Testing the mic, starting soon"},{"start":42,"end":46,"text":"No way! What just happened? Let's go!"}]
        def unavailable(_): raise RuntimeError("offline model")
        with self.assertLogs("backend.pipeline",level="WARNING"):
            result=choose_windows(seg,80,15,1,unavailable)[0]
        self.assertIn("No way",result["transcript"])
        self.assertIn("AI model unavailable",result["method"])
    def test_multiple_highlights_never_overlap(self):
        seg=[{"start":i,"end":i+2,"text":"No way! What just happened?"} for i in range(0,120,6)]
        clips=choose_windows(seg,120,15,5,lambda texts:[.2]*len(texts))
        self.assertGreater(len(clips),1)
        chronological=sorted(clips,key=lambda c:c["start"])
        self.assertTrue(all(a["end"]<=b["start"]+.002 for a,b in zip(chronological,chronological[1:])))
    def test_transcript_uses_only_words_in_window(self):
        segments=[{"start":0,"end":12,"text":"Before surprise after","words":[{"start":0,"end":2,"text":"Before"},{"start":6,"end":7,"text":"surprise"},{"start":10,"end":11,"text":"after"}]}]
        self.assertEqual(pipeline.window_text(segments,5,8),"surprise")
    def test_rank(self):
        seg=[{"start":10,"end":12,"text":"ordinary"},{"start":45,"end":50,"text":"big surprise"}]
        c=choose_windows(seg,80,15,1,lambda texts:[1 if "surprise" in t else 0 for t in texts])
        self.assertIn("surprise",c[0]["transcript"])

if __name__=="__main__": unittest.main()
