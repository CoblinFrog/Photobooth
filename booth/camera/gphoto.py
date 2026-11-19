from pathlib import Path
import logging, threading, time
import gphoto2 as gp
from ..config import settings

log = logging.getLogger(__name__)
class GPhotoCamera:
    def __init__(self):
        self.camera = gp.Camera(); self.lock = threading.RLock(); self._resume = True
        self._last_preview_error = None; self.preview_error = None
        self.preview_context = gp.Context()
        self._context_error = None
        self._context_callbacks = [self.preview_context.set_error_func(self._on_context_error, None)]
    def _on_context_error(self, context, message, data):
        self._context_error = str(message)
        log.warning("gphoto2 camera: %s", self._context_error)
    def connect(self) -> None:
        with self.lock:
            for attempt in range(1, 6):
                try:
                    self.camera.init()
                    break
                except gp.GPhoto2Error as exc:
                    if attempt == 5:
                        raise RuntimeError(
                            "Could not claim the camera's USB interface after 5 attempts. "
                            "Close Photos, Image Capture, or other camera software, then "
                            "disconnect and reconnect the camera. "
                            f"Last gphoto2 error: {exc}"
                        ) from exc
                    log.warning("Could not claim camera USB interface (attempt %s/5); retrying in 1 second: %s", attempt, exc)
                    try: self.camera.exit()
                    except Exception: pass
                    self.camera = gp.Camera()
                    time.sleep(1)
            try:
                cfg = self.camera.get_config(); changed = False
                target = gp.check_result(gp.gp_widget_get_child_by_name(cfg, "capturetarget"))
                choices = [gp.check_result(gp.gp_widget_get_choice(target, i)) for i in range(gp.check_result(gp.gp_widget_count_choices(target)))]
                if "Memory card" in choices:
                    gp.check_result(gp.gp_widget_set_value(target, "Memory card")); changed = True
                else: log.warning("Camera has no Memory card capturetarget option: %s", choices)
                try:
                    flash_comp = gp.check_result(gp.gp_widget_get_child_by_name(cfg, "flashexposurecompensation"))
                    gp.check_result(gp.gp_widget_set_value(flash_comp, settings.flash_exposure_compensation))
                    changed = True
                    log.info("Set flash exposure compensation to %+.1f EV", settings.flash_exposure_compensation)
                except Exception as exc:
                    log.warning("Could not set flash exposure compensation to %.1f EV: %s", settings.flash_exposure_compensation, exc)
                if changed: self.camera.set_config(cfg)
            except Exception as exc: log.warning("Could not configure camera: %s", exc)
            self._resume = True
    def reconnect(self) -> None:
        """Release libgphoto's USB handle before claiming the camera again."""
        with self.lock:
            try: self.camera.exit()
            except Exception: pass
            time.sleep(.25)
            self.connect()
    def preview_frame(self) -> bytes:
        with self.lock:
            if not self._resume:
                self.reconnect()
                self._resume = True
            last = None
            for attempt in range(3):
                try:
                    self._context_error = None
                    f = gp.check_result(gp.gp_camera_capture_preview(self.camera, None, self.preview_context))
                    data = gp.check_result(gp.gp_file_get_data_and_size(f))
                    self._last_preview_error = None; self.preview_error = None
                    return bytes(data)
                except gp.GPhoto2Error as exc:
                    last = exc; time.sleep(.3)
            message = self._context_error or str(last)
            self.preview_error = message
            if message != self._last_preview_error:
                log.warning("Camera live preview unavailable: %s", message)
                self._last_preview_error = message
            if last: raise last
            raise RuntimeError("Preview failed")
    def capture(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            last = None
            for attempt in range(3):
                try:
                    path = self.camera.capture(gp.GP_CAPTURE_IMAGE)
                    f = self.camera.file_get(path.folder, path.name, gp.GP_FILE_TYPE_NORMAL)
                    f.save(str(dest)); self._resume = False; return dest
                except gp.GPhoto2Error as exc:
                    last = exc
                    if attempt < 2:
                        try: self.reconnect()
                        except gp.GPhoto2Error as reconnect_error:
                            last = reconnect_error
                            time.sleep(.5)
            raise RuntimeError(f"Camera capture failed after retry and reconnect: {last}")
    def close(self) -> None:
        with self.lock:
            try: self.camera.exit()
            except Exception: pass
