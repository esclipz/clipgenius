"""Single-instance private beta service, not a multi-tenant public service."""
import asyncio, hmac, logging, os, shutil, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from .pipeline import process, MAX_SECONDS
from .imports import TwitchImport, ImportFailure, parse_source

ROOT=Path(os.getenv("CLIP_DATA_DIR","/tmp/clipgenius-jobs")).resolve()
ROOT.mkdir(parents=True,exist_ok=True)
TOKEN=os.getenv("CLIPGENIUS_TOKEN","")
MAX_BYTES=int(os.getenv("MAX_UPLOAD_MB","4096"))*1024*1024
UPLOAD_TIMEOUT=int(os.getenv("UPLOAD_TIMEOUT_SECONDS","1800"))
# Reserve disk room for extracted PCM and rendered output.
SCRATCH_RESERVE=512*1024*1024
MAX_CLIPS=10
TTL=24*3600
jobs={}
lock=threading.Lock()
pool=ThreadPoolExecutor(max_workers=1)
log=logging.getLogger("clipgenius")
app=FastAPI(title="ClipGenius Private Beta")
twitch=TwitchImport()
origins=os.getenv("ALLOWED_ORIGINS","https://esclips.net,https://www.esclips.net,http://localhost:8000,http://127.0.0.1:8000").split(",")
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=["GET","POST","DELETE"],allow_headers=["Authorization","Content-Type"],expose_headers=["Content-Disposition"])

def auth(req):
    if not TOKEN: raise HTTPException(503,"Server access token has not been configured.")
    if not hmac.compare_digest(req.headers.get("authorization",""),"Bearer "+TOKEN): raise HTTPException(401,"Incorrect or missing beta access key.")

def clean():
    now=time.time()
    for k,j in list(jobs.items()):
        if j["state"] in ("ready","error") and now-j["created"]>TTL:
            shutil.rmtree(ROOT/k,ignore_errors=True); jobs.pop(k,None)
    # Remove abandoned data after process restart.
    for p in ROOT.iterdir():
        if p.is_dir() and p.name not in jobs and now-p.stat().st_mtime>TTL:
            shutil.rmtree(p,ignore_errors=True)

@app.get("/api/limits")
def limits(req:Request):
    auth(req)
    return {"max_upload_bytes":MAX_BYTES,"max_video_seconds":MAX_SECONDS,"max_clips":MAX_CLIPS}

@app.get("/api/health")
def health():
    return {"status":"ready" if TOKEN else "configuration required"}

def validate_options(length,count,framing,source,authorized):
    if not authorized: raise HTTPException(400,"Confirm you have the right to edit and republish the video and all included audio.")
    if length not in (15,30,45,60) or not 1 <= count <= MAX_CLIPS or framing not in ("fit","crop") or source not in ("file","twitch","youtube"):
        raise HTTPException(400,"Invalid clip options.")

def reference(source,source_url):
    if not source_url: return None
    try: return parse_source(source_url,source)
    except ImportFailure as e: raise HTTPException(400,str(e)) from None

def reserve(source,meta,stage):
    with lock:
        clean()
        if any(j["state"] in ("uploading","processing") for j in jobs.values()): raise HTTPException(429,"One job is already active. Try again when it finishes.")
        if len(jobs)>=10: raise HTTPException(429,"Delete a completed job before uploading another.")
        key=uuid.uuid4().hex; folder=ROOT/key; folder.mkdir()
        jobs[key]={"id":key,"created":time.time(),"source":source,"source_url":meta["url"] if meta else None,"state":"uploading","stage":stage,"progress":0,"clips":[]}
    return key,folder,folder/"source.video"

def start_processing(key,folder,path,length,count,captions,framing,fetch=None):
    def update(stage,progress):
        with lock: jobs[key].update(state="processing",stage=stage,progress=progress)
    def work():
        try:
            if fetch:
                update("Downloading authorized Twitch clip",5)
                fetch()
            clips=process(path,folder,length,count,captions,framing,update)
            with lock: jobs[key].update(state="ready",stage="Finished",progress=100,clips=clips)
        except Exception as e:
            # Provider errors have safe, actionable messages. Do not log credentials or signed URLs.
            if isinstance(e,ImportFailure):
                log.warning("Twitch import failed for job %s",key)
            else:
                log.exception("Processing failed for %s",key)
            for p in folder.glob("*"): p.unlink(missing_ok=True)
            msg=str(e) if isinstance(e,ValueError) else "Processing failed. Check supported media, model availability and server logs."
            with lock: jobs[key].update(state="error",stage=msg,progress=0)
        finally:
            path.unlink(missing_ok=True)
    update("Queued",5)
    pool.submit(work)

