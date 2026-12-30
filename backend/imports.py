"""Provider-approved video source workflow. No arbitrary URL fetching."""
import os, re, secrets, threading, time
from urllib.parse import urlsplit, parse_qs, urlencode
import httpx

YOUTUBE_ID=re.compile(r"[A-Za-z0-9_-]{11}\Z")
TWITCH_CLIP=re.compile(r"[A-Za-z0-9_-]{1,160}\Z")
CHANNEL=re.compile(r"[A-Za-z0-9_]{1,25}\Z")
VIDEO_ID=re.compile(r"[0-9]{1,24}\Z")

class ImportFailure(ValueError):
    pass

def parse_source(raw,source):
    """Parse only known platform page URLs into a canonical reference; never fetch them."""
    if len(raw)>2048: raise ImportFailure("Source link is too long.")
    try:
        u=urlsplit(raw.strip())
        if u.scheme!="https" or u.username or u.password or u.port is not None:
            raise ValueError()
    except ValueError:
        raise ImportFailure("Enter a valid HTTPS platform video link.")
    host=u.hostname or ""
    bits=u.path.strip("/").split("/")
    if source=="youtube":
        if host=="youtu.be" and len(bits)==1: ident=bits[0]
        elif host in ("youtube.com","www.youtube.com","m.youtube.com"):
            if bits==["watch"]: ident=parse_qs(u.query).get("v",[""])[0]
            elif len(bits)==2 and bits[0] in ("shorts","live"): ident=bits[1]
            else: ident=""
        else: ident=""
        if not YOUTUBE_ID.fullmatch(ident): raise ImportFailure("Enter a YouTube watch, Shorts, live replay, or youtu.be video link.")
        return {"kind":"youtube-video","id":ident,"url":"https://www.youtube.com/watch?v="+ident}
    if source=="twitch":
        ident=""
        if host=="clips.twitch.tv" and len(bits)==1: ident=bits[0]
        elif host in ("twitch.tv","www.twitch.tv","m.twitch.tv"):
            if len(bits)==3 and CHANNEL.fullmatch(bits[0]) and bits[1]=="clip": ident=bits[2]
            elif len(bits)==2 and bits[0]=="videos" and VIDEO_ID.fullmatch(bits[1]):
                return {"kind":"twitch-vod","id":bits[1],"url":"https://www.twitch.tv/videos/"+bits[1]}
        if not TWITCH_CLIP.fullmatch(ident): raise ImportFailure("Enter a Twitch clip or /videos/ VOD link.")
        return {"kind":"twitch-clip","id":ident,"url":"https://clips.twitch.tv/"+ident}
    raise ImportFailure("Choose YouTube or Twitch before entering a source link.")

def cdn_allowed(raw):
    """Only Twitch-owned clip delivery hosts, from the official Helix API response."""
    try:
        u=urlsplit(raw); host=u.hostname or ""
        return u.scheme=="https" and not u.username and not u.password and u.port is None and (
            host=="production.assets.clips.twitchcdn.net" or
            host.endswith(".clips.twitchcdn.net") or
            bool(re.fullmatch(r"clips-media-assets[0-9]*\.twitch\.tv",host)))
    except (TypeError,ValueError,AttributeError): return False

