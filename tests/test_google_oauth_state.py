import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from requests.exceptions import Timeout

from flask import Blueprint, Flask

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import routes.auth_routes as auth_routes


def _create_temp_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(50) UNIQUE NOT NULL,
            email VARCHAR(100) UNIQUE NOT NULL,
            password_hash VARCHAR(255),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            profile_pic VARCHAR(500),
            auth_provider VARCHAR(20) DEFAULT 'local',
            google_id VARCHAR(255)
        )
        """
    )
    conn.commit()
    conn.close()


def _create_test_app(db_path: Path) -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test-secret-key"
    app.config["TESTING"] = True
    app.config["GOOGLE_CLIENT_ID"] = "test-client-id"
    app.config["GOOGLE_CLIENT_SECRET"] = "test-client-secret"
    app.config["GOOGLE_REDIRECT_URI"] = "http://localhost/auth/google/callback"
    app.config["OAUTH_REQUEST_TIMEOUT"] = 10

    dashboard_bp = Blueprint("dashboard", __name__)

    @dashboard_bp.route("/")
    def main():
        return "dashboard"

    app.register_blueprint(auth_routes.auth_bp, url_prefix="/auth")
    app.register_blueprint(dashboard_bp, url_prefix="/dashboard")

    def _get_test_conn():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        return conn

    app.extensions["test_db_conn_factory"] = _get_test_conn
    return app


def _mock_google_responses():
    token_resp = MagicMock()
    token_resp.status_code = 200
    token_resp.json.return_value = {
        "access_token": "mock-access-token",
        "id_token": "mock-id-token",
    }

    userinfo_resp = MagicMock()
    userinfo_resp.status_code = 200
    userinfo_resp.json.return_value = {
        "id": "google-uid-123",
        "email": "alice@example.com",
        "name": "Alice Tester",
        "picture": "https://example.com/avatar.png",
        "verified_email": True,
    }
    return token_resp, userinfo_resp


class GoogleOAuthStateTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "test_skillmatrix.db"
        _create_temp_db(self.db_path)
        self.app = _create_test_app(self.db_path)
        self.client = self.app.test_client()
        self.db_patcher = patch.object(
            auth_routes,
            "get_db_connection",
            new=self.app.extensions["test_db_conn_factory"],
        )
        self.db_patcher.start()

    def tearDown(self):
        self.db_patcher.stop()
        self.tmpdir.cleanup()

    def _assert_rejected_login(self, resp):
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/auth/login", resp.headers["Location"])
        with self.client.session_transaction() as sess:
            self.assertNotIn("user_id", sess)
            self.assertNotIn("oauth_state", sess)
            flashes = sess.pop("_flashes", [])
            self.assertTrue(any(cat == "error" for cat, _ in flashes))

    def test_missing_session_state_is_rejected_without_token_exchange(self):
        with patch("routes.auth_routes.requests.post") as mock_post, patch(
            "routes.auth_routes.requests.get"
        ) as mock_get:
            resp = self.client.get("/auth/google/callback?state=attacker-state&code=auth-code")

        self._assert_rejected_login(resp)
        mock_post.assert_not_called()
        mock_get.assert_not_called()

    def test_missing_or_empty_query_state_is_rejected_and_consumes_session_state(self):
        for query in ("/auth/google/callback?code=auth-code", "/auth/google/callback?state=&code=auth-code"):
            with self.subTest(query=query):
                with self.client.session_transaction() as sess:
                    sess["oauth_state"] = "valid-session-state"

                with patch("routes.auth_routes.requests.post") as mock_post, patch(
                    "routes.auth_routes.requests.get"
                ) as mock_get:
                    resp = self.client.get(query)

                self._assert_rejected_login(resp)
                mock_post.assert_not_called()
                mock_get.assert_not_called()

    def test_mismatched_state_including_non_ascii_is_rejected(self):
        for bad_state in ("wrong-state", "h\u00e9llo-unicode"):
            with self.subTest(bad_state=bad_state):
                with self.client.session_transaction() as sess:
                    sess["oauth_state"] = "expected-state"

                with patch("routes.auth_routes.requests.post") as mock_post, patch(
                    "routes.auth_routes.requests.get"
                ) as mock_get:
                    resp = self.client.get(
                        "/auth/google/callback",
                        query_string={"state": bad_state, "code": "auth-code"},
                    )

                self._assert_rejected_login(resp)
                mock_post.assert_not_called()
                mock_get.assert_not_called()

    def test_valid_matching_state_logs_in_and_prevents_replay_reuse(self):
        token_resp, userinfo_resp = _mock_google_responses()
        with self.client.session_transaction() as sess:
            sess["oauth_state"] = "one-time-valid-state"

        with patch("routes.auth_routes.requests.post", return_value=token_resp) as mock_post, patch(
            "routes.auth_routes.requests.get", return_value=userinfo_resp
        ) as mock_get:
            first_resp = self.client.get(
                "/auth/google/callback?state=one-time-valid-state&code=auth-code"
            )
            self.assertEqual(first_resp.status_code, 302)
            self.assertIn("/dashboard", first_resp.headers["Location"])
            self.assertEqual(mock_post.call_count, 1)
            self.assertEqual(mock_get.call_count, 1)

            with self.client.session_transaction() as sess:
                self.assertIsNotNone(sess.get("user_id"))
                self.assertNotIn("oauth_state", sess)
                sess.pop("user_id", None)

            # Replaying the already-consumed state must fail without contacting Google.
            replay_resp = self.client.get(
                "/auth/google/callback?state=one-time-valid-state&code=auth-code"
            )
            self.assertEqual(replay_resp.status_code, 302)
            self.assertIn("/auth/login", replay_resp.headers["Location"])
            self.assertEqual(mock_post.call_count, 1)
            self.assertEqual(mock_get.call_count, 1)
    
    @staticmethod
    def _simulate_stalled_http_request(*args, timeout=None, **kwargs):
        if timeout is None or timeout <= 0:
            raise AssertionError("Unbounded HTTP request would block the worker")

        raise Timeout("External service timed out")

    def test_stalled_token_exchange_does_not_block_login(self):
        self.app.config["OAUTH_REQUEST_TIMEOUT"] = 7

        with self.client.session_transaction() as sess:
            sess["oauth_state"] = "valid-state"

        with patch(
            "routes.auth_routes.requests.post",
            side_effect=self._simulate_stalled_http_request,
        ) as mock_post, patch(
            "routes.auth_routes.requests.get"
        ) as mock_get:
            resp = self.client.get(
                "/auth/google/callback?state=valid-state&code=auth-code"
            )

        mock_post.assert_called_once()
        self.assertEqual(mock_post.call_args.kwargs.get("timeout"), 7)
        mock_get.assert_not_called()
        self._assert_rejected_login(resp)

    def test_stalled_userinfo_request_does_not_block_login(self):
        self.app.config["OAUTH_REQUEST_TIMEOUT"] = 7
        token_resp, _ = _mock_google_responses()

        with self.client.session_transaction() as sess:
            sess["oauth_state"] = "valid-state"

        with patch(
            "routes.auth_routes.requests.post",
            return_value=token_resp,
        ) as mock_post, patch(
            "routes.auth_routes.requests.get",
            side_effect=self._simulate_stalled_http_request,
        ) as mock_get:
            resp = self.client.get(
                "/auth/google/callback?state=valid-state&code=auth-code"
            )

        mock_post.assert_called_once()
        mock_get.assert_called_once()
        self.assertEqual(mock_post.call_args.kwargs.get("timeout"), 7)
        self.assertEqual(mock_get.call_args.kwargs.get("timeout"), 7)
        self._assert_rejected_login(resp)


if __name__ == "__main__":
    unittest.main()
