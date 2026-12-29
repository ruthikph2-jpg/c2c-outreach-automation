"""Create a clean default Java Developer .docx resume template if missing."""

from __future__ import annotations

from pathlib import Path

from docx import Document


def ensure_sample_resume(output_path: Path = Path("clients/java_developer_resume.docx")) -> Path:
    """Generate a structured sample Java Developer resume for customization demos."""
    if output_path.exists():
        return output_path

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    doc.add_heading("Ruthik PH — Senior Java Backend Developer", level=1)
    doc.add_paragraph("Dallas, TX | H1B | Immediate Availability | Open to Relocation: Yes")

    doc.add_heading("PROFESSIONAL SUMMARY", level=2)
    doc.add_paragraph(
        "Results-driven Java Developer with 5+ years of experience designing scalable microservices, "
        "REST APIs, and event-driven backend systems using Java 17, Spring Boot, PostgreSQL, Kafka, and AWS."
    )

    doc.add_heading("EXPERIENCE", level=2)
    doc.add_paragraph(
        "Senior Java Developer | FinTech Enterprise Platform (2023 – Present): "
        "Architected Spring Boot microservices handling high-throughput payment workflows with Kafka, "
        "PostgreSQL, Redis caching, Docker, and Kubernetes on AWS."
    )
    doc.add_paragraph(
        "Java Backend Engineer | Cloud Commerce Systems (2021 – 2023): "
        "Built RESTful APIs and OAuth2/JWT security layers using Java, Spring Security, Hibernate/JPA, "
        "MySQL, and CI/CD pipelines with Jenkins and GitHub Actions."
    )

    doc.add_heading("TECHNICAL SKILLS", level=2)
    doc.add_paragraph(
        "Languages & Frameworks: Java, Spring Boot, Spring Security, Hibernate, JPA, Microservices, REST API\n"
        "Databases & Messaging: PostgreSQL, MySQL, MongoDB, Redis, Kafka, RabbitMQ\n"
        "Cloud & DevOps: AWS, Docker, Kubernetes, Terraform, Jenkins, GitHub Actions, Maven, JUnit"
    )

    doc.add_heading("EDUCATION", level=2)
    doc.add_paragraph("B.Tech in Computer Science & Engineering")

    doc.save(str(output_path))
    return output_path


if __name__ == "__main__":
    ensure_sample_resume()
