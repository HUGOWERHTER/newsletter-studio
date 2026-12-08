from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class SettingsConfig:
    storage_mode: str
    sqlite_path: str
    supabase_url: str
    supabase_service_key: str
    supabase_bucket: str
    admin_password: str
    session_secret: str
    cron_secret: str
    public_base_url: str
    uploads_dir: Path


def load_config() -> SettingsConfig:
    storage_mode = os.getenv("STORAGE_MODE", "").strip().lower()
    supabase_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    supabase_service_key = os.getenv("SUPABASE_SERVICE_KEY", "").strip()

    if not storage_mode:
        storage_mode = "supabase" if (supabase_url and supabase_service_key) else "sqlite"

    is_vercel = bool(os.getenv("VERCEL"))
    default_sqlite = "/tmp/newsletter.db" if is_vercel else str(BASE_DIR / "newsletter.db")
    sqlite_path = os.getenv("SQLITE_PATH", default_sqlite).strip()
    supabase_bucket = os.getenv("SUPABASE_BUCKET", "newsletter-images").strip() or "newsletter-images"
    admin_password = os.getenv("ADMIN_PASSWORD", "").strip()
    session_secret = os.getenv("SESSION_SECRET", "").strip() or admin_password or "newsletter-studio-dev-secret"
    cron_secret = os.getenv("CRON_SECRET", "").strip()
    public_base_url = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    uploads_dir = Path("/tmp/uploads") if is_vercel else (BASE_DIR / "public" / "uploads")
    try:
        uploads_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        uploads_dir = Path("/tmp/uploads")
        uploads_dir.mkdir(parents=True, exist_ok=True)

    return SettingsConfig(
        storage_mode=storage_mode,
        sqlite_path=sqlite_path,
        supabase_url=supabase_url,
        supabase_service_key=supabase_service_key,
        supabase_bucket=supabase_bucket,
        admin_password=admin_password,
        session_secret=session_secret,
        cron_secret=cron_secret,
        public_base_url=public_base_url,
        uploads_dir=uploads_dir,
    )