class TwitchImport:
    def __init__(self,client_id=None,client_secret=None,redirect_uri=None,client_factory=None):
        self.client_id=client_id if client_id is not None else os.getenv("TWITCH_CLIENT_ID","")
        self.client_secret=client_secret if client_secret is not None else os.getenv("TWITCH_CLIENT_SECRET","")
        self.redirect_uri=redirect_uri if redirect_uri is not None else os.getenv("TWITCH_REDIRECT_URI","http://localhost:8001/api/twitch/callback")
        self.factory=client_factory or (lambda: httpx.Client(timeout=httpx.Timeout(40,connect=15),follow_redirects=False,trust_env=False))
        self.lock=threading.Lock()
        self.pending=None
        self.token=None
        self.login=None
        self.expiry=0

    def status(self):
        with self.lock:
            if self.expiry<=time.time():
                self.token=None; self.login=None
            return {"configured":bool(self.client_id and self.client_secret),"connected":bool(self.token),"login":self.login}

    def begin(self,role):
        if not self.client_id or not self.client_secret:
            raise ImportFailure("Twitch is not configured on this server. Add the Twitch app credentials first.")
        scopes={"broadcaster":"channel:manage:clips","editor":"editor:manage:clips"}
        if role not in scopes: raise ImportFailure("Choose broadcaster or editor access.")
        state=secrets.token_urlsafe(32)
        with self.lock: self.pending=(state,time.time()+600,scopes[role])
        return "https://id.twitch.tv/oauth2/authorize?"+urlencode({"client_id":self.client_id,"redirect_uri":self.redirect_uri,"response_type":"code","scope":scopes[role],"state":state,"force_verify":"true"})

    def disconnect(self):
        with self.lock:
            self.pending=None; self.token=None; self.login=None; self.expiry=0

    def _validate(self,client,token,scope=None):
        response=client.get("https://id.twitch.tv/oauth2/validate",headers={"Authorization":"OAuth "+token})
        if response.status_code!=200: raise ImportFailure("Twitch authorization expired or was revoked. Reconnect Twitch.")
        info=response.json()
        scopes=set(info.get("scopes") or [])
        if info.get("client_id")!=self.client_id or not info.get("user_id") or not scopes.intersection({"editor:manage:clips","channel:manage:clips"}) or (scope and scope not in scopes):
            raise ImportFailure("Twitch did not grant the required clip permission. Reconnect with the correct account.")
        return info

    def complete(self,state,code,error=None):
        with self.lock:
            pending=self.pending
            if not pending or pending[1]<time.time() or not secrets.compare_digest(pending[0],state or ""):
                raise ImportFailure("Invalid or expired Twitch authorization. Start again.")
            self.pending=None
        if error or not code: raise ImportFailure("Twitch authorization was canceled.")
        try:
            with self.factory() as client:
                r=client.post("https://id.twitch.tv/oauth2/token",data={"client_id":self.client_id,"client_secret":self.client_secret,"code":code,"grant_type":"authorization_code","redirect_uri":self.redirect_uri})
                if r.status_code!=200: raise ImportFailure("Twitch authorization failed. Verify the app credentials and redirect URL.")
                token=r.json().get("access_token")
                if not token: raise ImportFailure("Twitch did not provide an access token.")
                info=self._validate(client,token,pending[2])
        except (httpx.HTTPError,KeyError,ValueError) as e:
            if isinstance(e,ImportFailure): raise
            raise ImportFailure("Could not connect to Twitch. Check network access and try again.") from None
        with self.lock:
            self.token=token; self.login=info.get("login") or "Twitch account"; self.expiry=time.time()+max(0,int(info.get("expires_in",0)))

    def download(self,clip_id,path,max_bytes):
        """Get metadata and official temporary download URL using the authorized account."""
        if not TWITCH_CLIP.fullmatch(clip_id): raise ImportFailure("Invalid Twitch clip ID.")
        with self.lock:
            token=self.token
            expiry=self.expiry
        if not token or expiry<=time.time(): raise ImportFailure("Connect Twitch with the broadcaster or editor account first.")
        try:
            with self.factory() as client:
                user=self._validate(client,token)
                headers={"Authorization":"Bearer "+token,"Client-Id":self.client_id}
                r=client.get("https://api.twitch.tv/helix/clips",params={"id":clip_id},headers=headers)
                if r.status_code!=200: raise ImportFailure("Twitch could not retrieve the clip. Check the link and authorization.")
                clips=r.json().get("data") or []
                clip=next((c for c in clips if c.get("id")==clip_id),None)
                if not clip or not clip.get("broadcaster_id"): raise ImportFailure("Twitch clip not found or no longer available.")
                r=client.get("https://api.twitch.tv/helix/clips/downloads",params={"clip_id":clip_id,"broadcaster_id":clip["broadcaster_id"],"editor_id":user["user_id"]},headers=headers)
                if r.status_code in (401,403): raise ImportFailure("Twitch does not permit this account to download that broadcaster's clip.")
                if r.status_code!=200: raise ImportFailure("Twitch could not issue a download for this clip.")
                row=next((c for c in (r.json().get("data") or []) if c.get("clip_id")==clip_id),None)
                if not row: raise ImportFailure("Twitch did not grant access to this clip. Connect as its broadcaster or authorized editor.")
                url=row.get("landscape_download_url") or row.get("portrait_download_url")
                if not cdn_allowed(url): raise ImportFailure("Twitch did not return a supported official clip download address.")
                # No auth headers sent to CDN. Redirects are deliberately disabled.
                with client.stream("GET",url,headers={"Accept":"video/mp4,application/octet-stream"}) as stream:
                    if stream.status_code!=200: raise ImportFailure("Twitch's temporary clip download failed. Try importing the link again.")
                    content_type=stream.headers.get("content-type","").split(";")[0].lower()
                    if content_type not in ("video/mp4","application/octet-stream"): raise ImportFailure("Twitch did not return an MP4 video.")
                    if int(stream.headers.get("content-length","0"))>max_bytes: raise ImportFailure("Clip exceeds the upload limit.")
                    total=0
                    deadline=time.monotonic()+180
                    with path.open("wb") as out:
                        for chunk in stream.iter_bytes():
                            total+=len(chunk)
                            if total>max_bytes or time.monotonic()>deadline: raise ImportFailure("Clip exceeded the download limits.")
                            out.write(chunk)
                    if not total: raise ImportFailure("Twitch returned an empty clip.")
        except (httpx.HTTPError,KeyError,ValueError) as e:
            path.unlink(missing_ok=True)
            if isinstance(e,ImportFailure): raise
            raise ImportFailure("Twitch import failed. Check the account connection and try again.") from None
