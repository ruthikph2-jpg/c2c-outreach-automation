"""Playwright LinkedIn scraper for US C2C hiring posts in the last 24 hours."""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse, urlunparse

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright
from rich.console import Console

from client_config import (
    BENCH_EXCLUSION_PHRASES,
    CANDIDATE_ROLES,
    DEFAULT_EXCLUSION_KEYWORDS,
    DOMAIN_MISMATCH_MAP,
    NON_USA_INDICATORS,
    US_LOCATION_TERMS,
    USA_GEO_URN,
)
from db_manager import append_recruiter_records
from linkedin_login import SESSION_FILE, is_session_valid

console = Console()

EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
US_STATE_CODE_REGEX = re.compile(
    r"(?:,\s*|\b)(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b"
)


def build_search_query(role: str, exclusion_keywords: list[str] | None = None) -> str:
    """Build LinkedIn search query with C2C and exclusion operators."""
    exclusions = exclusion_keywords if exclusion_keywords is not None else DEFAULT_EXCLUSION_KEYWORDS
    parts = [f"{role.strip()} C2C"]
    seen: set[str] = set()
    for kw in exclusions:
        cleaned = kw.strip()
        if not cleaned or cleaned.lower() in seen:
            continue
        seen.add(cleaned.lower())
        if " " in cleaned:
            parts.append(f'-"{cleaned}"')
        else:
            parts.append(f"-{cleaned}")
    return " ".join(parts)


def build_search_url(query: str, geo_urn: str = USA_GEO_URN) -> str:
    """Build LinkedIn content search URL filtered to last 24h, sorted by date, and US geoUrn."""
    encoded_query = quote(query)
    date_filter = quote('"past-24h"')
    sort_by = quote('"date_posted"')
    geo = quote(f'["{geo_urn}"]')
    return (
        f"https://www.linkedin.com/search/results/content/"
        f"?keywords={encoded_query}&datePosted={date_filter}&sortBy={sort_by}&geoUrn={geo}"
    )


def extract_emails(text: str, mailto_links: list[str] | None = None) -> list[str]:
    """Extract unique email addresses, checking mailto: links first then text regex."""
    found: list[str] = []
    seen: set[str] = set()

    for href in mailto_links or []:
        addr = href.replace("mailto:", "").split("?")[0].strip()
        if EMAIL_REGEX.fullmatch(addr) and addr.lower() not in seen:
            seen.add(addr.lower())
            found.append(addr)

    normalized_text = re.sub(r"\s+", " ", text or " ")
    for match in EMAIL_REGEX.findall(normalized_text):
        lowered = match.lower()
        if lowered not in seen:
            seen.add(lowered)
            found.append(match)

    return found


def is_usa_job(text: str) -> bool:
    """Return True if post appears to be a US-based role and not an excluded non-US location."""
    lowered = (text or "").lower()
    for indicator in NON_USA_INDICATORS:
        pattern = r"\b" + re.escape(indicator.lower()) + r"\b"
        if re.search(pattern, lowered):
            return False

    for term in US_LOCATION_TERMS:
        if term.lower() in lowered:
            return True

    if US_STATE_CODE_REGEX.search(text or ""):
        return True

    return False


def matches_strict_filter(text: str, target_role: str) -> tuple[bool, str]:
    """Apply bench exclusion, US location check, and domain mismatch check.

    Returns (is_valid, reason).
    """
    lowered = (text or "").lower()

    for phrase in BENCH_EXCLUSION_PHRASES:
        if phrase in lowered:
            return False, "bench_spam"

    if not is_usa_job(text):
        return False, "non_usa"

    # Check first 4 non-empty lines for declared job title domain mismatches
    lines = [ln.strip().lower() for ln in (text or "").splitlines() if ln.strip()][:4]
    header_block = " ".join(lines)
    role_key = target_role.lower().strip()
    mismatch_terms = DOMAIN_MISMATCH_MAP.get(role_key, [])

    if mismatch_terms and role_key not in header_block:
        for bad_term in mismatch_terms:
            if re.search(r"\b" + re.escape(bad_term) + r"\b", header_block):
                return False, "mismatched_role"

    return True, "ok"


def clean_post_url(raw_url: str) -> str:
    """Strip tracking query parameters from a copied LinkedIn post URL."""
    if not raw_url:
        return ""
    parsed = urlparse(raw_url.strip())
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


