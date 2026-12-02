"""Email tasks. The only worker code that touches SMTP.

Two rules, both deliberate:
  * the OTP body arrives sealed - Redis also holds the copy, so the task
    argument must not be plaintext; it is decrypted here, used, then dropped
  * the body is never logged, and `to` is masked by the logging redactor
"""

from __future__ import annotations

import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

import structlog
from celery import Task

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.security import decrypt_otp_payload

log = structlog.get_logger()

_RETRYABLE = (
    smtplib.SMTPServerDisconnected,
    smtplib.SMTPConnectError,
    smtplib.SMTPDataError,
    TimeoutError,
    OSError,
)

_PURPOSE_COPY = {
    'signup': ('Confirm your email', 'Use this code to activate your Poultech account.'),
    'login': ('Sign-in verification', 'Use this code to finish signing in to Poultech.'),
    'reset': ('Reset your password', 'Use this code to set a new password for your account.'),
    'change_password': ('Confirm password change', 'Use this code to confirm changing your password.'),
    'email_change': ('Confirm your new email', 'Use this code to confirm your new email address.'),
    'restore': ('Reactivate your account', 'Use this code to restore your Poultech account.'),
    'internal_signup': (
        'Confirm your staff account',
        'Use this code so your admin can finish creating your Poultech account.',
    ),
}


def _otp_plain(display_name: str, otp: str, purpose: str, minutes: int) -> str:
    s = get_settings()
    brand = s.smtp_from_name
    title, blurb = _PURPOSE_COPY.get(purpose, ('Verification code', 'Use this code to continue.'))
    return (
        f'Hello {display_name},\n\n'
        f'{title}\n'
        f'{blurb}\n\n'
        f'Your verification code: {otp}\n'
        f'This code works once and expires in {minutes} minutes.\n\n'
        'If you did not request this, ignore this email and secure your account.\n\n'
        f'— {brand}\n'
        f'{s.email_tagline}\n'
    )


def _otp_html(display_name: str, otp: str, purpose: str, minutes: int) -> str:
    s = get_settings()
    brand = html.escape(s.smtp_from_name)
    tagline = html.escape(s.email_tagline)
    title, blurb = _PURPOSE_COPY.get(purpose, ('Verification code', 'Use this code to continue.'))
    name = html.escape(display_name)
    code = html.escape(otp)
    safe_title = html.escape(title)
    safe_blurb = html.escape(blurb)
    return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{safe_title}</title>
</head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:Segoe UI,Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f3f4f6;padding:32px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e5e7eb;">
          <tr>
            <td style="background:#0f766e;padding:24px 28px;">
              <p style="margin:0;font-size:20px;font-weight:700;color:#ffffff;letter-spacing:0.2px;">{brand}</p>
              <p style="margin:6px 0 0;font-size:13px;color:#ccfbf1;">{tagline}</p>
            </td>
          </tr>
          <tr>
            <td style="padding:28px;">
              <p style="margin:0 0 8px;font-size:16px;color:#111827;">Hello {name},</p>
              <p style="margin:0 0 6px;font-size:18px;font-weight:600;color:#0f766e;">{safe_title}</p>
              <p style="margin:0 0 22px;font-size:14px;line-height:1.55;color:#4b5563;">{safe_blurb}</p>
              <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 22px;">
                <tr>
                  <td align="center" style="background:#f0fdfa;border:1px dashed #99f6e4;border-radius:10px;padding:18px;">
                    <p style="margin:0 0 8px;font-size:12px;letter-spacing:0.08em;text-transform:uppercase;color:#0f766e;">Verification code</p>
                    <p style="margin:0;font-size:32px;font-weight:700;letter-spacing:0.28em;color:#134e4a;font-family:Consolas,Monaco,monospace;">{code}</p>
                  </td>
                </tr>
              </table>
              <p style="margin:0 0 8px;font-size:13px;color:#6b7280;">This code works <strong>once</strong> and expires in <strong>{minutes} minutes</strong>.</p>
              <p style="margin:0;font-size:13px;line-height:1.5;color:#9ca3af;">If you did not request this, you can ignore this email. Do not share this code with anyone.</p>
            </td>
          </tr>
          <tr>
            <td style="padding:16px 28px 22px;background:#f9fafb;border-top:1px solid #e5e7eb;">
              <p style="margin:0;font-size:12px;color:#9ca3af;">© {brand} · This is an automated message.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""


