import pytest
from services.pdf_service import pdf_export_service

def test_generate_resume_pdf_valid_binary():
    """Verify that PDFExportService produces valid PDF bytes starting with %PDF- header."""
    resume_data = {
        "name": "Jane Doe",
        "target_role": "Senior AI Engineer",
        "contact": {
            "email": "jane.doe@example.com",
            "phone": "+1-555-0199",
            "location": "San Francisco, CA",
            "linkedin": "linkedin.com/in/janedoe",
            "github": "github.com/janedoe"
        },
        "summary": "Accomplished AI & Software Engineer with 6+ years of experience building scalable LLM pipelines.",
        "skills": ["Python", "FastAPI", "PyTorch", "Docker", "PostgreSQL", "React"],
        "experience": [
            {
                "title": "Lead AI Engineer",
                "company": "Tech Corp",
                "dates": "2022 - Present",
                "bullets": [
                    "Architected high-throughput RAG pipeline handling 10k requests/min with sub-200ms latency.",
                    "Optimized model inference using TensorRT, reducing cloud compute costs by 35%."
                ]
            }
        ],
        "education": [
            {
                "degree": "B.S. in Computer Science",
                "school": "University of California, Berkeley",
                "dates": "2016 - 2020"
            }
        ],
        "certifications": ["AWS Certified Machine Learning - Specialty"]
    }

    pdf_bytes = pdf_export_service.generate_resume_pdf(resume_data)
    
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 1000, "PDF output should contain content bytes"
    assert pdf_bytes.startswith(b"%PDF-"), "PDF header magic bytes should start with %PDF-"


def test_generate_resume_pdf_special_characters():
    """Verify that unescaped characters like &, <, > do not crash ReportLab Paragraph parsing."""
    resume_data = {
        "name": "Jane & John Doe <Developer>",
        "target_role": "R&D AI Engineer",
        "contact": {
            "email": "jane+dev@example.com?subj=hello&body=world",
            "phone": "+1 (555) 0199",
            "location": "Dallas, TX & Remote",
            "linkedin": "linkedin.com/in/jane-doe?ref=search&src=web",
            "github": "github.com/janedoe"
        },
        "summary": "Expert in C & C++ systems with <10ms response times & high availability >99.99%.",
        "skills": ["C & C++", "Python", "FastAPI <v1.0>", "CI/CD & DevOps"],
        "experience": [
            {
                "title": "Senior R&D Engineer",
                "company": "AT&T Labs & Research",
                "dates": "2020 - 2024",
                "bullets": [
                    "Reduced latency to <50ms & improved throughput by >40% for AT&T core services.",
                    "Managed AWS & GCP infrastructure with 99.9% uptime."
                ]
            }
        ],
        "education": [
            {
                "degree": "B.S. in Math & Computer Science",
                "school": "Texas A&M University",
                "dates": "2016 - 2020"
            }
        ],
        "certifications": ["AWS Certified Solutions Architect & SysOps"]
    }

    pdf_bytes = pdf_export_service.generate_resume_pdf(resume_data)
    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")

