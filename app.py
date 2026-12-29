"""FastAPI web dashboard & API for live Render deployment (Demo + Live modes)."""

from __future__ import annotations

import html
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from analytics import compute_pipeline_stats, export_analytics_html
from client_config import CANDIDATE_ROLES, CLIENTS
from create_sample_resume import ensure_sample_resume
from db_manager import (
    EMAIL_HISTORY_CSV,
    RECRUITERS_CSV,
    append_recruiter_records,
    load_email_history,
    load_recruiters,
    record_email_event,
    save_email_history,
    save_recruiters,
)
from followup_sender import generate_value_proposition, send_followups
from gmail_sender import build_outreach_email_body, send_outreach_for_candidate
from imap_reply_detector import check_replies
from linkedin_login import SESSION_FILE, is_session_valid
from linkedin_scraper import extract_emails, matches_strict_filter, run_scraper_for_candidate
from resume_customizer import customize_resume

app = FastAPI(title="C2C Recruitment & Outreach Automation", version="1.1.0")

DEMO_RAW_POSTS = [
    {
        "recruiter_name": "Sarah Jenkins",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-java-c2c-1/",
        "text": (
            "Hiring Senior Java Developer (C2C Only)\n"
            "Location: Dallas, TX (Hybrid / Remote USA)\n"
            "Tech Stack: Java 17, Spring Boot, Microservices, Kafka, PostgreSQL, AWS.\n"
            "Send updated resume to sarah.jenkins@usstaffing-demo.com"
        ),
    },
    {
        "recruiter_name": "Michael Carter",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-java-c2c-2/",
        "text": (
            "Urgent Need: Java Backend Engineer - Corp to Corp\n"
            "Location: Austin, TX / EST Hours (US Citizens, GC, H1B)\n"
            "Looking for Spring Boot, REST API, Docker, Kubernetes, Redis.\n"
            "Email resumes: mcarter@cloudtalent-demo.io"
        ),
    },
    {
        "recruiter_name": "Rajesh Kumar",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-bench-spam/",
        "text": (
            "My Java Developer is on my bench and candidate available for C2C roles.\n"
            "Location: Dallas, TX. Reach out to benchsales@hotlist-demo.com"
        ),
    },
    {
        "recruiter_name": "Priya Sharma",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-non-usa/",
        "text": (
            "Hiring Java Developer in Pune, India (Immediate Joiner).\n"
            "Share CV at hr@india-demo.in"
        ),
    },
    {
        "recruiter_name": "David Miller",
        "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-qa-mismatch/",
        "text": (
            "Hiring QA Automation SDET in Chicago, IL (C2C).\n"
            "Selenium, TestNG, Java. Contact qa.jobs@testing-demo.com"
        ),
    },
]


@app.on_event("startup")
def _startup() -> None:
    ensure_sample_resume()
    first_boot = not RECRUITERS_CSV.exists() and not EMAIL_HISTORY_CSV.exists()
    load_recruiters()
    load_email_history()
    if first_boot:
        _seed_initial_demo_data()


def _seed_initial_demo_data() -> None:
    """Populate initial US C2C demo records on fresh container startup."""
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    append_recruiter_records(
        [
            {
                "recruiter_name": "Emily Clark",
                "recruiter_email": "emily.clark@apexstaffing-demo.com",
                "role": "Java Developer",
                "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-seed-1/",
                "job_description": "Hiring Java Developer (C2C) in Dallas, TX. Java 17, Spring Boot, Microservices, AWS.",
                "email_sent_status": "sent",
                "timestamp": now_iso,
            },
            {
                "recruiter_name": "Daniel Brooks",
                "recruiter_email": "dbrooks@veritas-c2c-demo.com",
                "role": "Java Developer",
                "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-seed-2/",
                "job_description": "Urgent Java Backend Engineer (C2C) in Chicago, IL. Spring Boot, PostgreSQL, Kafka, Docker.",
                "email_sent_status": "pending",
                "timestamp": now_iso,
            },
        ]
    )
    record_email_event(
        {
            "recruiter_name": "Emily Clark",
            "recruiter_email": "emily.clark@apexstaffing-demo.com",
            "role": "Java Developer",
            "post_url": "https://www.linkedin.com/feed/update/urn:li:activity:demo-seed-1/",
            "candidate": CLIENTS["java_candidate"]["name"],
            "email_sent_status": "sent",
            "timestamp": now_iso,
            "subject": "[DEMO] C2C Application: Java Developer (Java/Spring Boot) | Ruthik PH",
            "message_id": "<demo-seed-1@c2c-demo.local>",
            "followup_count": "0",
            "last_followup_at": "",
            "replied": "1",
        }
    )


