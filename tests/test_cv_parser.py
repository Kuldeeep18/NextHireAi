"""Offline unit tests for CVParserService."""

import io
import json
from unittest.mock import MagicMock, patch

import docx
import pytest

import data.database as database
from services.cv_parser_service import CVParserService


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_cv_parser.db"
    monkeypatch.setattr(database, "DATABASE_PATH", str(db_file))
    database.init_db()
    return db_file


@pytest.fixture
def parser(isolated_db):
    with patch("services.cv_parser_service.OpenRouterCVService") as mock_ai_cls:
        mock_ai = MagicMock()
        mock_ai.parse_cv_with_ai.return_value = {"success": False, "error": "offline"}
        mock_ai_cls.return_value = mock_ai
        yield CVParserService()


def test_extract_text_from_docx_reads_paragraphs(parser, tmp_path):
    doc_path = tmp_path / "resume.docx"
    document = docx.Document()
    document.add_paragraph("Alex Morgan")
    document.add_paragraph("Senior Python and Docker Engineer with 6 years experience.")
    document.save(str(doc_path))

    text = parser.extract_text_from_file(str(doc_path))
    assert "Alex Morgan" in text
    assert "Senior Python and Docker Engineer" in text


def test_extract_text_from_pdf_reads_pages(parser, tmp_path):
    pdf_path = tmp_path / "resume.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n%%EOF\n")

    page1 = MagicMock()
    page1.extract_text.return_value = "Page 1: Python Flask SQL"
    page2 = MagicMock()
    page2.extract_text.return_value = "Page 2: Docker Kubernetes"
    fake_reader = MagicMock(pages=[page1, page2])

    with patch("services.cv_parser_service.PyPDF2.PdfReader", return_value=fake_reader):
        text = parser.extract_text_from_file(str(pdf_path))

    assert "Page 1: Python Flask SQL" in text
    assert "Page 2: Docker Kubernetes" in text


def test_extract_text_from_file_rejects_legacy_doc_and_unknown_format(parser, tmp_path):
    doc_file = tmp_path / "legacy.doc"
    doc_file.write_text("legacy")
    with pytest.raises(Exception, match="Legacy \\.doc files are not supported"):
        parser.extract_text_from_file(str(doc_file))

    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("plain text")
    with pytest.raises(Exception, match="Unsupported file format: txt"):
        parser.extract_text_from_file(str(txt_file))


@pytest.mark.parametrize(
    ("edu_text", "expected_level"),
    [
        ("Ph.D. in Machine Learning from MIT", "PhD"),
        ("M.Tech in Data Science", "Masters"),
        ("B.Tech in Computer Science", "Bachelors"),
        ("Diploma in Software Engineering", "Diploma"),
        ("Self-taught developer", "Not Specified"),
    ],
)
def test_fallback_parse_from_text_detects_skills_experience_and_education(
    parser, edu_text, expected_level
):
    raw = (
        f"Summary: 5+ years building backends with Python, NodeJS, SQL, React, and Docker. "
        f"Education: {edu_text}."
    )
    result = parser._fallback_parse_from_text(raw)

    assert result["success"] is True
    assert result["experience_years"] == 5.0
    assert result["education_level"] == expected_level
    names = {s["skill_name"] for s in result["extracted_skills"]}
    assert {"Python", "SQL", "React", "Docker", "Nodejs"}.issubset(names)
    assert result["skill_count"] == len(result["extracted_skills"])
    assert result["text_length"] == len(raw)


def test_parse_cv_returns_error_on_short_text(parser, tmp_path):
    doc_path = tmp_path / "short.docx"
    document = docx.Document()
    document.add_paragraph("Too short")
    document.save(str(doc_path))

    result = parser.parse_cv(str(doc_path), cv_upload_id=1)
    assert result["success"] is False
    assert "too short" in result["error"].lower()


def test_parse_cv_uses_fallback_and_persists_to_db(parser, tmp_path):
    doc_path = tmp_path / "full_resume.docx"
    document = docx.Document()
    document.add_paragraph(
        "Jordan Taylor - Senior Backend Engineer with 7 years experience building scalable "
        "Python, Flask, PostgreSQL, Docker, and Kubernetes services. Holds a Bachelor of "
        "Engineering in Computer Science and led cloud migrations on AWS."
    )
    document.save(str(doc_path))

    conn = database.get_db_connection()
    conn.execute(
        "INSERT INTO users (id, username, email, password_hash) VALUES (1, 'jordan', 't@example.com', 'h')"
    )
    conn.execute(
        "INSERT INTO cv_uploads (id, user_id, filename, original_filename, file_path) "
        "VALUES (10, 1, 'full_resume.docx', 'full_resume.docx', ?)",
        (str(doc_path),),
    )
    conn.commit()
    conn.close()

    parsed = parser.parse_cv(str(doc_path), cv_upload_id=10)
    assert parsed["success"] is True
    assert parsed["experience_years"] == 7.0
    assert parsed["education_level"] == "Bachelors"
    assert parsed["skill_count"] >= 4

    stored = parser.get_parsed_cv_data(10)
    assert stored is not None
    assert stored["cv_upload_id"] == 10
    assert stored["education_level"] == "Bachelors"
    assert len(stored["extracted_skills"]) == parsed["skill_count"]
    assert parser.get_parsed_cv_data(9999) is None
