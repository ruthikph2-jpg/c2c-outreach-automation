"""Example client-specific resume customizer hook (see Section 8.2 of Blueprint)."""

from __future__ import annotations

from pathlib import Path

from resume_customizer import (
    convert_docx_to_pdf,
    convert_pdf_to_docx,
    extract_resume_structure,
    register_client_customizer,
    rewrite_docx_preserving_styles,
    tailor_resume_with_ai,
)


def customize_safi_resume(source_path: Path, job_description: str, out_pdf: Path) -> Path:
    """Custom parsing/rewriting hook for Safi's resume template."""
    working_docx = source_path
    if source_path.suffix.lower() == ".pdf":
        working_docx = out_pdf.with_suffix(".base.docx")
        convert_pdf_to_docx(source_path, working_docx)

    structure = extract_resume_structure(working_docx)
    tailored = tailor_resume_with_ai(structure, job_description)
    tailored_docx = out_pdf.with_suffix(".tailored.docx")
    rewrite_docx_preserving_styles(working_docx, tailored_docx, structure, tailored)
    return convert_docx_to_pdf(tailored_docx, out_pdf)


# Uncomment to enable for a 'safi' candidate key in client_config.py:
# register_client_customizer("safi", customize_safi_resume)
