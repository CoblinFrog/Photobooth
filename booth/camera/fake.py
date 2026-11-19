from io import BytesIO
from pathlib import Path
import shutil
import threading
from PIL import Image, ImageDraw

class FakeCamera:
    def __init__(self, fixtures: Path | None = None):
        self.fixtures = fixtures or Path(__file__).resolve().parents[2] / "tests/fixtures/photos"
        self.counter = 0
        self.lock = threading.RLock()
    def connect(self) -> None: pass
    def preview_frame(self) -> bytes:
        with self.lock:
            self.counter += 1
            im = Image.new("RGB", (640, 480))
            px = im.load()
            phase = self.counter * 5
            for y in range(480):
                for x in range(640): px[x, y] = ((x + phase) % 256, (y + phase) % 256, (x//2+y//2) % 256)
            ImageDraw.Draw(im).text((18, 20), f"FAKE CAMERA  •  FRAME {self.counter}", fill="white")
            out = BytesIO(); im.save(out, "JPEG", quality=80); return out.getvalue()
    def capture(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            files = sorted(self.fixtures.glob("*.jpg"))
            if files: shutil.copyfile(files[self.counter % len(files)], dest)
            else:
                Image.new("RGB", (1200, 800), (60+self.counter*13 % 160, 90, 150)).save(dest, "JPEG", quality=92)
            self.counter += 1
        return dest
    def close(self) -> None: pass
