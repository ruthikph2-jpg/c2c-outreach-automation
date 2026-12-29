"""Interactive CLI entry point and automated batch orchestrator for C2C Outreach Automation."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import IntPrompt, Prompt
from rich.table import Table

from analytics import compute_pipeline_stats, export_analytics_html, print_analytics_summary
from client_config import CANDIDATE_ROLES, CLIENTS
from db_manager import load_email_history, load_recruiters
from followup_sender import send_followups
from gmail_sender import send_outreach_for_candidate
from imap_reply_detector import check_replies
from linkedin_login import SESSION_FILE, is_session_valid, setup_linkedin_session
from linkedin_scraper import run_scraper_for_candidate

load_dotenv()
console = Console()


def validate_setup() -> None:
    """Validate .env, LinkedIn session, CSV schemas, and client resume files."""
    table = Table(title="Environment & Setup Validation", show_header=True, header_style="bold cyan")
    table.add_column("Check")
    table.add_column("Status")

    env_exists = Path(".env").exists()
    table.add_row(".env file", "[green]Present[/green]" if env_exists else "[yellow]Missing (copy .env.example)[/yellow]")
    table.add_row("LinkedIn session.json", "[green]Valid[/green]" if is_session_valid(SESSION_FILE) else "[yellow]Not initialized (run Option 2)[/yellow]")

    gmail_ok = bool(os.getenv("GMAIL_EMAIL", "").strip() and os.getenv("GMAIL_APP_PASSWORD", "").strip())
    table.add_row("Gmail SMTP/IMAP credentials", "[green]Configured[/green]" if gmail_ok else "[yellow]Not configured in .env[/yellow]")

    load_recruiters()
    load_email_history()
    table.add_row("CSV Databases", "[green]Schema OK (recruiters.csv, email_sent_history.csv)[/green]")

    for key, profile in CLIENTS.items():
        has_resume = any(Path(p).exists() for p in profile.get("resume_candidates", []))
        status = "[green]Resume found[/green]" if has_resume else "[yellow]No resume file in clients/[/yellow]"
        table.add_row(f"Client '{key}' ({profile['name']})", status)

    console.print(table)


def _select_candidate() -> str:
    keys = list(CLIENTS.keys())
    if len(keys) == 1:
        return keys[0]
    console.print("\n[bold]Available Candidates:[/bold]")
    for idx, key in enumerate(keys, start=1):
        role = CANDIDATE_ROLES.get(key, {}).get("primary_role", "")
        console.print(f"  {idx}. {key} — {CLIENTS[key]['name']} ({role})")
    choice = IntPrompt.ask("Select candidate number", default=1)
    return keys[max(0, min(choice - 1, len(keys) - 1))]


def inspect_pending_records(limit: int = 20) -> None:
    """Display pending recruiter records from recruiters.csv."""
    df = load_recruiters()
    pending = df[df["email_sent_status"].str.lower().str.strip() == "pending"]
    if pending.empty:
        console.print("[yellow]No pending recruiter records found.[/yellow]")
        return

    table = Table(title=f"Pending Recruiter Records ({len(pending)} total)", show_header=True)
    table.add_column("Recruiter")
    table.add_column("Email")
    table.add_column("Role")
    table.add_column("Scraped At")

    for _, row in pending.head(limit).iterrows():
        table.add_row(
            str(row["recruiter_name"])[:28],
            str(row["recruiter_email"]),
            str(row["role"]),
            str(row["timestamp"]),
        )
    console.print(table)


def run_batch_mode() -> None:
    """Option 8: Run Full Pipeline for ALL Candidates (Automated Batch Mode)."""
    mode_choice = Prompt.ask("Select sending mode", choices=["Test", "Live"], default="Test")
    test_mode = mode_choice == "Test"

    if not test_mode:
        confirm = Prompt.ask('Type "SEND" to confirm LIVE outreach emails to recruiters', default="")
        if confirm.strip() != "SEND":
            console.print("[yellow]Live outreach cancelled.[/yellow]")
            return

    daily_limit = IntPrompt.ask("Global daily email limit", default=20)
    if not is_session_valid(SESSION_FILE):
        console.print("[yellow]LinkedIn session missing. Launching login setup...[/yellow]")
        if not setup_linkedin_session(SESSION_FILE):
            return

    remaining = daily_limit
    for candidate_key in CLIENTS:
        if remaining <= 0:
            break
        console.rule(f"[bold cyan]Processing Candidate: {candidate_key}[/bold cyan]")
        try:
            run_scraper_for_candidate(candidate_key, headless=True)
            stats = send_outreach_for_candidate(
                candidate_key,
                test_mode=test_mode,
                daily_limit=remaining,
            )
            remaining -= stats.get("sent", 0)
        except Exception as exc:
            console.print(f"[red]Error processing {candidate_key}: {exc}[/red]")


def main() -> None:
    """Main interactive CLI loop."""
    while True:
        console.print(
            Panel.fit(
                "[bold cyan]Recruitment & C2C Outreach Automation System[/bold cyan]\n"
                "1. Validate Setup & Configuration\n"
                "2. Setup/Test LinkedIn Login Session (Option 2)\n"
                "3. Scrape LinkedIn C2C Posts (Single Candidate)\n"
                "4. Inspect Pending Recruiter Records\n"
                "5. Send Outreach Emails (Single Candidate)\n"
                "6. Send Threaded Follow-Ups\n"
                "7. Check Gmail Inbox for Recruiter Replies (IMAP Sync)\n"
                "8. Run Full Pipeline for ALL Candidates (Automated Batch Mode)\n"
                "9. View Analytics & Export HTML Dashboard\n"
                "0. Exit",
                border_style="cyan",
            )
        )
        choice = Prompt.ask("Select an option", default="0").strip()

        if choice == "1":
            validate_setup()
        elif choice == "2":
            setup_linkedin_session(SESSION_FILE)
        elif choice == "3":
            key = _select_candidate()
            run_scraper_for_candidate(key, headless=True)
        elif choice == "4":
            inspect_pending_records()
        elif choice == "5":
            key = _select_candidate()
            inspect_pending_records(limit=10)
            mode = Prompt.ask("Sending mode", choices=["Test", "Live"], default="Test")
            test_mode = mode == "Test"
            if not test_mode:
                confirm = Prompt.ask('Approve outreach by typing "SEND"', default="")
                if confirm.strip() != "SEND":
                    console.print("[yellow]Outreach aborted.[/yellow]")
                    continue
            limit = IntPrompt.ask("Max emails to send", default=15)
            send_outreach_for_candidate(key, test_mode=test_mode, daily_limit=limit)
        elif choice == "6":
            days = IntPrompt.ask("Follow up on emails older than (days)", default=7)
            mode = Prompt.ask("Sending mode", choices=["Test", "Live"], default="Test")
            send_followups(days_threshold=days, test_mode=(mode == "Test"))
        elif choice == "7":
            check_replies()
        elif choice == "8":
            run_batch_mode()
        elif choice == "9":
            stats = compute_pipeline_stats()
            print_analytics_summary(stats)
            export_analytics_html(stats=stats)
        elif choice == "0":
            console.print("[dim]Goodbye.[/dim]")
            break
        else:
            console.print("[red]Invalid option.[/red]")


if __name__ == "__main__":
    main()
