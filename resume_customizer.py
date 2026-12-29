"""AI Resume Customizer: PDF/DOCX parsing, LLM tailoring, style-preserving XML rewrite, and COM PDF build."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from docx import Document
from docx.text.paragraph import Paragraph
from pdf2docx import Converter
from rich.console import Console

from llm_client import call_llm_with_fallback, parse_json_response
from lock_util import acquire_word_com_lock

console = Console()
SCRATCH_DIR = Path("scratch")

SUMMARY_HEADERS = ("professional summary", "summary", "profile", "career summary")
EXPERIENCE_HEADERS = ("experience", "professional experience", "work experience", "projects", "project experience")
SKILLS_HEADERS = ("technical skills", "skills", "core competencies", "technologies")
STOP_HEADERS = ("education", "certifications", "awards", "publications", "references")

# Registry for client-specific customizers (e.g. safi_customizer)
CLIENT_CUSTOMIZERS: dict[str, Callable[[Path, str, Path], Path]] = {}


def register_client_customizer(candidate_key: str, fn: Callable[[Path, str, Path], Path]) -> None:
    """Register a custom resume tailoring hook for a specific candidate."""
    CLIENT_CUSTOMIZERS[candidate_key] = fn


def convert_pdf_to_docx(pdf_path: Path, out_docx: Path) -> Path:
    """Convert a source PDF resume to a temporary DOCX using pdf2docx."""
    out_docx.parent.mkdir(parents=True, exist_ok=True)
    converter = Converter(str(pdf_path))
    try:
        converter.convert(str(out_docx))
    finally:
        converter.close()
    return out_docx


def _classify_header(text: str) -> str | None:
    cleaned = text.strip().rstrip(":").lower()
    if not cleaned or len(cleaned) > 45:
        return None
    if cleaned in SUMMARY_HEADERS:
        return "summary"
    if cleaned in EXPERIENCE_HEADERS:
        return "experience"
    if cleaned in SKILLS_HEADERS:
        return "skills"
    if cleaned in STOP_HEADERS:
        return "stop"
    return None


def extract_resume_structure(docx_path: Path) -> dict[str, Any]:
    """Extract summary, project/experience paragraphs, and skills from a DOCX."""
    doc = Document(str(docx_path))
    summary_items: list[tuple[int, str]] = []
    experience_items: list[tuple[int, str]] = []
    skills_items: list[tuple[int, str]] = []

    current_section: str | None = None
    for idx, para in enumerate(doc.paragraphs):
        txt = para.text.strip()
        if not txt:
            continue
        header_type = _classify_header(txt)
        if header_type == "stop":
            current_section = None
            continue
        if header_type is not None:
            current_section = header_type
            continue

        if current_section == "summary":
            summary_items.append((idx, txt))
        elif current_section == "experience":
            experience_items.append((idx, txt))
        elif current_section == "skills":
            skills_items.append((idx, txt))

    return {
        "summary": summary_items,
        "experience": experience_items,
        "skills": skills_items,
    }


def _overwrite_paragraph_preserving_style(para: Paragraph, new_text: str) -> None:
    """Overwrite paragraph text run-by-run while preserving original run formatting."""
    if not para.runs:
        para.text = new_text
        return
    para.runs[0].text = new_text
    for run in para.runs[1:]:
        run.text = ""


def tailor_resume_with_ai(structure: dict[str, Any], job_description: str) -> dict[str, Any]:
    """Use Gemini (with Groq/OpenRouter fallback) to align resume sections with the JD."""
    summary_texts = [t for _, t in structure["summary"]]
    exp_texts = [t for _, t in structure["experience"]]
    skills_texts = [t for _, t in structure["skills"]]

    prompt = (
        "You are an expert technical resume writer. Align the candidate's resume sections to the "
        "target job description while keeping all historical employers, dates, and facts truthful.\n"
        "Weave key JD technologies 2 to 3 times across project bullets where relevant.\n"
        "Return ONLY valid JSON with exact keys:\n"
        '  "rewritten_summary": list of strings (same length as input summary),\n'
        '  "rewritten_paragraphs": list of strings (same length as input experience),\n'
        '  "rewritten_skills": list of strings (same length as input skills).\n\n'
        f"JOB DESCRIPTION:\n{job_description[:4000]}\n\n"
        f"INPUT JSON:\n{json.dumps({'summary': summary_texts, 'experience': exp_texts, 'skills': skills_texts})}"
    )

    raw = call_llm_with_fallback(prompt, json_mode=True, provider_order=("gemini", "groq", "openrouter"))
    parsed = parse_json_response(raw)
    return {
        "rewritten_summary": parsed.get("rewritten_summary", summary_texts),
        "rewritten_paragraphs": parsed.get("rewritten_paragraphs", exp_texts),
        "rewritten_skills": parsed.get("rewritten_skills", skills_texts),
    }


def rewrite_docx_preserving_styles(
    source_docx: Path,
    out_docx: Path,
    structure: dict[str, Any],
    tailored: dict[str, Any],
) -> Path:
    """Apply tailored text back into the DOCX preserving XML run styles and layout."""
    doc = Document(str(source_docx))

    mappings = [
        (structure["summary"], tailored.get("rewritten_summary", [])),
        (structure["experience"], tailored.get("rewritten_paragraphs", [])),
        (structure["skills"], tailored.get("rewritten_skills", [])),
    ]
    for orig_items, new_texts in mappings:
        for (para_idx, _), new_txt in zip(orig_items, new_texts):
            if new_txt and 0 <= para_idx < len(doc.paragraphs):
                _overwrite_paragraph_preserving_style(doc.paragraphs[para_idx], str(new_txt).strip())

    out_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_docx))
    return out_docx


def _kill_hung_word() -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/f", "/im", "winword.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def convert_docx_to_pdf(docx_path: Path, out_pdf: Path) -> Path:
    """Convert DOCX to PDF via MS Word COM on Windows or LibreOffice on Linux."""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)

    if os.name == "nt":
        from docx2pdf import convert

        with acquire_word_com_lock():
            try:
                convert(str(docx_path), str(out_pdf))
                return out_pdf
            except Exception as exc:
                _kill_hung_word()
                if not shutil.which("soffice"):
                    raise RuntimeError(f"DOCX to PDF conversion failed: {exc}") from exc

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("No PDF converter available (MS Word COM on Windows or LibreOffice on Linux).")

    res = subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_pdf.parent), str(docx_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    generated = out_pdf.parent / f"{docx_path.stem}.pdf"
    if res.returncode != 0 or not generated.exists():
        raise RuntimeError(f"LibreOffice PDF conversion failed: {res.stderr}")
    if generated != out_pdf:
        generated.replace(out_pdf)
    return out_pdf


def resolve_resume_source(client_profile: dict[str, Any]) -> Path:
    """Locate the first existing resume file for a client candidate."""
    for candidate_path in client_profile.get("resume_candidates", []):
        p = Path(candidate_path)
        if p.exists():
            return p
    raise FileNotFoundError(
        f"No resume template found for {client_profile.get('name', 'candidate')}. "
        f"Checked: {client_profile.get('resume_candidates', [])}"
    )


def customize_resume(
    candidate_key: str,
    job_description: str,
    client_profile: dict[str, Any],
) -> Path:
    """Generate a JD-tailored PDF resume in scratch/ for the given candidate."""
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    source_path = resolve_resume_source(client_profile)
    safe_name = "".join(ch if ch.isalnum() else "_" for ch in client_profile.get("name", candidate_key))
    timestamp = int(time.time())
    out_pdf = SCRATCH_DIR / f"{safe_name}_Resume_{timestamp}.pdf"

    if candidate_key in CLIENT_CUSTOMIZERS:
        return CLIENT_CUSTOMIZERS[candidate_key](source_path, job_description, out_pdf)

    working_docx = source_path
    if source_path.suffix.lower() == ".pdf":
        working_docx = SCRATCH_DIR / f"{safe_name}_base_{timestamp}.docx"
        convert_pdf_to_docx(source_path, working_docx)

    structure = extract_resume_structure(working_docx)
    if not (structure["summary"] or structure["experience"] or structure["skills"]):
        # No recognized sections; fallback to direct PDF copy/conversion
        if source_path.suffix.lower() == ".pdf":
            shutil.copy2(source_path, out_pdf)
            return out_pdf
        return convert_docx_to_pdf(working_docx, out_pdf)

    try:
        tailored = tailor_resume_with_ai(structure, job_description)
        tailored_docx = SCRATCH_DIR / f"{safe_name}_tailored_{timestamp}.docx"
        rewrite_docx_preserving_styles(working_docx, tailored_docx, structure, tailored)
        return convert_docx_to_pdf(tailored_docx, out_pdf)
    except Exception as exc:
        console.print(f"[yellow]AI customization fallback ({exc}); using base resume.[/yellow]")
        if source_path.suffix.lower() == ".pdf":
            shutil.copy2(source_path, out_pdf)
            return out_pdf
        return convert_docx_to_pdf(working_docx, out_pdf)
