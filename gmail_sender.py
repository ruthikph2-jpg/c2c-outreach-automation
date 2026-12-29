"""Gmail SMTP outreach sender with dynamic JD hooks, de-duplication, and MIME attachments."""

from __future__ import annotations

import os
import re
import smtplib
import time
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import make_msgid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console

from client_config import CLIENTS, JD_KEYWORDS
from db_manager import (
    load_email_history,
    load_recruiters,
    record_email_event,
    save_recruiters,
)
from resume_customizer import customize_resume, resolve_resume_source

load_dotenv()
console = Console()


def extract_jd_keywords(job_description: str, top_n: int = 3) -> list[str]:
    """Scan job description against JD_KEYWORDS and return top_n matched technologies."""
    text = job_description or ""
    matched: list[str] = []
    for kw in JD_KEYWORDS:
        pattern = r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])"
        if re.search(pattern, text, flags=re.IGNORECASE):
            matched.append(kw)
        if len(matched) >= top_n:
            break
    return matched


def build_dynamic_hook(keywords: list[str]) -> str:
    """Build a personalized hook sentence from extracted JD keywords."""
    if not keywords:
        return "My hands-on backend and enterprise development experience maps directly to what your team is looking for."
    if len(keywords) == 1:
        joined = keywords[0]
    elif len(keywords) == 2:
        joined = f"{keywords[0]} and {keywords[1]}"
    else:
        joined = f"{', '.join(keywords[:-1])}, and {keywords[-1]}"
    return f"My hands-on experience with {joined} maps directly to what you are looking for in this C2C role."


def sanitize_filename(name: str) -> str:
    """Sanitize attachment filename to ASCII-safe characters to avoid 'noname' issues."""
    ascii_only = name.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_only).strip("_")
    return cleaned or "Candidate_Resume.pdf"


def open_gmail_smtp(gmail_email: str, app_password: str) -> smtplib.SMTP:
    """Connect to smtp.gmail.com:587 (STARTTLS) with fallback to port 465 (SSL)."""
    try:
        server = smtplib.SMTP("smtp.gmail.com", 587, timeout=20)
        server.ehlo()
        server.starttls()
        server.ehlo()
        server.login(gmail_email, app_password)
        return server
    except Exception:
        server_ssl = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20)
        server_ssl.ehlo()
        server_ssl.login(gmail_email, app_password)
        return server_ssl


def build_outreach_email_body(
    recruiter_name: str,
    role: str,
    job_description: str,
    client_profile: dict[str, Any],
    post_url: str = "",
) -> tuple[str, str]:
    """Construct subject and plain-text email body for C2C outreach."""
    keywords = extract_jd_keywords(job_description, top_n=3)
    hook = build_dynamic_hook(keywords)
    name = client_profile.get("name", "Candidate")
    location = client_profile.get("location", "USA")
    relocation = client_profile.get("relocation", "Yes")
    work_auth = client_profile.get("work_auth", "H1B")
    availability = client_profile.get("availability", "Immediate")
    experience = client_profile.get("experience", "5+ Years")
    phone = client_profile.get("phone", "")
    linkedin = client_profile.get("linkedin", "")

    subject = f"C2C Application: {role} | {name} ({experience}, {work_auth})"
    if keywords:
        subject = f"C2C Application: {role} ({'/'.join(keywords[:2])}) | {name}"

    body = (
        f"Hi {recruiter_name or 'Hiring Team'},\n\n"
        f"I came across your LinkedIn post for the {role} C2C position"
        f"{f' ({post_url})' if post_url else ''}.\n\n"
        f"{hook}\n\n"
        f"Candidate Snapshot:\n"
        f"- Name: {name}\n"
        f"- Experience: {experience}\n"
        f"- Location: {location} (Open to Relocation: {relocation})\n"
        f"- Work Authorization: {work_auth}\n"
        f"- Availability: {availability}\n"
        f"- Phone: {phone}\n"
        f"- LinkedIn: {linkedin}\n\n"
        f"Please find the tailored resume attached. Let me know a good time to connect.\n\n"
        f"Best regards,\n{name}\n"
    )
    return subject, body


