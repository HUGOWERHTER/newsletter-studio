from __future__ import annotations

import html
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

import httpx


def _inject_preheader(body_html: str, preheader: str) -> str:
    if not preheader:
        return body_html
    safe_preheader = html.escape(preheader.strip())
    snippet = (
        f'<div style="display:none;font-size:1px;color:#ffffff;line-height:1px;'
        f'max-height:0px;max-width:0px;opacity:0;overflow:hidden;">{safe_preheader}</div>'
    )
    match = re.search(r"<body[^>]*>", body_html, flags=re.IGNORECASE)
    if match:
        idx = match.end()
        return body_html[:idx] + snippet + body_html[idx:]
    return snippet + body_html


def render_newsletter_html(
    html_content: str,
    preheader: str = "",
    name: str = "",
    email: str = "",
    unsubscribe_url: str = "",
) -> str:
    has_unsub_placeholder = "{{unsubscribe_url}}" in (html_content or "")
    rendered = html_content or ""
    replacements = {
        "{{nombre}}": html.escape(name or "Suscriptor"),
        "{{name}}": html.escape(name or "Suscriptor"),
        "{{email}}": html.escape(email or ""),
        "{{unsubscribe_url}}": unsubscribe_url or "#",
    }
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)

    rendered = _inject_preheader(rendered, preheader)

    if not has_unsub_placeholder and unsubscribe_url:
        footer = (
            '<div style="margin-top:24px;padding-top:12px;border-top:1px solid #e5e7eb;'
            'font-family:sans-serif;font-size:12px;color:#6b7280;text-align:center;">'
            f'Si no deseas recibir más correos, puedes <a href="{html.escape(unsubscribe_url)}" '
            'style="color:#6b7280;text-decoration:underline;">darte de baja aquí</a>.'
            "</div>"
        )
        if re.search(r"</body>", rendered, flags=re.IGNORECASE):
            rendered = re.sub(r"</body>", footer + "</body>", rendered, count=1, flags=re.IGNORECASE)
        else:
            rendered += footer
    return rendered


def _html_to_plain(raw_html: str) -> str:
    text = re.sub(r"<style[^>]*>.*?</style>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>|</div>|</h[1-6]>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def send_email(
    settings: dict[str, Any],
    to_email: str,
    to_name: str,
    subject: str,
    html_body: str,
    unsubscribe_url: str = "",
) -> None:
    provider = (settings.get("provider") or "smtp").strip().lower()
    from_name = (settings.get("from_name") or "Mi Newsletter").strip()
    from_email = (settings.get("from_email") or settings.get("smtp_user") or "").strip()
    reply_to = (settings.get("reply_to") or "").strip()

    if not from_email:
        raise ValueError("Falta configurar el correo remitente (from_email).")

    if provider == "brevo_api":
        api_key = (settings.get("brevo_api_key") or "").strip()
        if not api_key:
            raise ValueError("Falta configurar la API Key de Brevo.")
        payload: dict[str, Any] = {
            "sender": {"name": from_name, "email": from_email},
            "to": [{"email": to_email, "name": to_name or to_email}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": _html_to_plain(html_body),
        }
        if reply_to:
            payload["replyTo"] = {"email": reply_to}
        if unsubscribe_url:
            payload["headers"] = {
                "List-Unsubscribe": f"<{unsubscribe_url}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            )
            resp.raise_for_status()
        return

    smtp_host = (settings.get("smtp_host") or "").strip()
    smtp_port = int(settings.get("smtp_port") or 587)
    smtp_security = (settings.get("smtp_security") or "tls").strip().lower()
    smtp_user = (settings.get("smtp_user") or "").strip()
    smtp_password = settings.get("smtp_password") or ""

    if not smtp_host:
        raise ValueError("Falta configurar el servidor SMTP (smtp_host).")

    domain = from_email.split("@")[-1] if "@" in from_email else "localhost"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((from_name, from_email))
    msg["To"] = formataddr((to_name, to_email)) if to_name else to_email
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    if reply_to:
        msg["Reply-To"] = reply_to
    if unsubscribe_url:
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    msg.set_content(_html_to_plain(html_body) or subject)
    msg.add_alternative(html_body, subtype="html")

    if smtp_security == "ssl":
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=25) as server:
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=25) as server:
            server.ehlo()
            if smtp_security == "tls":
                server.starttls()
                server.ehlo()
            if smtp_user:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
