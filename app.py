"""
NextHire AI - Main Application Entry Point
Production-grade Flask application with proper architecture
"""

from flask import Flask, render_template, session, redirect, url_for
from flask_session import Session
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv()

DEFAULT_SECRET_KEY = 'skillmatrix-platform-secret-key-2024'
INSECURE_SECRET_KEYS = {
    '',
    DEFAULT_SECRET_KEY,
    'your-secret-key-here-change-in-production',
}


def parse_bool_env(name, default=False):
    """Parse a boolean environment variable (supports true/1/yes/on and false/0/no/off)."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in {'1', 'true', 'yes', 'on'}:
        return True
    if normalized in {'0', 'false', 'no', 'off'}:
        return False
    return default


def _is_test_runner():
    """Return True when the current process was launched by unittest or pytest."""
    if os.environ.get('PYTEST_CURRENT_TEST'):
        return True
    argv0 = sys.argv[0] if sys.argv else ''
    base = os.path.basename(argv0)
    if base in {'pytest', 'py.test'}:
        return True
    main_mod = sys.modules.get('__main__')
    main_file = (getattr(main_mod, '__file__', '') or '').replace('\\', '/')
    if 'unittest' in sys.modules and (
        main_file.endswith('/unittest/__main__.py') or base.startswith('test_')
    ):
        return True
    if 'pytest' in sys.modules and main_file.endswith('/pytest/__main__.py'):
        return True
    return False


def get_run_config():
    """Build Flask app.run() keyword arguments from environment variables."""
    return {
        'debug': parse_bool_env('FLASK_DEBUG', default=False),
        'host': os.environ.get('HOST', '0.0.0.0'),
        'port': int(os.environ.get('PORT', '5000')),
    }


# Import blueprints
from routes.auth_routes import auth_bp
from routes.cv_routes import cv_bp
from routes.analysis_routes import analysis_bp
from routes.dashboard_routes import dashboard_bp
from routes.roadmap_routes import roadmap_bp
from routes.interview_prep_routes import interview_prep_bp

# Import database initialization
from data import database
from utils.rate_limiter import DEFAULT_RATE_LIMITS, init_rate_limiter


def create_app(test_config=None):
    """Application factory pattern for Flask app creation"""
    app = Flask(__name__)

    overrides = test_config or {}
    debug_enabled = overrides.get('DEBUG', parse_bool_env('FLASK_DEBUG', default=False))
    raw_testing_env = os.environ.get('TESTING')
    testing_explicitly_set = 'TESTING' in overrides or (
        raw_testing_env is not None and bool(raw_testing_env.strip())
    )
    testing_enabled = overrides.get('TESTING', parse_bool_env('TESTING', default=False))

    # ========================================================================
    # CRITICAL: Flask Session Configuration for OAuth
    # ========================================================================
    raw_secret_key = (
        overrides['SECRET_KEY']
        if 'SECRET_KEY' in overrides
        else os.environ.get('SECRET_KEY')
    )
    secret_key = raw_secret_key.strip() if isinstance(raw_secret_key, str) else ''

    allow_default_secret = (
        bool(debug_enabled)
        or bool(testing_enabled)
        or (not testing_explicitly_set and _is_test_runner())
    )

    if secret_key in INSECURE_SECRET_KEYS:
        if not allow_default_secret:
            raise RuntimeError(
                'SECRET_KEY must be set to a strong, non-default value when '
                'FLASK_DEBUG is false and TESTING is not enabled.'
            )
        secret_key = DEFAULT_SECRET_KEY

    # Use a CONSTANT SECRET_KEY (not random) - required for session persistence
    app.config['SECRET_KEY'] = secret_key
    app.config['DEBUG'] = bool(debug_enabled)
    app.config['TESTING'] = bool(testing_enabled)

    # Session configuration - CRITICAL for OAuth state parameter
    app.config['SESSION_TYPE'] = 'filesystem'  # Store sessions on filesystem
    app.config['SESSION_PERMANENT'] = True  # Make session permanent to persist across redirects
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # Allow cookies on OAuth redirects
    app.config['SESSION_COOKIE_SECURE'] = parse_bool_env('SESSION_COOKIE_SECURE', default=False)
    app.config['SESSION_COOKIE_HTTPONLY'] = True  # Prevent XSS attacks

    app.config['SESSION_COOKIE_NAME'] = 'skillmatrix_session'  # Custom session cookie name
    app.config['SESSION_COOKIE_PATH'] = '/'  # Cookie available for all paths
    app.config['SESSION_FILE_THRESHOLD'] = 500  # Max number of sessions to store
    app.config['SESSION_REFRESH_EACH_REQUEST'] = True  # Refresh session on each request

    # Upload configuration
    app.config['UPLOAD_FOLDER'] = 'uploads'
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max file size

    # Google OAuth Configuration
    app.config['GOOGLE_CLIENT_ID'] = os.environ.get('GOOGLE_CLIENT_ID', '')
    app.config['GOOGLE_CLIENT_SECRET'] = os.environ.get('GOOGLE_CLIENT_SECRET', '')
    app.config['GOOGLE_REDIRECT_URI'] = os.environ.get('GOOGLE_REDIRECT_URI', '')
    app.config['GOOGLE_REDIRECT_URI_FALLBACK'] = os.environ.get('GOOGLE_REDIRECT_URI_FALLBACK', 'http://localhost:5000/auth/google/callback')
    app.config['GOOGLE_DISCOVERY_URL'] = 'https://accounts.google.com/.well-known/openid-configuration'

    # Rate Limiting Configuration (sliding-window SQLite store)
    app.config['RATE_LIMIT_ENABLED'] = os.environ.get('RATE_LIMIT_ENABLED', 'true')
    app.config['RATE_LIMIT_STORAGE_PATH'] = os.environ.get(
        'RATE_LIMIT_STORAGE_PATH',
        os.path.join(app.instance_path, 'rate_limits.sqlite3'),
    )
    app.config['RATE_LIMIT_TRUST_PROXY_COUNT'] = os.environ.get('RATE_LIMIT_TRUST_PROXY_COUNT', '0')
    app.config['RATE_LIMIT_TRUSTED_PROXIES'] = os.environ.get('RATE_LIMIT_TRUSTED_PROXIES', '')
    for config_key, default_spec in DEFAULT_RATE_LIMITS.items():
        app.config[config_key] = os.environ.get(config_key, default_spec)

    # Apply non-security overrides while preserving validated SECRET_KEY/DEBUG/TESTING
    if overrides:
        for key, value in overrides.items():
            if key not in {'SECRET_KEY', 'DEBUG', 'TESTING'}:
                app.config[key] = value

    # Initialize session and rate limiter BEFORE registering blueprints
    Session(app)
    init_rate_limiter(app)

    # Create upload directory
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    # Initialize database
    database.init_db()

    # Register blueprints
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(cv_bp, url_prefix='/cv')
    app.register_blueprint(analysis_bp, url_prefix='/analysis')
    app.register_blueprint(dashboard_bp, url_prefix='/dashboard')
    app.register_blueprint(interview_prep_bp, url_prefix='/interview-prep')
    app.register_blueprint(roadmap_bp, url_prefix='/roadmap')

    @app.get('/api/health')
    def health():
        timestamp = datetime.now(timezone.utc).isoformat()
        # A probe must not create an empty database if the file is missing.
        uri = Path(database.DATABASE_PATH).absolute().as_uri() + '?mode=ro'
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as conn:
                conn.execute('SELECT 1').fetchone()
        except sqlite3.Error:
            return {'status': 'unhealthy', 'database': 'unavailable', 'timestamp': timestamp}, 503
        return {'status': 'healthy', 'database': 'connected', 'timestamp': timestamp}, 200

    @app.route('/')
    def index():
        """Landing page route"""
        if 'user_id' in session:
            return redirect(url_for('dashboard.main'))
        return render_template('landing.html')

    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def internal_error(error):
        return render_template('errors/500.html'), 500

    return app


app = create_app()

if __name__ == '__main__':
    app.run(**get_run_config())
