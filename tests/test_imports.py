import tempfile,time,unittest
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
import httpx
from backend.imports import parse_source,cdn_allowed,TwitchImport,ImportFailure

class ImportTests(unittest.TestCase):
    def test_canonical_urls(self):
        self.assertEqual(parse_source("https://youtu.be/AbCdEf012_-?si=x","youtube")["url"],"https://www.youtube.com/watch?v=AbCdEf012_-")
        self.assertEqual(parse_source("https://www.youtube.com/shorts/AbCdEf012_-","youtube")["kind"],"youtube-video")
        self.assertEqual(parse_source("https://www.twitch.tv/somechannel/clip/AwesomeClip-abc?foo=bar","twitch")["id"],"AwesomeClip-abc")
        self.assertEqual(parse_source("https://www.twitch.tv/videos/12345","twitch")["kind"],"twitch-vod")
    def test_reject_untrusted_source(self):
        for url in ["https://youtube.com.evil.test/watch?v=AbCdEf012_-","https://youtube.com@evil.test/watch?v=AbCdEf012_-","http://www.youtube.com/watch?v=AbCdEf012_-","https://www.youtube.com:9000/watch?v=AbCdEf012_-","https://127.0.0.1/watch?v=AbCdEf012_-","https://youtu.be/notavalidid123","https://youtube.com/playlist?list=123"]:
            with self.subTest(url=url),self.assertRaises(ImportFailure): parse_source(url,"youtube")
        self.assertFalse(cdn_allowed("https://production.assets.clips.twitchcdn.net.evil.test/file.mp4"))
        self.assertFalse(cdn_allowed("http://production.assets.clips.twitchcdn.net/file.mp4"))
        self.assertFalse(cdn_allowed("https://127.0.0.1/private"))
        self.assertTrue(cdn_allowed("https://production.assets.clips.twitchcdn.net/file.mp4?token=abc"))
    def provider(self,cdn_url="https://production.assets.clips.twitchcdn.net/file.mp4",cdn_response=200,denied=False):
        calls=[]
        def handle(req):
            calls.append(req)
            if req.url.host=="id.twitch.tv" and req.url.path=="/oauth2/token":
                self.assertIn(b"client_secret=test-secret",req.content)
                return httpx.Response(200,json={"access_token":"fake-access-token"})
            if req.url.host=="id.twitch.tv" and req.url.path=="/oauth2/validate":
                self.assertEqual(req.headers["authorization"],"OAuth fake-access-token")
                return httpx.Response(200,json={"client_id":"test-app","user_id":"123","login":"creator","expires_in":3600,"scopes":["editor:manage:clips"]})
            if req.url.host=="api.twitch.tv" and req.url.path=="/helix/clips":
                self.assertEqual(req.url.params["id"],"ExampleClip")
                return httpx.Response(200,json={"data":[{"id":"ExampleClip","broadcaster_id":"456"}]})
            if req.url.host=="api.twitch.tv" and req.url.path=="/helix/clips/downloads":
                self.assertEqual(req.url.params["editor_id"],"123")
                self.assertEqual(req.url.params["broadcaster_id"],"456")
                self.assertEqual(req.headers["authorization"],"Bearer fake-access-token")
                if denied: return httpx.Response(403)
                return httpx.Response(200,json={"data":[{"clip_id":"ExampleClip","landscape_download_url":cdn_url}]})
            if req.url.host=="production.assets.clips.twitchcdn.net":
                self.assertNotIn("authorization",req.headers)
                self.assertNotIn("client-id",req.headers)
                if cdn_response==302: return httpx.Response(302,headers={"location":"https://127.0.0.1/internal"})
                return httpx.Response(200,headers={"content-type":"video/mp4"},content=b"mock-mp4")
            self.fail("Unexpected request to "+str(req.url))
        manager=TwitchImport("test-app","test-secret","http://localhost:8001/api/twitch/callback",lambda:httpx.Client(transport=httpx.MockTransport(handle),follow_redirects=False))
        return manager,calls
    def connect(self,m):
        url=m.begin("editor")
        params=parse_qs(urlsplit(url).query)
        state=params["state"][0]
        with self.assertRaises(ImportFailure): m.complete("wrong","code")
        m.complete(state,"valid-code")
        self.assertTrue(m.status()["connected"])
        self.assertEqual(m.status()["login"],"creator")
        with self.assertRaises(ImportFailure): m.complete(state,"valid-code")
    def test_oauth_and_official_clip_download(self):
        m,calls=self.provider()
        self.connect(m)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"clip.mp4"
            m.download("ExampleClip",path,500)
            self.assertEqual(path.read_bytes(),b"mock-mp4")
        m.disconnect();self.assertFalse(m.status()["connected"])
    def test_not_editor_or_nonofficial_cdn_or_redirect(self):
        for options in [{"denied":True},{"cdn_url":"https://example.org/movie.mp4"},{"cdn_response":302}]:
            m,calls=self.provider(**options);self.connect(m)
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"clip.mp4"
                with self.assertRaises(ImportFailure): m.download("ExampleClip",p,500)
                self.assertFalse(p.exists())
                self.assertNotIn("127.0.0.1",[r.url.host for r in calls])
    def test_download_byte_cap(self):
        m,_=self.provider();self.connect(m)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"clip.mp4"
            with self.assertRaises(ImportFailure): m.download("ExampleClip",p,3)
            self.assertFalse(p.exists())
