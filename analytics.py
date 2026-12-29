"""Pipeline statistics and dark-themed HTML analytics report generator."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from db_manager import load_email_history, load_recruiters

console = Console()


def compute_pipeline_stats(
    recruiters_csv: Path | None = None,
    history_csv: Path | None = None,
) -> dict[str, Any]:
    """Compute summary and per-candidate metrics from CSV databases."""
    rec_df = load_recruiters(recruiters_csv) if recruiters_csv else load_recruiters()
    hist_df = load_email_history(history_csv) if history_csv else load_email_history()

    rec_status = rec_df["email_sent_status"].str.lower().str.strip() if not rec_df.empty else rec_df.get("email_sent_status", [])
    total_scraped = len(rec_df)
    pending_count = int((rec_status == "pending").sum()) if total_scraped else 0
    mismatched_count = int((rec_status == "mismatched_role").sum()) if total_scraped else 0

    sent_df = hist_df[hist_df["email_sent_status"].str.lower().str.strip() == "sent"] if not hist_df.empty else hist_df
    total_sent = len(sent_df)
    followups_sent = int((sent_df["followup_count"].astype(str).str.strip() != "0").sum()) if total_sent else 0
    replies_received = int((sent_df["replied"].astype(str).str.strip() == "1").sum()) if total_sent else 0
    reply_rate = round((replies_received / total_sent) * 100, 1) if total_sent else 0.0

    by_candidate: list[dict[str, Any]] = []
    if total_sent:
        for cand, grp in sent_df.groupby("candidate"):
            c_sent = len(grp)
            c_rep = int((grp["replied"].astype(str).str.strip() == "1").sum())
            c_fu = int((grp["followup_count"].astype(str).str.strip() != "0").sum())
            by_candidate.append(
                {
                    "candidate": str(cand),
                    "sent": c_sent,
                    "followups": c_fu,
                    "replies": c_rep,
                    "reply_rate": round((c_rep / c_sent) * 100, 1) if c_sent else 0.0,
                }
            )

    recent_rows = sent_df.tail(15).to_dict(orient="records") if total_sent else []

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_scraped": total_scraped,
        "pending_count": pending_count,
        "mismatched_count": mismatched_count,
        "total_sent": total_sent,
        "followups_sent": followups_sent,
        "replies_received": replies_received,
        "reply_rate": reply_rate,
        "by_candidate": by_candidate,
        "recent_rows": recent_rows,
    }


def print_analytics_summary(stats: dict[str, Any]) -> None:
    """Print pipeline analytics to the terminal using Rich."""
    table = Table(title="C2C Outreach Pipeline Analytics", show_header=True, header_style="bold cyan")
    table.add_column("Metric", style="white")
    table.add_column("Value", justify="right", style="green")

    table.add_row("Total Scraped Posts", str(stats["total_scraped"]))
    table.add_row("Pending Outreach", str(stats["pending_count"]))
    table.add_row("Mismatched Roles Filtered", str(stats["mismatched_count"]))
    table.add_row("Total Emails Sent", str(stats["total_sent"]))
    table.add_row("Follow-Ups Sent", str(stats["followups_sent"]))
    table.add_row("Replies Received", str(stats["replies_received"]))
    table.add_row("Reply Rate (%)", f"{stats['reply_rate']}%")
    console.print(table)


def export_analytics_html(
    output_path: Path = Path("analytics_report.html"),
    stats: dict[str, Any] | None = None,
) -> Path:
    """Render and save a dark-themed HTML analytics dashboard."""
    data = stats or compute_pipeline_stats()

    candidate_rows_html = "".join(
        f"<tr><td>{html.escape(c['candidate'])}</td>"
        f"<td>{c['sent']}</td>"
        f"<td>{c['followups']}</td>"
        f"<td>{c['replies']}</td>"
        f"<td>{c['reply_rate']}%</td></tr>"
        for c in data["by_candidate"]
    ) or '<tr><td colspan="5" class="muted">No outreach records yet.</td></tr>'

    recent_rows_html = "".join(
        f"<tr><td>{html.escape(str(r.get('timestamp', '')))}</td>"
        f"<td>{html.escape(str(r.get('candidate', '')))}</td>"
        f"<td>{html.escape(str(r.get('recruiter_email', '')))}</td>"
        f"<td>{html.escape(str(r.get('role', '')))}</td>"
        f"<td>{'Replied' if str(r.get('replied', '0')) == '1' else 'Sent'}</td></tr>"
        for r in reversed(data["recent_rows"])
    ) or '<tr><td colspan="5" class="muted">No recent outreach activity.</td></tr>'

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>C2C Outreach Analytics Dashboard</title>
  <style>
    :root {{
      --bg: #0b1120;
      --card: #111827;
      --border: #1f2937;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --good: #34d399;
    }}
    body {{
      margin: 0; padding: 32px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg); color: var(--text);
    }}
    .container {{ max-width: 1100px; margin: 0 auto; }}
    h1 {{ margin: 0 0 6px; font-size: 26px; }}
    .sub {{ color: var(--muted); font-size: 14px; margin-bottom: 24px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin-bottom: 28px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; }}
    .label {{ font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
    .value {{ font-size: 28px; font-weight: 700; margin-top: 8px; color: var(--accent); }}
    .value.good {{ color: var(--good); }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; margin-bottom: 28px; }}
    th, td {{ padding: 12px 14px; text-align: left; border-bottom: 1px solid var(--border); font-size: 14px; }}
    th {{ background: #161f31; color: var(--muted); font-weight: 600; }}
    .muted {{ color: var(--muted); text-align: center; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>Recruitment &amp; C2C Outreach Analytics</h1>
    <div class="sub">Generated at {html.escape(data['generated_at'])}</div>
    <div class="grid">
      <div class="card"><div class="label">Scraped Posts</div><div class="value">{data['total_scraped']}</div></div>
      <div class="card"><div class="label">Pending Queue</div><div class="value">{data['pending_count']}</div></div>
      <div class="card"><div class="label">Emails Sent</div><div class="value">{data['total_sent']}</div></div>
      <div class="card"><div class="label">Follow-Ups</div><div class="value">{data['followups_sent']}</div></div>
      <div class="card"><div class="label">Replies</div><div class="value good">{data['replies_received']}</div></div>
      <div class="card"><div class="label">Reply Rate</div><div class="value good">{data['reply_rate']}%</div></div>
    </div>
    <h2>Candidate Breakdown</h2>
    <table>
      <thead><tr><th>Candidate</th><th>Sent</th><th>Follow-Ups</th><th>Replies</th><th>Reply Rate</th></tr></thead>
      <tbody>{candidate_rows_html}</tbody>
    </table>
    <h2>Recent Outreach Activity</h2>
    <table>
      <thead><tr><th>Timestamp</th><th>Candidate</th><th>Recruiter Email</th><th>Role</th><th>Status</th></tr></thead>
      <tbody>{recent_rows_html}</tbody>
    </table>
  </div>
</body>
</html>
"""
    output_path.write_text(page_html, encoding="utf-8")
    console.print(f"[green]Analytics dashboard exported to {output_path}[/green]")
    return output_path