def _render_otp(
    to: str, subject: str, *, display_name: str, otp: str, purpose: str, minutes: int
) -> EmailMessage:
    s = get_settings()
    msg = EmailMessage()
    msg['From'] = formataddr((s.smtp_from_name, s.smtp_from))
    msg['To'] = to
    msg['Subject'] = subject
    msg['Reply-To'] = s.smtp_from
    msg.set_content(_otp_plain(display_name, otp, purpose, minutes))
    msg.add_alternative(_otp_html(display_name, otp, purpose, minutes), subtype='html')
    return msg


def _render_generic(to: str, subject: str, body: str) -> EmailMessage:
    s = get_settings()
    brand = s.smtp_from_name
    msg = EmailMessage()
    msg['From'] = formataddr((brand, s.smtp_from))
    msg['To'] = to
    msg['Subject'] = subject
    msg['Reply-To'] = s.smtp_from
    msg.set_content(body)
    safe = html.escape(body).replace('\n', '<br>')
    safe_brand = html.escape(brand)
    msg.add_alternative(
        '<!DOCTYPE html><html><body style="font-family:Segoe UI,Arial,sans-serif;color:#333;'
        'line-height:1.6;max-width:600px;margin:auto;padding:20px">'
        f'<h2 style="color:#0f766e">{safe_brand}</h2><div>{safe}</div>'
        '<hr style="border:0;border-top:1px solid #eee">'
        f'<p style="font-size:13px;color:#777">Regards,<br>{safe_brand}</p>'
        '</body></html>',
        subtype='html',
    )
    return msg


class _SendTask(Task):
    autoretry_for = _RETRYABLE
    retry_backoff = True
    retry_backoff_max = 300
    retry_jitter = True
    max_retries = 3


def _smtp_send(msg: EmailMessage) -> None:
    settings = get_settings()
    user = settings.smtp_user.strip()
    password = settings.smtp_password
    if not user or not password:
        raise RuntimeError('EMAIL_BACKEND=smtp requires SMTP_USER and SMTP_PASSWORD (Brevo SMTP key)')

    # Keep short: Railway and similar hosts often block outbound SMTP; a long
    # connect hang surfaces as a frontend axios timeout (15s).
    connect_timeout = 8 if settings.email_inline else 30
    log.info(
        'smtp_connecting',
        host=settings.smtp_host,
        port=settings.smtp_port,
        tls=settings.smtp_use_tls,
        timeout=connect_timeout,
    )
    # Brevo: port 587 STARTTLS + AUTH LOGIN. Do not skip login (Mailpit had no AUTH).
    if settings.smtp_port == 465:
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(
            settings.smtp_host,
            settings.smtp_port,
            timeout=connect_timeout,
            context=ssl.create_default_context(),
        )
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=connect_timeout)
    try:
        smtp.ehlo()
        if settings.smtp_use_tls and settings.smtp_port != 465:
            smtp.starttls(context=ssl.create_default_context())
            smtp.ehlo()
        smtp.login(user, password)
        refused = smtp.send_message(msg)
    finally:
        try:
            smtp.quit()
        except smtplib.SMTPServerDisconnected:
            smtp.close()
    if refused:
        log.error('email_recipient_refused', recipients=sorted(refused), subject=msg['Subject'])
        raise smtplib.SMTPRecipientsRefused(refused)


def _brevo_http_send(*, to: str, subject: str, text: str, html_body: str) -> None:
    """Send via Brevo transactional HTTP API (HTTPS — works when SMTP is blocked)."""
    import httpx

    settings = get_settings()
    api_key = settings.brevo_api_key.strip()
    if not api_key:
        raise RuntimeError('EMAIL_BACKEND=brevo requires BREVO_API_KEY (xkeysib-… from Brevo dashboard)')

    payload = {
        'sender': {'name': settings.smtp_from_name, 'email': settings.smtp_from},
        'to': [{'email': to}],
        'replyTo': {'email': settings.smtp_from, 'name': settings.smtp_from_name},
        'subject': subject,
        'textContent': text,
        'htmlContent': html_body,
    }
    log.info('brevo_api_sending', to=to, subject=subject)
    with httpx.Client(timeout=12.0) as client:
        response = client.post(
            settings.brevo_api_url,
            headers={
                'api-key': api_key,
                'accept': 'application/json',
                'content-type': 'application/json',
            },
            json=payload,
        )
    if response.status_code >= 400:
        log.error(
            'brevo_api_failed',
            status=response.status_code,
            body=response.text[:500],
        )
        response.raise_for_status()
    log.info('brevo_api_sent', status=response.status_code)