def compose_mime_message(
    sender_email: str,
    to_email: str,
    subject: str,
    body: str,
    attachment_path: Path | None = None,
    cc_emails: list[str] | None = None,
    bcc_emails: list[str] | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> tuple[MIMEMultipart, list[str], str]:
    """Build a MIME message with optional PDF attachment and threading headers."""
    msg = MIMEMultipart()
    msg_id = make_msgid(domain="gmail.com")
    msg["From"] = sender_email
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Message-ID"] = msg_id

    cc_list = [e.strip() for e in (cc_emails or []) if e and e.strip()]
    bcc_list = [e.strip() for e in (bcc_emails or []) if e and e.strip()]
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references

    msg.attach(MIMEText(body, "plain", "utf-8"))

    if attachment_path and attachment_path.exists():
        timestamp = int(time.time())
        base_stem = sanitize_filename(attachment_path.stem)
        attach_name = sanitize_filename(f"{base_stem}_{timestamp}{attachment_path.suffix}")
        with attachment_path.open("rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{attach_name}"')
        msg.attach(part)

    recipients = [to_email] + cc_list + bcc_list
    return msg, recipients, msg_id


def send_outreach_for_candidate(
    candidate_key: str,
    test_mode: bool = True,
    daily_limit: int = 20,
    delay_seconds: float = 3.0,
) -> dict[str, int]:
    """Send personalized outreach emails for pending recruiters of a candidate."""
    client_profile = CLIENTS.get(candidate_key)
    if not client_profile:
        raise KeyError(f"Candidate '{candidate_key}' not found in CLIENTS.")

    candidate_name = client_profile["name"]
    gmail_email = os.getenv("GMAIL_EMAIL", "").strip()
    app_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    team_lead_email = os.getenv("TEAM_LEAD_EMAIL", "").strip()
    admin_bcc_email = os.getenv("ADMIN_BCC_EMAIL", "").strip()

    recruiters_df = load_recruiters()
    history_df = load_email_history()

    already_sent = set(
        zip(
            history_df[history_df["candidate"] == candidate_name]["recruiter_email"].str.lower().str.strip(),
            history_df[history_df["candidate"] == candidate_name]["email_sent_status"].str.lower().str.strip(),
        )
    )

    pending_mask = recruiters_df["email_sent_status"].str.lower().str.strip() == "pending"
    pending_indices = recruiters_df[pending_mask].index.tolist()

    stats = {"sent": 0, "skipped_duplicate": 0, "failed": 0}
    if not pending_indices:
        console.print("[yellow]No pending recruiter records to process.[/yellow]")
        return stats

    smtp_conn: smtplib.SMTP | None = None
    if not test_mode:
        if not gmail_email or not app_password:
            raise RuntimeError("GMAIL_EMAIL and GMAIL_APP_PASSWORD must be set in .env for Live mode.")
        smtp_conn = open_gmail_smtp(gmail_email, app_password)

    try:
        for idx in pending_indices:
            if stats["sent"] >= daily_limit:
                console.print(f"[yellow]Daily limit ({daily_limit}) reached.[/yellow]")
                break

            row = recruiters_df.loc[idx]
            rec_email = str(row["recruiter_email"]).strip()
            rec_name = str(row["recruiter_name"]).strip()
            role = str(row["role"]).strip()
            post_url = str(row["post_url"]).strip()
            jd = str(row["job_description"]).strip()

            if (rec_email.lower(), "sent") in already_sent:
                stats["skipped_duplicate"] += 1
                continue

            subject, body = build_outreach_email_body(rec_name, role, jd, client_profile, post_url)

            resume_path: Path | None = None
            try:
                resume_path = customize_resume(candidate_key, jd, client_profile)
            except Exception as exc:
                console.print(f"[yellow]Resume customization skipped ({exc}); checking base file...[/yellow]")
                try:
                    resume_path = resolve_resume_source(client_profile)
                except FileNotFoundError:
                    resume_path = None

            cc_list = [client_profile.get("email", ""), team_lead_email]
            bcc_list = [admin_bcc_email]

            if test_mode:
                console.print(f"[cyan][TEST MODE][/cyan] Would send to {rec_email} | Subject: {subject}")
                stats["sent"] += 1
                continue

            try:
                assert smtp_conn is not None
                msg, recipients, msg_id = compose_mime_message(
                    sender_email=gmail_email,
                    to_email=rec_email,
                    subject=subject,
                    body=body,
                    attachment_path=resume_path,
                    cc_emails=cc_list,
                    bcc_emails=bcc_list,
                )
                smtp_conn.sendmail(gmail_email, recipients, msg.as_string())

                now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                recruiters_df.at[idx, "email_sent_status"] = "sent"
                record_email_event(
                    {
                        "recruiter_name": rec_name,
                        "recruiter_email": rec_email,
                        "role": role,
                        "post_url": post_url,
                        "candidate": candidate_name,
                        "email_sent_status": "sent",
                        "timestamp": now_str,
                        "subject": subject,
                        "message_id": msg_id,
                        "followup_count": "0",
                        "last_followup_at": "",
                        "replied": "0",
                    }
                )
                already_sent.add((rec_email.lower(), "sent"))
                stats["sent"] += 1
                console.print(f"[green]Sent to {rec_email}[/green]")
                time.sleep(delay_seconds)
            except Exception as exc:
                recruiters_df.at[idx, "email_sent_status"] = "failed"
                stats["failed"] += 1
                console.print(f"[red]Failed to send to {rec_email}: {exc}[/red]")

        save_recruiters(recruiters_df)
    finally:
        if smtp_conn is not None:
            try:
                smtp_conn.quit()
            except Exception:
                pass

    return stats