def _redirect_notice(msg: str) -> RedirectResponse:
    return RedirectResponse(url=f"/?notice={quote(msg)}", status_code=303)


def _run_demo_scrape(candidate_key: str) -> str:
    role_cfg = CANDIDATE_ROLES.get(candidate_key, {"primary_role": "Java Developer"})
    target_role = role_cfg["primary_role"]
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    accepted: list[dict[str, str]] = []
    filtered_counts = {"bench_spam": 0, "non_usa": 0, "mismatched_role": 0}

    for post in DEMO_RAW_POSTS:
        emails = extract_emails(post["text"])
        if not emails:
            continue
        is_valid, reason = matches_strict_filter(post["text"], target_role)
        if not is_valid:
            filtered_counts[reason] = filtered_counts.get(reason, 0) + 1
            continue
        for email_addr in emails:
            accepted.append(
                {
                    "recruiter_name": post["recruiter_name"],
                    "recruiter_email": email_addr,
                    "role": target_role,
                    "post_url": post["post_url"],
                    "job_description": post["text"],
                    "email_sent_status": "pending",
                    "timestamp": now_iso,
                }
            )

    added = append_recruiter_records(accepted)
    return (
        f"Demo Scrape complete: added {added} valid US {target_role} C2C lead(s); "
        f"filtered out {filtered_counts['bench_spam']} bench spam, "
        f"{filtered_counts['non_usa']} non-USA, {filtered_counts['mismatched_role']} mismatched role."
    )


def _run_demo_outreach(candidate_key: str, daily_limit: int) -> str:
    profile = CLIENTS.get(candidate_key)
    if not profile:
        return f"Candidate '{candidate_key}' not found."

    rec_df = load_recruiters()
    pending_idx = rec_df[rec_df["email_sent_status"].str.lower().str.strip() == "pending"].index.tolist()
    if not pending_idx:
        return "No pending recruiters found. Run Step 1 (Scrape) first!"

    sent = 0
    last_subject = ""
    for idx in pending_idx[:daily_limit]:
        row = rec_df.loc[idx]
        rec_email = str(row["recruiter_email"]).strip()
        rec_name = str(row["recruiter_name"]).strip()
        role = str(row["role"]).strip()
        post_url = str(row["post_url"]).strip()
        jd = str(row["job_description"]).strip()

        subject, _ = build_outreach_email_body(rec_name, role, jd, profile, post_url)
        last_subject = f"[DEMO] {subject}"

        try:
            customize_resume(candidate_key, jd, profile)
        except Exception:
            pass

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec_df.at[idx, "email_sent_status"] = "sent"
        record_email_event(
            {
                "recruiter_name": rec_name,
                "recruiter_email": rec_email,
                "role": role,
                "post_url": post_url,
                "candidate": profile["name"],
                "email_sent_status": "sent",
                "timestamp": now_str,
                "subject": last_subject,
                "message_id": f"<demo-{int(datetime.now().timestamp())}-{sent}@c2c-demo.local>",
                "followup_count": "0",
                "last_followup_at": "",
                "replied": "0",
            }
        )
        sent += 1

    save_recruiters(rec_df)
    return f"Demo Outreach complete: generated tailored resumes & logged {sent} email(s) (e.g. {last_subject})."


def _run_demo_followups() -> str:
    hist_df = load_email_history()
    eligible_idx = hist_df[
        (hist_df["email_sent_status"].str.lower().str.strip() == "sent")
        & (hist_df["followup_count"].astype(str).str.strip() == "0")
        & (hist_df["replied"].astype(str).str.strip() == "0")
    ].index.tolist()
    if not eligible_idx:
        return "No unanswered outreach records ready for follow-up. Run Step 2 (Outreach) first!"

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for idx in eligible_idx:
        row = hist_df.loc[idx]
        generate_value_proposition(str(row["candidate"]), str(row["role"]), "")
        hist_df.at[idx, "followup_count"] = "1"
        hist_df.at[idx, "last_followup_at"] = now_str
    save_email_history(hist_df)
    return f"Demo Follow-Ups complete: threaded In-Reply-To follow-up logged for {len(eligible_idx)} recruiter(s)."


