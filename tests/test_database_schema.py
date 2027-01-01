"""Offline tests for database schema alignment and auth/OTP flows (Issue #39)."""

import os
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from flask import Flask
from flask_session import Session

import data.database as database
from routes.auth_routes import auth_bp


def _build_test_app(session_dir):
    """Create a minimal Flask app wired to auth_bp with isolated sessions."""
    templates_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), '..', 'templates')
    )
    app = Flask(__name__, template_folder=templates_dir)
    app.config.update(
        TESTING=True,
        SECRET_KEY='test-secret-key',
        SESSION_TYPE='filesystem',
        SESSION_FILE_DIR=session_dir,
        GOOGLE_CLIENT_ID='test-client-id',
        GOOGLE_CLIENT_SECRET='test-client-secret',
        GOOGLE_REDIRECT_URI='http://localhost/auth/google/callback',
        GOOGLE_REDIRECT_URI_FALLBACK='http://localhost/auth/google/callback',
    )
    Session(app)
    app.register_blueprint(auth_bp, url_prefix='/auth')

    # Minimal stub endpoints used by redirects in auth_routes.
    @app.route('/')
    def index():
        return 'index'

    @app.route('/dashboard/', endpoint='dashboard.main')
    def dashboard_main():
        return 'dashboard'

    return app


def _mock_oauth_responses(google_id, email, name, picture):
    token_resp = MagicMock(status_code=200)
    token_resp.json.return_value = {'access_token': 'fake-access-token'}

    userinfo_resp = MagicMock(status_code=200)
    userinfo_resp.json.return_value = {
        'id': google_id,
        'email': email,
        'name': name,
        'picture': picture,
        'verified_email': True,
    }
    return token_resp, userinfo_resp


