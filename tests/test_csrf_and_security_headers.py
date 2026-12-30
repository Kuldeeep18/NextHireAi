import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import app as app_module


class CsrfAndSecurityHeadersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session_directory = tempfile.TemporaryDirectory()
        with patch.object(app_module, "init_db"):
            cls.app = app_module.create_app(
                {
                    "TESTING": True,
                    "SECRET_KEY": "csrf-integration-test-key",
                    "SESSION_FILE_DIR": cls.session_directory.name,
                    "UPLOAD_FOLDER": cls.session_directory.name,
                }
            )

    @classmethod
    def tearDownClass(cls):
        cls.session_directory.cleanup()

    def setUp(self):
        self.client = self.app.test_client()

    def csrf_token(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        match = re.search(
            r'<meta name="csrf-token" content="([^"]+)"',
            response.get_data(as_text=True),
        )
        self.assertIsNotNone(match, "The HTML response should render the CSRF meta token")
        return match.group(1)

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post("/auth/test/set-session")
        self.assertIn(response.status_code, (400, 403))

    def test_post_with_csrf_token_succeeds(self):
        token = self.csrf_token()
        response = self.client.post(
            "/auth/test/set-session",
            headers={"X-CSRFToken": token},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])

    def test_delete_without_csrf_token_is_rejected(self):
        response = self.client.delete("/cv/delete/1")
        self.assertIn(response.status_code, (400, 403))

    def test_delete_with_csrf_token_succeeds(self):
        token = self.csrf_token()
        with self.client.session_transaction() as session:
            session["user_id"] = 42

        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute(
            "CREATE TABLE cv_uploads (id INTEGER PRIMARY KEY, user_id INTEGER, file_path TEXT)"
        )
        connection.execute(
            "INSERT INTO cv_uploads (id, user_id, file_path) VALUES (?, ?, ?)",
            (1, 42, "/path/that/does/not/exist"),
        )
        connection.commit()

        try:
            with patch("routes.cv_routes.get_db_connection", return_value=connection):
                response = self.client.delete(
                    "/cv/delete/1",
                    headers={"X-CSRFToken": token},
                )
        finally:
            connection.close()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])

    def test_security_headers_are_present_on_html_and_api_responses(self):
        responses = (
            self.client.get("/"),
            self.client.get("/auth/check-session"),
        )
        expected_headers = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
        }

        for response in responses:
            for header, value in expected_headers.items():
                with self.subTest(path=response.request.path, header=header):
                    self.assertEqual(response.headers.get(header), value)
            with self.subTest(path=response.request.path, header="Content-Security-Policy"):
                self.assertTrue(response.headers.get("Content-Security-Policy"))

        self.assertIn("text/html", responses[0].content_type)
        self.assertIn("application/json", responses[1].content_type)


if __name__ == "__main__":
    unittest.main()