def _run_demo_replies() -> str:
    hist_df = load_email_history()
    unreplied_idx = hist_df[
        (hist_df["email_sent_status"].str.lower().str.strip() == "sent")
        & (hist_df["replied"].astype(str).str.strip() != "1")
    ].index.tolist()
    if not unreplied_idx:
        return "No unreplied outreach records to mark. Run Step 2 (Outreach) first!"

    first_idx = unreplied_idx[0]
    hist_df.at[first_idx, "replied"] = "1"
    rec_email = str(hist_df.at[first_idx, "recruiter_email"])
    save_email_history(hist_df)
    return f"Demo IMAP Sync complete: detected reply from {rec_email} and marked replied=1."


@app.get("/health")
def health() -> dict[str, Any]:
    """Render health check endpoint."""
    return {
        "status": "ok",
        "linkedin_session": is_session_valid(SESSION_FILE),
        "gmail_configured": bool(os.getenv("GMAIL_EMAIL") and os.getenv("GMAIL_APP_PASSWORD")),
        "resume_ready": any(
            Path(p).exists()
            for c in CLIENTS.values()
            for p in c.get("resume_candidates", [])
        ),
    }


@app.get("/api/stats")
def api_stats() -> JSONResponse:
    """Return JSON pipeline statistics."""
    return JSONResponse(compute_pipeline_stats())


@app.get("/analytics.html", response_class=HTMLResponse)
def view_analytics_report() -> str:
    """Generate and serve the standalone dark-themed analytics dashboard."""
    out_path = export_analytics_html(Path("analytics_report.html"))
    return out_path.read_text(encoding="utf-8")


@app.post("/action/scrape")
def action_scrape(
    candidate_key: str = Form("java_candidate"),
    mode: str = Form("Demo"),
) -> RedirectResponse:
    try:
        if mode == "Demo":
            return _redirect_notice(_run_demo_scrape(candidate_key))
        added = run_scraper_for_candidate(candidate_key, headless=True)
        return _redirect_notice(f"Live Scrape complete: added {added} new recruiter(s).")
    except Exception as exc:
        return _redirect_notice(f"Scrape error: {exc}")


@app.post("/action/outreach")
def action_outreach(
    candidate_key: str = Form("java_candidate"),
    mode: str = Form("Demo"),
    daily_limit: int = Form(10),
) -> RedirectResponse:
    try:
        if mode == "Demo":
            return _redirect_notice(_run_demo_outreach(candidate_key, daily_limit))
        stats = send_outreach_for_candidate(
            candidate_key,
            test_mode=(mode != "Live"),
            daily_limit=daily_limit,
        )
        return _redirect_notice(
            f"Outreach ({mode}): sent={stats['sent']}, skipped={stats['skipped_duplicate']}, failed={stats['failed']}"
        )
    except Exception as exc:
        return _redirect_notice(f"Outreach error: {exc}")


@app.post("/action/followups")
def action_followups(mode: str = Form("Demo"), days: int = Form(7)) -> RedirectResponse:
    try:
        if mode == "Demo":
            return _redirect_notice(_run_demo_followups())
        count = send_followups(days_threshold=days, test_mode=(mode != "Live"))
        return _redirect_notice(f"Follow-ups ({mode}): processed {count} email(s).")
    except Exception as exc:
        return _redirect_notice(f"Follow-up error: {exc}")


@app.post("/action/replies")
def action_replies(mode: str = Form("Demo")) -> RedirectResponse:
    try:
        if mode == "Demo":
            return _redirect_notice(_run_demo_replies())
        count = check_replies()
        return _redirect_notice(f"Live IMAP sync complete: {count} reply(s) marked.")
    except Exception as exc:
        return _redirect_notice(f"IMAP sync error: {exc}")


