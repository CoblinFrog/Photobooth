from pathlib import Path
import logging, threading, time
import gphoto2 as gp

log = logging.getLogger(__name__)
class GPhotoCamera:
    def __init__(self):
        self.camera = gp.Camera(); self.lock = threading.RLock(); self._resume = True
        self._last_preview_error = None
    def connect(self) -> None:
        with self.lock:
            self.camera.init()
            try:
                cfg = self.camera.get_config(); changed = False
                target = gp.check_result(gp.gp_widget_get_child_by_name(cfg, "capturetarget"))
                choices = [gp.check_result(gp.gp_widget_get_choice(target, i)) for i in range(gp.check_result(gp.gp_widget_count_choices(target)))]
                if "Memory card" in choices:
                    gp.check_result(gp.gp_widget_set_value(target, "Memory card")); changed = True
                else: log.warning("Camera has no Memory card capturetarget option: %s", choices)
                try:
                    viewfinder = gp.check_result(gp.gp_widget_get_child_by_name(cfg, "viewfinder"))
                    viewfinder_choices = [gp.check_result(gp.gp_widget_get_choice(viewfinder, i)) for i in range(gp.check_result(gp.gp_widget_count_choices(viewfinder)))]
                    enabled = next((choice for choice in viewfinder_choices if choice.lower() in {"1", "on", "yes", "enabled"}), "1")
                    gp.check_result(gp.gp_widget_set_value(viewfinder, enabled)); changed = True
                except Exception as exc:
                    log.warning("Could not enable Nikon live view: %s", exc)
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
                    f = self.camera.capture_preview()
                    self._last_preview_error = None
                    return bytes(f.get_data_and_size())
                except gp.GPhoto2Error as exc:
                    last = exc; time.sleep(.3)
            message = str(last)
            if message != self._last_preview_error:
                log.warning("Camera live preview unavailable: %s", message)
                self._last_preview_error = message
            self.reconnect()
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
