import pytest
import io
import sqlite3

import services.openrouter_cv_service as openrouter_cv_service
import routes.cv_routes as cv_routes
from app import create_app  # adjust import if your app factory/instance lives elsewhere
from services.cv_parser_service import CVParserService
from pathlib import Path
from pypdf import PdfWriter
import docx

from services.cv_parser_service import CVParserService


def _create_pdf_file(path: Path, blank: bool = True) -> Path:
    """Create a real PDF file on disk using pypdf."""
    writer = PdfWriter()
    if blank:
        writer.add_blank_page(width=200, height=200)
    with open(path, "wb") as f:
        writer.write(f)
    return path


def _create_docx_file(path: Path, lines: list[str]) -> Path:
    """Create a real DOCX file on disk using python-docx."""
    document = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    document.save(path)
    return path


def test_extract_text_from_pdf_valid_no_name_error(tmp_path: Path):
    """Ensure extract_text_from_pdf iterates pdf_reader.pages without NameError."""
    pdf_path = _create_pdf_file(tmp_path / "sample.pdf", blank=True)
    service = CVParserService()

    result = service.extract_text_from_pdf(str(pdf_path))
    assert isinstance(result, str)


def test_extract_text_from_file_pdf_dispatches_to_pdf_extractor(tmp_path: Path):
    """Ensure .pdf extension routes through extract_text_from_pdf."""
    pdf_path = _create_pdf_file(tmp_path / "resume.pdf", blank=True)
    service = CVParserService()

    result = service.extract_text_from_file(str(pdf_path))
    assert isinstance(result, str)


def test_extract_text_from_pdf_invalid_file_raises(tmp_path: Path):
    """Ensure corrupt/non-PDF bytes raise an exception cleanly."""
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"not a valid pdf file")
    service = CVParserService()

    with pytest.raises(Exception, match="Error extracting text from PDF"):
        service.extract_text_from_pdf(str(bad_pdf))


def test_extract_text_from_file_docx(tmp_path: Path):
    """Ensure .docx files extract paragraph text accurately."""
    docx_path = _create_docx_file(
        tmp_path / "resume.docx",
        ["Sanchleen Kaur", "Python and Flask developer"],
    )
    service = CVParserService()

    result = service.extract_text_from_file(str(docx_path))
    assert "Sanchleen Kaur" in result
    assert "Python and Flask developer" in result


def test_extract_text_from_file_txt(tmp_path: Path):
    """Ensure .txt files are read and stripped."""
    txt_path = tmp_path / "resume.txt"
    txt_path.write_text("  Backend Developer with Python  \n", encoding="utf-8")
    service = CVParserService()

    result = service.extract_text_from_file(str(txt_path))
    assert result == "Backend Developer with Python"


def test_extract_text_from_file_legacy_doc_rejected(tmp_path: Path):
    """Ensure legacy .doc files raise a clear unsupported error."""
    doc_path = tmp_path / "resume.doc"
    doc_path.write_bytes(b"legacy doc content")
    service = CVParserService()

    with pytest.raises(Exception, match="Legacy \\.doc files are not supported"):
        service.extract_text_from_file(str(doc_path))


def test_extract_text_from_file_unsupported_extension_rejected(tmp_path: Path):
    """Ensure unknown file extensions raise an unsupported format error."""
    exe_path = tmp_path / "malware.exe"
    exe_path.write_bytes(b"MZ")
    service = CVParserService()

    with pytest.raises(Exception, match="Unsupported file format: exe"):
        service.extract_text_from_file(str(exe_path))

def test_upload_cv_unexpected_error_returns_generic_500(client, monkeypatch):
    test_client, tmp_path = client
    secret_error = "SENSITIVE_DB_PASSWORD_OR_TRACE_DETAIL"

    def boom(*args, **kwargs):
        raise RuntimeError(secret_error)

    monkeypatch.setattr(cv_routes, "get_db_connection", boom)

    resp = test_client.post(
        "/cv/upload",
        data={"cv_file": (io.BytesIO(b"%PDF-1.4 dummy"), "resume.pdf")},
        content_type="multipart/form-data",
    )

    assert resp.status_code == 500
    body = resp.get_json()
    assert body is not None
    assert body["success"] is False

    raw_body = resp.get_data(as_text=True)
    assert secret_error not in raw_body
    assert "RuntimeError" not in raw_body

    user_upload_dir = tmp_path / "uploads" / "42"
    leftovers = list(user_upload_dir.glob("*")) if user_upload_dir.exists() else []
    assert leftovers == []
