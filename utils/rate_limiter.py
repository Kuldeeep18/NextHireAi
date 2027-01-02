"""
Configurable SQLite-backed sliding-window rate limiter for NextHire AI.

Features:
- Zero external dependencies (Python stdlib sqlite3 + threading + ipaddress).
- Supports WAL mode + BEGIN IMMEDIATE transactions for thread- and
  multi-worker-safe atomic checks across a shared host filesystem.
- Supports ':memory:' storage (serialized with a process-local lock) for tests.
- Atomic multi-bucket check_and_hit(): denied requests never record a hit,
  preventing lockout extension and ensuring accurate Retry-After headers.
- Anti-spoofing client IP extraction that ignores X-Forwarded-For unless
  explicit proxy trust (count or trusted IP/CIDR allowlist) is configured.
- HMAC-SHA256 hashing of dynamic identifiers so raw emails/PII/IPs are never
  stored in the limiter SQLite database.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import math
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import wraps

from flask import current_app, g, jsonify, request, session

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

_RATE_SPEC_RE = re.compile(r'^\s*(\d+)\s*/\s*(\d+)\s*([smhdSMHD])\s*$')
_UNIT_SECONDS = {
    's': 1,
    'm': 60,
    'h': 3600,
    'd': 86400,
}

DEFAULT_RATE_LIMITS: dict[str, str] = {
    'RATE_LIMIT_AUTH_LOGIN_IP': '10/1m',
    'RATE_LIMIT_AUTH_LOGIN_ACCOUNT': '10/5m',
    'RATE_LIMIT_AUTH_REGISTER_IP': '5/15m',
    'RATE_LIMIT_AUTH_FORGOT_PASSWORD_IP': '5/15m',
    'RATE_LIMIT_AUTH_FORGOT_PASSWORD_EMAIL': '3/1h',
    'RATE_LIMIT_AUTH_VERIFY_OTP_IP': '10/15m',
    'RATE_LIMIT_AUTH_VERIFY_OTP_EMAIL': '5/15m',
    'RATE_LIMIT_AUTH_RESEND_OTP_IP': '5/15m',
    'RATE_LIMIT_AUTH_RESEND_OTP_EMAIL': '3/1h',
    'RATE_LIMIT_CV_UPLOAD_USER': '5/10m',
    'RATE_LIMIT_CV_REPARSE_USER': '10/10m',
    'RATE_LIMIT_CV_AI_GENERATE_USER': '15/10m',
    'RATE_LIMIT_INTERVIEW_GENERATE_USER': '5/10m',
    'RATE_LIMIT_INTERVIEW_LIVE_START_USER': '5/10m',
    'RATE_LIMIT_INTERVIEW_LIVE_ANSWER_USER': '30/10m',
    'RATE_LIMIT_INTERVIEW_LIVE_INTERACT_USER': '20/10m',
    'RATE_LIMIT_INTERVIEW_LIVE_FINISH_USER': '10/10m',
    'RATE_LIMIT_INTERVIEW_TRANSCRIBE_USER': '15/10m',
}


@dataclass(frozen=True)
class RateLimitRule:
    """Parsed sliding-window rate limit specification."""

    count: int
    window_seconds: int
    raw: str


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of an atomic rate limit check (and conditional hit)."""

    allowed: bool
    limit: int
    remaining: int
    reset_at: float
    retry_after: int
    violated_bucket: str | None = None


def parse_rate_limit(spec: str) -> RateLimitRule:
    """Parse '<count>/<amount><s|m|h|d>' into a RateLimitRule.

    Raises ValueError for malformed specs or non-positive counts/amounts.
    """
    if not isinstance(spec, str):
        raise ValueError(f'Rate limit spec must be a string, got {type(spec).__name__}')  # noqa: TRY004

    match = _RATE_SPEC_RE.match(spec)
    if not match:
        raise ValueError(
            f'Invalid rate limit spec {spec!r}; expected "<count>/<amount><s|m|h|d>" '
            '(for example "10/1m" or "3/1h")'
        )

    count = int(match.group(1))
    amount = int(match.group(2))
    unit = match.group(3).lower()

    if count <= 0 or amount <= 0:
        raise ValueError(
            f'Invalid rate limit spec {spec!r}; count and window amount must be positive integers'
        )

    window_seconds = amount * _UNIT_SECONDS[unit]
    return RateLimitRule(count=count, window_seconds=window_seconds, raw=f'{count}/{amount}{unit}')


