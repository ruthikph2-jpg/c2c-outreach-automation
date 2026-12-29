"""Unit tests for the C2C Recruitment & Outreach Automation pipeline."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from analytics import compute_pipeline_stats, export_analytics_html
from db_manager import (
    EMAIL_HISTORY_COLUMNS,
    RECRUITERS_COLUMNS,
    append_recruiter_records,
    ensure_csv_schema,
    record_email_event,
)
from followup_sender import find_eligible_followups
from gmail_sender import (
    build_dynamic_hook,
    compose_mime_message,
    extract_jd_keywords,
    sanitize_filename,
)
from imap_reply_detector import format_imap_since, get_oldest_unreplied_date
from linkedin_scraper import (
    build_search_query,
    build_search_url,
    clean_post_url,
    extract_emails,
    is_usa_job,
    matches_strict_filter,
)
from lock_util import WordCOMLockTimeout, acquire_word_com_lock


def test_search_query_and_url_filters() -> None:
    query = build_search_query("Java Developer")
    assert "Java Developer C2C" in query
    assert "-hotlist" in query
    assert "-Bench" in query
    assert '-"available consultants"' in query

    url = build_search_url(query)
    assert "past-24h" in url
    assert "date_posted" in url
    assert "103644278" in url


def test_email_extraction_prefers_mailto_and_deduplicates() -> None:
    text = "Reach out to hiring@acme-tech.com or HIRING@acme-tech.com and jobs@beta.io"
    emails = extract_emails(text, mailto_links=["mailto:lead@acme-tech.com?subject=Java"])
    assert emails == ["lead@acme-tech.com", "hiring@acme-tech.com", "jobs@beta.io"]


def test_strict_filters_us_bench_and_domain() -> None:
    valid_post = (
        "Hiring Senior Java Developer (C2C)\n"
        "Location: Dallas, TX (Remote USA)\n"
        "Must have Java, Spring Boot, Microservices, AWS. Send resume to hr@usstaffing.com"
    )
    ok, reason = matches_strict_filter(valid_post, "Java Developer")
    assert ok is True
    assert reason == "ok"

    bench_post = "My Java Developer is on my bench and available for C2C. Dallas, TX."
    ok, reason = matches_strict_filter(bench_post, "Java Developer")
    assert ok is False
    assert reason == "bench_spam"

    india_post = "Urgent Java Developer opening in Pune, India. Email hr@india.in"
    assert is_usa_job(india_post) is False
    ok, reason = matches_strict_filter(india_post, "Java Developer")
    assert ok is False
    assert reason == "non_usa"

    qa_post = "Looking for QA Automation SDET in Austin, TX (C2C). Email qa@test.com"
    ok, reason = matches_strict_filter(qa_post, "Java Developer")
    assert ok is False
    assert reason == "mismatched_role"


def test_clean_post_url() -> None:
    raw = "https://www.linkedin.com/posts/recruiter_java-c2c-activity-12345/?utm_source=share&rcm=abc"
    assert clean_post_url(raw) == "https://www.linkedin.com/posts/recruiter_java-c2c-activity-12345/"


def test_csv_schema_migration_and_dedup(tmp_path: Path) -> None:
    rec_csv = tmp_path / "recruiters.csv"
    pd.DataFrame([{"recruiter_email": "a@b.com"}]).to_csv(rec_csv, index=False)
    migrated = ensure_csv_schema(rec_csv, RECRUITERS_COLUMNS, {"email_sent_status": "pending"})
    assert list(migrated.columns) == RECRUITERS_COLUMNS

    added = append_recruiter_records(
        [
            {"recruiter_email": "r1@co.com", "post_url": "https://lnkd.in/1", "role": "Java Developer"},
            {"recruiter_email": "r1@co.com", "post_url": "https://lnkd.in/1", "role": "Java Developer"},
        ],
        csv_path=rec_csv,
    )
    assert added == 1


def test_gmail_helpers_and_mime(tmp_path: Path) -> None:
    jd = "We need Java, Spring Boot, PostgreSQL, and Kubernetes."
    kws = extract_jd_keywords(jd, top_n=3)
    assert kws == ["Java", "Spring Boot", "PostgreSQL"]
    hook = build_dynamic_hook(kws)
    assert "Java, Spring Boot, and PostgreSQL" in hook

    assert sanitize_filename("Ruthik résumé (1).pdf") == "Ruthik_rsum_1.pdf"

    dummy_pdf = tmp_path / "resume.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4 test")
    msg, recipients, msg_id = compose_mime_message(
        sender_email="me@gmail.com",
        to_email="rec@co.com",
        subject="C2C Java",
        body="Hello",
        attachment_path=dummy_pdf,
        cc_emails=["cand@co.com"],
        bcc_emails=["admin@co.com"],
    )
    assert msg["Message-ID"] == msg_id
    assert recipients == ["rec@co.com", "cand@co.com", "admin@co.com"]


def test_followup_and_imap_helpers(tmp_path: Path) -> None:
    hist_csv = tmp_path / "email_sent_history.csv"
    old_ts = (datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d %H:%M:%S")
    recent_ts = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")

    record_email_event(
        {
            "recruiter_name": "Alice",
            "recruiter_email": "alice@co.com",
            "role": "Java Developer",
            "candidate": "Ruthik PH",
            "email_sent_status": "sent",
            "timestamp": old_ts,
            "subject": "Java C2C",
            "message_id": "<123@gmail.com>",
            "followup_count": "0",
            "replied": "0",
        },
        csv_path=hist_csv,
    )
    record_email_event(
        {
            "recruiter_name": "Bob",
            "recruiter_email": "bob@co.com",
            "role": "Java Developer",
            "candidate": "Ruthik PH",
            "email_sent_status": "sent",
            "timestamp": recent_ts,
            "subject": "Java C2C",
            "message_id": "<456@gmail.com>",
            "followup_count": "0",
            "replied": "0",
        },
        csv_path=hist_csv,
    )

    df = ensure_csv_schema(hist_csv, EMAIL_HISTORY_COLUMNS)
    eligible = find_eligible_followups(df, days_threshold=7)
    assert len(eligible) == 1
    assert eligible.iloc[0]["recruiter_email"] == "alice@co.com"

    oldest = get_oldest_unreplied_date(df)
    assert format_imap_since(oldest) == datetime.strptime(old_ts, "%Y-%m-%d %H:%M:%S").strftime("%d-%b-%Y")


def test_analytics_and_lock(tmp_path: Path) -> None:
    rec_csv = tmp_path / "recruiters.csv"
    hist_csv = tmp_path / "history.csv"
    ensure_csv_schema(rec_csv, RECRUITERS_COLUMNS)
    ensure_csv_schema(hist_csv, EMAIL_HISTORY_COLUMNS)

    stats = compute_pipeline_stats(rec_csv, hist_csv)
    out_html = tmp_path / "analytics_report.html"
    export_analytics_html(out_html, stats=stats)
    assert out_html.exists()
    assert "Recruitment &amp; C2C Outreach Analytics" in out_html.read_text(encoding="utf-8")

    lock_file = tmp_path / "word.lock"
    with acquire_word_com_lock(lock_file, timeout_seconds=1.0):
        assert lock_file.exists()
        with pytest.raises(WordCOMLockTimeout):
            with acquire_word_com_lock(lock_file, timeout_seconds=0.3, poll_interval=0.1):
                pass
    assert not lock_file.exists()
