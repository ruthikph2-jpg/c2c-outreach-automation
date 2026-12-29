"""IMAP Reply Detector: scans Gmail INBOX in read-only mode to sync recruiter replies."""

from __future__ import annotations

import email
import imaplib
import os
from datetime import datetime, timedelta
from email.utils import parseaddr

import pandas as pd
from dotenv import load_dotenv
from rich.console import Console

from db_manager import load_email_history, save_email_history

load_dotenv()
console = Console()


def get_oldest_unreplied_date(history_df: pd.DataFrame, default_days: int = 30) -> datetime:
    """Return the timestamp of the oldest unreplied sent email, or default_days ago."""
    if history_df.empty:
        return datetime.now() - timedelta(days=default_days)

    unreplied = history_df[
        (history_df["email_sent_status"].str.lower().str.strip() == "sent")
        & (history_df["replied"].astype(str).str.strip() != "1")
    ]
    dates: list[datetime] = []
    for ts in unreplied["timestamp"].tolist():
        try:
            dates.append(datetime.strptime(str(ts).strip(), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            continue

    return min(dates) if dates else (datetime.now() - timedelta(days=default_days))


def format_imap_since(dt: datetime) -> str:
    """Format datetime as IMAP SINCE filter string (DD-Mon-YYYY)."""
    return dt.strftime("%d-%b-%Y")


def check_replies(batch_size: int = 100) -> int:
    """Scan Gmail INBOX via IMAP SSL for replies from contacted recruiters."""
    gmail_email = os.getenv("GMAIL_EMAIL", "").strip()
    app_password = os.getenv("GMAIL_APP_PASSWORD", "").strip()
    if not gmail_email or not app_password:
        raise RuntimeError("GMAIL_EMAIL and GMAIL_APP_PASSWORD must be set in .env to check replies.")

    history_df = load_email_history()
    unreplied_mask = (
        (history_df["email_sent_status"].str.lower().str.strip() == "sent")
        & (history_df["replied"].astype(str).str.strip() != "1")
    )
    target_emails = set(history_df.loc[unreplied_mask, "recruiter_email"].str.lower().str.strip())
    if not target_emails:
        console.print("[yellow]No unreplied outreach records to check.[/yellow]")
        return 0

    since_dt = get_oldest_unreplied_date(history_df)
    since_str = format_imap_since(since_dt)
    console.print(f"[cyan]Scanning Gmail INBOX since {since_str} for {len(target_emails)} recruiters...[/cyan]")

    matched_senders: set[str] = set()
    mail = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    try:
        mail.login(gmail_email, app_password)
        mail.select("INBOX", readonly=True)

        status, data = mail.search(None, "SINCE", since_str)
        if status != "OK" or not data or not data[0]:
            return 0

        msg_ids = data[0].split()
        for start in range(0, len(msg_ids), batch_size):
            batch = msg_ids[start : start + batch_size]
            id_range = b",".join(batch)
            res, fetched = mail.fetch(id_range, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            if res != "OK":
                continue
            for item in fetched:
                if not isinstance(item, tuple) or len(item) < 2:
                    continue
                msg = email.message_from_bytes(item[1])
                _, sender_addr = parseaddr(msg.get("From", ""))
                sender_lower = sender_addr.strip().lower()
                if sender_lower in target_emails:
                    matched_senders.add(sender_lower)
    finally:
        try:
            mail.logout()
        except Exception:
            pass

    updated_count = 0
    if matched_senders:
        for idx in history_df[unreplied_mask].index:
            rec_email = str(history_df.at[idx, "recruiter_email"]).strip().lower()
            if rec_email in matched_senders:
                history_df.at[idx, "replied"] = "1"
                updated_count += 1
        save_email_history(history_df)

    console.print(f"[green]Marked {updated_count} outreach record(s) as replied=1.[/green]")
    return updated_count
