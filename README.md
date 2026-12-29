# Recruitment & C2C Outreach Automation System

End-to-end CLI pipeline for LinkedIn C2C job post scraping, strict US/bench/domain filtering, AI resume tailoring, Gmail SMTP outreach, threaded follow-ups, IMAP reply detection, and HTML analytics reporting.

## Quick Start

1. **Install dependencies**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   playwright install chromium
   ```

2. **Configure environment**
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in `LINKEDIN_EMAIL`, `LINKEDIN_PASSWORD`, `GMAIL_EMAIL`, `GMAIL_APP_PASSWORD` (Google App Password), and at least one AI API key (`GEMINI_API_KEY`, `OPENROUTER_API_KEY`, or `GROQ_API_KEY`).

3. **Add candidate resume**
   Place your candidate `.docx` or `.pdf` resume inside `clients/` (e.g. `clients/java_developer_resume.docx`) and verify `client_config.py`.

4. **Run the interactive CLI**
   ```powershell
   python main.py
   ```
   - Choose **Option 2** first to authenticate LinkedIn in a headful browser and save `session.json`.
   - Choose **Option 3** to scrape last-24h US C2C posts (excluding `Bench`, `Sales`, `W2`, `Full-Time`, `Hotlist`, `"available consultants"`).
   - Choose **Option 5** (or **Option 8** for batch mode) to send personalized outreach emails.

## Running Tests

```powershell
pytest -v
```

## Deploy Live Demo on Render

1. Push this repository to GitHub.
2. In [Render](https://render.com), click **New + -> Blueprint** (or **Web Service**) and connect this GitHub repo.
3. Render automatically detects `render.yaml` and `Dockerfile` (which bundles Python, Playwright Chromium, LibreOffice for PDF conversion, and the FastAPI dashboard in `app.py`).
4. Add your environment variables (`GMAIL_EMAIL`, `GMAIL_APP_PASSWORD`, `GEMINI_API_KEY`, etc.) in the Render dashboard.
5. (Optional) Generate `session.json` locally using `python main.py` (Option 2) and upload it as a Render **Secret File** at `/app/session.json` for live LinkedIn scraping.