class _FakeRow(dict):
    """Supports both dict-style (`row['id']`) and attribute/index access if needed."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


class _FakeCursor:
    def __init__(self, conn):
        self._conn = conn
        self.lastrowid = 1
        self.rowcount = 1
        self.description = []
        self._last_sql = ""

    def execute(self, sql, params=()):
        normalized = " ".join(sql.split())
        self._conn.executed.append((normalized, params))
        self._last_sql = normalized.lower()
        return self

    def executemany(self, sql, seq_of_params):
        for params in seq_of_params:
            self.execute(sql, params)
        return self

    def fetchone(self):
        # Return a realistic row for ownership/activation checks instead of None
        if "select" in self._last_sql:
            return _FakeRow(
                id=1,
                user_id=42,
                is_active=0,
                file_path="uploads/42/resume.pdf",
                filename="resume.pdf",
            )
        return None

    def fetchall(self):
        return []

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeConn:
    def __init__(self):
        self.executed = []
        self.rolled_back = False
        self.committed = False
        self.closed = False

    def cursor(self, *args, **kwargs):
        return _FakeCursor(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            self.rollback()
        return False


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Create a Flask test client with auth bypassed and uploads isolated to tmp_path."""
    monkeypatch.chdir(tmp_path)

    # Bypass @require_auth decorator for route-level validation tests
    monkeypatch.setattr(cv_routes, "require_auth", lambda fn: fn)

    # Reload or re-register blueprint with patched auth if needed
    app = create_app() if hasattr(cv_routes, "current_app") else None
    if app is None:
        from flask import Flask
        app = Flask(__name__)
        app.secret_key = "test-secret"
        app.register_blueprint(cv_routes.cv_bp, url_prefix="/cv")
    if "dashboard.main" not in app.view_functions:
        from flask import Blueprint

        dashboard_bp = Blueprint("dashboard", __name__)

        @dashboard_bp.route("/")
        def main():
            return "", 200

        app.register_blueprint(dashboard_bp, url_prefix="/dashboard")
    app.config["TESTING"] = True

    fake_conn = _FakeConn()
    monkeypatch.setattr(cv_routes, "get_db_connection", lambda: fake_conn)

    with app.test_client() as test_client:
        with test_client.session_transaction() as sess:
            sess["user_id"] = 42
        yield test_client, tmp_path


def test_rejects_exe_with_400(client):
    test_client, tmp_path = client
    resp = test_client.post(
        "/cv/upload",
        data={"cv_file": (io.BytesIO(b"MZ-fake-exe"), "malware.exe")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["success"] is False
    uploads_dir = tmp_path / "uploads"
    leftovers = list(uploads_dir.rglob("*")) if uploads_dir.exists() else []
    assert [p for p in leftovers if p.is_file()] == []


def test_rejects_empty_file_with_400(client):
    test_client, tmp_path = client
    resp = test_client.post(
        "/cv/upload",
        data={"cv_file": (io.BytesIO(b""), "resume.txt")},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    body = resp.get_json()
    assert body["success"] is False
    assert "empty" in body["error"].lower()


def test_rejects_oversized_upload_and_cleans_partial_file(client, monkeypatch):
    test_client, tmp_path = client
    monkeypatch.setattr(cv_routes, "MAX_FILE_SIZE", 1024)  # 1 KB for fast test
    monkeypatch.setattr(cv_routes, "CHUNK_SIZE", 256)

    oversized_stream = io.BytesIO(b"A" * 2048)
    resp = test_client.post(
        "/cv/upload",
        data={"cv_file": (oversized_stream, "resume.pdf")},
        content_type="multipart/form-data",
    )
    assert resp.status_code in (400, 413)
    body = resp.get_json()
    assert body["success"] is False

    # Confirm no leftover partial upload files remain under uploads/42
    user_upload_dir = tmp_path / "uploads" / "42"
    leftovers = list(user_upload_dir.glob("*")) if user_upload_dir.exists() else []
    assert leftovers == []


@pytest.mark.parametrize("filename", ["resume.pdf", "resume.docx", "resume.txt", "RESUME.TXT"])
def test_accepts_allowed_extensions_within_limit(client, monkeypatch, filename):
    test_client, _ = client
    

    class _FakeOpenRouterCVService:
        def analyze_cv(self, raw_text):
            return {
            "is_cv": True,
            "confidence": 0.95,
            "summary": "Mocked CV verification",
            }

    monkeypatch.setattr(openrouter_cv_service, "OpenRouterCVService", _FakeOpenRouterCVService)
    class FakeParserService:
        def parse_cv(self, file_path, cv_upload_id):
            return {
                "success": True,
                "skill_count": 3,
                "experience_years": 2,
                "education_level": "Bachelors",
                "text_length": 250,
            }

        def extract_text_from_file(self, file_path):
            return "Python, Flask, SQL experience summary."

    monkeypatch.setattr(cv_routes, "CVParserService", FakeParserService)

    resp = test_client.post(
        "/cv/upload",
        data={"cv_file": (io.BytesIO(b"Sample CV content"), filename)},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200,resp.get_json()


def test_parser_extract_text_from_txt_strips_leading_dot(tmp_path, monkeypatch):
    monkeypatch.setattr("services.cv_parser_service.OpenRouterCVService", lambda: object())
    parser = CVParserService()

    txt_file = tmp_path / "cv.txt"
    txt_file.write_text("  Experienced Python developer  \n", encoding="utf-8")

    extracted = parser.extract_text_from_file(str(txt_file))
    assert extracted == "Experienced Python developer"


def test_parser_rejects_unsupported_extension(tmp_path, monkeypatch):
    monkeypatch.setattr("services.cv_parser_service.OpenRouterCVService", lambda: object())
    parser = CVParserService()

    exe_file = tmp_path / "cv.exe"
    exe_file.write_bytes(b"MZ")

    with pytest.raises(Exception, match="Unsupported file format"):
        parser.extract_text_from_file(str(exe_file))