"use strict";
const $=id=>document.getElementById(id);
let base="",key="",source="file",connected=false,active=false,pollTimer=null,session=0,urls=[],twitchConnected=false,serverLimits=null;
function status(message,error=false){$("jobStatus").textContent=message;$("jobStatus").classList.toggle("error",error)}
function nav(page){document.querySelectorAll(".nav button").forEach(b=>b.classList.toggle("active",b.dataset.page===page));$("crumb").textContent=page;$("pageTitle").textContent=page==="Overview"?"Your clipping workspace":page;$("pageDesc").textContent=({Overview:"Turn your authorized videos into short-form clips.","My clips":"Preview and download your finished clips.","Create clips":"Start a new AI clipping job.",Uploads:"Review processing history.",Settings:"Connect or disconnect your processing service."})[page];$("settings").classList.toggle("hidden",page!=="Settings");$("stats").classList.toggle("hidden",page!=="Overview");$("createGrid").classList.toggle("hidden",!["Overview","Create clips"].includes(page));$("library").classList.toggle("hidden",!["Overview","My clips"].includes(page));$("uploads").classList.toggle("hidden",page!=="Uploads")}
document.querySelectorAll("[data-page]").forEach(b=>b.addEventListener("click",()=>nav(b.dataset.page)));
function isTwitchLink(){return source==="twitch"&&$("sourceMode").value==="url"}
function updateSource(){
const link=isTwitchLink();
$("twitchMethod").classList.toggle("hidden",source!=="twitch");
$("sourceReference").classList.toggle("hidden",source==="file");
$("sourceUrl").required=link;
$("sourceUrlLabel").textContent=link?"Twitch clip URL":"Video URL (optional source reference)";
$("sourceUrl").placeholder=source==="youtube"?"https://www.youtube.com/watch?v=…":"https://clips.twitch.tv/…";
$("videoFileField").classList.toggle("hidden",link);$("videoFile").required=!link;
$("exportHelp").replaceChildren();$("exportHelp").classList.toggle("hidden",source==="file");
if(source==="file"){$("sourceHelp").textContent="Select an original recording or authorized copy from your computer.";return}
if(source==="youtube"){
 $("sourceHelp").textContent="Paste a YouTube URL to record the source, then select your official export or a creator-supplied file. YouTube does not offer a general media download API.";
 const a=node("a","","Open YouTube Studio ↗");a.href="https://studio.youtube.com/";a.target="_blank";a.rel="noopener noreferrer";$("exportHelp").append(a);
}else if(link){
 $("sourceHelp").textContent="Import an existing Twitch clip through the broadcaster or authorized editor account. Public clip links alone do not grant access.";
 const b=node("button","secondary",twitchConnected?"Twitch connected — manage":"Connect Twitch in Settings");b.type="button";b.onclick=()=>nav("Settings");$("exportHelp").append(b);
}else{
 $("sourceHelp").textContent="Paste the Twitch VOD or clip URL as a source reference, then upload an official export or creator-supplied copy.";
 const a=node("a","","Open Twitch Creator Dashboard ↗");a.href="https://dashboard.twitch.tv/";a.target="_blank";a.rel="noopener noreferrer";$("exportHelp").append(a)
}}
document.querySelectorAll("[data-source]").forEach(b=>b.addEventListener("click",()=>{source=b.dataset.source;document.querySelectorAll("[data-source]").forEach(x=>x.classList.toggle("on",x===b));$("sourceUrl").value="";updateSource()}));
$("sourceMode").onchange=updateSource;
function setTwitch(status){
const previous=twitchConnected;twitchConnected=Boolean(status.connected);
$("twitchStatus").textContent=!connected?"Connect the processing server first.":!status.configured?"Twitch app credentials are not configured on this server.":twitchConnected?"Connected: "+status.login:"Twitch is not connected.";
$("twitchConnect").disabled=!connected||!status.configured;$("twitchDisconnect").disabled=!connected||!twitchConnected;
if(twitchConnected)$("twitchAuthorize").classList.add("hidden");
if(previous!==twitchConnected)updateSource();
}
async function refreshTwitch(s=session){if(!connected)return;try{const info=await(await request("/api/twitch/status")).json();if(s===session)setTwitch(info)}catch(e){if(s===session){setTwitch({});$("twitchStatus").textContent="Twitch import is not available on this server."}}}
$("twitchConnect").onclick=async()=>{try{const r=await(await request("/api/twitch/connect?role="+$("twitchRole").value,{method:"POST"})).json();const u=new URL(r.url);if(u.origin!=="https://id.twitch.tv"||u.pathname!=="/oauth2/authorize")throw Error("Invalid authorization address.");$("twitchAuthorize").href=u.href;$("twitchAuthorize").classList.remove("hidden");$("twitchNote").textContent="Click Continue to Twitch authorization. After authorizing, return to this tab."}catch(e){$("twitchNote").textContent=e.message}};
$("twitchDisconnect").onclick=async()=>{try{await request("/api/twitch/connection",{method:"DELETE"});$("twitchAuthorize").classList.add("hidden");await refreshTwitch()}catch(e){$("twitchNote").textContent=e.message}};
function validBase(raw){const u=new URL(raw);if(u.username||u.password||u.search||u.hash||u.pathname!=="/")throw Error("Enter only the server origin, without a path.");if(u.protocol!=="https:"&&!(u.protocol==="http:"&&["localhost","127.0.0.1"].includes(u.hostname)))throw Error("Use HTTPS or a local development server.");return u.origin;}
async function request(path,options={}){const r=await fetch(base+path,{...options,headers:{...options.headers,Authorization:"Bearer "+key}});if(!r.ok){let msg="Request failed ("+r.status+")";try{const j=await r.json();if(typeof j.detail==="string")msg=j.detail;}catch{}throw Error(msg)}return r}
function formatSize(bytes){return bytes>=1024**3?Number((bytes/1024**3).toFixed(1))+" GB":Math.round(bytes/1024**2)+" MB"}
async function refreshLimits(s=session){
 try{const v=await(await request("/api/limits")).json();if(s!==session)return;serverLimits=v;$("fileLimit").textContent="Video file (up to "+formatSize(v.max_upload_bytes)+" / "+Math.floor(v.max_video_seconds/60)+" min)";for(const o of $("count").options)o.disabled=Number(o.value)>v.max_clips;if(Number($("count").value)>v.max_clips)$("count").value=String(v.max_clips)}
 catch{if(s===session){serverLimits=null;$("fileLimit").textContent="Video file (server limit unknown)"}}
}
function uploadFile(path,file,s){
 return new Promise((resolve,reject)=>{
 const xhr=new XMLHttpRequest();xhr.open("POST",base+path);xhr.setRequestHeader("Authorization","Bearer "+key);xhr.setRequestHeader("Content-Type","application/octet-stream");
 xhr.upload.onprogress=e=>{if(s!==session||!e.lengthComputable)return;const pct=Math.round(100*e.loaded/e.total);status("Uploading video… "+pct+"% ("+formatSize(e.loaded)+" / "+formatSize(e.total)+")");$("jobProgress").classList.remove("hidden");$("progressFill").style.width=pct+"%"};
 xhr.onload=()=>{if(xhr.status>=200&&xhr.status<300){if(s===session){status("Upload complete. Processing has started.");$("progressFill").style.width="5%"}resolve();return}let msg="Upload failed ("+xhr.status+")";try{const j=JSON.parse(xhr.responseText);if(typeof j.detail==="string")msg=j.detail}catch{}reject(Error(msg))};
 xhr.onerror=()=>reject(Error("Upload lost the connection. Check that Docker and the local server are running."));xhr.onabort=()=>reject(Error("Upload canceled."));xhr.send(file);
 })
}
function resetLibrary(){urls.forEach(URL.revokeObjectURL);urls=[];$("clips").replaceChildren();$("jobs").replaceChildren();for(const id of ["clipCount","finishedCount","activeCount"])$(id).textContent="—";$("empty").textContent="No clips to display. Connect a server to load your library.";}
function disconnect(){session++;clearTimeout(pollTimer);connected=false;active=false;base=key="";serverLimits=null;$("fileLimit").textContent="Video file (connect server to check limits)";setTwitch({});$("twitchAuthorize").classList.add("hidden");$("token").value="";$("connection").textContent="Not connected";$("connectMessage").textContent="Disconnected.";$("submitJob").disabled=false;$("jobProgress").classList.add("hidden");resetLibrary();status("Connect your processing server in Settings to begin.")}
$("disconnect").onclick=disconnect;
$("apiUrl").value=["8000","8001"].includes(location.port)?location.origin:"";
$("connectForm").onsubmit=async e=>{e.preventDefault();if(active){$("connectMessage").textContent="Wait for the current job to finish.";return}try{session++;clearTimeout(pollTimer);connected=false;resetLibrary();base=validBase($("apiUrl").value.trim());key=$("token").value;const jobs=await(await request("/api/jobs")).json();connected=true;$("connection").textContent="Server connected";$("connectMessage").textContent="Connected successfully.";showJobs(jobs);status("Ready to generate clips.");await refreshLimits(session);await refreshTwitch(session);schedule(session)}catch(e){connected=false;key="";$("connection").textContent="Not connected";$("connectMessage").textContent=e.message}};
function schedule(s){clearTimeout(pollTimer);pollTimer=setTimeout(async()=>{if(s!==session||!connected)return;try{await refresh(s);await refreshTwitch(s)}catch(e){status(e.message,true)}if(s===session&&connected)schedule(s)},4000)}
function node(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
async function getFile(job,file){return (await request("/api/jobs/"+job+"/files/"+encodeURIComponent(file))).blob()}
async function download(job,file,button){button.disabled=true;try{const blob=await getFile(job,file);const u=URL.createObjectURL(blob);const a=node("a");a.href=u;a.download=file;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000)}catch(e){status(e.message,true);alert(e.message)}finally{button.disabled=false}}
let previousSignature="";
function showJobs(jobs){const current=jobs.find(j=>["uploading","processing"].includes(j.state));$("activeCount").textContent=jobs.filter(j=>["uploading","processing"].includes(j.state)).length;$("finishedCount").textContent=jobs.filter(j=>j.state==="ready").length;$("clipCount").textContent=jobs.reduce((a,j)=>a+j.clips.length,0);if(current){status(current.stage);$("jobProgress").classList.remove("hidden");$("progressFill").style.width=current.progress+"%";$("submitJob").disabled=true}else if(!active){$("submitJob").disabled=false;$("jobProgress").classList.add("hidden");if(jobs[0]?.state==="error")status(jobs[0].stage,true);else if(jobs[0]?.state==="ready")status("Clips ready. Open My clips to review and download.")}
const signature=JSON.stringify(jobs.map(j=>[j.id,j.state,j.clips.map(c=>c.file)]));
if(signature===previousSignature&&$("jobs").childElementCount)return;previousSignature=signature;resetMedia();$("clips").replaceChildren();$("jobs").replaceChildren();
for(const j of jobs){
 const row=node("div","jobrow"),left=node("div");left.append(node("strong","",j.source+" · "+j.state),node("div","status",new Date(j.created*1000).toLocaleString()));if(j.source_url){try{const u=new URL(j.source_url);if(u.protocol==="https:"&&["www.youtube.com","www.twitch.tv","clips.twitch.tv"].includes(u.hostname)){const a=node("a","status","Original source ↗");a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";left.append(a)}}catch{}}row.append(left);
 if(["ready","error"].includes(j.state)){const del=node("button","secondary","Delete");del.onclick=async()=>{if(!confirm("Delete this job and its clips?"))return;try{await request("/api/jobs/"+j.id,{method:"DELETE"});await refresh(session)}catch(e){alert(e.message)}};row.append(del)}$("jobs").append(row);
 for(const c of j.clips){const card=node("article","clip"),thumb=node("div","thumb"),play=node("button","primary","▶ Preview video");play.onclick=async()=>{play.disabled=true;play.textContent="Loading…";try{const blob=await getFile(j.id,c.file);const u=URL.createObjectURL(blob);urls.push(u);const video=node("video");video.src=u;video.controls=true;video.playsInline=true;thumb.replaceChildren(video)}catch(e){play.textContent="Retry preview";play.disabled=false;alert(e.message)}};thumb.append(play);const body=node("div","clipbody");body.append(node("h3","",c.title),node("p","",c.duration+"s · 9:16 · "+c.method));const foot=node("div","clipfoot");const dl=node("button","","Download MP4");dl.onclick=()=>download(j.id,c.file,dl);foot.append(dl);if(c.captions){const sub=node("button","","Download SRT");sub.onclick=()=>download(j.id,c.captions,sub);foot.append(sub)}body.append(foot);card.append(thumb,body);$("clips").append(card)}
}
$("empty").textContent=$("clips").childElementCount?"":"No completed clips yet.";if(!jobs.length)$("jobs").append(node("p","sub","No processing jobs yet."));}
function resetMedia(){urls.forEach(URL.revokeObjectURL);urls=[]}
async function refresh(s){if(!connected)return;const jobs=await(await request("/api/jobs")).json();if(s===session)showJobs(jobs)}
$("refresh").onclick=async()=>{try{if(!connected){nav("Settings");return}await refresh(session)}catch(e){alert(e.message)}};
$("createForm").onsubmit=async e=>{
 e.preventDefault();if(!connected){nav("Settings");$("connectMessage").textContent="Connect the processing server first.";return}if(active)return;
 const link=isTwitchLink(),file=$("videoFile").files[0],ref=$("sourceUrl").value.trim();
 if(!link&&!file||!$("authorized").checked)return;
 if(!link&&serverLimits&&file.size>serverLimits.max_upload_bytes){status("File exceeds the current server upload limit ("+formatSize(serverLimits.max_upload_bytes)+").",true);return}
 if(link&&!twitchConnected){nav("Settings");$("twitchNote").textContent="Connect your broadcaster or authorized editor account first.";return}
 active=true;$("submitJob").disabled=true;status(link?"Starting authorized Twitch import…":"Uploading your video…");clearTimeout(pollTimer);const s=session;
 let failure="";
 try{
 const params=new URLSearchParams({length:$("length").value,count:$("count").value,captions:$("captions").value,framing:$("framing").value,authorized:"true",source});
 if(source!=="file"&&ref)params.set("source_url",ref);
 if(link){await request("/api/jobs/twitch?"+params,{method:"POST"})}else{await uploadFile("/api/jobs?"+params,file,s)}
 if(s===session){status("Job accepted. Processing has started.");await refresh(s)}
 }catch(e){failure=e.message}
 finally{if(s===session){active=false;try{await refresh(s)}catch{}schedule(s);if($("activeCount").textContent==="0")$("submitJob").disabled=false;if(failure)status(failure,true)}}
};
updateSource();
