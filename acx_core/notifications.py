"""SMTP email notifications and crash excepthook installer."""
from __future__ import annotations

import mimetypes
import os
import smtplib
import ssl
import sys
import traceback
from email.message import EmailMessage

_NON_RETRYABLE_SMTP_ERRORS = (
    smtplib.SMTPAuthenticationError,
    smtplib.SMTPRecipientsRefused,
    smtplib.SMTPSenderRefused,
)


def _send_via_smtp_detailed(
    smtp_server: str,
    sender_email: str,
    sender_password: str,
    msg: EmailMessage,
) -> tuple[bool, str, bool]:
    """Send message over SSL (465) with fallback to STARTTLS (587) on connect/login failure.

    Returns ``(ok, error_message, can_retry_without_attachments)``.
    """
    context = ssl.create_default_context()

    sent = False
    in_send = False
    try:
        with smtplib.SMTP_SSL(smtp_server, 465, local_hostname="localhost", context=context, timeout=120) as server:
            server.login(sender_email, sender_password)
            in_send = True
            server.send_message(msg)
            sent = True
        return True, "", False
    except Exception as e_ssl:
        if sent:
            return True, "", False
        if isinstance(e_ssl, _NON_RETRYABLE_SMTP_ERRORS):
            return False, str(e_ssl), False
        if in_send:
            return False, str(e_ssl), True
        print(f"[!] Port 465 (SSL) nie powiódł się ({e_ssl}). Próbuję port 587 (STARTTLS)...")

    sent = False
    in_send = False
    try:
        with smtplib.SMTP(smtp_server, 587, local_hostname="localhost", timeout=120) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(sender_email, sender_password)
            in_send = True
            server.send_message(msg)
            sent = True
        return True, "", False
    except Exception as e_tls:
        if sent:
            return True, "", False
        if isinstance(e_tls, _NON_RETRYABLE_SMTP_ERRORS):
            return False, str(e_tls), False
        return False, str(e_tls), in_send


def _send_via_smtp(smtp_server: str, sender_email: str, sender_password: str, msg: EmailMessage) -> tuple[bool, str]:
    ok, err, _ = _send_via_smtp_detailed(smtp_server, sender_email, sender_password, msg)
    return ok, err


def send_email_notification(subject: str, body: str, attachments: list[str] | None = None):
    sender_email = os.environ.get("EMAIL_USER", "").strip()
    sender_password = os.environ.get("EMAIL_PASS", "").replace(" ", "").strip()

    if not sender_email or not sender_password:
        print("[!] Ostrzeżenie: Brak EMAIL_USER lub EMAIL_PASS w zmiennych środowiskowych. Pomijam wysyłkę e-mail.")
        return

    smtp_server = "smtp.gmail.com"
    max_total_bytes = 18 * 1024 * 1024

    attached_files = []
    skipped_files = []
    total_attached_bytes = 0
    files_to_attach = []

    if attachments:
        for file_path in attachments:
            if not file_path or not os.path.exists(file_path):
                continue
            file_size = os.path.getsize(file_path)
            size_mb = file_size / (1024 * 1024)
            file_name = os.path.basename(file_path)

            if total_attached_bytes + file_size <= max_total_bytes:
                files_to_attach.append((file_path, file_name, size_mb))
                attached_files.append(f"{file_name} ({size_mb:.2f} MB)")
                total_attached_bytes += file_size
            else:
                skipped_files.append(f"{file_name} ({size_mb:.2f} MB — przekracza limit załączników Gmaila)")

    final_body = body
    if attached_files:
        final_body += "\n\n📎 Załączone pliki (kopia zapasowa):\n- " + "\n- ".join(attached_files)
    if skipped_files:
        final_body += "\n\n⚠️ Pominięte załączniki (zbyt duży rozmiar):\n- " + "\n- ".join(skipped_files)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender_email
    msg["To"] = sender_email
    msg.set_content(final_body, subtype="plain", charset="utf-8")

    for file_path, file_name, _ in files_to_attach:
        mime_type, _ = mimetypes.guess_type(file_path)
        if mime_type:
            maintype, subtype = mime_type.split("/", 1)
        elif file_name.lower().endswith(".epub"):
            maintype, subtype = "application", "epub+zip"
        else:
            maintype, subtype = "application", "octet-stream"

        try:
            with open(file_path, "rb") as f:
                msg.add_attachment(f.read(), maintype=maintype, subtype=subtype, filename=file_name)
        except Exception as e:
            print(f"[!] Nie udało się dodać załącznika {file_name}: {e}")

    ok, err, can_retry_plain = _send_via_smtp_detailed(smtp_server, sender_email, sender_password, msg)
    if ok:
        if attached_files:
            print(f"✅ Powiadomienie e-mail wysłane (załączniki: {len(attached_files)}).")
        else:
            print("✅ Powiadomienie e-mail wysłane.")
        return

    if files_to_attach and can_retry_plain:
        print(f"[!] Wysyłka z załącznikami nie powiodła się ({err}). Próbuję wysłać samo powiadomienie tekstowe...")
        msg_plain = EmailMessage()
        msg_plain["Subject"] = subject
        msg_plain["From"] = sender_email
        msg_plain["To"] = sender_email
        msg_plain.set_content(
            body + "\n\n⚠️ Uwaga: Połączenie z załącznikami zostało zerwane (sprawdź VPN lub osłonę poczty w antywirusie). Pliki czekają lokalnie na dysku.",
            subtype="plain",
            charset="utf-8",
        )
        ok_plain, err_plain, _ = _send_via_smtp_detailed(smtp_server, sender_email, sender_password, msg_plain)
        if ok_plain:
            print("✅ Powiadomienie e-mail wysłane (bez załączników).")
            return
        err = err_plain

    print(f"[!] BŁĄD: Nie udało się wysłać e-maila. Powód: {err}")
    print("    💡 Wskazówka: Jeśli używasz VPN (np. Surfshark) lub antywirusa z osłoną poczty, sprawdź czy nie blokuje portów 465/587.")