@app.post("/api/jobs",status_code=202)
async def upload(req:Request,length:int=30,count:int=3,captions:bool=True,framing:str="fit",authorized:bool=False,source:str="file",source_url:str=""):
    auth(req)
    validate_options(length,count,framing,source,authorized)
    meta=reference(source,source_url)
    if not req.headers.get("content-type","").startswith(("video/","application/octet-stream")):
        raise HTTPException(415,"Upload a video file.")
    try:
        declared=int(req.headers.get("content-length","0"))
    except ValueError: raise HTTPException(400,"Invalid content length.")
    if declared<0: raise HTTPException(400,"Invalid content length.")
    if declared>MAX_BYTES: raise HTTPException(413,"Video is too large for the configured upload limit.")
    with lock:
        clean()
        if shutil.disk_usage(ROOT).free < declared+SCRATCH_RESERVE:
            raise HTTPException(507,"Not enough free disk space for the upload and video processing. Free up space or use a smaller file.")
    key,folder,path=reserve(source,meta,"Uploading")
    try:
        total=0
        disk_check=0
        with path.open("wb") as f:
            async with asyncio.timeout(UPLOAD_TIMEOUT):
                async for chunk in req.stream():
                    total+=len(chunk)
                    if total>MAX_BYTES: raise HTTPException(413,"Video is too large for the configured upload limit.")
                    if total>=disk_check:
                        if shutil.disk_usage(ROOT).free < SCRATCH_RESERVE+len(chunk):
                            raise HTTPException(507,"Not enough free disk space to complete the upload.")
                        disk_check=total+64*1024*1024
                    f.write(chunk)
                    if declared:
                        with lock: jobs[key]["progress"]=min(4,round(4*total/declared))
        if total==0: raise HTTPException(400,"Empty upload.")
    except TimeoutError:
        with lock: jobs.pop(key,None)
        shutil.rmtree(folder,ignore_errors=True)
        raise HTTPException(408,"Upload timed out. Try again or use a smaller file.") from None
    except BaseException:
        with lock: jobs.pop(key,None)
        shutil.rmtree(folder,ignore_errors=True)
        raise
    start_processing(key,folder,path,length,count,captions,framing)
    return {"id":key}

@app.get("/api/twitch/status")
def twitch_status(req:Request):
    auth(req); return twitch.status()

@app.post("/api/twitch/connect")
def connect_twitch(req:Request,role:str="broadcaster"):
    auth(req)
    try: return {"url":twitch.begin(role)}
    except ImportFailure as e: raise HTTPException(400,str(e)) from None

@app.get("/api/twitch/callback",response_class=HTMLResponse)
def twitch_callback(state:str="",code:str="",error:str=""):
    # OAuth callback is protected by single-use random state, not the browser beta key.
    try:
        twitch.complete(state,code,error)
        ok=True
    except ImportFailure:
        ok=False
    message=("Twitch connected. Close this tab and return to ClipGenius." if ok else
             "Twitch authorization did not complete. Return to ClipGenius and try again.")
    return HTMLResponse("<!doctype html><html lang='en'><meta charset='utf-8'><title>Twitch connection</title><h1>"+message+"</h1></html>",
                        status_code=200 if ok else 400,headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","Content-Security-Policy":"default-src 'none'; frame-ancestors 'none'"})

@app.delete("/api/twitch/connection")
def disconnect_twitch(req:Request):
    auth(req); twitch.disconnect(); return {"disconnected":True}

@app.post("/api/jobs/twitch",status_code=202)
def import_twitch(req:Request,source_url:str,length:int=30,count:int=3,captions:bool=True,framing:str="fit",authorized:bool=False):
    auth(req)
    validate_options(length,count,framing,"twitch",authorized)
    meta=reference("twitch",source_url)
    if not meta or meta["kind"]!="twitch-clip":
        raise HTTPException(400,"Automatic import supports Twitch clip links only. Download VODs through Video Producer and upload the file.")
    if not twitch.status()["connected"]: raise HTTPException(401,"Connect your authorized Twitch account first.")
    key,folder,path=reserve("twitch",meta,"Preparing authorized clip import")
    start_processing(key,folder,path,length,count,captions,framing,fetch=lambda: twitch.download(meta["id"],path,MAX_BYTES))
    return {"id":key}

@app.get("/api/jobs")
def list_jobs(req:Request):
    auth(req)
    with lock:
        clean()
        return sorted([dict(j) for j in jobs.values()],key=lambda j:j["created"],reverse=True)

@app.get("/api/jobs/{key}")
def get_job(key:str,req:Request):
    auth(req)
    with lock:
        clean()
        if key not in jobs: raise HTTPException(404,"Job not found.")
        return dict(jobs[key])

@app.get("/api/jobs/{key}/files/{name}")
def download(key:str,name:str,req:Request):
    auth(req)
    with lock:
        j=jobs.get(key)
        if not j or j["state"]!="ready" or name not in [f for c in j["clips"] for f in (c["file"],c["captions"]) if f]:
            raise HTTPException(404,"File not found.")
    p=ROOT/key/name
    if not p.is_file(): raise HTTPException(404,"File expired.")
    return FileResponse(p,media_type="video/mp4" if name.endswith(".mp4") else "application/x-subrip",filename=name)

@app.delete("/api/jobs/{key}")
def delete(key:str,req:Request):
    auth(req)
    with lock:
        j=jobs.get(key)
        if not j: raise HTTPException(404,"Job not found.")
        if j["state"] in ("processing","uploading"): raise HTTPException(409,"Wait for processing to finish.")
        jobs.pop(key); shutil.rmtree(ROOT/key,ignore_errors=True)
    return {"deleted":True}

# Serve same-origin interface for local testing or standalone deployment.
app.mount("/",StaticFiles(directory=Path(__file__).resolve().parent.parent/"public",html=True),name="dashboard")
