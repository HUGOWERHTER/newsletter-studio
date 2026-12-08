from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import SettingsConfig
from app.main import create_app
from app.queue_engine import process_queue
from app.storage import SQLiteStore


def _make_test_env(
    tmp_path: Path,
    admin_password: str = "",
    cron_secret: str = "secret-cron",
):
    sent_emails: list[dict] = []

    def fake_send(settings, to_email, to_name, subject, html_body, unsubscribe_url):
        sent_emails.append(
            {
                "to_email": to_email,
                "to_name": to_name,
                "subject": subject,
                "html_body": html_body,
                "unsubscribe_url": unsubscribe_url,
            }
        )

    cfg = SettingsConfig(
        storage_mode="sqlite",
        sqlite_path=str(tmp_path / "test.db"),
        supabase_url="",
        supabase_service_key="",
        supabase_bucket="newsletter-images",
        admin_password=admin_password,
        session_secret="test-session-secret",
        cron_secret=cron_secret,
        public_base_url="https://example.com",
        uploads_dir=tmp_path / "uploads",
    )
    store = SQLiteStore(cfg.sqlite_path, cfg.uploads_dir)
    app = create_app(config=cfg, store=store, send_fn=fake_send)
    client = TestClient(app)
    return client, store, sent_emails


def test_csv_import_and_export(tmp_path: Path):
    client, _, _ = _make_test_env(tmp_path)

    csv_content = (
        "email,name,tags,status\n"
        "ana@example.com,Ana,vip,active\n"
        "luis@example.com,Luis,curso,active\n"
        "invalido,,vip,active\n"
    )
    res = client.post(
        "/api/subscribers/import-csv",
        files={"file": ("contacts.csv", csv_content.encode("utf-8"), "text/csv")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["created"] == 2
    assert data["skipped"] == 1

    export_res = client.get("/api/subscribers/export-csv")
    assert export_res.status_code == 200
    assert "ana@example.com" in export_res.text
    assert "luis@example.com" in export_res.text


def test_rate_limit_and_min_interval(tmp_path: Path):
    _, store, sent_emails = _make_test_env(tmp_path)

    store.update_settings(
        {
            "daily_limit": 2,
            "min_interval_seconds": 300,
            "batch_size": 1,
            "send_window_start": 0,
            "send_window_end": 24,
            "timezone_offset_minutes": 0,
        }
    )
    for i in range(4):
        store.upsert_subscriber(f"user{i}@example.com", name=f"User {i}")

    camp = store.create_campaign(
        {
            "title": "Test Camp",
            "subject": "Hola {{nombre}}",
            "html_content": "<p>Hola {{nombre}}</p>",
        }
    )
    store.enqueue_campaign(camp["id"])

    t0 = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
    r1 = process_queue(store, send_fn=lambda *a: sent_emails.append({"to": a[1]}), now=t0)
    assert r1["status"] == "processed"
    assert r1["sent"] == 1

    # Too soon (60s < 300s) -> skipped
    r2 = process_queue(
        store,
        send_fn=lambda *a: sent_emails.append({"to": a[1]}),
        now=t0 + timedelta(seconds=60),
    )
    assert r2["status"] == "skipped"
    assert r2["reason"] == "min_interval_not_elapsed"

    # After 301s -> sends 2nd email
    r3 = process_queue(
        store,
        send_fn=lambda *a: sent_emails.append({"to": a[1]}),
        now=t0 + timedelta(seconds=301),
    )
    assert r3["status"] == "processed"
    assert r3["sent"] == 1

    # Daily limit (2) reached -> skipped
    r4 = process_queue(
        store,
        send_fn=lambda *a: sent_emails.append({"to": a[1]}),
        now=t0 + timedelta(seconds=700),
    )
    assert r4["status"] == "skipped"
    assert r4["reason"] == "daily_limit_reached"
    assert len(sent_emails) == 2


def test_unsubscribe_skips_pending_queue(tmp_path: Path):
    client, store, sent_emails = _make_test_env(tmp_path)
    store.update_settings(
        {
            "daily_limit": 10,
            "min_interval_seconds": 0,
            "batch_size": 10,
            "send_window_start": 0,
            "send_window_end": 24,
        }
    )

    sub1, _ = store.upsert_subscriber("uno@example.com", name="Uno")
    sub2, _ = store.upsert_subscriber("dos@example.com", name="Dos")

    camp = store.create_campaign(
        {
            "title": "Camp Unsub",
            "subject": "Asunto",
            "html_content": "<p>Contenido</p>",
        }
    )
    store.enqueue_campaign(camp["id"])

    # sub1 unsubscribes via public endpoint before queue runs
    unsub_res = client.get(f"/unsubscribe/{sub1['unsubscribe_token']}")
    assert unsub_res.status_code == 200
    assert "uno@example.com" in unsub_res.text

    # Process queue: only sub2 should receive the email
    proc = client.post("/api/queue/process-now")
    assert proc.status_code == 200
    assert proc.json()["sent"] == 1
    assert [e["to_email"] for e in sent_emails] == ["dos@example.com"]


def test_auth_and_cron_protection(tmp_path: Path):
    client, _, _ = _make_test_env(
        tmp_path,
        admin_password="super-secret-password",
        cron_secret="cron-12345",
    )

    # Protected API fails without login
    assert client.get("/api/dashboard").status_code == 401

    # Cron fails with wrong secret
    assert client.get("/api/cron/process?secret=wrong").status_code == 401

    # Cron succeeds with valid secret
    cron_ok = client.get("/api/cron/process?secret=cron-12345")
    assert cron_ok.status_code == 200
    assert cron_ok.json()["status"] == "idle"

    # Login with wrong password fails
    assert client.post("/api/auth/login", json={"password": "bad"}).status_code == 401

    # Login with right password sets cookie and allows /api/dashboard
    login_ok = client.post("/api/auth/login", json={"password": "super-secret-password"})
    assert login_ok.status_code == 200
    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert dash.json()["storage_mode"] == "sqlite"