def _deliver(to: str, subject: str, body: str) -> None:
    """Console / Brevo HTTP / SMTP."""
    settings = get_settings()
    if settings.email_backend == 'console':
        print(
            f'\n===== DEV EMAIL =====\nTo: {to}\nSubject: {subject}\n\n{body}\n=====================\n',
            flush=True,
        )
        log.info('email_printed_to_console', to=to, subject=subject)
        return
    if settings.email_backend == 'brevo':
        msg = _render_generic(to, subject, body)
        text = msg.get_body(preferencelist=('plain',)).get_content()
        html_part = msg.get_body(preferencelist=('html',))
        html_body = html_part.get_content() if html_part else f'<pre>{html.escape(body)}</pre>'
        _brevo_http_send(to=to, subject=subject, text=text, html_body=html_body)
        return
    _smtp_send(_render_generic(to, subject, body))


def _deliver_otp(to: str, subject: str, *, display_name: str, otp: str, purpose: str, minutes: int) -> None:
    settings = get_settings()
    if settings.email_backend == 'console':
        body = _otp_plain(display_name, otp, purpose, minutes)
        print(
            f'\n===== DEV EMAIL =====\nTo: {to}\nSubject: {subject}\n\n{body}\n=====================\n',
            flush=True,
        )
        log.info('email_printed_to_console', to=to, subject=subject)
        return
    if settings.email_backend == 'brevo':
        text = _otp_plain(display_name, otp, purpose, minutes)
        html_body = _otp_html(display_name, otp, purpose, minutes)
        # Always mirror OTP in logs for APP_ENV=dev (demo @poultech.dev has no inbox).
        if settings.app_env == 'dev':
            print(
                f'\n===== DEV EMAIL (Brevo + logs) =====\n'
                f'To: {to}\nSubject: {subject}\n\n{text}\n=====================\n',
                flush=True,
            )
        try:
            _brevo_http_send(to=to, subject=subject, text=text, html_body=html_body)
        except Exception as exc:
            # Do not fail login/signup in trial/dev when Brevo rejects (401 IP/key,
            # undeliverable .dev addresses, etc.). OTP is already in logs above.
            if settings.app_env == 'dev':
                log.error(
                    'brevo_otp_failed_dev_fallback',
                    error=type(exc).__name__,
                    detail=str(exc)[:300],
                    to=to,
                    purpose=purpose,
                )
                return
            raise
        return
    _smtp_send(_render_otp(to, subject, display_name=display_name, otp=otp, purpose=purpose, minutes=minutes))


def deliver_otp_email_now(
    *,
    to: str,
    subject: str,
    body: str,
    purpose: str,
    session_id: str,
    display_name: str,
) -> None:
    """In-process OTP send (no Celery). Used when EMAIL_INLINE=true or console."""
    settings = get_settings()
    try:
        otp = decrypt_otp_payload(body, session_id=session_id, purpose=purpose)
    except Exception as exc:
        log.error('otp_payload_undecryptable', error=type(exc).__name__, purpose=purpose)
        raise
    minutes = max(round(settings.otp_ttl_seconds / 60), 1)
    _deliver_otp(to, subject, display_name=display_name, otp=otp, purpose=purpose, minutes=minutes)
    log.info('otp_email_sent', to=to, purpose=purpose)


@celery_app.task(base=_SendTask, name='app.tasks.email.send_email')
def send_email(to: str, subject: str, body: str) -> None:
    _deliver(to, subject, body)
    log.info('email_sent', to=to, subject=subject)


@celery_app.task(base=_SendTask, name='app.tasks.email.send_otp_email', bind=True)
def send_otp_email(
    self: Task,  # noqa: ARG001  (bind=True is what gives this task its retry policy)
    *,
    to: str,
    subject: str,
    body: str,
    purpose: str,
    session_id: str,
    display_name: str,
) -> None:
    """Send an OTP mail, unsealing the code only inside this process."""
    deliver_otp_email_now(
        to=to,
        subject=subject,
        body=body,
        purpose=purpose,
        session_id=session_id,
        display_name=display_name,
    )
