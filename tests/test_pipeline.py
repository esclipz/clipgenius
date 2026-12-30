import json, os, subprocess, tempfile, unittest, wave
from unittest.mock import patch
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
    def test_rank(self):
        seg=[{"start":10,"end":12,"text":"ordinary"},{"start":45,"end":50,"text":"big surprise"}]
        c=choose_windows(seg,80,15,1,lambda texts:[1 if "surprise" in t else 0 for t in texts])
        self.assertIn("surprise",c[0]["transcript"])

if __name__=="__main__": unittest.main()
