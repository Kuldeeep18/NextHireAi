"""Unit and integration tests for the SQLite sliding-window rate limiter."""

from __future__ import annotations

import io
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from werkzeug.datastructures import Headers

import app as app_module
from utils.rate_limiter import (
    DEFAULT_RATE_LIMITS,
    SlidingWindowRateLimiter,
    get_client_ip,
    parse_bool_env,
    parse_non_negative_int,
    parse_rate_limit,
    parse_trusted_proxies,
)


class FakeClock:
    """Deterministic injectable clock for sleep-free tests."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_request(remote_addr: str | None = '203.0.113.10', xff_values: list[str] | None = None):
    headers = Headers()
    for val in xff_values or []:
        headers.add('X-Forwarded-For', val)
    return SimpleNamespace(remote_addr=remote_addr, headers=headers)


# ---------------------------------------------------------------------------
# Spec & config parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ('spec', 'expected_count', 'expected_window', 'expected_raw'),
    [
        ('5/10s', 5, 10, '5/10s'),
        ('10/1m', 10, 60, '10/1m'),
        ('3/1h', 3, 3600, '3/1h'),
        ('100/2d', 100, 172800, '100/2d'),
        (' 7 / 15M ', 7, 900, '7/15m'),
    ],
)
def test_parse_rate_limit_valid(spec, expected_count, expected_window, expected_raw):
    rule = parse_rate_limit(spec)
    assert rule.count == expected_count
    assert rule.window_seconds == expected_window
    assert rule.raw == expected_raw


@pytest.mark.parametrize(
    'spec',
    ['', '   ', '0/1m', '5/0s', '-1/1m', '5/-1m', '1.5/1m', '5/m', '5/1w', 'invalid', None, 10],
)
def test_parse_rate_limit_invalid(spec):
    with pytest.raises(ValueError):
        parse_rate_limit(spec)


def test_parse_bool_and_int_and_proxies():
    assert parse_bool_env(True) is True
    assert parse_bool_env('false') is False
    assert parse_bool_env('0') is False
    assert parse_bool_env('YES') is True
    with pytest.raises(ValueError):
        parse_bool_env('maybe')

    assert parse_non_negative_int('0') == 0
    assert parse_non_negative_int('2') == 2
    with pytest.raises(ValueError):
        parse_non_negative_int('-1')
    with pytest.raises(ValueError):
        parse_non_negative_int(True)

    nets = parse_trusted_proxies('127.0.0.1, 10.0.0.0/8, ::1')
    assert len(nets) == 3
    with pytest.raises(ValueError):
        parse_trusted_proxies('not-an-ip')


# ---------------------------------------------------------------------------
# Client IP extraction (anti-spoofing)
# ---------------------------------------------------------------------------


def test_client_ip_ignores_xff_when_untrusted():
    req = _make_request('198.51.100.5', ['1.2.3.4, 5.6.7.8'])
    assert get_client_ip(req, trust_proxy_count=0, trusted_proxies=()) == '198.51.100.5'


def test_client_ip_count_mode_combines_headers_and_skips_malformed():
    req = _make_request('10.0.0.1', ['1.2.3.4, garbage', '203.0.113.9, invalid-ip'])
    # Valid hops from left to right: ['1.2.3.4', '203.0.113.9']
    assert get_client_ip(req, trust_proxy_count=1) == '203.0.113.9'
    assert get_client_ip(req, trust_proxy_count=2) == '1.2.3.4'
    # Fewer valid hops than configured trust count fails closed to remote_addr
    assert get_client_ip(req, trust_proxy_count=3) == '10.0.0.1'


def test_client_ip_cidr_mode_checks_remote_addr_and_walks_right_to_left():
    trusted = parse_trusted_proxies('10.0.0.0/8, 172.16.0.0/12, ::1')

    # Untrusted remote_addr: completely ignore X-Forwarded-For
    untrusted_req = _make_request('198.51.100.20', ['1.2.3.4'])
    assert get_client_ip(untrusted_req, trusted_proxies=trusted) == '198.51.100.20'

    # Trusted remote_addr with spoofed leftmost IP and internal hop
    trusted_req = _make_request('10.0.0.1', ['9.9.9.9, 203.0.113.42', '172.16.5.4'])
    assert get_client_ip(trusted_req, trusted_proxies=trusted) == '203.0.113.42'

    # IPv6 trusted proxy
    ipv6_req = _make_request('::1', ['2001:db8::10'])
    assert get_client_ip(ipv6_req, trusted_proxies=trusted) == '2001:db8::10'

    # All hops trusted returns leftmost trusted hop
    all_trusted = _make_request('10.0.0.1', ['10.0.0.5, 10.0.0.2'])
    assert get_client_ip(all_trusted, trusted_proxies=trusted) == '10.0.0.5'


# ---------------------------------------------------------------------------
# SlidingWindowRateLimiter core behavior
# ---------------------------------------------------------------------------


def test_sliding_window_denies_without_recording_and_accurate_retry_after():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowRateLimiter(storage_path=':memory:', time_fn=clock)
    rule = parse_rate_limit('3/60s')

    assert limiter.check_and_hit([('bucket:a', rule)]).allowed is True
    clock.advance(10)
    assert limiter.check_and_hit([('bucket:a', rule)]).allowed is True
    clock.advance(10)
    r3 = limiter.check_and_hit([('bucket:a', rule)])
    assert r3.allowed is True
    assert r3.remaining == 0

    # At t=1030, oldest hit was at t=1000 -> Retry-After = 30s
    clock.advance(10)
    r4 = limiter.check_and_hit([('bucket:a', rule)])
    assert r4.allowed is False
    assert r4.retry_after == 30
    assert r4.remaining == 0

    # Subsequent denied request at t=1045 must NOT extend lockout (Retry-After = 15s)
    clock.advance(15)
    r5 = limiter.check_and_hit([('bucket:a', rule)])
    assert r5.allowed is False
    assert r5.retry_after == 15

    # Exactly when oldest hit expires (t=1060), request is allowed again
    clock.advance(15)
    r6 = limiter.check_and_hit([('bucket:a', rule)])
    assert r6.allowed is True
    assert r6.remaining == 0

    # Verify only 3 rows exist (denied requests were never inserted)
    conn = limiter._get_connection()
    row_count = conn.execute('SELECT COUNT(*) FROM rate_limit_events').fetchone()[0]
    assert row_count == 3
    limiter.close()


def test_multi_bucket_check_is_atomic_no_partial_write():
    clock = FakeClock(2000.0)
    limiter = SlidingWindowRateLimiter(storage_path=':memory:', time_fn=clock)
    strict = parse_rate_limit('1/60s')
    loose = parse_rate_limit('5/60s')

    # Exhaust strict bucket B
    assert limiter.check_and_hit([('bucket:b', strict)]).allowed is True

    # Combined check on (A, B) must fail AND not write to A
    denied = limiter.check_and_hit([('bucket:a', loose), ('bucket:b', strict)])
    assert denied.allowed is False
    assert denied.violated_bucket == 'bucket:b'

    conn = limiter._get_connection()
    a_count = conn.execute(
        'SELECT COUNT(*) FROM rate_limit_events WHERE bucket_key = ?',
        ('bucket:a',),
    ).fetchone()[0]
    assert a_count == 0
    limiter.close()


def test_file_storage_wal_mode_auto_creates_parent_and_prunes(tmp_path):
    db_path = tmp_path / 'nested' / 'dir' / 'rate_limits.sqlite3'
    clock = FakeClock(5000.0)
    limiter = SlidingWindowRateLimiter(
        storage_path=str(db_path),
        time_fn=clock,
        prune_interval_seconds=10.0,
    )

    short_rule = parse_rate_limit('2/30s')
    long_rule = parse_rate_limit('2/3600s')

    assert limiter.check_and_hit([('short:1', short_rule)]).allowed is True
    assert limiter.check_and_hit([('long:1', long_rule)]).allowed is True
    assert db_path.exists()

    # Confirm WAL mode is enabled on disk-backed DB
    check_conn = sqlite3.connect(str(db_path))
    mode = check_conn.execute('PRAGMA journal_mode').fetchone()[0]
    check_conn.close()
    assert mode.lower() == 'wal'

    # Advance past short window (not long window) and trigger prune via another bucket
    clock.advance(40)
    assert limiter.check_and_hit([('other:1', short_rule)]).allowed is True

    check_conn = sqlite3.connect(str(db_path))
    remaining = [
        row[0] for row in check_conn.execute('SELECT bucket_key FROM rate_limit_events ORDER BY bucket_key')
    ]
    check_conn.close()
    assert remaining == ['long:1', 'other:1']
    limiter.close()


def test_reset_prefix_with_wildcard_escaping():
    clock = FakeClock(3000.0)
    limiter = SlidingWindowRateLimiter(storage_path=':memory:', time_fn=clock)
    rule = parse_rate_limit('5/60s')

    limiter.check_and_hit([('auth_login:1', rule)])
    limiter.check_and_hit([('authXlogin:1', rule)])
    limiter.check_and_hit([('cv_upload:1', rule)])

    # '_' must be treated literally, not as a wildcard
    deleted = limiter.reset('auth_')
    assert deleted == 1

    conn = limiter._get_connection()
    keys = [r[0] for r in conn.execute('SELECT bucket_key FROM rate_limit_events ORDER BY bucket_key')]
    assert keys == ['authXlogin:1', 'cv_upload:1']

    assert limiter.reset() == 2
    assert conn.execute('SELECT COUNT(*) FROM rate_limit_events').fetchone()[0] == 0
    limiter.close()


@pytest.mark.parametrize('use_memory', [True, False])
def test_concurrent_check_and_hit_has_no_race(tmp_path, use_memory):
    storage = ':memory:' if use_memory else str(tmp_path / 'concurrent.sqlite3')
    clock = FakeClock(4000.0)
    limiter = SlidingWindowRateLimiter(storage_path=storage, time_fn=clock)
    rule = parse_rate_limit('5/60s')

    total_threads = 16
    barrier = threading.Barrier(total_threads)
    results: list[bool] = []
    results_lock = threading.Lock()

    def worker():
        barrier.wait()
        res = limiter.check_and_hit([('shared:bucket', rule)])
        with results_lock:
            results.append(res.allowed)

    threads = [threading.Thread(target=worker) for _ in range(total_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(True) == 5
    assert results.count(False) == total_threads - 5
    limiter.close()


# ---------------------------------------------------------------------------
# Flask route integration tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def test_app(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module.database, 'init_db', lambda: None)
    db_path = tmp_path / 'app_rate_limits.sqlite3'
    config = {
        'TESTING': True,
        'SECRET_KEY': 'test-secret-key-for-rate-limiter',
        'SESSION_TYPE': 'filesystem',
        'SESSION_FILE_DIR': str(tmp_path / 'sessions'),
        'RATE_LIMIT_ENABLED': True,
        'RATE_LIMIT_STORAGE_PATH': str(db_path),
        'RATE_LIMIT_TRUST_PROXY_COUNT': 0,
        'RATE_LIMIT_TRUSTED_PROXIES': '',
        **{k: v for k, v in DEFAULT_RATE_LIMITS.items()},
    }
    flask_app = app_module.create_app(config)
    clock = FakeClock(1_700_000_000.0)
    flask_app.extensions['rate_limiter'].time_fn = clock
    flask_app._test_clock = clock  # type: ignore[attr-defined]
    yield flask_app
    flask_app.extensions['rate_limiter'].close()


def _login_session(client, user_id: int = 1):
    with client.session_transaction() as sess:
        sess['user_id'] = user_id
        sess['username'] = f'user{user_id}'
        sess['email'] = f'user{user_id}@example.com'


def test_create_app_rejects_invalid_rate_limit_spec(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module.database, 'init_db', lambda: None)
    with pytest.raises(ValueError):
        app_module.create_app(
            {
                'TESTING': True,
                'SESSION_FILE_DIR': str(tmp_path / 'sessions'),
                'RATE_LIMIT_STORAGE_PATH': ':memory:',
                'RATE_LIMIT_AUTH_LOGIN_IP': '0/1m',
            }
        )


def test_auth_login_limits_and_no_pii_in_db(test_app):
    test_app.config['RATE_LIMIT_AUTH_LOGIN_IP'] = '2/60s'
    test_app.config['RATE_LIMIT_AUTH_LOGIN_ACCOUNT'] = '10/60s'
    client = test_app.test_client()

    # GET renders are never rate limited
    for _ in range(4):
        assert client.get('/auth/login').status_code == 200

    # First 2 POST requests allowed (return 400 due to empty password, not 429)
    r1 = client.post(
        '/auth/login',
        json={'email_or_username': 'victim@example.com', 'password': ''},
        environ_base={'REMOTE_ADDR': '203.0.113.5'},
    )
    assert r1.status_code == 400
    assert 'X-RateLimit-Remaining' in r1.headers

    r2 = client.post(
        '/auth/login',
        json={'email_or_username': 'victim@example.com', 'password': ''},
        environ_base={'REMOTE_ADDR': '203.0.113.5'},
    )
    assert r2.status_code == 400

    # Spoofed X-Forwarded-For must NOT bypass IP limit when proxy trust is disabled
    r3 = client.post(
        '/auth/login',
        json={'email_or_username': 'victim@example.com', 'password': ''},
        headers={'X-Forwarded-For': '1.1.1.1'},
        environ_base={'REMOTE_ADDR': '203.0.113.5'},
    )
    assert r3.status_code == 429
    body = r3.get_json()
    assert body['success'] is False
    assert 'retry_after' in body
    assert int(r3.headers['Retry-After']) == 60

    # Verify raw email and raw IP are NOT stored in SQLite
    conn = sqlite3.connect(test_app.config['RATE_LIMIT_STORAGE_PATH'])
    stored_keys = [row[0] for row in conn.execute('SELECT bucket_key FROM rate_limit_events')]
    conn.close()
    assert stored_keys
    assert all('victim@example.com' not in key for key in stored_keys)
    assert all('203.0.113.5' not in key for key in stored_keys)

    # Malformed JSON body does not crash the decorator
    test_app.extensions['rate_limiter'].reset()
    bad_json = client.post(
        '/auth/login',
        data='{not valid json',
        content_type='application/json',
        environ_base={'REMOTE_ADDR': '203.0.113.6'},
    )
    assert bad_json.status_code != 429


def test_auth_otp_and_register_limits_including_rotating_ips(test_app):
    test_app.config['RATE_LIMIT_TRUST_PROXY_COUNT'] = 1
    test_app.config['RATE_LIMIT_AUTH_REGISTER_IP'] = '1/60s'
    test_app.config['RATE_LIMIT_AUTH_FORGOT_PASSWORD_IP'] = '10/60s'
    test_app.config['RATE_LIMIT_AUTH_FORGOT_PASSWORD_EMAIL'] = '2/3600s'
    test_app.config['RATE_LIMIT_AUTH_VERIFY_OTP_IP'] = '10/60s'
    test_app.config['RATE_LIMIT_AUTH_VERIFY_OTP_EMAIL'] = '2/900s'
    test_app.config['RATE_LIMIT_AUTH_RESEND_OTP_IP'] = '10/60s'
    test_app.config['RATE_LIMIT_AUTH_RESEND_OTP_EMAIL'] = '1/3600s'
    client = test_app.test_client()

    # Register limit
    assert client.post('/auth/register', json={'username': 'ab'}).status_code == 400
    reg_429 = client.post('/auth/register', json={'username': 'ab'})
    assert reg_429.status_code == 429
    assert int(reg_429.headers['Retry-After']) >= 1

    # Verify OTP email bucket blocks brute force across rotating client IPs
    for i, ip in enumerate(['198.51.100.1', '198.51.100.2']):
        resp = client.post(
            '/auth/verify-otp',
            json={'email': 'user@example.com', 'otp': 'abc'},
            headers={'X-Forwarded-For': ip},
        )
        assert resp.status_code == 400, f'attempt {i} should hit validation'

    otp_429 = client.post(
        '/auth/verify-otp',
        json={'email': 'USER@Example.COM', 'otp': 'abc'},
        headers={'X-Forwarded-For': '198.51.100.3'},
    )
    assert otp_429.status_code == 429
    assert int(otp_429.headers['Retry-After']) == 900

    # Forgot-password email bucket
    for ip in ['198.51.100.1', '198.51.100.2']:
        assert (
            client.post(
                '/auth/forgot-password',
                json={'email': 'bad-email'},
                headers={'X-Forwarded-For': ip},
            ).status_code
            == 400
        )
    assert (
        client.post(
            '/auth/forgot-password',
            json={'email': 'bad-email'},
            headers={'X-Forwarded-For': '198.51.100.3'},
        ).status_code
        == 429
    )

    # Resend OTP email bucket
    with patch('routes.auth_routes.get_db_connection') as mock_db:
        cursor = MagicMock()
        cursor.fetchone.side_effect = [{'count': 0}, None]
        conn = MagicMock()
        conn.cursor.return_value = cursor
        mock_db.return_value = conn

        first = client.post(
            '/auth/resend-otp',
            json={'email': 'target@example.com'},
            headers={'X-Forwarded-For': '198.51.100.1'},
        )
        assert first.status_code == 404

    second = client.post(
        '/auth/resend-otp',
        json={'email': 'target@example.com'},
        headers={'X-Forwarded-For': '198.51.100.2'},
    )
    assert second.status_code == 429
    assert int(second.headers['Retry-After']) == 3600


def test_cv_endpoints_limit_per_user_and_unauth_does_not_consume(test_app):
    test_app.config['RATE_LIMIT_CV_UPLOAD_USER'] = '1/60s'
    test_app.config['RATE_LIMIT_CV_REPARSE_USER'] = '1/60s'
    test_app.config['RATE_LIMIT_CV_AI_GENERATE_USER'] = '1/60s'
    client = test_app.test_client()

    # Unauthenticated request returns 401 and must NOT consume user quota
    assert client.post('/cv/ai-generate', json={}).status_code == 401

    _login_session(client, user_id=42)

    # GET /cv/upload page is not rate limited
    assert client.get('/cv/upload').status_code == 200

    # /cv/upload
    assert client.post('/cv/upload').status_code == 400
    upload_429 = client.post('/cv/upload')
    assert upload_429.status_code == 429
    assert 'Retry-After' in upload_429.headers

    # /cv/reparse/<cv_id>
    with patch('routes.cv_routes.get_db_connection') as mock_db:
        cursor = MagicMock()
        cursor.fetchone.return_value = None
        conn = MagicMock()
        conn.cursor.return_value = cursor
        mock_db.return_value = conn
        assert client.post('/cv/reparse/99').status_code == 404
    assert client.post('/cv/reparse/99').status_code == 429

    # /cv/ai-generate
    assert client.post('/cv/ai-generate', json={}).status_code == 400
    assert client.post('/cv/ai-generate', json={}).status_code == 429

    # Different user has independent quota
    other_client = test_app.test_client()
    _login_session(other_client, user_id=99)
    assert other_client.post('/cv/ai-generate', json={}).status_code == 400


@pytest.mark.parametrize(
    ('endpoint', 'config_key', 'payload', 'is_multipart', 'expected_status'),
    [
        ('/interview-prep/generate', 'RATE_LIMIT_INTERVIEW_GENERATE_USER', {'role': ''}, False, 400),
        ('/interview-prep/live/start', 'RATE_LIMIT_INTERVIEW_LIVE_START_USER', {'role': ''}, False, 400),
        ('/interview-prep/live/answer', 'RATE_LIMIT_INTERVIEW_LIVE_ANSWER_USER', {'session_id': '', 'answer': ''}, False, 400),
        ('/interview-prep/live/interact', 'RATE_LIMIT_INTERVIEW_LIVE_INTERACT_USER', {'session_id': '', 'message': ''}, False, 400),
        ('/interview-prep/live/finish', 'RATE_LIMIT_INTERVIEW_LIVE_FINISH_USER', {'session_id': ''}, False, 404),
        ('/interview-prep/live/transcribe', 'RATE_LIMIT_INTERVIEW_TRANSCRIBE_USER', {'audio': (io.BytesIO(b''), 'empty.webm')}, True, 400),
    ],
)
def test_interview_prep_ai_and_audio_endpoints_rate_limited(test_app, endpoint, config_key, payload, is_multipart, expected_status):
    test_app.config[config_key] = '1/60s'
    client = test_app.test_client()
    _login_session(client, user_id=7)

    # Read-only page stays unaffected
    for _ in range(3):
        assert client.get('/interview-prep/').status_code == 200

    if is_multipart:
        first = client.post(endpoint, data=payload, content_type='multipart/form-data')
        second = client.post(endpoint, data={'audio': (io.BytesIO(b''), 'empty.webm')}, content_type='multipart/form-data')
    else:
        first = client.post(endpoint, json=payload)
        second = client.post(endpoint, json=payload)

    assert first.status_code == expected_status
    assert second.status_code == 429
    assert int(second.headers['Retry-After']) == 60


def test_rate_limit_disabled_flag_and_reset(test_app):
    test_app.config['RATE_LIMIT_AUTH_LOGIN_IP'] = '1/60s'
    client = test_app.test_client()

    assert client.post('/auth/login', json={'email_or_username': 'a', 'password': ''}).status_code == 400
    assert client.post('/auth/login', json={'email_or_username': 'a', 'password': ''}).status_code == 429

    # Reset restores access cleanly
    test_app.extensions['rate_limiter'].reset('auth_login:')
    assert client.post('/auth/login', json={'email_or_username': 'a', 'password': ''}).status_code == 400

    # Disabling bypasses limits completely
    test_app.config['RATE_LIMIT_ENABLED'] = False
    for _ in range(3):
        assert client.post('/auth/login', json={'email_or_username': 'a', 'password': ''}).status_code == 400

