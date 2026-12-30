"""Single-instance private beta service, not a multi-tenant public service."""
import asyncio, hmac, logging, os, shutil, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from .pipeline import process

ROOT=Path(os.getenv("CLIP_DATA_DIR","/tmp/clipgenius-jobs")).resolve()
ROOT.mkdir(parents=True,exist_ok=True)
TOKEN=os.getenv("CLIPGENIUS_TOKEN","")
MAX_BYTES=int(os.getenv("MAX_UPLOAD_MB","300"))*1024*1024
TTL=24*3600
jobs={}
lock=threading.Lock()
pool=ThreadPoolExecutor(max_workers=1)
log=logging.getLogger("clipgenius")
app=FastAPI(title="ClipGenius Private Beta")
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

@app.get("/api/health")
def health():
    return {"status":"ready" if TOKEN else "configuration required"}

@app.post("/api/jobs",status_code=202)
async def upload(req:Request,length:int=30,count:int=3,captions:bool=True,framing:str="fit",authorized:bool=False,source:str="file"):
    auth(req)
    if not authorized: raise HTTPException(400,"Confirm you have the right to edit and republish this file.")
    if length not in (15,30,45,60) or count not in (1,2,3,4,5) or framing not in ("fit","crop") or source not in ("file","twitch","youtube"):
        raise HTTPException(400,"Invalid clip options.")
    if not req.headers.get("content-type","").startswith(("video/","application/octet-stream")):
        raise HTTPException(415,"Upload a video file.")
    try:
        declared=int(req.headers.get("content-length","0"))
    except ValueError: raise HTTPException(400,"Invalid content length.")
    if declared>MAX_BYTES: raise HTTPException(413,"Video is too large.")
    with lock:
        clean()
        if any(j["state"] in ("uploading","processing") for j in jobs.values()): raise HTTPException(429,"One job is already active. Try again when it finishes.")
        if len(jobs)>=10: raise HTTPException(429,"Delete a completed job before uploading another.")
        key=uuid.uuid4().hex; folder=ROOT/key; folder.mkdir()
        jobs[key]={"id":key,"created":time.time(),"source":source,"state":"uploading","stage":"Uploading","progress":0,"clips":[]}
    path=folder/"source.video"
    try:
        total=0
        with path.open("wb") as f:
            async with asyncio.timeout(600):
                async for chunk in req.stream():
                    total+=len(chunk)
                    if total>MAX_BYTES: raise HTTPException(413,"Video is too large.")
                    f.write(chunk)
        if total==0: raise HTTPException(400,"Empty upload.")
    except BaseException:
        with lock: jobs.pop(key,None)
        shutil.rmtree(folder,ignore_errors=True)
        raise
    def update(stage,progress):
        with lock: jobs[key].update(state="processing",stage=stage,progress=progress)
    def work():
        try:
            clips=process(path,folder,length,count,captions,framing,update)
            with lock: jobs[key].update(state="ready",stage="Finished",progress=100,clips=clips)
        except Exception as e:
            log.exception("Processing failed for %s",key)
            for p in folder.glob("*"): p.unlink(missing_ok=True)
            msg=str(e) if isinstance(e,ValueError) else "Processing failed. Check supported media, model availability and server logs."
            with lock: jobs[key].update(state="error",stage=msg,progress=0)
        finally:
            path.unlink(missing_ok=True)
    update("Queued",5)
    pool.submit(work)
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
