from __future__ import annotations

import base64
import csv
import io
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel

from app.config import SettingsConfig, load_config
from app.mailer import render_newsletter_html, send_email
from app.queue_engine import SendFn, get_today_start_utc_iso, process_queue
from app.storage import BaseStore, create_store

APP_DIR = Path(__file__).resolve().parent
SESSION_COOKIE_NAME = "ns_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 14  # 14 days


class LoginPayload(BaseModel):
    password: str


class SubscriberCreate(BaseModel):
    email: str
    name: str = ""
    phone: str = ""
    tags: str = ""
    status: str = "active"


class SubscriberUpdate(BaseModel):
    email: str | None = None
    name: str | None = None
    phone: str | None = None
    tags: str | None = None
    status: str | None = None


_DOMAIN_TYPO_MAP = {
    "hormail.com": "hotmail.com",
    "hotnail.com": "hotmail.com",
    "hotmial.com": "hotmail.com",
    "hotmai.com": "hotmail.com",
    "hotmal.com": "hotmail.com",
    "htomail.com": "hotmail.com",
    "hotamil.com": "hotmail.com",
    "jotmail.com": "hotmail.com",
    "hotmail.con": "hotmail.com",
    "hotmail.co": "hotmail.com",
    "hotmail.cim": "hotmail.com",
    "hotmail.cpm": "hotmail.com",
    "h6t0a53.c60": "hotmail.com",
    "gmai.com": "gmail.com",
    "gmal.com": "gmail.com",
    "gmil.com": "gmail.com",
    "gmial.com": "gmail.com",
    "gamil.com": "gmail.com",
    "gnail.com": "gmail.com",
    "gmail.con": "gmail.com",
    "gmail.co": "gmail.com",
    "gmail.cim": "gmail.com",
    "gmail.cpm": "gmail.com",
    "gmail.com.ar": "gmail.com",
    "libe.com": "live.com",
    "outlok.com": "outlook.com",
    "outllok.com": "outlook.com",
    "outlook.com.arsaludos": "outlook.com.ar",
    "yaho.com": "yahoo.com",
    "yhoo.com": "yahoo.com",
    "yahho.com": "yahoo.com",
}


def clean_email(raw: str) -> str:
    """Normalize and fix common typos in email addresses."""
    email = (raw or "").strip().lower().replace(" ", "")
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    # Strip garbage prefix before ellipsis or double dots (e.g. 'correos...user' -> 'user')
    if ".." in local and not local.endswith(".."):
        after_dots = local.rsplit("..", 1)[-1].lstrip(".")
        if after_dots:
            local = after_dots
    # Strip leading 'www.' mistakenly pasted in front of local part
    if local.startswith("www.") and len(local) > 4:
        local = local[4:]
    domain = _DOMAIN_TYPO_MAP.get(domain, domain)
    return f"{local}@{domain}"


class BulkTagPayload(BaseModel):
    tag: str
    only_empty: bool = True


class CampaignPayload(BaseModel):
    title: str
    subject: str
    preheader: str = ""
    html_content: str = ""
    target_tag: str = ""
    daily_limit_override: int | None = None
    interval_seconds_override: int | None = None
    batch_size_override: int | None = None


class TestEmailPayload(BaseModel):
    to_email: str
    subject: str = "Correo de prueba - Newsletter Studio"
    html_content: str = "<p>Hola {{nombre}}, este es un correo de prueba desde Newsletter Studio.</p>"


def _resolve_base_url(request: Request, config: SettingsConfig, settings: dict[str, Any]) -> str:
    configured = (settings.get("public_base_url") or config.public_base_url or "").strip().rstrip("/")
    if configured:
        return configured
    return str(request.base_url).rstrip("/")


