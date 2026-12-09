from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from app.mailer import inject_tracking, render_newsletter_html, send_email
from app.storage import BaseStore

SendFn = Callable[[dict[str, Any], str, str, str, str, str], None]


def _parse_iso(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _in_send_window(local_hour: int, start_hour: int, end_hour: int) -> bool:
    if start_hour == end_hour:
        return True
    if start_hour == 0 and end_hour >= 24:
        return True
    if start_hour < end_hour:
        return start_hour <= local_hour < end_hour
    return local_hour >= start_hour or local_hour < end_hour


def get_today_start_utc_iso(now_utc: datetime, tz_offset_minutes: int) -> str:
    tz = timezone(timedelta(minutes=tz_offset_minutes))
    local_now = now_utc.astimezone(tz)
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_midnight.astimezone(timezone.utc).isoformat()


def build_unsubscribe_url(base_url: str, token: str) -> str:
    clean_base = (base_url or "").strip().rstrip("/")
    if clean_base:
        return f"{clean_base}/unsubscribe/{token}"
    return f"/unsubscribe/{token}"


def process_queue(
    store: BaseStore,
    send_fn: SendFn | None = None,
    now: datetime | None = None,
    base_url_override: str = "",
) -> dict[str, Any]:
    sender = send_fn or send_email
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    settings = store.get_settings()

    campaign = store.get_active_campaign()
    if not campaign:
        return {
            "status": "idle",
            "reason": "no_active_campaign",
            "sent": 0,
            "failed": 0,
        }

    tz_offset = int(settings.get("timezone_offset_minutes") or -180)
    local_now = now_utc.astimezone(timezone(timedelta(minutes=tz_offset)))
    start_h = int(settings.get("send_window_start") if settings.get("send_window_start") is not None else 8)
    end_h = int(settings.get("send_window_end") if settings.get("send_window_end") is not None else 22)

    if not _in_send_window(local_now.hour, start_h, end_h):
        return {
            "status": "skipped",
            "reason": "outside_send_window",
            "campaign_id": campaign["id"],
            "local_hour": local_now.hour,
            "sent": 0,
            "failed": 0,
        }

    daily_limit = int(
        campaign.get("daily_limit_override")
        if campaign.get("daily_limit_override") is not None
        else (settings.get("daily_limit") or 80)
    )
    min_interval = int(
        campaign.get("interval_seconds_override")
        if campaign.get("interval_seconds_override") is not None
        else (settings.get("min_interval_seconds") or 300)
    )
    batch_size = int(
        campaign.get("batch_size_override")
        if campaign.get("batch_size_override") is not None
        else (settings.get("batch_size") or 3)
    )

    today_start_iso = get_today_start_utc_iso(now_utc, tz_offset)
    sent_today = store.count_sent_since(today_start_iso)
    remaining_today = max(0, daily_limit - sent_today)
    if remaining_today <= 0:
        return {
            "status": "skipped",
            "reason": "daily_limit_reached",
            "campaign_id": campaign["id"],
            "sent_today": sent_today,
            "daily_limit": daily_limit,
            "sent": 0,
            "failed": 0,
        }

    last_sent_iso = store.get_last_sent_at()
    if last_sent_iso and min_interval > 0:
        elapsed = (now_utc - _parse_iso(last_sent_iso)).total_seconds()
        if elapsed < min_interval:
            return {
                "status": "skipped",
                "reason": "min_interval_not_elapsed",
                "campaign_id": campaign["id"],
                "retry_after_seconds": int(min_interval - elapsed),
                "sent": 0,
                "failed": 0,
            }

    to_fetch = min(max(1, batch_size), remaining_today)
    pending_items = store.get_pending_queue_items(campaign["id"], to_fetch)
    if not pending_items:
        store.increment_campaign_counts(campaign["id"], 0, 0, mark_completed=True)
        return {
            "status": "completed",
            "campaign_id": campaign["id"],
            "sent": 0,
            "failed": 0,
        }

    effective_base_url = (settings.get("public_base_url") or base_url_override or "").strip()
    sent_count = 0
    failed_count = 0

    for item in pending_items:
        unsub_url = build_unsubscribe_url(effective_base_url, item["unsubscribe_token"])
        html_body = render_newsletter_html(
            html_content=campaign.get("html_content", ""),
            preheader=campaign.get("preheader", ""),
            name=item.get("name", ""),
            email=item["email"],
            unsubscribe_url=unsub_url,
        )
        html_body = inject_tracking(html_body, effective_base_url, int(item["id"]))
        ts = now_utc.isoformat()
        try:
            sender(
                settings,
                item["email"],
                item.get("name", ""),
                campaign.get("subject", ""),
                html_body,
                unsub_url,
            )
            store.mark_queue_item(item["id"], "sent", "", sent_at=ts)
            store.add_send_log(campaign["id"], item["subscriber_id"], item["email"], "sent", "", sent_at=ts)
            sent_count += 1
        except Exception as exc:
            err = str(exc)[:500]
            store.mark_queue_item(item["id"], "failed", err)
            store.add_send_log(campaign["id"], item["subscriber_id"], item["email"], "failed", err, sent_at=ts)
            failed_count += 1

    remaining_pending = store.count_pending_queue_items(campaign["id"])
    store.increment_campaign_counts(
        campaign["id"],
        sent_delta=sent_count,
        failed_delta=failed_count,
        mark_completed=(remaining_pending == 0),
    )

    return {
        "status": "completed" if remaining_pending == 0 else "processed",
        "campaign_id": campaign["id"],
        "sent": sent_count,
        "failed": failed_count,
        "remaining_pending": remaining_pending,
    }
