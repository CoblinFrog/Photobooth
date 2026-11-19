from dataclasses import dataclass
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

@dataclass(frozen=True)
class Settings:
    camera: str = os.getenv("CAMERA", "fake").lower()
    supabase_url: str = os.getenv("SUPABASE_URL", "").rstrip("/")
    anon_key: str = os.getenv("SUPABASE_PUBLISHABLE_KEY", os.getenv("SUPABASE_ANON_KEY", ""))
    service_key: str = os.getenv("SUPABASE_SECRET_KEY", os.getenv("SUPABASE_SERVICE_KEY", ""))
    bucket: str = os.getenv("SUPABASE_BUCKET", "strips")
    pages_url: str = os.getenv("PAGES_URL", "").rstrip("/")
    data_dir: Path = Path(os.getenv("DATA_DIR", str(ROOT / "data"))).resolve()
    template_dir: Path = Path(os.getenv("TEMPLATE_DIR", str(ROOT / "templates"))).resolve()
    countdown_seconds: int = int(os.getenv("COUNTDOWN_SECONDS", "5"))
    review_timeout_seconds: int = int(os.getenv("REVIEW_TIMEOUT_SECONDS", "120"))
    done_screen_seconds: int = int(os.getenv("DONE_SCREEN_SECONDS", "180"))
    jpeg_quality: int = int(os.getenv("JPEG_QUALITY", "90"))
    flash_exposure_compensation: float = float(os.getenv("FLASH_EXPOSURE_COMPENSATION", "-1.0"))
    supabase_session_retention_seconds: int = int(os.getenv("SUPABASE_SESSION_RETENTION_SECONDS", "120"))
    dev: bool = os.getenv("DEV", "0") == "1"

settings = Settings()
