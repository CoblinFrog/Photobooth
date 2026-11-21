from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
import asyncio, json, logging, mimetypes, secrets, shutil, subprocess, sys, time
from pathlib import Path
from urllib.parse import quote
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
import qrcode
from .camera.fake import FakeCamera
from .compositor import render, template_dirs, load_template
from .config import settings
from .state import Phase, Session, transition
from .transport import RealtimeTransport
from .uploader import SupabaseUploader

logging.basicConfig(level=logging.INFO); log=logging.getLogger("booth")
lock=asyncio.Lock(); session=Session(); camera=None; transport=None; templates=[]
last_capture=0.0; timed_out_until=0.0; idle_since=time.monotonic(); last_preview=time.monotonic()
main_loop=None
cached_preview=b""
_remote_cleanup_tasks: dict[str, asyncio.Task] = {}

def _play_countdown_beep():
    if sys.platform == "darwin":
        try:
            subprocess.Popen(["/usr/bin/osascript", "-e", "beep"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            log.warning("Could not play countdown beep")

def _template_preview_filename(template_dir):
    spec=load_template(template_dir)
    configured=spec.get("preview","preview.jpg")
    if (template_dir/configured).is_file(): return configured
    for candidate in ("preview.jpg","preview.jpeg","preview.png","preview.webp"):
        if (template_dir/candidate).is_file(): return candidate
    return configured

@asynccontextmanager
async def lifespan(app):
    global camera,templates,transport,main_loop
    main_loop=asyncio.get_running_loop()
    settings.data_dir.mkdir(parents=True,exist_ok=True)
    if not any(settings.template_dir.glob("*/template.json")):
        from make_sample_templates import main as make_templates
        make_templates()
    templates=template_dirs(settings.template_dir)
    if settings.camera=="fake":
        camera=FakeCamera()
    else:
        from .camera.gphoto import GPhotoCamera
        camera=GPhotoCamera()
    camera.connect()
    if settings.supabase_url and settings.service_key:
        try:
            uploader=SupabaseUploader()
            for folder in templates:
                preview=folder/_template_preview_filename(folder)
                if preview.exists(): await asyncio.to_thread(uploader.upload,f"templates/{folder.name}/{preview.name}",preview)
        except Exception: log.warning("Could not publish template preview images",exc_info=True)
    _start_transport()
    _resume_remote_cleanup_tasks()
    task=asyncio.create_task(_supervisor())
    yield
    task.cancel()
    if transport: transport.close()
    camera.close()

app=FastAPI(title="Photobooth",lifespan=lifespan)
app.mount("/static",StaticFiles(directory=Path(__file__).parent/"static"),name="static")

@app.get("/",include_in_schema=False)
def home(): return RedirectResponse("/booth",status_code=307)

@app.get("/favicon.ico",include_in_schema=False)
def favicon(): return Response(status_code=204)

def _start_transport():
    global transport
    if transport: transport.close()
    if not settings.supabase_url or not settings.anon_key: return
    transport=RealtimeTransport(settings.supabase_url,settings.anon_key,session.id)
    transport.on_command(lambda msg: asyncio.run_coroutine_threadsafe(_handle_command(msg),main_loop))
    transport.start()

def _template_state():
    state=[]
    for path in templates:
        spec=load_template(path); preview=_template_preview_filename(path)
        state.append({"name":path.name,"label":spec.get("label",path.name),"category":spec.get("category","Other"),"preview":_storage_public(f"templates/{path.name}/{preview}") or f"/templates/{path.name}/{preview}"})
    return state

def _storage_public(key):
    if not settings.supabase_url: return None
    return f"{settings.supabase_url}/storage/v1/object/public/{quote(settings.bucket,safe='')}/{quote(key,safe='/')}"

def _state(for_client=None):
    shots=[]
    for i,p in enumerate(session.photos):
        if p:
            version=p.stat().st_mtime_ns if p.exists() else 0
            shots.append({"slot":i,"tv_url":f"/files/{session.id}/orig/{i}.jpg?v={version}"})
        else:
            shots.append(None)
    strip_path=settings.data_dir/"sessions"/session.id/"strips"/f"{session.template}.jpg" if session.template else None
    strip_version=strip_path.stat().st_mtime_ns if strip_path and strip_path.exists() else 0
    strip_url=f"/files/{session.id}/strips/{quote(session.template,safe='')}.jpg?v={strip_version}" if session.template else None
    selected=next((path for path in templates if path.name==session.template),None)
    photo_aspect=1.5; overlay_url=None
    if selected:
        spec=load_template(selected); slots=spec["slots"]
        slot=slots[min(session.slot,len(slots)-1)]
        photo_aspect=slot["w"]/slot["h"]
        overlay_name=spec.get("overlay")
        overlay_path=selected/overlay_name if overlay_name else None
        overlay_version=overlay_path.stat().st_mtime_ns if overlay_path and overlay_path.is_file() else 0
        if overlay_path and overlay_path.is_file():
            overlay_url=f"/api/template-overlay/{quote(selected.name,safe='')}/{session.slot}.png?v={overlay_version}"
        for i,shot in enumerate(shots):
            if shot and i<len(slots):
                photo_path=session.photos[i]
                photo_version=photo_path.stat().st_mtime_ns if photo_path.exists() else 0
                shot["tv_url"]=f"/api/session-preview/{session.id}/{i}.jpg?v={photo_version}-{overlay_version}"
    return {"session":session.id,"control_url":f"{settings.pages_url}/control.html" if settings.pages_url else None,"phase":session.phase.value,"slot":session.slot,"template":session.template,"photo_aspect":photo_aspect,"overlay_url":overlay_url,"countdown":session.countdown,"shots":shots,"templates":_template_state(),"gallery_url":session.gallery_url,"strip_url":strip_url,"error":session.error,"error_kind":session.error_kind,"controller_id":session.controller_id,"controller":bool(for_client and for_client==session.controller_id),"offline":bool(not transport or not transport.online),"camera_sleeping":session.phase==Phase.IDLE and time.monotonic()-idle_since>600,"local":session.local}

def _broadcast():
    if transport: transport.send_state(_state())

async def _transition(cmd,arg=None,client_id=None,token=None,force=False):
    global session, idle_since, timed_out_until
    arg=arg or {}
    if not isinstance(arg,dict): arg={"template":arg}
    if cmd=="select_template":
        template_name=str(arg.get("template", "classic"))
        template_dir=next((path for path in templates if path.name==template_name),None)
        if template_dir:
            arg={**arg,"photo_count":len(load_template(template_dir)["slots"])}
    async with lock:
        result=transition(session,cmd,arg,client_id=client_id,token=token,force=force)
        if result=="reset":
            old=session; session=Session(); idle_since=time.monotonic(); _start_transport()
        elif result=="accepted":
            if cmd=="claim" and client_id!="local-test": session.local=False
            idle_since=time.monotonic()
    _broadcast()
    return result

async def _handle_command(msg):
    global last_capture
    if not isinstance(msg,dict): return
    cmd=msg.get("cmd"); client_id=msg.get("client_id"); token=msg.get("token")
    if cmd=="capture" and time.monotonic()-last_capture<2: return
    ended_session_id=session.id
    result=await _transition(str(cmd),msg.get("arg") or {},client_id,token)
    if result=="reset" and cmd=="new_session" and settings.supabase_url and settings.service_key:
        _cleanup_remote_session_now(ended_session_id)
    if result=="accepted":
        if cmd=="capture":
            last_capture=time.monotonic(); asyncio.create_task(_capture_flow())
        elif cmd=="finish": asyncio.create_task(_finish_flow())
        elif cmd=="retry_upload": asyncio.create_task(_finish_flow(retry=True))

async def _capture_flow():
    global session
    try:
        for n in range(settings.countdown_seconds,0,-1):
            session.countdown=n; _play_countdown_beep(); _broadcast(); await asyncio.sleep(1)
        session.countdown=0; _broadcast()
        await _transition("capture_started",force=True)
        dest=settings.data_dir/"sessions"/session.id/"orig"/f"{session.slot}.jpg"
        await asyncio.to_thread(camera.capture,dest)
        session.photos[session.slot]=dest
        session.countdown=None
        await _transition("camera_captured",force=True)
    except Exception as exc:
        log.exception("Capture failed")
        session.countdown=None
        await _transition("failure",{"message":"Camera problem, one moment","kind":"camera"},force=True)

def _local_manifest_path(sid):
    return settings.data_dir/"sessions"/sid/"manifest.json"

def _schedule_remote_cleanup(sid,expires_at):
    task=_remote_cleanup_tasks.get(sid)
    if task and not task.done(): return
    task=asyncio.create_task(_expire_remote_session(sid,expires_at))
    _remote_cleanup_tasks[sid]=task
    task.add_done_callback(lambda finished, session_id=sid: _remote_cleanup_tasks.pop(session_id,None) if _remote_cleanup_tasks.get(session_id) is finished else None)

def _cleanup_remote_session_now(sid):
    task=_remote_cleanup_tasks.get(sid)
    if task and not task.done():
        task.cancel()
        _remote_cleanup_tasks.pop(sid,None)
    _schedule_remote_cleanup(sid,datetime.now(timezone.utc))

def _resume_remote_cleanup_tasks():
    for manifest_path in (settings.data_dir/"sessions").glob("*/manifest.json"):
        try:
            manifest=json.loads(manifest_path.read_text())
            expires_at=manifest.get("supabase_expires_at")
            if expires_at:
                _schedule_remote_cleanup(manifest["session"],datetime.fromisoformat(expires_at))
        except Exception:
            log.warning("Could not resume remote cleanup for %s",manifest_path,exc_info=True)

async def _expire_remote_session(sid,expires_at):
    delay=max(0,(expires_at-datetime.now(timezone.utc)).total_seconds())
    if delay: await asyncio.sleep(delay)
    while True:
        try:
            await asyncio.to_thread(SupabaseUploader().delete_prefix,f"sessions/{sid}/")
            path=_local_manifest_path(sid)
            if path.is_file():
                manifest=json.loads(path.read_text())
                manifest.pop("supabase_expires_at",None)
                manifest["supabase_deleted_at"]=datetime.now(timezone.utc).isoformat()
                path.write_text(json.dumps(manifest,indent=2))
            log.info("Removed expired Supabase session %s",sid)
            return
        except Exception:
            log.warning("Could not remove expired Supabase session %s; retrying in 30 seconds",sid,exc_info=True)
            await asyncio.sleep(30)

async def _finish_flow(retry=False):
    global session
    try:
        photos=[p for p in session.photos if p]
        if len(photos)!=len(session.photos) or any(photo is None for photo in session.photos): raise ValueError(f"All {len(session.photos)} photos are required")
        out=settings.data_dir/"sessions"/session.id/"strips"
        chosen=session.template or "classic"
        template_dir=next((path for path in templates if path.name==chosen),None)
        if template_dir is None: raise ValueError(f"Selected template '{chosen}' is unavailable")
        output=await asyncio.to_thread(render,template_dir,photos,out/f"{chosen}.jpg",settings.jpeg_quality)
        spec=load_template(template_dir)
        rendered=[{"name":chosen,"label":spec.get("label",chosen),"file":str(output)}]
        default=chosen
        if settings.supabase_url and settings.service_key:
            uploader=SupabaseUploader()
            entries=[]
            for item in rendered:
                public=await asyncio.to_thread(uploader.upload,f"sessions/{session.id}/{item['name']}.jpg",Path(item["file"]))
                entries.append({"name":item["name"],"label":item["label"],"file":f"{item['name']}.jpg","url":public})
            manifest={"session":session.id,"created":datetime.now(timezone.utc).isoformat(),"default":default,"templates":entries}
            await asyncio.to_thread(uploader.upload_manifest,f"sessions/{session.id}/manifest.json",manifest)
            try: await asyncio.to_thread(uploader.delete_prefix,f"sessions/{session.id}/tmp/")
            except Exception: log.warning("Could not remove review previews",exc_info=True)
            expires_at=datetime.now(timezone.utc)+timedelta(seconds=settings.supabase_session_retention_seconds)
            local_entries=[{"name":i["name"],"label":i["label"],"file":f"{i['name']}.jpg","url":f"/api/gallery/{session.id}/strip/{i['name']}"} for i in rendered]
            local_manifest={**manifest,"templates":local_entries,"supabase_expires_at":expires_at.isoformat()}
            _local_manifest_path(session.id).write_text(json.dumps(local_manifest,indent=2))
            _schedule_remote_cleanup(session.id,expires_at)
        else:
            entries=[{"name":i["name"],"label":i["label"],"file":f"{i['name']}.jpg","url":f"/api/gallery/{session.id}/strip/{i['name']}"} for i in rendered]
            manifest={"session":session.id,"created":datetime.now(timezone.utc).isoformat(),"default":default,"templates":entries}
            _local_manifest_path(session.id).write_text(json.dumps(manifest,indent=2))
        gallery_query=f"s={session.id}&t={quote(session.token)}&c={quote(session.controller_id or '')}"
        session.gallery_url=f"{settings.pages_url}/gallery.html?{gallery_query}" if settings.pages_url else f"/gallery.html?{gallery_query}"
        await _transition("done",force=True)
    except Exception as exc:
        log.exception("Processing/upload failed")
        await _transition("failure",{"message":"Couldn't upload photos.","kind":"upload"},force=True)

async def _supervisor():
    global session, timed_out_until
    while True:
        await asyncio.sleep(2)
        now=time.monotonic()
        if transport: _broadcast()
        if session.phase not in (Phase.IDLE,Phase.DONE,Phase.ERROR) and now-session.last_activity>settings.review_timeout_seconds:
            sid=session.id; await _transition("reset",force=True); timed_out_until=time.monotonic()+5
            shutil.rmtree(settings.data_dir/"sessions"/sid/"preview",ignore_errors=True)
            if settings.supabase_url and settings.service_key:
                try: await asyncio.to_thread(SupabaseUploader().delete_prefix,f"sessions/{sid}/tmp/")
                except Exception: log.warning("Could not remove timed out review previews",exc_info=True)
        elif session.phase==Phase.DONE and now-session.last_activity>settings.done_screen_seconds:
            await _transition("reset",force=True)
        elif session.phase==Phase.ERROR and session.error_kind=="camera":
            try:
                await asyncio.to_thread(camera.connect); await _transition("recovered",force=True)
            except Exception: pass
        if session.phase==Phase.IDLE and now-idle_since>600:
            # Keep the server responsive while avoiding continuous camera live view when idle.
            pass

@app.get("/booth",response_class=HTMLResponse)
def booth(): return FileResponse(Path(__file__).parent/"static/booth.html")
@app.get("/api/state")
def api_state():
    result=_state()
    result["token"]=session.token
    if time.monotonic()<timed_out_until: result["message"]="Session timed out"
    return result
@app.get("/api/qr.png")
def qr(data: str):
    image=qrcode.make(data); out=BytesIO(); image.save(out,format="PNG"); return Response(out.getvalue(),media_type="image/png")
@app.get("/preview.mjpg")
async def preview():
    async def stream():
        global cached_preview
        while True:
            try:
                if session.phase==Phase.IDLE and time.monotonic()-idle_since>600:
                    frame=cached_preview
                else:
                    frame=await asyncio.to_thread(camera.preview_frame); cached_preview=frame
            except Exception: frame=cached_preview
            if frame: yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "+str(len(frame)).encode()+b"\r\n\r\n"+frame+b"\r\n"
            await asyncio.sleep(1/15)
    return StreamingResponse(stream(),media_type="multipart/x-mixed-replace; boundary=frame",headers={"Cache-Control":"no-store, no-cache, must-revalidate"})

@app.get("/preview.jpg")
async def preview_jpg():
    global cached_preview
    try:
        cached_preview=await asyncio.to_thread(camera.preview_frame)
    except Exception as exc:
        detail=getattr(camera,"preview_error",None) or str(exc)
        log.warning("Live view frame failed: %s",detail)
        if not cached_preview: raise HTTPException(503,f"Live view unavailable: {detail}")
    if not cached_preview: raise HTTPException(503,"Camera preview unavailable")
    return Response(cached_preview,media_type="image/jpeg",headers={"Cache-Control":"no-store, no-cache, must-revalidate"})

@app.get("/files/{sid}/{kind}/{filename}")
def files(sid:str,kind:str,filename:str):
    if not sid.isalnum() or kind not in {"orig","preview","strips"} or Path(filename).name != filename: raise HTTPException(404)
    path=settings.data_dir/"sessions"/sid/kind/filename
    try: path.resolve().relative_to((settings.data_dir/"sessions").resolve())
    except ValueError: raise HTTPException(404)
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path)
@app.get("/api/session-preview/{sid}/{slot}.jpg")
def session_preview(sid:str,slot:int):
    if not sid.isalnum() or sid!=session.id or not 0<=slot<len(session.photos): raise HTTPException(404)
    photo_path=session.photos[slot]
    if not photo_path or not photo_path.is_file(): raise HTTPException(404)
    template_dir=next((path for path in templates if path.name==session.template),None)
    if template_dir is None: raise HTTPException(404)
    spec=load_template(template_dir); area=spec["slots"][slot]
    size=(area["w"],area["h"])
    with Image.open(photo_path) as source:
        photo=ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"),size,method=Image.Resampling.LANCZOS).convert("RGBA")
    overlay_name=spec.get("overlay")
    overlay_path=template_dir/overlay_name if overlay_name else None
    if overlay_path and overlay_path.is_file():
        try: overlay_path.resolve().relative_to(template_dir.resolve())
        except ValueError: raise HTTPException(404)
        with Image.open(overlay_path) as source:
            overlay=ImageOps.exif_transpose(source).convert("RGBA")
            if overlay.size!=tuple(spec["size"]): raise HTTPException(422,"Overlay dimensions must match the template canvas")
            overlay=overlay.crop((area["x"],area["y"],area["x"]+area["w"],area["y"]+area["h"]))
        photo=Image.alpha_composite(photo,overlay)
    output=BytesIO(); photo.convert("RGB").save(output,format="JPEG",quality=90,optimize=True)
    return Response(output.getvalue(),media_type="image/jpeg",headers={"Cache-Control":"private, max-age=3600"})
@app.get("/templates/{name}/{filename}")
def template_file(name:str,filename:str):
    path=settings.template_dir/name/filename
    if name not in {p.name for p in templates} or not path.is_file(): raise HTTPException(404)
    return FileResponse(path)
@app.get("/api/template-overlay/{name}/{slot}.png")
def template_overlay(name:str,slot:int):
    template_dir=next((path for path in templates if path.name==name),None)
    if template_dir is None: raise HTTPException(404)
    spec=load_template(template_dir); slots=spec["slots"]
    if not 0<=slot<len(slots) or not spec.get("overlay"): raise HTTPException(404)
    overlay_path=template_dir/spec["overlay"]
    try: overlay_path.resolve().relative_to(template_dir.resolve())
    except ValueError: raise HTTPException(404)
    if not overlay_path.is_file(): raise HTTPException(404)
    area=slots[slot]
    with Image.open(overlay_path) as image:
        overlay=ImageOps.exif_transpose(image).convert("RGBA")
        if overlay.size!=tuple(spec["size"]): raise HTTPException(422,"Overlay dimensions must match the template canvas")
        crop=overlay.crop((area["x"],area["y"],area["x"]+area["w"],area["y"]+area["h"]))
        data=BytesIO(); crop.save(data,format="PNG")
    return Response(data.getvalue(),media_type="image/png",headers={"Cache-Control":"public, max-age=3600"})
@app.get("/gallery.html")
def local_gallery(): return FileResponse(Path(__file__).parent.parent/"docs/gallery.html")
@app.get("/config.js")
def local_gallery_config(): return FileResponse(Path(__file__).parent.parent/"docs/config.js",media_type="text/javascript")
@app.get("/api/gallery/{sid}/manifest")
def local_manifest(sid:str):
    path=settings.data_dir/"sessions"/sid/"manifest.json"
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path,media_type="application/json")
@app.get("/api/gallery/{sid}/strip/{name}")
def local_strip(sid:str,name:str):
    if not name.replace("-", "").isalnum(): raise HTTPException(404)
    path=settings.data_dir/"sessions"/sid/"strips"/(name+".jpg")
    if not path.is_file(): raise HTTPException(404)
    return FileResponse(path,media_type="image/jpeg")

