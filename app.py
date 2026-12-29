"""
NextHire AI - Main Application Entry Point
Production-grade Flask application with proper architecture
"""

from flask import Flask, render_template, session, redirect, url_for
from flask_session import Session
import os
from datetime import timedelta

# Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv()

# Import blueprints
from routes.auth_routes import auth_bp
from routes.cv_routes import cv_bp
from routes.analysis_routes import analysis_bp
from routes.dashboard_routes import dashboard_bp
from routes.roadmap_routes import roadmap_bp
from routes.interview_prep_routes import interview_prep_bp

# Import database initialization
from data.database import init_db
from utils.rate_limiter import DEFAULT_RATE_LIMITS, init_rate_limiter


def create_app(test_config=None):
    """Application factory pattern for Flask app creation"""
    app = Flask(__name__)
    
    # ============================================================================
    # CRITICAL: Flask Session Configuration for OAuth
    # ============================================================================
    # Use a CONSTANT SECRET_KEY (not random) - required for session persistence
    app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'skillmatrix-platform-secret-key-2024')
    
    # Session configuration - CRITICAL for OAuth state parameter
    app.config['SESSION_TYPE'] = 'filesystem'  # Store sessions on filesystem
    app.config['SESSION_PERMANENT'] = True  # Make session permanent to persist across redirects
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'  # Allow cookies on OAuth redirects
    app.config['SESSION_COOKIE_SECURE'] = False  # Set to True in production with HTTPS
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

    if test_config:
        app.config.update(test_config)

    # Initialize session and rate limiter BEFORE registering blueprints
    Session(app)
    init_rate_limiter(app)
    
    # Create upload directory
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    
    # Initialize database
    init_db()
    
    # Register blueprints
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(cv_bp, url_prefix='/cv')
    app.register_blueprint(analysis_bp, url_prefix='/analysis')
    app.register_blueprint(dashboard_bp, url_prefix='/dashboard')
    app.register_blueprint(interview_prep_bp, url_prefix='/interview-prep')
    app.register_blueprint(roadmap_bp, url_prefix='/roadmap')
    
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
    app = create_app()
    app.run(debug=True, host='0.0.0.0', port=5000)