def create_app(
    config: SettingsConfig | None = None,
    store: BaseStore | None = None,
    send_fn: SendFn | None = None,
) -> FastAPI:
    cfg = config or load_config()
    db = store or create_store(cfg)
    mailer_fn: SendFn = send_fn or send_email
    serializer = URLSafeTimedSerializer(cfg.session_secret, salt="newsletter-studio-auth")
    templates = Jinja2Templates(directory=str(APP_DIR / "templates"))

    app = FastAPI(title="Newsletter Studio", version="1.0.0")
    app.state.config = cfg
    app.state.store = db

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        import traceback
        tb = traceback.extract_tb(exc.__traceback__)
        where = f"{tb[-1].filename.split('/')[-1]}:{tb[-1].lineno}" if tb else "unknown"
        return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc} [{where}]"})

    app.mount("/static", StaticFiles(directory=str(APP_DIR / "static")), name="static")
    try:
        cfg.uploads_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    if cfg.uploads_dir.exists():
        app.mount("/uploads", StaticFiles(directory=str(cfg.uploads_dir)), name="uploads")

    def is_authenticated(request: Request) -> bool:
        if not cfg.admin_password:
            return True
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            return False
        try:
            data = serializer.loads(token, max_age=SESSION_MAX_AGE)
            return bool(data.get("auth") is True)
        except (BadSignature, SignatureExpired):
            return False

    def require_auth(request: Request) -> None:
        if not is_authenticated(request):
            raise HTTPException(status_code=401, detail="No autorizado")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "authenticated": is_authenticated(request),
                "auth_required": bool(cfg.admin_password),
                "storage_mode": db.mode,
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "storage_mode": db.mode}

    @app.post("/api/auth/login")
    def login(payload: LoginPayload, response: Response) -> dict[str, Any]:
        if cfg.admin_password and not secrets.compare_digest(payload.password, cfg.admin_password):
            raise HTTPException(status_code=401, detail="Contraseña incorrecta")
        token = serializer.dumps({"auth": True})
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            max_age=SESSION_MAX_AGE,
        )
        return {"ok": True}

    @app.post("/api/auth/logout")
    def logout(response: Response) -> dict[str, Any]:
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"ok": True}

    @app.get("/api/dashboard", dependencies=[Depends(require_auth)])
    def dashboard() -> dict[str, Any]:
        settings = db.get_settings()
        tz_offset = int(settings.get("timezone_offset_minutes") or -180)
        today_start = get_today_start_utc_iso(datetime.now(timezone.utc), tz_offset)
        sent_today = db.count_sent_since(today_start)
        daily_limit = int(settings.get("daily_limit") or 80)
        active_subscribers = db.count_subscribers(status="active")
        total_subscribers = db.count_subscribers()
        active_campaign = db.get_active_campaign()
        recent_logs = db.list_send_logs(limit=25)
        return {
            "sent_today": sent_today,
            "daily_limit": daily_limit,
            "remaining_today": max(0, daily_limit - sent_today),
            "active_subscribers": active_subscribers,
            "total_subscribers": total_subscribers,
            "active_campaign": active_campaign,
            "recent_logs": recent_logs,
            "storage_mode": db.mode,
        }

    @app.get("/api/settings", dependencies=[Depends(require_auth)])
    def get_settings() -> dict[str, Any]:
        return db.get_settings()

    @app.put("/api/settings", dependencies=[Depends(require_auth)])
    def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
        return db.update_settings(payload)

    @app.post("/api/settings/test-email", dependencies=[Depends(require_auth)])
    def send_test_email(payload: TestEmailPayload, request: Request) -> dict[str, Any]:
        settings = db.get_settings()
        base_url = _resolve_base_url(request, cfg, settings)
        unsub_url = f"{base_url}/unsubscribe/demo-token"
        html_body = render_newsletter_html(
            html_content=payload.html_content,
            preheader="Correo de prueba",
            name="Prueba",
            email=payload.to_email,
            unsubscribe_url=unsub_url,
        )
        try:
            mailer_fn(settings, payload.to_email, "Prueba", payload.subject, html_body, unsub_url)
            return {"ok": True, "message": f"Correo de prueba enviado a {payload.to_email}"}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Error al enviar correo de prueba: {exc}")

    @app.get("/api/subscribers", dependencies=[Depends(require_auth)])
    def list_subscribers(
        status: str | None = None,
        search: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        return db.list_subscribers(status=status, search=search, tag=tag)

    @app.post("/api/subscribers", dependencies=[Depends(require_auth)])
    def create_subscriber(payload: SubscriberCreate) -> dict[str, Any]:
        cleaned = clean_email(payload.email)
        if "@" not in cleaned:
            raise HTTPException(status_code=400, detail="Email inválido")
        sub, created = db.upsert_subscriber(
            email=cleaned,
            name=payload.name,
            phone=payload.phone,
            tags=payload.tags,
            status=payload.status,
        )
        return {"subscriber": sub, "created": created}

    @app.patch("/api/subscribers/{subscriber_id}", dependencies=[Depends(require_auth)])
    def update_subscriber(subscriber_id: int, payload: SubscriberUpdate) -> dict[str, Any]:
        updated = db.update_subscriber(subscriber_id, payload.model_dump(exclude_none=True))
        if not updated:
            raise HTTPException(status_code=404, detail="Suscriptor no encontrado")
        return updated

    @app.delete("/api/subscribers/{subscriber_id}", dependencies=[Depends(require_auth)])
    def delete_subscriber(subscriber_id: int) -> dict[str, Any]:
        ok = db.delete_subscriber(subscriber_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Suscriptor no encontrado")
        return {"ok": True}

    @app.post("/api/subscribers/bulk-tag", dependencies=[Depends(require_auth)])
    def bulk_tag(payload: BulkTagPayload) -> dict[str, Any]:
        if not payload.tag.strip():
            raise HTTPException(status_code=400, detail="Ingresa una etiqueta válida")
        updated = db.bulk_tag_subscribers(payload.tag.strip(), only_empty=payload.only_empty)
        return {"ok": True, "updated": updated, "tag": payload.tag.strip()}

    @app.post("/api/subscribers/import-csv", dependencies=[Depends(require_auth)])
    async def import_csv(
        request: Request,
        file: UploadFile | None = File(default=None),
        default_tag: str = Form(default=""),
    ) -> dict[str, Any]:
        raw_text = ""
        if file is not None:
            raw_bytes = await file.read()
            raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
        else:
            content_type = request.headers.get("content-type", "")
            if "application/json" in content_type:
                body = await request.json()
                raw_text = str(body.get("csv_text", ""))
            else:
                raw_text = (await request.body()).decode("utf-8-sig", errors="replace")

        if not raw_text.strip():
            raise HTTPException(status_code=400, detail="El CSV está vacío")

        sample = raw_text[:2048]
        delimiter = ","
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ";" if sample.count(";") > sample.count(",") else ","

        reader = csv.DictReader(io.StringIO(raw_text), delimiter=delimiter)
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="No se detectaron columnas en el CSV")

        created_count = 0
        updated_count = 0
        skipped_count = 0

        for row in reader:
            norm_row = {str(k).strip().lower(): (v or "").strip() for k, v in row.items() if k is not None}
            email = clean_email(
                norm_row.get("email")
                or norm_row.get("correo")
                or norm_row.get("e-mail")
                or norm_row.get("mail")
                or ""
            )
            if "@" not in email:
                skipped_count += 1
                continue
            name = norm_row.get("name") or norm_row.get("nombre") or norm_row.get("first_name") or ""
            phone = (
                norm_row.get("phone")
                or norm_row.get("whatsapp")
                or norm_row.get("número de whatsapp")
                or norm_row.get("numero de whatsapp")
                or norm_row.get("telefono")
                or norm_row.get("teléfono")
                or norm_row.get("numero")
                or norm_row.get("número")
                or norm_row.get("celular")
                or ""
            )
            tags = norm_row.get("tags") or norm_row.get("etiquetas") or norm_row.get("tag") or default_tag.strip()
            status = (norm_row.get("status") or norm_row.get("estado") or "active").lower()
            if status not in {"active", "unsubscribed", "bounced"}:
                status = "active"
            _, created = db.upsert_subscriber(email=email, name=name, phone=phone, tags=tags, status=status)
            if created:
                created_count += 1
            else:
                updated_count += 1

        return {
            "ok": True,
            "created": created_count,
            "updated": updated_count,
            "skipped": skipped_count,
        }

    @app.get("/api/subscribers/export-csv", dependencies=[Depends(require_auth)])
    def export_csv(status: str | None = None) -> Response:
        rows = db.list_subscribers(status=status)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["email", "name", "phone", "tags", "status", "created_at"])
        for r in rows:
            writer.writerow(
                [
                    r.get("email", ""),
                    r.get("name", ""),
                    r.get("phone", ""),
                    r.get("tags", ""),
                    r.get("status", "active"),
                    r.get("created_at", ""),
                ]
            )
        return Response(
            content=output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="subscribers.csv"'},
        )

    @app.get("/api/campaigns", dependencies=[Depends(require_auth)])
    def list_campaigns() -> list[dict[str, Any]]:
        return db.list_campaigns()

    @app.get("/api/campaigns/{campaign_id}/stats", dependencies=[Depends(require_auth)])
    def campaign_stats(campaign_id: int) -> dict[str, Any]:
        raw = db.get_campaign_stats(campaign_id)
        if not raw:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        camp = raw["campaign"]
        qc = raw["queue_counts"]
        settings = db.get_settings()

        total = int(camp.get("total_recipients") or 0)
        sent = int(qc.get("sent", camp.get("sent_count") or 0))
        failed = int(qc.get("failed", camp.get("failed_count") or 0))
        pending = int(qc.get("pending", 0))
        skipped = int(qc.get("skipped", 0))
        cancelled = int(qc.get("cancelled", 0))

        processed = sent + failed + skipped + cancelled
        progress_pct = round((processed / total) * 100, 1) if total > 0 else 0.0
        attempted = sent + failed
        success_rate_pct = round((sent / attempted) * 100, 1) if attempted > 0 else 0.0

        duration_seconds: int | None = None
        if camp.get("started_at"):
            start_dt = datetime.fromisoformat(str(camp["started_at"]).replace("Z", "+00:00"))
            end_str = camp.get("completed_at")
            end_dt = (
                datetime.fromisoformat(str(end_str).replace("Z", "+00:00"))
                if end_str
                else datetime.now(timezone.utc)
            )
            duration_seconds = max(0, int((end_dt - start_dt).total_seconds()))

        batch_size = int(camp.get("batch_size_override") or settings.get("batch_size") or 3)
        interval_sec = int(
            camp.get("interval_seconds_override")
            if camp.get("interval_seconds_override") is not None
            else (settings.get("min_interval_seconds") or 300)
        )
        daily_limit = int(camp.get("daily_limit_override") or settings.get("daily_limit") or 80)

        batches_left = (pending + batch_size - 1) // batch_size if pending > 0 and batch_size > 0 else 0
        estimated_remaining_seconds = max(0, (batches_left - 1) * interval_sec) if batches_left > 0 else 0

        tr = raw.get("tracking") or {}
        unique_opens = int(tr.get("unique_opens") or 0)
        total_opens = int(tr.get("total_opens") or 0)
        unique_clicks = int(tr.get("unique_clicks") or 0)
        total_clicks = int(tr.get("total_clicks") or 0)
        open_rate_pct = round((unique_opens / sent) * 100, 1) if sent > 0 else 0.0
        click_rate_pct = round((unique_clicks / sent) * 100, 1) if sent > 0 else 0.0

        # Domain breakdown
        buckets: dict[str, dict[str, int]] = {}
        for row in raw.get("queue_rows") or []:
            em = str(row.get("email") or "").lower()
            dom = em.split("@")[-1] if "@" in em else "otros"
            if dom in ("gmail.com", "googlemail.com"):
                grp = "Gmail"
            elif dom in ("hotmail.com", "hotmail.es", "outlook.com", "live.com", "msn.com", "live.com.ar"):
                grp = "Hotmail / Outlook"
            elif dom.startswith("yahoo."):
                grp = "Yahoo"
            else:
                grp = "Otros dominios"
            b = buckets.setdefault(grp, {"sent": 0, "opens": 0, "clicks": 0, "failed": 0})
            st = row.get("status")
            if st == "sent":
                b["sent"] += 1
            elif st == "failed":
                b["failed"] += 1
            if int(row.get("open_count") or 0) > 0:
                b["opens"] += 1
            if int(row.get("click_count") or 0) > 0:
                b["clicks"] += 1

        domain_breakdown = [
            {
                "provider": k,
                "sent": v["sent"],
                "opens": v["opens"],
                "clicks": v["clicks"],
                "failed": v["failed"],
                "open_rate_pct": round((v["opens"] / v["sent"]) * 100, 1) if v["sent"] > 0 else 0.0,
            }
            for k, v in sorted(buckets.items(), key=lambda item: item[1]["sent"], reverse=True)
        ]

        # Automatic data-driven diagnosis
        insights: list[str] = []
        if sent == 0:
            insights.append("Todavía no se registraron envíos completados en esta campaña.")
        else:
            if failed > 0 and (failed / max(1, sent + failed)) >= 0.1:
                insights.append(
                    f"Alta tasa de fallos ({failed} de {sent + failed}). Revisa la tabla de errores abajo para detectar rebotes o límites del servidor."
                )
            else:
                insights.append(f"Entrega técnica saludable: {sent} enviados con {success_rate_pct}% de éxito.")

            if open_rate_pct < 8.0:
                insights.append(
                    f"Tasa de apertura baja ({open_rate_pct}%). Posibles causas: parte de los correos cayó en Spam/Promociones, el asunto no generó urgencia, o muchos destinatarios bloquean imágenes (como Apple Mail)."
                )
            elif open_rate_pct < 20.0:
                insights.append(
                    f"Tasa de apertura moderada ({open_rate_pct}%). El correo está llegando, aunque se puede mejorar el asunto y preheader para subir al 20–30%."
                )
            else:
                insights.append(
                    f"Excelente tasa de apertura ({open_rate_pct}%): la mayoría vio tu asunto y abrió el newsletter."
                )

            if unique_clicks == 0 and unique_opens > 0:
                insights.append(
                    "Hubo aperturas pero 0 clics en botones: el diseño se abrió, pero los botones/oferta no motivaron el clic (prueba un beneficio más directo, precio visible o un único CTA principal)."
                )
            elif click_rate_pct >= 1.5:
                insights.append(
                    f"Buen interés en los enlaces ({unique_clicks} clics únicos, {click_rate_pct}% CTR). Si no te contactaron por WhatsApp, revisa si el precio o la página de destino frenan la consulta."
                )
            elif unique_clicks > 0:
                insights.append(
                    f"Se registraron {unique_clicks} clics únicos ({click_rate_pct}% CTR). Es un volumen chico sobre {sent} envíos; probar un descuento o llamado directo a WhatsApp suele multiplicar las consultas."
                )

            if skipped > 0:
                insights.append(f"{skipped} suscriptor(es) se dieron de baja antes o durante la campaña.")

        return {
            "campaign": camp,
            "summary": {
                "total_recipients": total,
                "sent": sent,
                "failed": failed,
                "pending": pending,
                "skipped": skipped,
                "cancelled": cancelled,
                "progress_pct": progress_pct,
                "success_rate_pct": success_rate_pct,
                "unique_opens": unique_opens,
                "total_opens": total_opens,
                "open_rate_pct": open_rate_pct,
                "unique_clicks": unique_clicks,
                "total_clicks": total_clicks,
                "click_rate_pct": click_rate_pct,
                "duration_seconds": duration_seconds,
                "estimated_remaining_seconds": estimated_remaining_seconds,
                "effective_batch_size": batch_size,
                "effective_interval_seconds": interval_sec,
                "effective_daily_limit": daily_limit,
            },
            "insights": insights,
            "domain_breakdown": domain_breakdown,
            "engaged_items": raw.get("engaged_items") or [],
            "failed_items": raw["failed_items"],
            "recent_logs": raw["recent_logs"],
        }

    @app.post("/api/campaigns", dependencies=[Depends(require_auth)])
    def create_campaign(payload: CampaignPayload) -> dict[str, Any]:
        return db.create_campaign(payload.model_dump())

    @app.put("/api/campaigns/{campaign_id}", dependencies=[Depends(require_auth)])
    def update_campaign(campaign_id: int, payload: CampaignPayload) -> dict[str, Any]:
        updated = db.update_campaign(campaign_id, payload.model_dump())
        if not updated:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return updated

    @app.delete("/api/campaigns/{campaign_id}", dependencies=[Depends(require_auth)])
    def delete_campaign(campaign_id: int) -> dict[str, Any]:
        ok = db.delete_campaign(campaign_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return {"ok": True}

    @app.post("/api/campaigns/{campaign_id}/launch", dependencies=[Depends(require_auth)])
    def launch_campaign(campaign_id: int) -> dict[str, Any]:
        camp = db.enqueue_campaign(campaign_id)
        if not camp:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return camp

    @app.post("/api/campaigns/{campaign_id}/pause", dependencies=[Depends(require_auth)])
    def pause_campaign(campaign_id: int) -> dict[str, Any]:
        camp = db.pause_campaign(campaign_id)
        if not camp:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return camp

    @app.post("/api/campaigns/{campaign_id}/resume", dependencies=[Depends(require_auth)])
    def resume_campaign(campaign_id: int) -> dict[str, Any]:
        camp = db.resume_campaign(campaign_id)
        if not camp:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return camp

    @app.post("/api/campaigns/{campaign_id}/cancel", dependencies=[Depends(require_auth)])
    def cancel_campaign(campaign_id: int) -> dict[str, Any]:
        camp = db.cancel_campaign(campaign_id)
        if not camp:
            raise HTTPException(status_code=404, detail="Campaña no encontrada")
        return camp

    @app.post("/api/images/upload", dependencies=[Depends(require_auth)])
    async def upload_image(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail="Archivo vacío")
        settings = db.get_settings()
        base_url = _resolve_base_url(request, cfg, settings)
        url = db.upload_image(
            filename=file.filename or "image.png",
            content=content,
            content_type=file.content_type or "image/png",
            public_base_url=base_url,
        )
        return {"ok": True, "url": url}

    @app.api_route("/api/cron/process", methods=["GET", "POST"])
    def cron_process(request: Request, secret: str = Query(default="")) -> dict[str, Any]:
        provided = secret or request.headers.get("X-Cron-Secret", "")
        if cfg.cron_secret and not secrets.compare_digest(provided, cfg.cron_secret):
            raise HTTPException(status_code=401, detail="CRON_SECRET inválido")
        settings = db.get_settings()
        base_url = _resolve_base_url(request, cfg, settings)
        return process_queue(db, send_fn=mailer_fn, base_url_override=base_url)

    @app.post("/api/queue/process-now", dependencies=[Depends(require_auth)])
    def process_now(request: Request) -> dict[str, Any]:
        settings = db.get_settings()
        base_url = _resolve_base_url(request, cfg, settings)
        return process_queue(db, send_fn=mailer_fn, base_url_override=base_url)

    _PIXEL_PNG = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    )

    @app.get("/t/o/{queue_id}.png")
    def track_open(queue_id: int) -> Response:
        db.record_tracking_event(queue_id, "open")
        return Response(
            content=_PIXEL_PNG,
            media_type="image/png",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @app.get("/t/c/{queue_id}")
    def track_click(queue_id: int, u: str = Query(default="")) -> RedirectResponse:
        if not u.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="URL inválida")
        db.record_tracking_event(queue_id, "click")
        return RedirectResponse(url=u, status_code=302)

    @app.get("/unsubscribe/{token}", response_class=HTMLResponse)
    def unsubscribe_get(token: str, request: Request) -> HTMLResponse:
        sub = db.unsubscribe_by_token(token)
        return templates.TemplateResponse(
            request=request,
            name="unsubscribe.html",
            context={
                "found": sub is not None,
                "email": sub.get("email", "") if sub else "",
            },
            status_code=200 if sub else 404,
        )

    @app.post("/unsubscribe/{token}")
    def unsubscribe_post(token: str) -> JSONResponse:
        sub = db.unsubscribe_by_token(token)
        if not sub:
            return JSONResponse({"ok": False, "detail": "Token no encontrado"}, status_code=404)
        return JSONResponse({"ok": True, "email": sub["email"], "status": "unsubscribed"})

    return app


app = create_app()
