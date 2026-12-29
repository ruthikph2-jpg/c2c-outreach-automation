"""Automated headful LinkedIn login to establish and persist session.json."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright
from rich.console import Console

console = Console()
SESSION_FILE = Path("session.json")
LINKEDIN_LOGIN_URL = "https://www.linkedin.com/login"
LINKEDIN_FEED_URL = "https://www.linkedin.com/feed/"


def is_session_valid(session_path: Path = SESSION_FILE) -> bool:
    """Return True if session.json exists and contains LinkedIn cookies."""
    if not session_path.exists() or session_path.stat().st_size == 0:
        return False
    try:
        data = json.loads(session_path.read_text(encoding="utf-8"))
        cookies = data.get("cookies", [])
        return any("li_at" == c.get("name") for c in cookies)
    except (json.JSONDecodeError, OSError):
        return False


def setup_linkedin_session(
    session_path: Path = SESSION_FILE,
    timeout_ms: int = 180_000,
) -> bool:
    """Open a headful browser for LinkedIn login and save cookies to session.json.

    If LINKEDIN_EMAIL and LINKEDIN_PASSWORD are set in .env, they are pre-filled.
    Any 2FA or security prompt is completed manually by the user in the browser.
    """
    load_dotenv()
    email = os.getenv("LINKEDIN_EMAIL", "").strip()
    password = os.getenv("LINKEDIN_PASSWORD", "").strip()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        console.print("[cyan]Opening LinkedIn login page in headful browser...[/cyan]")
        page.goto(LINKEDIN_LOGIN_URL, wait_until="domcontentloaded")

        if email and "example.com" not in email:
            try:
                page.fill("#username", email)
            except PlaywrightTimeoutError:
                pass
        if password and "your_linkedin_password" not in password:
            try:
                page.fill("#password", password)
            except PlaywrightTimeoutError:
                pass

        if email and password and "example.com" not in email and "your_linkedin_password" not in password:
            try:
                page.click("button[type='submit']")
            except PlaywrightTimeoutError:
                pass

        console.print(
            "[yellow]Complete login (and any 2FA/security check if prompted) in the browser window. "
            "Waiting for LinkedIn home feed...[/yellow]"
        )

        try:
            # Wait for global navigation bar on authenticated LinkedIn pages
            page.wait_for_selector("nav.global-nav, #global-nav", timeout=timeout_ms)
            context.storage_state(path=str(session_path))
            console.print(f"[green]LinkedIn session saved to {session_path}[/green]")
            return True
        except PlaywrightTimeoutError:
            console.print("[red]Timed out waiting for LinkedIn home feed. Session not saved.[/red]")
            return False
        finally:
            browser.close()


if __name__ == "__main__":
    setup_linkedin_session()
