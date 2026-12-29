"""FastAPI web dashboard & API for live Render deployment."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from analytics import compute_pipeline_stats
from client_config import CLIENTS
from db_manager import load_email_history, load_recruiters
from followup_sender import send_followups
from gmail_sender import send_outreach_for_candidate
from imap_reply_detector import check_replies
from linkedin_login import SESSION_FILE, is_session_valid
from linkedin_scraper import run_scraper_for_candidate

app = FastAPI(title="C2C Recruitment & Outreach Automation", version="1.0.0")


@app.get("/health")
def health() -> dict[str, Any]:
    """Render health check endpoint."""
    return {
        "status": "ok",
        "linkedin_session": is_session_valid(SESSION_FILE),
        "gmail_configured": bool(os.getenv("GMAIL_EMAIL") and os.getenv("GMAIL_APP_PASSWORD")),
    }


@app.get("/api/stats")
def api_stats() -> JSONResponse:
    """Return JSON pipeline statistics."""
    return JSONResponse(compute_pipeline_stats())


@app.post("/action/scrape")
def action_scrape(candidate_key: str = Form("java_candidate")) -> RedirectResponse:
    try:
        added = run_scraper_for_candidate(candidate_key, headless=True)
        msg = f"Scraped and added {added} new recruiter(s)."
    except Exception as exc:
        msg = f"Scrape error: {exc}"
    return RedirectResponse(url=f"/?notice={html.escape(msg)}", status_code=303)


@app.post("/action/outreach")
def action_outreach(
    candidate_key: str = Form("java_candidate"),
    mode: str = Form("Test"),
    daily_limit: int = Form(10),
) -> RedirectResponse:
    try:
        stats = send_outreach_for_candidate(
            candidate_key,
            test_mode=(mode != "Live"),
            daily_limit=daily_limit,
        )
        msg = f"Outreach ({mode}): sent={stats['sent']}, skipped={stats['skipped_duplicate']}, failed={stats['failed']}"
    except Exception as exc:
        msg = f"Outreach error: {exc}"
    return RedirectResponse(url=f"/?notice={html.escape(msg)}", status_code=303)


@app.post("/action/followups")
def action_followups(mode: str = Form("Test"), days: int = Form(7)) -> RedirectResponse:
    try:
        count = send_followups(days_threshold=days, test_mode=(mode != "Live"))
        msg = f"Follow-ups ({mode}): processed {count} email(s)."
    except Exception as exc:
        msg = f"Follow-up error: {exc}"
    return RedirectResponse(url=f"/?notice={html.escape(msg)}", status_code=303)


@app.post("/action/replies")
def action_replies() -> RedirectResponse:
    try:
        count = check_replies()
        msg = f"IMAP sync complete: {count} reply(s) marked."
    except Exception as exc:
        msg = f"IMAP sync error: {exc}"
    return RedirectResponse(url=f"/?notice={html.escape(msg)}", status_code=303)


@app.get("/", response_class=HTMLResponse)
def dashboard(notice: str = "") -> str:
    """Render live dark-themed web dashboard."""
    stats = compute_pipeline_stats()
    rec_df = load_recruiters()
    hist_df = load_email_history()

    session_ok = is_session_valid(SESSION_FILE)
    gmail_ok = bool(os.getenv("GMAIL_EMAIL") and os.getenv("GMAIL_APP_PASSWORD"))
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
        pending_rows = '<tr><td colspan="4" class="muted">No pending recruiters yet. Run Scrape or upload recruiters.csv.</td></tr>'

    history_rows = ""
    if not hist_df.empty:
        for _, r in hist_df.tail(12).iloc[::-1].iterrows():
            history_rows += (
                f"<tr><td>{html.escape(str(r['timestamp']))}</td>"
                f"<td>{html.escape(str(r['recruiter_email']))}</td>"
                f"<td>{html.escape(str(r['role']))}</td>"
                f"<td>{'Replied' if str(r['replied']) == '1' else 'Sent'}</td></tr>"
            )
    if not history_rows:
        history_rows = '<tr><td colspan="4" class="muted">No outreach emails sent yet.</td></tr>'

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
    .wrap {{ max-width:1120px; margin:0 auto; }}
    h1 {{ margin:0 0 6px; font-size:26px; }}
    .sub {{ color:var(--muted); font-size:14px; margin-bottom:20px; }}
    .badges {{ display:flex; gap:10px; flex-wrap:wrap; margin-bottom:20px; }}
    .badge {{ padding:6px 12px; border-radius:999px; font-size:12px; border:1px solid var(--border); background:var(--card); }}
    .ok {{ color:var(--good); }} .warn {{ color:var(--warn); }}
    .notice {{ background:#172554; border:1px solid #1d4ed8; padding:12px 16px; border-radius:10px; margin-bottom:20px; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(165px,1fr)); gap:14px; margin-bottom:24px; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
    .label {{ font-size:11px; text-transform:uppercase; color:var(--muted); letter-spacing:.06em; }}
    .val {{ font-size:26px; font-weight:700; margin-top:6px; color:var(--accent); }}
    .actions {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:14px; margin-bottom:26px; }}
    form {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; display:flex; flex-direction:column; gap:10px; }}
    select, input, button {{ padding:9px 11px; border-radius:8px; border:1px solid var(--border); background:#0f172a; color:var(--text); font-size:13px; }}
    button {{ background:#0284c7; border:none; font-weight:600; cursor:pointer; }}
    button:hover {{ background:#0369a1; }}
    table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--border); border-radius:12px; overflow:hidden; margin-bottom:24px; }}
    th, td {{ padding:11px 14px; text-align:left; border-bottom:1px solid var(--border); font-size:13px; }}
    th {{ background:#161f31; color:var(--muted); }}
    .muted {{ color:var(--muted); text-align:center; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>API C2C Recruitment &amp; Outreach Automation</h1>
    <div class="sub">LinkedIn 24h US C2C Scraper • AI Resume Customizer • Gmail SMTP/IMAP Pipeline</div>
    <div class="badges">
      <div class="badge">LinkedIn Session: <span class="{'ok' if session_ok else 'warn'}">{'Connected' if session_ok else 'Not Uploaded'}</span></div>
      <div class="badge">Gmail SMTP/IMAP: <span class="{'ok' if gmail_ok else 'warn'}">{'Configured' if gmail_ok else 'Missing .env'}</span></div>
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
      <form method="post" action="/action/scrape">
        <strong>1. Scrape LinkedIn (24h US C2C)</strong>
        <select name="candidate_key">{candidate_options}</select>
        <button type="submit">Run Scraper</button>
      </form>
      <form method="post" action="/action/outreach">
        <strong>2. Send Outreach Emails</strong>
        <select name="candidate_key">{candidate_options}</select>
        <select name="mode"><option value="Test">Test Mode</option><option value="Live">Live Mode</option></select>
        <input type="number" name="daily_limit" value="10" min="1" max="50" />
        <button type="submit">Dispatch Outreach</button>
      </form>
      <form method="post" action="/action/followups">
        <strong>3. Threaded Follow-Ups</strong>
        <select name="mode"><option value="Test">Test Mode</option><option value="Live">Live Mode</option></select>
        <input type="number" name="days" value="7" min="1" max="30" />
        <button type="submit">Run Follow-Ups</button>
      </form>
      <form method="post" action="/action/replies">
        <strong>4. Sync Gmail Replies (IMAP)</strong>
        <div class="sub" style="margin:0;">Checks INBOX for recruiter replies</div>
        <button type="submit">Check Replies</button>
      </form>
    </div>
    <h2>Pending Recruiters</h2>
    <table><thead><tr><th>Recruiter</th><th>Email</th><th>Role</th><th>Scraped</th></tr></thead><tbody>{pending_rows}</tbody></table>
    <h2>Recent Outreach History</h2>
    <table><thead><tr><th>Timestamp</th><th>Recruiter Email</th><th>Role</th><th>Status</th></tr></thead><tbody>{history_rows}</tbody></table>
  </div>
</body>
</html>"""
