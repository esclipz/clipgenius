import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
tmp=tempfile.TemporaryDirectory()
os.environ["CLIP_DATA_DIR"]=tmp.name
os.environ["CLIPGENIUS_TOKEN"]="test-key"
from fastapi.testclient import TestClient
from backend import app
class ApiTest(unittest.TestCase):
    def test_authorization_and_lifecycle(self):
        token={"Authorization":"Bearer test-key","Content-Type":"application/octet-stream"}
        with TestClient(app.app) as c:
            self.assertEqual(c.get("/api/jobs").status_code,401)
            self.assertEqual(c.post("/api/jobs?authorized=false",headers=token,content=b"abc").status_code,400)
            def fake(path,folder,*args):
                (folder/"clip-1.mp4").write_bytes(b"example")
                return [{"file":"clip-1.mp4","captions":None}]
            with patch.object(app,"process",fake):
                r=c.post("/api/jobs?authorized=true",headers=token,content=b"abc")
                self.assertEqual(r.status_code,202,r.text); key=r.json()["id"]
                for _ in range(100):
                    j=c.get(f"/api/jobs/{key}",headers=token).json()
                    if j["state"]=="ready":break
                    time.sleep(.01)
                self.assertEqual(j["state"],"ready")
                self.assertEqual(c.get(f"/api/jobs/{key}/files/clip-1.mp4").status_code,401)
                self.assertEqual(c.get(f"/api/jobs/{key}/files/clip-1.mp4",headers=token).content,b"example")
                self.assertEqual(c.get(f"/api/jobs/{key}/files/source.video",headers=token).status_code,404)
                self.assertEqual(c.delete(f"/api/jobs/{key}",headers=token).status_code,200)
                self.assertEqual(c.get(f"/api/jobs/{key}",headers=token).status_code,404)
    def test_limits_and_disk_protection(self):
        token={"Authorization":"Bearer test-key","Content-Type":"application/octet-stream"}
        with TestClient(app.app) as c:
            self.assertEqual(c.get("/api/limits").status_code,401)
            limits=c.get("/api/limits",headers=token).json()
            self.assertEqual(limits["max_upload_bytes"],4096*1024*1024)
            self.assertEqual(limits["max_video_seconds"],7200)
            self.assertEqual(limits["max_clips"],10)
            with patch.object(app,"MAX_BYTES",3):
                self.assertEqual(c.post("/api/jobs?authorized=true",headers=token,content=b"1234").status_code,413)
            with patch.object(app.shutil,"disk_usage",return_value=type("Disk",(),{"free":100})()):
                self.assertEqual(c.post("/api/jobs?authorized=true",headers=token,content=b"x").status_code,507)
            self.assertEqual(c.post("/api/jobs?authorized=true&count=11",headers=token,content=b"x").status_code,400)
    def test_import_requires_permission_and_platform_link(self):
        token={"Authorization":"Bearer test-key","Content-Type":"application/octet-stream"}
        with TestClient(app.app) as c:
            self.assertEqual(c.get("/api/twitch/status").status_code,401)
            self.assertEqual(c.post("/api/jobs/twitch?source_url=https://clips.twitch.tv/ExampleClip",headers=token).status_code,400)
            self.assertEqual(c.post("/api/jobs/twitch?source_url=https://www.twitch.tv/videos/123&authorized=true",headers=token).status_code,400)
            self.assertEqual(c.post("/api/jobs/twitch?source_url=https://clips.twitch.tv/ExampleClip&authorized=true",headers=token).status_code,401)
            self.assertEqual(c.post("/api/jobs?authorized=true&source=youtube&source_url=https://evil.test/file",headers=token,content=b"x").status_code,400)
            def fake_process(path,folder,*args):
                self.assertEqual(path.read_bytes(),b"mock-video")
                (folder/"clip-1.mp4").write_bytes(b"example")
                return [{"file":"clip-1.mp4","captions":None}]
            def fake_download(ident,path,limit):
                self.assertEqual(ident,"ExampleClip");path.write_bytes(b"mock-video")
            with patch.object(app,"process",fake_process),patch.object(app.twitch,"status",return_value={"connected":True}),patch.object(app.twitch,"download",fake_download):
                r=c.post("/api/jobs/twitch?source_url=https://clips.twitch.tv/ExampleClip&authorized=true",headers=token)
                self.assertEqual(r.status_code,202,r.text)
                key=r.json()["id"]
                for _ in range(100):
                    job=c.get("/api/jobs/"+key,headers=token).json()
                    if job["state"]=="ready": break
                    time.sleep(.01)
                self.assertEqual(job["state"],"ready")
                self.assertEqual(job["source_url"],"https://clips.twitch.tv/ExampleClip")
                c.delete("/api/jobs/"+key,headers=token)
if __name__=="__main__":unittest.main()
