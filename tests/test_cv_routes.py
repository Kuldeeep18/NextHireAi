import io
import sqlite3
import pytest
import services.openrouter_cv_service as openrouter_cv_service
import routes.cv_routes as cv_routes
from app import create_app  # adjust import if your app factory/instance lives elsewhere
from services.cv_parser_service import CVParserService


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
    assert not (tmp_path / "uploads").exists()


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