@app.post("/action/reset")
def action_reset() -> RedirectResponse:
    """Clear local CSV tables to reset the demo state."""
    for path in (RECRUITERS_CSV, EMAIL_HISTORY_CSV):
        if path.exists():
            path.unlink()
    load_recruiters()
    load_email_history()
    return _redirect_notice("Demo data reset cleanly.")


@app.post("/action/config")
async def action_config(
    gmail_email: str = Form(""),
    gmail_app_password: str = Form(""),
    gemini_api_key: str = Form(""),
    openrouter_api_key: str = Form(""),
    groq_api_key: str = Form(""),
    session_file: UploadFile | None = File(None),
    resume_file: UploadFile | None = File(None),
) -> RedirectResponse:
    """Save runtime credentials, LinkedIn session.json, or resume template from the UI."""
    updated: list[str] = []
    env_updates = {
        "GMAIL_EMAIL": gmail_email.strip(),
        "GMAIL_APP_PASSWORD": gmail_app_password.strip(),
        "GEMINI_API_KEY": gemini_api_key.strip(),
        "OPENROUTER_API_KEY": openrouter_api_key.strip(),
        "GROQ_API_KEY": groq_api_key.strip(),
    }
    for k, v in env_updates.items():
        if v:
            os.environ[k] = v
            updated.append(k)

    if session_file and session_file.filename:
        raw_bytes = await session_file.read()
        try:
            json.loads(raw_bytes.decode("utf-8"))
            SESSION_FILE.write_bytes(raw_bytes)
            updated.append("session.json")
        except Exception as exc:
            return _redirect_notice(f"Invalid session.json upload: {exc}")

    if resume_file and resume_file.filename:
        ext = Path(resume_file.filename).suffix.lower()
        if ext not in (".docx", ".pdf"):
            return _redirect_notice("Resume upload must be .docx or .pdf")
        target = Path("clients") / f"java_developer_resume{ext}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(await resume_file.read())
        updated.append(target.name)

    if not updated:
        return _redirect_notice("No new configuration values or files provided.")
    return _redirect_notice("Updated runtime config: " + ", ".join(updated))


