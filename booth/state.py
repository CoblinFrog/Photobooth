from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
import secrets, time, uuid
from threading import RLock

class Phase(StrEnum):
    IDLE="IDLE"; CLAIMED="CLAIMED"; READY="READY"; COUNTDOWN="COUNTDOWN"; CAPTURING="CAPTURING"
    REVIEW="REVIEW"; FINAL_REVIEW="FINAL_REVIEW"; PROCESSING="PROCESSING"; DONE="DONE"; ERROR="ERROR"

@dataclass
class Session:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    controller_id: str | None = None
    phase: Phase = Phase.IDLE
    template: str | None = None
    slot: int = 0
    photos: list[Path | None] = field(default_factory=lambda: [None]*4)
    last_activity: float = field(default_factory=time.monotonic)
    gallery_url: str | None = None
    error: str | None = None
    local: bool = False
    return_to_final: bool = False
    countdown: int | None = None
    error_kind: str | None = None

_lock=RLock()

def transition(session: Session, command: str, arg: dict | None = None, *, client_id: str | None = None, token: str | None = None, force: bool=False) -> str:
    """Validate and apply a single state transition. Returns accepted, busy, ignored, or error code."""
    arg = arg or {}
    with _lock:
        if not force and token != session.token: return "ignored"
        if command == "claim":
            if not client_id: return "ignored"
            if session.phase != Phase.IDLE: return "busy"
            session.controller_id = client_id; session.phase = Phase.CLAIMED
        elif command in ("abort", "new_session", "reset"):
            if command == "new_session" and session.phase != Phase.DONE: return "error: bad_phase"
            if not force and client_id != session.controller_id: return "ignored"
            return "reset"
        elif command == "retry_upload":
            if not force and client_id != session.controller_id: return "ignored"
            if session.phase != Phase.ERROR or session.error_kind != "upload": return "error: bad_phase"
            session.phase = Phase.PROCESSING; session.error = None; session.error_kind = None
        else:
            if not force and client_id != session.controller_id: return "ignored"
            if command == "select_template" and session.phase == Phase.CLAIMED:
                session.template = str(arg.get("template", "classic")); session.slot=0
                session.photos = [None] * max(1, int(arg.get("photo_count", 4)))
                session.phase=Phase.READY
            elif command == "capture" and session.phase == Phase.READY: session.phase=Phase.COUNTDOWN
            elif command == "retake" and session.phase == Phase.REVIEW:
                session.photos[session.slot]=None; session.phase=Phase.READY
            elif command == "keep" and session.phase == Phase.REVIEW:
                if session.return_to_final:
                    session.return_to_final=False; session.phase=Phase.FINAL_REVIEW
                elif session.slot == len(session.photos) - 1:
                    session.phase=Phase.FINAL_REVIEW
                else:
                    session.slot += 1; session.phase=Phase.READY
            elif command == "retake_slot" and session.phase == Phase.FINAL_REVIEW:
                try: n=int(arg["slot"])
                except (KeyError,ValueError,TypeError): return "error: bad_slot"
                if not 0 <= n < len(session.photos): return "error: bad_slot"
                session.slot=n; session.photos[n]=None; session.return_to_final=True; session.phase=Phase.READY
            elif command == "finish" and session.phase == Phase.FINAL_REVIEW: session.phase=Phase.PROCESSING
            elif command == "camera_captured" and session.phase == Phase.CAPTURING: session.phase=Phase.REVIEW
            elif command == "capture_started" and session.phase == Phase.COUNTDOWN: session.phase=Phase.CAPTURING
            elif command == "done" and session.phase == Phase.PROCESSING: session.phase=Phase.DONE
            elif command == "failure":
                session.error=str(arg.get("message", "Camera problem, one moment")); session.error_kind=str(arg.get("kind", "camera")); session.phase=Phase.ERROR
            elif command == "recovered" and session.phase == Phase.ERROR:
                session.error=None; session.error_kind=None; session.phase=Phase.READY
            else: return "error: bad_phase"
        session.last_activity=time.monotonic()
        return "accepted"