class TestDatabaseSchema(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, 'test_skillmatrix.db')
        self.session_dir = os.path.join(self.tmpdir.name, 'sessions')
        os.makedirs(self.session_dir, exist_ok=True)
        self._orig_db_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.db_path

    def tearDown(self):
        database.DATABASE_PATH = self._orig_db_path
        self.tmpdir.cleanup()

    def test_fresh_init_db_creates_expected_users_and_otp_schema(self):
        database.init_db()

        conn = sqlite3.connect(self.db_path)
        try:
            user_cols = {row[1] for row in conn.execute('PRAGMA table_info(users)')}
            self.assertIn('auth_provider', user_cols)
            self.assertIn('google_id', user_cols)
            self.assertIn('profile_pic', user_cols)
            self.assertNotIn('provider', user_cols)
            self.assertNotIn('profile_picture', user_cols)

            otp_cols = {
                row[1] for row in conn.execute('PRAGMA table_info(password_reset_otp)')
            }
            expected_otp_cols = {
                'id',
                'email',
                'otp_hash',
                'created_at',
                'expires_at',
                'attempt_count',
                'is_used',
                'resend_count',
                'last_resend_at',
            }
            self.assertTrue(expected_otp_cols.issubset(otp_cols))

            indexes = {
                row[1]
                for row in conn.execute("PRAGMA index_list('password_reset_otp')")
            }
            self.assertIn('idx_password_reset_otp_email', indexes)
        finally:
            conn.close()

    def test_init_db_is_idempotent_and_migrates_legacy_users_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute('''
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    email VARCHAR(100) UNIQUE NOT NULL,
                    password_hash VARCHAR(255),
                    provider VARCHAR(20) DEFAULT 'local',
                    profile_picture VARCHAR(500),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            conn.execute(
                '''
                INSERT INTO users (username, email, password_hash, provider, profile_picture)
                VALUES (?, ?, ?, ?, ?)
                ''',
                ('legacy_google', 'legacy@example.com', None, 'google', 'https://example.com/a.png'),
            )
            conn.execute(
                '''
                INSERT INTO users (username, email, password_hash, provider, profile_picture)
                VALUES (?, ?, ?, ?, ?)
                ''',
                ('legacy_local', 'local@example.com', 'hashed', '', None),
            )
            conn.commit()
        finally:
            conn.close()

        database.init_db()
        database.init_db()  # second run must be a no-op

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = {
                r['username']: dict(r)
                for r in conn.execute(
                    'SELECT username, auth_provider, google_id, profile_pic FROM users'
                )
            }
            self.assertEqual(rows['legacy_google']['auth_provider'], 'google')
            self.assertEqual(rows['legacy_google']['profile_pic'], 'https://example.com/a.png')
            self.assertIsNone(rows['legacy_google']['google_id'])
            self.assertEqual(rows['legacy_local']['auth_provider'], 'local')
            self.assertIsNone(rows['legacy_local']['profile_pic'])

            otp_table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='password_reset_otp'"
            ).fetchone()
            self.assertIsNotNone(otp_table)
        finally:
            conn.close()

    def test_register_and_google_oauth_upsert_on_fresh_db(self):
        database.init_db()
        app = _build_test_app(self.session_dir)
        client = app.test_client()

        # 1. Local registration
        resp = client.post(
            '/auth/register',
            json={
                'username': 'alice',
                'email': 'alice@example.com',
                'password': 'Password1',
                'confirm_password': 'Password1',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['success'])

        # 2. Google OAuth creating a brand-new user
        token_resp, userinfo_resp = _mock_oauth_responses(
            google_id='gid-new-1',
            email='bob@example.com',
            name='Bob Smith',
            picture='https://example.com/bob.png',
        )
        with client.session_transaction() as sess:
            sess['oauth_state'] = 'state-1'
            sess['oauth_source'] = 'login'
        with patch('requests.post', return_value=token_resp), patch(
            'requests.get', return_value=userinfo_resp
        ):
            resp = client.get('/auth/google/callback?state=state-1&code=abc')
        self.assertEqual(resp.status_code, 302)

        # 3. Google OAuth login for existing Google user
        with client.session_transaction() as sess:
            sess['oauth_state'] = 'state-2'
            sess['oauth_source'] = 'login'
        with patch('requests.post', return_value=token_resp), patch(
            'requests.get', return_value=userinfo_resp
        ):
            resp = client.get('/auth/google/callback?state=state-2&code=def')
        self.assertEqual(resp.status_code, 302)

        # 4. Google OAuth linking an existing local email account
        link_token_resp, link_userinfo_resp = _mock_oauth_responses(
            google_id='gid-alice-1',
            email='alice@example.com',
            name='Alice',
            picture='https://example.com/alice.png',
        )
        with client.session_transaction() as sess:
            sess['oauth_state'] = 'state-3'
            sess['oauth_source'] = 'login'
        with patch('requests.post', return_value=link_token_resp), patch(
            'requests.get', return_value=link_userinfo_resp
        ):
            resp = client.get('/auth/google/callback?state=state-3&code=ghi')
        self.assertEqual(resp.status_code, 302)

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            users = {
                r['email']: dict(r)
                for r in conn.execute(
                    'SELECT email, auth_provider, google_id, profile_pic FROM users'
                )
            }
            self.assertEqual(users['bob@example.com']['auth_provider'], 'google')
            self.assertEqual(users['bob@example.com']['google_id'], 'gid-new-1')
            self.assertEqual(
                users['bob@example.com']['profile_pic'], 'https://example.com/bob.png'
            )
            self.assertEqual(users['alice@example.com']['google_id'], 'gid-alice-1')
            self.assertEqual(
                users['alice@example.com']['profile_pic'], 'https://example.com/alice.png'
            )
        finally:
            conn.close()

    def test_otp_forgot_verify_and_reset_password_flow_on_fresh_db(self):
        database.init_db()
        app = _build_test_app(self.session_dir)
        client = app.test_client()

        resp = client.post(
            '/auth/register',
            json={
                'username': 'charlie',
                'email': 'charlie@example.com',
                'password': 'OldPassword1',
                'confirm_password': 'OldPassword1',
            },
        )
        self.assertEqual(resp.status_code, 200)

        captured_otps = []

        def fake_send_otp(to_email, otp):
            captured_otps.append((to_email, otp))
            return True, None

        with patch('routes.auth_routes.send_otp_email', side_effect=fake_send_otp):
            resp = client.post(
                '/auth/forgot-password',
                json={'email': 'charlie@example.com'},
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(captured_otps), 1)
        otp = captured_otps[0][1]

        resp = client.post(
            '/auth/verify-otp',
            json={'email': 'charlie@example.com', 'otp': otp},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['success'])

        with patch(
            'routes.auth_routes.send_password_reset_confirmation',
            return_value=(True, None),
        ):
            resp = client.post(
                '/auth/reset-password',
                json={
                    'new_password': 'NewPassword2',
                    'confirm_password': 'NewPassword2',
                },
            )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['success'])

        # Login succeeds with the new password
        resp = client.post(
            '/auth/login',
            json={
                'email_or_username': 'charlie@example.com',
                'password': 'NewPassword2',
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()['success'])


if __name__ == '__main__':
    unittest.main()
