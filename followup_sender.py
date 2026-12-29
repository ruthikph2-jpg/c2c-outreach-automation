"""Threaded follow-up outreach pipeline using In-Reply-To & References headers."""

from __future__ import annotations

import os
import smtplib
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from rich.console import Console

from client_config import CLIENTS
from db_manager import load_email_history, load_recruiters, save_email_history
from gmail_sender import compose_mime_message, open_gmail_smtp
from llm_client import call_llm_with_fallback
from resume_customizer import resolve_resume_source

load_dotenv()
console = Console()


def find_eligible_followups(history_df: pd.DataFrame, days_threshold: int = 7) -> pd.DataFrame:
    """Filter outreach records eligible for a first follow-up."""
    if history_df.empty:
        return history_df

    cutoff = datetime.now() - timedelta(days=days_threshold)
    eligible_indices: list[int] = []

    for idx, row in history_df.iterrows():
        status = str(row.get("email_sent_status", "")).strip().lower()
        followup_count = int(str(row.get("followup_count", "0") or "0"))
        replied = int(str(row.get("replied", "0") or "0"))
        ts_str = str(row.get("timestamp", "")).strip()

        if status != "sent" or followup_count != 0 or replied != 0:
            continue
        try:
            sent_dt = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        if sent_dt <= cutoff:
            eligible_indices.append(idx)

    return history_df.loc[eligible_indices]


def generate_value_proposition(candidate_name: str, role: str, job_description: str) -> str:
    """Generate a concise 1-2 sentence value proposition via OpenRouter (with fallbacks)."""
    prompt = (
        f"Write a concise, polite 1-2 sentence follow-up value proposition for {candidate_name} "
        f"applying for a {role} C2C contract role. Reference key skills from this JD:\n"
        f"{job_description[:2000]}"
    )
    try:
        return call_llm_with_fallback(
            prompt,
            json_mode=False,
            provider_order=("openrouter", "gemini", "groq"),
        )
    except Exception:
        return (
            f"{candidate_name} brings strong hands-on experience aligned with your {role} "
            "requirements and is immediately available for a C2C engagement."
        )


def _find_candidate_profile(candidate_name: str) -> dict:
    for profile in CLIENTS.values():
        if profile.get("name", "").lower() == candidate_name.lower():
            return profile
    return {}


def send_followups(days_threshold: int = 7, test_mode: bool = True, delay_seconds: float = 3.0) -> int:
    """Send threaded follow-ups for unanswered outreach emails older than days_threshold."""
    history_df = load_email_history()
    eligible_df = find_eligible_followups(history_df, days_threshold=days_threshold)

    if eligible_df.empty:
        console.print("[yellow]No eligible records found for follow-up.[/yellow]")
        return 0

    recruiters_df = load_recruiters()
    jd_lookup = dict(zip(recruiters_df["recruiter_email"].str.lower(), recruiters_df["job_description"]))

    gmail_email = os.getenv("GMAIL_EMAIL", "").strip()
    app_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    team_lead_email = os.getenv("TEAM_LEAD_EMAIL", "").strip()
    admin_bcc_email = os.getenv("ADMIN_BCC_EMAIL", "").strip()

    smtp_conn: smtplib.SMTP | None = None
    if not test_mode:
        if not gmail_email or not app_password:
            raise RuntimeError("GMAIL_EMAIL and GMAIL_APP_PASSWORD must be set in .env for Live mode.")
        smtp_conn = open_gmail_smtp(gmail_email, app_password)

    sent_count = 0
    try:
        for idx, row in eligible_df.iterrows():
            rec_email = str(row["recruiter_email"]).strip()
            rec_name = str(row["recruiter_name"]).strip()
            role = str(row["role"]).strip()
            candidate_name = str(row["candidate"]).strip()
            orig_subject = str(row["subject"]).strip()
            orig_msg_id = str(row["message_id"]).strip()

            subject = orig_subject if orig_subject.lower().startswith("re:") else f"Re: {orig_subject}"
            jd = jd_lookup.get(rec_email.lower(), "")
            pitch = generate_value_proposition(candidate_name, role, jd)

            body = (
                f"Hi {rec_name or 'Hiring Team'},\n\n"
                f"Following up on my previous email regarding the {role} C2C opportunity.\n\n"
                f"{pitch}\n\n"
                f"I have re-attached the resume for your convenience. Please let me know if we can connect.\n\n"
                f"Best regards,\n{candidate_name}\n"
            )

            profile = _find_candidate_profile(candidate_name)
            resume_path: Path | None = None
            if profile:
                try:
                    resume_path = resolve_resume_source(profile)
                except FileNotFoundError:
                    resume_path = None

            if test_mode:
                console.print(f"[cyan][TEST MODE][/cyan] Follow-up to {rec_email} | {subject}")
                sent_count += 1
                continue

            assert smtp_conn is not None
            cc_list = [profile.get("email", ""), team_lead_email]
            bcc_list = [admin_bcc_email]

            msg, recipients, _ = compose_mime_message(
                sender_email=gmail_email,
                to_email=rec_email,
                subject=subject,
                body=body,
                attachment_path=resume_path,
                cc_emails=cc_list,
                bcc_emails=bcc_list,
                in_reply_to=orig_msg_id or None,
                references=orig_msg_id or None,
            )
            smtp_conn.sendmail(gmail_email, recipients, msg.as_string())

            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            history_df.at[idx, "followup_count"] = "1"
            history_df.at[idx, "last_followup_at"] = now_str
            sent_count += 1
            console.print(f"[green]Follow-up sent to {rec_email}[/green]")
            time.sleep(delay_seconds)

        if not test_mode:
            save_email_history(history_df)
    finally:
        if smtp_conn is not None:
            try:
                smtp_conn.quit()
            except Exception:
                pass

    return sent_count