def _extract_post_url_via_clipboard(page: Page, card_locator: Any) -> str:
    """Three-Dots Clipboard Interceptor: click 'Copy link' and read clipboard."""
    try:
        card_locator.scroll_into_view_if_needed(timeout=3000)
        menu_btn = card_locator.locator("button[aria-label*='control menu for post']").first
        if menu_btn.count() == 0:
            return ""
        menu_btn.click(timeout=3000)
        copy_item = page.locator("div.artdeco-dropdown__content-inner >> text=Copy link").first
        if copy_item.count() == 0:
            copy_item = page.locator("text=Copy link").first
        page.evaluate("navigator.clipboard.writeText('')")
        copy_item.click(timeout=3000)
        time.sleep(0.3)
        copied = page.evaluate("navigator.clipboard.readText()")
        return clean_post_url(copied)
    except Exception:
        return ""


def scrape_role_posts(
    role: str,
    exclusion_keywords: list[str] | None = None,
    session_path: Path = SESSION_FILE,
    headless: bool = True,
    scroll_count: int = 6,
) -> list[dict[str, str]]:
    """Scrape LinkedIn posts for a single role and return filtered recruiter records."""
    if not is_session_valid(session_path):
        raise RuntimeError(
            f"Valid LinkedIn session not found at {session_path}. Run login setup first."
        )

    query = build_search_query(role, exclusion_keywords)
    url = build_search_url(query)
    console.print(f"[cyan]Scraping LinkedIn for:[/cyan] {query}")

    records: list[dict[str, str]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            storage_state=str(session_path),
            permissions=["clipboard-read", "clipboard-write"],
            viewport={"width": 1280, "height": 900},
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        time.sleep(3)

        # Scroll 6 times and expand "See more" buttons
        for _ in range(scroll_count):
            see_more_btns = page.locator("button:has-text('See more'), button:has-text('…see more')")
            for i in range(min(see_more_btns.count(), 20)):
                try:
                    btn = see_more_btns.nth(i)
                    if btn.is_visible():
                        btn.click(timeout=1000)
                except Exception:
                    pass
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(2)

        cards = page.locator("div.feed-shared-update-v2, li.reusable-search__result-container")
        total_cards = cards.count()
        console.print(f"[dim]Found {total_cards} post cards for '{role}'. Filtering...[/dim]")

        for idx in range(total_cards):
            card = cards.nth(idx)
            try:
                text = card.inner_text(timeout=3000)
            except PlaywrightTimeoutError:
                continue

            mailto_hrefs: list[str] = []
            try:
                mail_links = card.locator("a[href^='mailto:']")
                for m_idx in range(mail_links.count()):
                    href = mail_links.nth(m_idx).get_attribute("href")
                    if href:
                        mailto_hrefs.append(href)
            except Exception:
                pass

            emails = extract_emails(text, mailto_hrefs)
            if not emails:
                continue

            is_valid, reason = matches_strict_filter(text, role)
            status = "pending" if is_valid else ("mismatched_role" if reason == "mismatched_role" else "")
            if not is_valid and reason != "mismatched_role":
                continue

            recruiter_name = "Recruiter"
            try:
                profile_link = card.locator("a[href*='/in/']").first
                if profile_link.count() > 0:
                    name_candidate = profile_link.inner_text(timeout=1500).strip().splitlines()[0]
                    if name_candidate:
                        recruiter_name = name_candidate
            except Exception:
                pass

            post_url = _extract_post_url_via_clipboard(page, card)
            if not post_url:
                try:
                    urn = card.get_attribute("data-urn") or ""
                    if urn:
                        post_url = f"https://www.linkedin.com/feed/update/{urn}/"
                except Exception:
                    post_url = ""

            now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for email in emails:
                records.append(
                    {
                        "recruiter_name": recruiter_name,
                        "recruiter_email": email,
                        "role": role,
                        "post_url": post_url,
                        "job_description": text.strip(),
                        "email_sent_status": status,
                        "timestamp": now_iso,
                    }
                )

        browser.close()

    return records


def run_scraper_for_candidate(
    candidate_key: str,
    headless: bool = True,
    session_path: Path = SESSION_FILE,
) -> int:
    """Run scraper for all target search_roles of a candidate and save to recruiters.csv."""
    role_cfg = CANDIDATE_ROLES.get(candidate_key)
    if not role_cfg:
        raise KeyError(f"Candidate '{candidate_key}' not found in CANDIDATE_ROLES.")

    search_roles = role_cfg.get("search_roles", [role_cfg["primary_role"]])
    exclusions = role_cfg.get("exclusion_keywords", DEFAULT_EXCLUSION_KEYWORDS)

    all_records: list[dict[str, str]] = []
    for role in search_roles:
        all_records.extend(
            scrape_role_posts(
                role=role,
                exclusion_keywords=exclusions,
                session_path=session_path,
                headless=headless,
            )
        )

    added = append_recruiter_records(all_records)
    console.print(f"[green]Added {added} new recruiter records to recruiters.csv[/green]")
    return added