def parse_bool_env(value: bool | str | int | None, default: bool = True) -> bool:
    """Parse a boolean configuration value strictly."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value)
        raise ValueError(f'Invalid boolean value: {value!r}')
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ('true', '1', 'yes', 'on'):
            return True
        if normalized in ('false', '0', 'no', 'off'):
            return False
    raise ValueError(f'Invalid boolean value: {value!r}')


def parse_non_negative_int(value: int | str | None, default: int = 0, name: str = 'value') -> int:
    """Parse a non-negative integer config value."""
    if value is None or value == '':
        return default
    if isinstance(value, bool):
        raise ValueError(f'{name} must be a non-negative integer, got {value!r}')  # noqa: TRY004
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{name} must be a non-negative integer, got {value!r}') from exc
    if parsed < 0:
        raise ValueError(f'{name} must be >= 0, got {parsed}')
    return parsed


def parse_trusted_proxies(raw: str | Sequence[str] | None) -> tuple[IPNetwork, ...]:
    """Parse comma-separated IP addresses or CIDRs into network objects."""
    if not raw:
        return ()

    items: Iterable[str]
    if isinstance(raw, str):
        items = raw.split(',')
    else:
        items = raw

    networks: list[IPNetwork] = []
    for item in items:
        entry = str(item).strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError as exc:
            raise ValueError(f'Invalid trusted proxy IP/CIDR {entry!r}') from exc
    return tuple(networks)


def _normalize_ip(raw: str | None) -> str | None:
    """Return canonical IP string if valid, otherwise None."""
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def _extract_xff_ips(header_values: Sequence[str]) -> list[str]:
    """Combine multiple X-Forwarded-For headers and return valid IP strings."""
    ips: list[str] = []
    for header in header_values:
        for part in header.split(','):
            normalized = _normalize_ip(part)
            if normalized is not None:
                ips.append(normalized)
    return ips


def get_client_ip(
    req=None,
    trust_proxy_count: int = 0,
    trusted_proxies: Sequence[IPNetwork] = (),
) -> str:
    """Extract client IP safely without blindly trusting spoofed headers.

    - When proxy trust is disabled (count == 0 and no trusted_proxies),
      ignores X-Forwarded-For completely and returns validated remote_addr.
    - When trusted_proxies is configured, X-Forwarded-For is only trusted if
      remote_addr itself belongs to trusted_proxies, then walked right-to-left
      to find the first untrusted hop (optionally capped by trust_proxy_count).
    - When only trust_proxy_count > 0 is configured, combines duplicate
      X-Forwarded-For headers, skips malformed entries, and picks the Nth hop
      from the right (failing closed to remote_addr if fewer than N hops exist).
    """
    active_req = req if req is not None else request
    remote_ip = _normalize_ip(getattr(active_req, 'remote_addr', None))

    if trust_proxy_count <= 0 and not trusted_proxies:
        return remote_ip or 'unknown'

    xff_headers = active_req.headers.getlist('X-Forwarded-For')
    if not xff_headers:
        return remote_ip or 'unknown'

    if trusted_proxies:
        if remote_ip is None:
            return 'unknown'
        remote_addr_obj = ipaddress.ip_address(remote_ip)
        if not any(remote_addr_obj in net for net in trusted_proxies):
            return remote_ip

        xff_ips = _extract_xff_ips(xff_headers)
        if not xff_ips:
            return remote_ip

        candidate = remote_ip
        for hops_skipped, ip_str in enumerate(reversed(xff_ips), start=1):
            ip_obj = ipaddress.ip_address(ip_str)
            candidate = ip_str
            if not any(ip_obj in net for net in trusted_proxies):
                return ip_str
            if trust_proxy_count > 0 and hops_skipped >= trust_proxy_count:
                break
        return candidate

    # Count-only proxy trust mode
    xff_ips = _extract_xff_ips(xff_headers)
    if len(xff_ips) < trust_proxy_count:
        return remote_ip or 'unknown'
    return xff_ips[-trust_proxy_count]


def hash_identifier(value: str, secret: str) -> str:
    """Hash dynamic bucket identifiers with HMAC-SHA256 so no PII is stored."""
    key_bytes = (secret or 'nexthire-rate-limit-default-key').encode('utf-8')
    return hmac.new(key_bytes, value.encode('utf-8'), hashlib.sha256).hexdigest()


class SlidingWindowRateLimiter:
    """SQLite-backed sliding-window log rate limiter with atomic multi-bucket checks."""

    def __init__(
        self,
        storage_path: str = 'instance/rate_limits.sqlite3',
        time_fn: Callable[[], float] = time.time,
        prune_interval_seconds: float = 60.0,
        busy_timeout_ms: int = 5000,
    ) -> None:
        self.storage_path = storage_path
        self.time_fn = time_fn
        self.prune_interval_seconds = max(0.0, float(prune_interval_seconds))
        self.busy_timeout_ms = max(100, int(busy_timeout_ms))
        self._is_memory = storage_path == ':memory:' or storage_path.startswith('file::memory:')
        self._lock = threading.RLock()
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._memory_conn: sqlite3.Connection | None = None
        self._schema_initialized = False
        self._last_prune_at: float | None = None

    def _open_connection(self) -> sqlite3.Connection:
        if not self._is_memory:
            parent_dir = os.path.dirname(os.path.abspath(self.storage_path))
            if parent_dir:
                os.makedirs(parent_dir, exist_ok=True)

        conn = sqlite3.connect(
            self.storage_path,
            timeout=self.busy_timeout_ms / 1000.0,
            isolation_level=None,
            check_same_thread=not self._is_memory,
            uri=self._is_memory and self.storage_path.startswith('file:'),
        )
        conn.execute(f'PRAGMA busy_timeout = {self.busy_timeout_ms}')
        if not self._is_memory:
            conn.execute('PRAGMA journal_mode = WAL')
            conn.execute('PRAGMA synchronous = NORMAL')
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        if self._schema_initialized:
            return
        conn.execute(
            '''
            CREATE TABLE IF NOT EXISTS rate_limit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bucket_key TEXT NOT NULL,
                timestamp REAL NOT NULL,
                expires_at REAL NOT NULL
            )
            '''
        )
        conn.execute(
            '''
            CREATE INDEX IF NOT EXISTS idx_rate_limit_bucket_ts
            ON rate_limit_events (bucket_key, timestamp)
            '''
        )
        conn.execute(
            '''
            CREATE INDEX IF NOT EXISTS idx_rate_limit_expires
            ON rate_limit_events (expires_at)
            '''
        )
        self._schema_initialized = True

    def _get_connection(self) -> sqlite3.Connection:
        if self._is_memory:
            if self._memory_conn is None:
                self._memory_conn = self._open_connection()
                self._connections.append(self._memory_conn)
            self._ensure_schema(self._memory_conn)
            return self._memory_conn

        conn: sqlite3.Connection | None = getattr(self._local, 'conn', None)
        if conn is None:
            conn = self._open_connection()
            self._local.conn = conn
            self._connections.append(conn)
        self._ensure_schema(conn)
        return conn

    def check_and_hit(self, buckets: Sequence[tuple[str, RateLimitRule]]) -> RateLimitResult:
        """Atomically evaluate all buckets and record a hit only if all allow.

        Rejected requests do not record timestamps, so lockouts are never extended
        and Retry-After reflects the exact time until a slot frees up.
        """
        if not buckets:
            now = float(self.time_fn())
            return RateLimitResult(
                allowed=True,
                limit=0,
                remaining=0,
                reset_at=now,
                retry_after=0,
            )

        with self._lock:
            conn = self._get_connection()
            now = float(self.time_fn())
            conn.execute('BEGIN IMMEDIATE')
            try:
                # Periodically prune globally expired events across all buckets.
                if (
                    self._last_prune_at is None
                    or now < self._last_prune_at
                    or (now - self._last_prune_at) >= self.prune_interval_seconds
                ):
                    conn.execute('DELETE FROM rate_limit_events WHERE expires_at <= ?', (now,))
                    self._last_prune_at = now

                denied = False
                max_wait = 0.0
                violated_bucket: str | None = None
                violated_limit = 0
                min_remaining: int | None = None
                min_limit: int | None = None
                max_reset_at = now

                for bucket_key, rule in buckets:
                    window_start = now - rule.window_seconds
                    conn.execute(
                        'DELETE FROM rate_limit_events WHERE bucket_key = ? AND timestamp <= ?',
                        (bucket_key, window_start),
                    )
                    count_row = conn.execute(
                        'SELECT COUNT(*) FROM rate_limit_events WHERE bucket_key = ? AND timestamp > ?',
                        (bucket_key, window_start),
                    ).fetchone()
                    current_count = int(count_row[0]) if count_row else 0

                    if min_limit is None or rule.count < min_limit:
                        min_limit = rule.count

                    if current_count >= rule.count:
                        offset = current_count - rule.count
                        ts_row = conn.execute(
                            '''
                            SELECT timestamp FROM rate_limit_events
                            WHERE bucket_key = ? AND timestamp > ?
                            ORDER BY timestamp ASC
                            LIMIT 1 OFFSET ?
                            ''',
                            (bucket_key, window_start, offset),
                        ).fetchone()
                        oldest_ts = float(ts_row[0]) if ts_row else now
                        bucket_reset_at = oldest_ts + rule.window_seconds
                        wait_seconds = max(0.0, bucket_reset_at - now)
                        if not denied or wait_seconds > max_wait:
                            denied = True
                            max_wait = wait_seconds
                            violated_bucket = bucket_key
                            violated_limit = rule.count
                        max_reset_at = max(max_reset_at, bucket_reset_at)
                    else:
                        remaining_after_hit = rule.count - (current_count + 1)
                        if min_remaining is None or remaining_after_hit < min_remaining:
                            min_remaining = remaining_after_hit
                        bucket_reset_at = now + rule.window_seconds
                        max_reset_at = max(max_reset_at, bucket_reset_at)

                if denied:
                    conn.execute('COMMIT')
                    retry_after = max(1, math.ceil(max_wait))
                    return RateLimitResult(
                        allowed=False,
                        limit=violated_limit,
                        remaining=0,
                        reset_at=now + retry_after,
                        retry_after=retry_after,
                        violated_bucket=violated_bucket,
                    )

                conn.executemany(
                    'INSERT INTO rate_limit_events (bucket_key, timestamp, expires_at) VALUES (?, ?, ?)',
                    [(bucket_key, now, now + rule.window_seconds) for bucket_key, rule in buckets],
                )
                conn.execute('COMMIT')
                return RateLimitResult(
                    allowed=True,
                    limit=min_limit if min_limit is not None else 0,
                    remaining=min_remaining if min_remaining is not None else 0,
                    reset_at=max_reset_at,
                    retry_after=0,
                )
            except Exception:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise

    def reset(self, prefix: str | None = None) -> int:
        """Delete stored rate-limit events (all rows or those matching prefix)."""
        with self._lock:
            conn = self._get_connection()
            conn.execute('BEGIN IMMEDIATE')
            try:
                if prefix is None:
                    cursor = conn.execute('DELETE FROM rate_limit_events')
                    self._last_prune_at = None
                else:
                    escaped = prefix.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
                    cursor = conn.execute(
                        "DELETE FROM rate_limit_events WHERE bucket_key LIKE ? ESCAPE '\\'",
                        (f'{escaped}%',),
                    )
                conn.execute('COMMIT')
                return int(cursor.rowcount)
            except Exception:
                try:
                    conn.execute('ROLLBACK')
                except sqlite3.Error:
                    pass
                raise

    def close(self) -> None:
        """Close all open SQLite connections managed by this limiter."""
        with self._lock:
            for conn in self._connections:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._connections.clear()
            self._memory_conn = None
            self._local = threading.local()
            self._schema_initialized = False


def init_rate_limiter(app, *, register_after_request: bool = True) -> SlidingWindowRateLimiter:
    """Validate configuration and attach the SQLite rate limiter to the Flask app."""
    # Validate boolean and proxy config eagerly so misconfiguration fails fast.
    enabled = parse_bool_env(app.config.get('RATE_LIMIT_ENABLED', True), default=True)
    app.config['RATE_LIMIT_ENABLED'] = enabled

    trust_proxy_count = parse_non_negative_int(
        app.config.get('RATE_LIMIT_TRUST_PROXY_COUNT', 0),
        default=0,
        name='RATE_LIMIT_TRUST_PROXY_COUNT',
    )
    app.config['RATE_LIMIT_TRUST_PROXY_COUNT'] = trust_proxy_count

    trusted_proxies = parse_trusted_proxies(app.config.get('RATE_LIMIT_TRUSTED_PROXIES', ''))
    app.config['RATE_LIMIT_TRUSTED_PROXIES_PARSED'] = trusted_proxies

    for config_key, default_spec in DEFAULT_RATE_LIMITS.items():
        raw_spec = app.config.get(config_key, default_spec)
        app.config[config_key] = parse_rate_limit(raw_spec).raw

    storage_path = str(app.config.get('RATE_LIMIT_STORAGE_PATH') or 'instance/rate_limits.sqlite3')
    app.config['RATE_LIMIT_STORAGE_PATH'] = storage_path

    limiter = SlidingWindowRateLimiter(storage_path=storage_path)
    app.extensions['rate_limiter'] = limiter

    if register_after_request and not app.extensions.get('_rate_limiter_hook_registered'):
        @app.after_request
        def _attach_rate_limit_headers(response):
            headers = getattr(g, '_rate_limit_headers', None)
            if headers:
                for header_name, header_value in headers.items():
                    response.headers.setdefault(header_name, str(header_value))
            return response
        app.extensions['_rate_limiter_hook_registered'] = True

    return limiter


def _extract_request_identifier(field_names: Sequence[str]) -> str | None:
    """Safely extract and normalize a request identifier (e.g., email/username)."""
    payload = request.get_json(silent=True) if request.is_json else None
    source = payload if isinstance(payload, dict) else request.form

    for field_name in field_names:
        raw_value = source.get(field_name)
        if raw_value is None:
            continue
        if not isinstance(raw_value, str):
            continue
        normalized = raw_value.strip().lower()
        if normalized:
            return normalized
    return None


def _get_rule(config_key: str) -> RateLimitRule:
    raw_spec = current_app.config.get(config_key, DEFAULT_RATE_LIMITS.get(config_key))
    return parse_rate_limit(raw_spec)


def _get_limiter_from_app() -> SlidingWindowRateLimiter:
    limiter = current_app.extensions.get('rate_limiter')
    if limiter is None:
        limiter = init_rate_limiter(current_app, register_after_request=False)
    return limiter


def _get_active_trusted_proxies() -> tuple[IPNetwork, ...]:
    raw_value = current_app.config.get('RATE_LIMIT_TRUSTED_PROXIES', '')
    if not raw_value:
        return ()
    return parse_trusted_proxies(raw_value)


def rate_limit(
    namespace: str,
    *,
    ip_config_key: str | None = None,
    identifier_config_key: str | None = None,
    identifier_fields: Sequence[str] = (),
    identifier_label: str = 'id',
    user_config_key: str | None = None,
    methods: Sequence[str] = ('POST',),
):
    """Decorator enforcing atomic sliding-window rate limits on a Flask view."""
    allowed_methods = {m.upper() for m in methods}

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if request.method.upper() not in allowed_methods:
                return view_func(*args, **kwargs)

            if not parse_bool_env(current_app.config.get('RATE_LIMIT_ENABLED', True), default=True):
                return view_func(*args, **kwargs)

            secret = str(current_app.config.get('SECRET_KEY', ''))
            trust_proxy_count = parse_non_negative_int(
                current_app.config.get('RATE_LIMIT_TRUST_PROXY_COUNT', 0),
                default=0,
                name='RATE_LIMIT_TRUST_PROXY_COUNT',
            )
            trusted_proxies = _get_active_trusted_proxies()
            client_ip = get_client_ip(
                request,
                trust_proxy_count=trust_proxy_count,
                trusted_proxies=trusted_proxies,
            )

            buckets: list[tuple[str, RateLimitRule]] = []

            if ip_config_key:
                rule = _get_rule(ip_config_key)
                ip_hash = hash_identifier(client_ip, secret)
                buckets.append((f'{namespace}:ip:{ip_hash}', rule))

            if identifier_config_key and identifier_fields:
                identifier = _extract_request_identifier(identifier_fields)
                if identifier:
                    rule = _get_rule(identifier_config_key)
                    id_hash = hash_identifier(identifier, secret)
                    buckets.append((f'{namespace}:{identifier_label}:{id_hash}', rule))

            if user_config_key:
                rule = _get_rule(user_config_key)
                user_id = session.get('user_id')
                if user_id is not None:
                    user_hash = hash_identifier(str(user_id), secret)
                    buckets.append((f'{namespace}:user:{user_hash}', rule))
                else:
                    ip_hash = hash_identifier(client_ip, secret)
                    buckets.append((f'{namespace}:ip:{ip_hash}', rule))

            if not buckets:
                return view_func(*args, **kwargs)

            limiter = _get_limiter_from_app()
            result = limiter.check_and_hit(buckets)

            headers = {
                'X-RateLimit-Limit': str(result.limit),
                'X-RateLimit-Remaining': str(result.remaining),
                'X-RateLimit-Reset': str(math.ceil(result.reset_at)),
            }

            if not result.allowed:
                headers['Retry-After'] = str(result.retry_after)
                response = jsonify(
                    {
                        'success': False,
                        'error': (
                            f'Too many requests. Please try again in '
                            f'{result.retry_after} second(s).'
                        ),
                        'retry_after': result.retry_after,
                    }
                )
                response.status_code = 429
                for header_name, header_value in headers.items():
                    response.headers[header_name] = header_value
                return response

            g._rate_limit_headers = headers
            res = view_func(*args, **kwargs)
            if not current_app.extensions.get('_rate_limiter_hook_registered'):
                response = current_app.make_response(res)
                for header_name, header_value in headers.items():
                    response.headers.setdefault(header_name, str(header_value))
                return response
            return res

        return wrapped

    return decorator