def custom_excepthook(exc_type, exc_value, exc_traceback):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return

    error_message = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    print(f"\n[!] KRYTYCZNY BŁĄD: {exc_type.__name__}")
    print(error_message)

    send_email_notification(
        subject=f"❌ AWARIA skryptu: {exc_type.__name__}",
        body=f"Skrypt tłumaczący zatrzymał się z powodu błędu.\n\nSzczegóły:\n{error_message}",
    )
    sys.__excepthook__(exc_type, exc_value, exc_traceback)



def install_excepthook() -> None:
    """Install global crash notification excepthook for CLI runs."""
    sys.excepthook = custom_excepthook


def notify_autopilot_event(
    category: str,
    book_name: str,
    lang_upper: str = "PL",
    stage_id: str = "",
    reason: str = "",
    report_path: str = "",
    log_path: str = "",
    send_email_fn=None,
) -> dict[str, str]:
    """Emit Autopilot notification for categories: 'gotowe' or 'utknelo' ('utknęło: etap X, powód')."""
    cat_norm = (category or "").strip().lower()
    mailer = send_email_fn or send_email_notification

    if cat_norm in ("gotowe", "done", "ok"):
        label = "gotowe"
        subject = f"✅ [Autopilot] Gotowe ({lang_upper}): {book_name}"
        lines = [
            f"Autopilot zakończył plan tłumaczenia książki '{book_name}' ({lang_upper}).",
            "Kategoria: gotowe",
        ]
        if report_path:
            lines.append(f"Raport planu: {report_path}")
        if log_path:
            lines.append(f"Plik logu: {log_path}")
    else:
        why = (reason or "błędy krytyczne po ponowieniu etapu").strip()
        stg = (stage_id or "?").strip()
        label = f"utknęło: etap {stg}, {why}"
        subject = f"🛑 [Autopilot] Utknęło: etap {stg} ({lang_upper}) — {book_name}"
        lines = [
            f"Autopilot zatrzymał wykonanie planu książki '{book_name}' ({lang_upper}).",
            f"Kategoria: {label}",
        ]
        if report_path:
            lines.append(f"Raport planu: {report_path}")
        if log_path:
            lines.append(f"Plik logu: {log_path}")

    body = "\n".join(lines)
    print(f"📣 Powiadomienie Autopilota [{label}]", flush=True)
    mailer(subject=subject, body=body)
    return {"category": label, "subject": subject, "body": body}