@app.get("/", response_class=HTMLResponse)
def dashboard(notice: str = "") -> str:
    """Render live dark-themed web dashboard."""
    stats = compute_pipeline_stats()
    rec_df = load_recruiters()
    hist_df = load_email_history()

    session_ok = is_session_valid(SESSION_FILE)
    gmail_ok = bool(os.getenv("GMAIL_EMAIL") and os.getenv("GMAIL_APP_PASSWORD"))
    ai_ok = any(
        os.getenv(k, "").strip() and "Your" not in os.getenv(k, "")
        for k in ("GEMINI_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY")
    )
    resume_ok = any(
        Path(p).exists()
        for c in CLIENTS.values()
        for p in c.get("resume_candidates", [])
    )

    candidate_options = "".join(
        f'<option value="{html.escape(k)}">{html.escape(v["name"])} ({html.escape(k)})</option>'
        for k, v in CLIENTS.items()
    )

    pending_rows = ""
    if not rec_df.empty:
        pending = rec_df[rec_df["email_sent_status"].str.lower().str.strip() == "pending"].tail(12)
        pending_rows = "".join(
            f"<tr><td>{html.escape(str(r['recruiter_name']))}</td>"
            f"<td>{html.escape(str(r['recruiter_email']))}</td>"
            f"<td>{html.escape(str(r['role']))}</td>"
            f"<td>{html.escape(str(r['timestamp']))}</td></tr>"
            for _, r in pending.iterrows()
        )
    if not pending_rows:
        pending_rows = '<tr><td colspan="4" class="muted">No pending recruiters yet. Click "Run Scraper" in Step 1.</td></tr>'

    history_rows = ""
    if not hist_df.empty:
        for _, r in hist_df.tail(12).iloc[::-1].iterrows():
            status_txt = "Replied" if str(r["replied"]) == "1" else ("Follow-Up Sent" if str(r["followup_count"]) != "0" else "Sent")
            history_rows += (
                f"<tr><td>{html.escape(str(r['timestamp']))}</td>"
                f"<td>{html.escape(str(r['recruiter_email']))}</td>"
                f"<td>{html.escape(str(r['subject']))}</td>"
                f"<td>{status_txt}</td></tr>"
            )
    if not history_rows:
        history_rows = '<tr><td colspan="4" class="muted">No outreach emails sent yet. Run Step 1 then Step 2.</td></tr>'

    notice_html = f'<div class="notice">{html.escape(notice)}</div>' if notice else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>API C2C Outreach Automation — Live Dashboard</title>
  <style>
    :root {{ --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#f3f4f6; --muted:#9ca3af; --accent:#38bdf8; --good:#34d399; --warn:#fbbf24; }}
    body {{ margin:0; padding:28px; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; background:var(--bg); color:var(--text); }}
    .wrap {{ max-width:1140px; margin:0 auto; }}
    .topbar {{ display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px; margin-bottom:14px; }}
    h1 {{ margin:0 0 6px; font-size:26px; }}
    .sub {{ color:var(--muted); font-size:14px; }}
    .top-links {{ display:flex; gap:10px; align-items:center; }}
    .btn-link {{ padding:8px 14px; border-radius:8px; background:#1e293b; color:var(--text); text-decoration:none; font-size:13px; border:1px solid var(--border); }}
    .btn-link:hover {{ background:#334155; }}
    .badges {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:18px; }}
    .badge {{ padding:6px 12px; border-radius:999px; font-size:12px; border:1px solid var(--border); background:var(--card); }}
    .ok {{ color:var(--good); }} .warn {{ color:var(--warn); }}
    .notice {{ background:#172554; border:1px solid #1d4ed8; padding:12px 16px; border-radius:10px; margin-bottom:20px; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(165px,1fr)); gap:14px; margin-bottom:24px; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
    .label {{ font-size:11px; text-transform:uppercase; color:var(--muted); letter-spacing:.06em; }}
    .val {{ font-size:26px; font-weight:700; margin-top:6px; color:var(--accent); }}
    .actions {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; margin-bottom:26px; }}
    form.panel {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; display:flex; flex-direction:column; gap:10px; }}
    select, input, button {{ padding:9px 11px; border-radius:8px; border:1px solid var(--border); background:#0f172a; color:var(--text); font-size:13px; }}
    button {{ background:#0284c7; border:none; font-weight:600; cursor:pointer; }}
    button:hover {{ background:#0369a1; }}
    button.secondary {{ background:#334155; }}
    details {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:14px 18px; margin-bottom:24px; }}
    summary {{ cursor:pointer; font-weight:600; }}
    .cfg-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:12px; margin-top:14px; }}
    table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border); border-radius:12px; overflow:hidden; margin-bottom:24px; }}
    th, td {{ padding:11px 14px; text-align:left; border-bottom:1px solid var(--border); font-size:13px; }}
    th {{ background:#161f31; color:var(--muted); }}
    .muted {{ color:var(--muted); text-align:center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div>
        <h1>API C2C Recruitment &amp; Outreach Automation</h1>
        <div class="sub">LinkedIn 24h US C2C Scraper • AI Resume Customizer • Gmail SMTP/IMAP Pipeline</div>
      </div>
      <div class="top-links">
        <a class="btn-link" href="/analytics.html" target="_blank">Open Analytics Report</a>
        <a class="btn-link" href="/api/stats" target="_blank">JSON API</a>
        <form method="post" action="/action/reset" style="margin:0;">
          <button type="submit" class="secondary">Reset Demo Data</button>
        </form>
      </div>
    </div>

    <div class="badges">
      <div class="badge">Sample Resume: <span class="{'ok' if resume_ok else 'warn'}">{'Ready' if resume_ok else 'Missing'}</span></div>
      <div class="badge">Demo Pipeline: <span class="ok">Ready (Click Steps 1–4 below)</span></div>
      <div class="badge">Live LinkedIn Session: <span class="{'ok' if session_ok else 'warn'}">{'Connected' if session_ok else 'Not Uploaded'}</span></div>
      <div class="badge">Live Gmail SMTP/IMAP: <span class="{'ok' if gmail_ok else 'warn'}">{'Configured' if gmail_ok else 'Not Set'}</span></div>
      <div class="badge">AI Resume Key: <span class="{'ok' if ai_ok else 'warn'}">{'Configured' if ai_ok else 'Fallback Mode'}</span></div>
    </div>

    {notice_html}

    <div class="grid">
      <div class="card"><div class="label">Scraped Posts</div><div class="val">{stats['total_scraped']}</div></div>
      <div class="card"><div class="label">Pending Queue</div><div class="val">{stats['pending_count']}</div></div>
      <div class="card"><div class="label">Emails Sent</div><div class="val">{stats['total_sent']}</div></div>
      <div class="card"><div class="label">Follow-Ups</div><div class="val">{stats['followups_sent']}</div></div>
      <div class="card"><div class="label">Replies</div><div class="val">{stats['replies_received']}</div></div>
      <div class="card"><div class="label">Reply Rate</div><div class="val">{stats['reply_rate']}%</div></div>
    </div>

    <div class="actions">
      <form class="panel" method="post" action="/action/scrape">
        <strong>1. Scrape LinkedIn (24h US C2C)</strong>
        <select name="candidate_key">{candidate_options}</select>
        <select name="mode"><option value="Demo">Demo Mode (Sample US C2C Posts)</option><option value="Live">Live Mode (Playwright)</option></select>
        <button type="submit">Run Scraper</button>
      </form>
      <form class="panel" method="post" action="/action/outreach">
        <strong>2. Send Outreach Emails</strong>
        <select name="candidate_key">{candidate_options}</select>
        <select name="mode"><option value="Demo">Demo Mode (Simulate &amp; Log)</option><option value="Test">Test Mode (Dry Run)</option><option value="Live">Live Mode (Gmail SMTP)</option></select>
        <input type="number" name="daily_limit" value="10" min="1" max="50" />
        <button type="submit">Dispatch Outreach</button>
      </form>
      <form class="panel" method="post" action="/action/followups">
        <strong>3. Threaded Follow-Ups</strong>
        <select name="mode"><option value="Demo">Demo Mode (Immediate)</option><option value="Test">Test Mode (Dry Run)</option><option value="Live">Live Mode (Gmail SMTP)</option></select>
        <input type="number" name="days" value="7" min="1" max="30" />
        <button type="submit">Run Follow-Ups</button>
      </form>
      <form class="panel" method="post" action="/action/replies">
        <strong>4. Sync Gmail Replies (IMAP)</strong>
        <select name="mode"><option value="Demo">Demo Mode (Simulate Reply)</option><option value="Live">Live Mode (Gmail IMAP)</option></select>
        <div class="sub" style="margin:0;">Detects recruiter replies &amp; updates rate</div>
        <button type="submit">Check Replies</button>
      </form>
    </div>

    <details>
      <summary>Live Credentials &amp; Session Setup (Optional — for Live LinkedIn/Gmail Execution)</summary>
      <form method="post" action="/action/config" enctype="multipart/form-data">
        <div class="cfg-grid">
          <input type="email" name="gmail_email" placeholder="Gmail Address (SMTP/IMAP)" />
          <input type="password" name="gmail_app_password" placeholder="Gmail App Password (16 chars)" />
          <input type="password" name="gemini_api_key" placeholder="Gemini API Key" />
          <input type="password" name="openrouter_api_key" placeholder="OpenRouter API Key" />
          <input type="password" name="groq_api_key" placeholder="Groq API Key" />
          <div><div class="sub" style="margin-bottom:4px;">LinkedIn session.json:</div><input type="file" name="session_file" accept=".json" /></div>
          <div><div class="sub" style="margin-bottom:4px;">Candidate Resume (.docx/.pdf):</div><input type="file" name="resume_file" accept=".docx,.pdf" /></div>
        </div>
        <div style="margin-top:12px;"><button type="submit">Save Live Config</button></div>
      </form>
    </details>

    <h2>Pending Recruiters</h2>
    <table><thead><tr><th>Recruiter</th><th>Email</th><th>Role</th><th>Scraped</th></tr></thead><tbody>{pending_rows}</tbody></table>
    <h2>Recent Outreach History</h2>
    <table><thead><tr><th>Timestamp</th><th>Recruiter Email</th><th>Subject</th><th>Status</th></tr></thead><tbody>{history_rows}</tbody></table>
  </div>
</body>
</html>"""
