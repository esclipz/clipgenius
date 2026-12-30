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
if __name__=="__main__":unittest.main()
