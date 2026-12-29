"""Flat CSV database management with automatic schema validation and migration."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import pandas as pd

RECRUITERS_CSV = Path("recruiters.csv")
EMAIL_HISTORY_CSV = Path("email_sent_history.csv")

RECRUITERS_COLUMNS = [
    "recruiter_name",
    "recruiter_email",
    "role",
    "post_url",
    "job_description",
    "email_sent_status",
    "timestamp",
]

EMAIL_HISTORY_COLUMNS = [
    "recruiter_name",
    "recruiter_email",
    "role",
    "post_url",
    "candidate",
    "email_sent_status",
    "timestamp",
    "subject",
    "message_id",
    "followup_count",
    "last_followup_at",
    "replied",
]


def ensure_csv_schema(csv_path: Path, columns: list[str], defaults: dict[str, Any] | None = None) -> pd.DataFrame:
    """Create the CSV if missing, or migrate missing columns to prevent schema drift."""
    defaults = defaults or {}
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        df = pd.DataFrame(columns=columns)
        df.to_csv(csv_path, index=False, quoting=csv.QUOTE_MINIMAL)
        return df

    df = pd.read_csv(csv_path, dtype=str).fillna("")
    changed = False
    for col in columns:
        if col not in df.columns:
            df[col] = str(defaults.get(col, ""))
            changed = True

    # Reorder to canonical schema
    df = df[columns]
    if changed:
        df.to_csv(csv_path, index=False, quoting=csv.QUOTE_MINIMAL)
    return df


def load_recruiters(csv_path: Path = RECRUITERS_CSV) -> pd.DataFrame:
    """Load recruiters.csv, ensuring canonical schema."""
    return ensure_csv_schema(csv_path, RECRUITERS_COLUMNS, {"email_sent_status": "pending"})


def save_recruiters(df: pd.DataFrame, csv_path: Path = RECRUITERS_CSV) -> None:
    """Persist recruiters dataframe with canonical columns."""
    for col in RECRUITERS_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    df[RECRUITERS_COLUMNS].to_csv(csv_path, index=False, quoting=csv.QUOTE_MINIMAL)


def append_recruiter_records(records: list[dict[str, Any]], csv_path: Path = RECRUITERS_CSV) -> int:
    """Append unique recruiter records (by email + role) to recruiters.csv. Returns count added."""
    df = load_recruiters(csv_path)
    existing_keys = set(
        zip(df["recruiter_email"].str.lower().str.strip(), df["post_url"].str.strip())
    )

    new_rows = []
    for rec in records:
        email = str(rec.get("recruiter_email", "")).strip().lower()
        post_url = str(rec.get("post_url", "")).strip()
        if not email or (email, post_url) in existing_keys:
            continue
        existing_keys.add((email, post_url))
        row = {col: str(rec.get(col, "")) for col in RECRUITERS_COLUMNS}
        if not row["email_sent_status"]:
            row["email_sent_status"] = "pending"
        new_rows.append(row)

    if new_rows:
        df = pd.concat([df, pd.DataFrame(new_rows)], ignore_index=True)
        save_recruiters(df, csv_path)
    return len(new_rows)


def load_email_history(csv_path: Path = EMAIL_HISTORY_CSV) -> pd.DataFrame:
    """Load email_sent_history.csv, ensuring canonical schema."""
    return ensure_csv_schema(
        csv_path,
        EMAIL_HISTORY_COLUMNS,
        {"followup_count": "0", "replied": "0"},
    )


def save_email_history(df: pd.DataFrame, csv_path: Path = EMAIL_HISTORY_CSV) -> None:
    """Persist email_sent_history.csv with canonical columns."""
    for col in EMAIL_HISTORY_COLUMNS:
        if col not in df.columns:
            df[col] = "0" if col in ("followup_count", "replied") else ""
    df[EMAIL_HISTORY_COLUMNS].to_csv(csv_path, index=False, quoting=csv.QUOTE_MINIMAL)


def record_email_event(event: dict[str, Any], csv_path: Path = EMAIL_HISTORY_CSV) -> None:
    """Append a sent/failed email event to email_sent_history.csv."""
    df = load_email_history(csv_path)
    row = {col: str(event.get(col, "")) for col in EMAIL_HISTORY_COLUMNS}
    if not row["followup_count"]:
        row["followup_count"] = "0"
    if not row["replied"]:
        row["replied"] = "0"
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    save_email_history(df, csv_path)