async def _local_command(cmd,arg=None):
    global session,last_capture
    if session.phase==Phase.IDLE and cmd=="start":
        session.local=True
        client="local-test"
        result=await _transition("claim",{},client,session.token,True)
        if result=="accepted": return await _transition("select_template",{"template":"classic"},client,session.token,True)
        return result
    if session.local:
        if session.phase==Phase.CLAIMED and cmd=="select_template": arg=arg if isinstance(arg,dict) else {"template":arg or "classic"}
        if cmd=="step":
            cmd={Phase.READY:"capture",Phase.REVIEW:"keep",Phase.FINAL_REVIEW:"finish",Phase.ERROR:("retry_upload" if session.error_kind=="upload" else "")}.get(session.phase,"")
        c=cmd if cmd!="start" else "claim"
        result=await _transition(c,arg,"local-test",session.token,True)
        if result=="accepted" and c=="capture":
            last_capture=time.monotonic(); asyncio.create_task(_capture_flow())
        if result=="accepted" and c=="finish": asyncio.create_task(_finish_flow())
        if result=="accepted" and c=="retry_upload": asyncio.create_task(_finish_flow(retry=True))
        return result
    return "error: no_local_session"
@app.post("/api/dev/cmd")
async def dev_cmd(request:Request):
    if not settings.dev: raise HTTPException(404)
    body=await request.json(); cmd=body.get("cmd"); arg=body.get("arg")
    if cmd in ("start","step","select_template","capture","retake","keep","retake_slot","finish","abort","retry_upload"):
        return {"result":await _local_command(cmd,arg)}
    raise HTTPException(400,"unknown command")
@app.post("/api/dev/local/{cmd}")
async def local_cmd(cmd:str):
    if not settings.dev: raise HTTPException(404)
    return {"result":await _local_command(cmd)}
