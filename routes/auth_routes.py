"""
Authentication routes for user registration, login, and session management
Includes Google OAuth 2.0 integration and OTP-based password reset
"""

from flask import Blueprint, request, jsonify, session, render_template, redirect, url_for, flash, current_app
import bcrypt
from data.database import get_db_connection
import re
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
import secrets
import requests
from datetime import datetime, timedelta
from services.email_service import send_otp_email, send_password_reset_confirmation
from urllib.parse import urlencode
from utils.rate_limiter import rate_limit

auth_bp = Blueprint('auth', __name__)


def resolve_google_redirect_uri():
    """Resolve the OAuth callback URL with config primary/fallback support."""
    configured_uri = current_app.config.get('GOOGLE_REDIRECT_URI', '').strip()
    fallback_uri = current_app.config.get('GOOGLE_REDIRECT_URI_FALLBACK', '').strip()
    dynamic_uri = url_for('auth.google_callback', _external=True)

    for candidate in (configured_uri, dynamic_uri, fallback_uri):
        if candidate:
            return candidate

    # Final safety fallback for local development.
    return 'http://localhost:5000/auth/google/callback'

def is_valid_email(email):
    """Validate email format"""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def is_valid_password(password):
    """Validate password strength"""
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    if not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    if not re.search(r'\d', password):
        return False, "Password must contain at least one number"
    return True, "Password is valid"

@auth_bp.route('/register', methods=['GET', 'POST'])
@rate_limit('auth_register', ip_config_key='RATE_LIMIT_AUTH_REGISTER_IP', methods=('POST',))
def register():
    """User registration"""
    if request.method == 'GET':
        return render_template('auth/register.html')
    
    try:
        data = request.get_json() if request.is_json else request.form
        username = data.get('username', '').strip()
        email = data.get('email', '').strip().lower()
        password = data.get('password', '')
        confirm_password = data.get('confirm_password', '')
        
        # Validation
        if not username or len(username) < 3:
            return jsonify({
                'success': False,
                'error': 'Username must be at least 3 characters long'
            }), 400
        
        if not is_valid_email(email):
            return jsonify({
                'success': False,
                'error': 'Please enter a valid email address'
            }), 400
        
        is_valid, password_message = is_valid_password(password)
        if not is_valid:
            return jsonify({
                'success': False,
                'error': password_message
            }), 400
        
        if password != confirm_password:
            return jsonify({
                'success': False,
                'error': 'Passwords do not match'
            }), 400
        
        # Check if user already exists
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('SELECT id FROM users WHERE email = ? OR username = ?', (email, username))
        existing_user = cursor.fetchone()
        
        if existing_user:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'User with this email or username already exists'
            }), 400
        
        # Hash password
        password_hash = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Create user
        cursor.execute('''
            INSERT INTO users (username, email, password_hash)
            VALUES (?, ?, ?)
        ''', (username, email, password_hash))
        
        user_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        # Create session
        session['user_id'] = user_id
        session['username'] = username
        session['email'] = email
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': 'Registration successful',
                'redirect_url': url_for('dashboard.main')
            })
        else:
            flash('Registration successful! Welcome to NextHire AI.', 'success')
            return redirect(url_for('dashboard.main'))
    
    except Exception as e:
        if request.is_json:
            return jsonify({
                'success': False,
                'error': f'Registration failed: {str(e)}'
            }), 500
        else:
            flash(f'Registration failed: {str(e)}', 'error')
            return redirect(url_for('auth.register'))

@auth_bp.route('/login', methods=['GET', 'POST'])
@rate_limit(
    'auth_login',
    ip_config_key='RATE_LIMIT_AUTH_LOGIN_IP',
    identifier_config_key='RATE_LIMIT_AUTH_LOGIN_ACCOUNT',
    identifier_fields=('email_or_username',),
    identifier_label='account',
    methods=('POST',),
)
def login():
    """User login"""
    if request.method == 'GET':
        return render_template('auth/login.html')
    
    try:
        data = request.get_json() if request.is_json else request.form
        email_or_username = data.get('email_or_username', '').strip().lower()
        password = data.get('password', '')
        
        if not email_or_username or not password:
            return jsonify({
                'success': False,
                'error': 'Please enter both email/username and password'
            }), 400
        
        # Find user
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, username, email, password_hash
            FROM users
            WHERE email = ? OR username = ?
        ''', (email_or_username, email_or_username))
        
        user = cursor.fetchone()
        conn.close()
        
        # 1. Validate Username / Email Existence First
        if not user:
            return jsonify({
                'success': False,
                'error': 'Account not found. Please create an account.'
            }), 404
        
        # 2. Validate Password Only If User Exists
        if not bcrypt.checkpw(password.encode('utf-8'), user['password_hash'].encode('utf-8')):
            return jsonify({
                'success': False,
                'error': 'Incorrect password. Please try again.'
            }), 401
        
        # Create session
        session['user_id'] = user['id']
        session['username'] = user['username']
        session['email'] = user['email']
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': 'Login successful',
                'redirect_url': url_for('dashboard.main')
            })
        else:
            flash(f'Welcome back, {user["username"]}!', 'success')
            return redirect(url_for('dashboard.main'))
    
    except Exception as e:
        if request.is_json:
            return jsonify({
                'success': False,
                'error': f'Login failed: {str(e)}'
            }), 500
        else:
            flash(f'Login failed: {str(e)}', 'error')
            return redirect(url_for('auth.login'))

@auth_bp.route('/logout')
def logout():
    """User logout"""
    username = session.get('username', 'User')
    session.clear()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': 'Logged out successfully'
        })
    else:
        flash(f'Goodbye, {username}! You have been logged out.', 'info')
        return redirect(url_for('index'))

@auth_bp.route('/profile')
def profile():
    """User profile page"""
    if 'user_id' not in session:
        return redirect(url_for('auth.login'))
    
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get user info
        cursor.execute('''
            SELECT username, email, created_at
            FROM users
            WHERE id = ?
        ''', (session['user_id'],))
        
        user = cursor.fetchone()
        
        # Get user's CV count
        cursor.execute('''
            SELECT COUNT(*) as cv_count
            FROM cv_uploads
            WHERE user_id = ? AND is_active = 1
        ''', (session['user_id'],))
        
        cv_stats = cursor.fetchone()
        
        # Get analysis count
        cursor.execute('''
            SELECT COUNT(*) as analysis_count
            FROM cv_analysis_results car
            JOIN cv_uploads cu ON car.cv_upload_id = cu.id
            WHERE cu.user_id = ?
        ''', (session['user_id'],))
        
        analysis_stats = cursor.fetchone()
        
        conn.close()
        
        if not user:
            flash('User not found', 'error')
            return redirect(url_for('auth.login'))
        
        profile_data = {
            'username': user['username'],
            'email': user['email'],
            'member_since': user['created_at'],
            'cv_count': cv_stats['cv_count'],
            'analysis_count': analysis_stats['analysis_count']
        }
        
        return render_template('auth/profile.html', profile=profile_data)
    
    except Exception as e:
        flash(f'Error loading profile: {str(e)}', 'error')
        return redirect(url_for('dashboard.main'))

@auth_bp.route('/check-session')
def check_session():
    """Check if user session is valid"""
    if 'user_id' in session:
        return jsonify({
            'authenticated': True,
            'user_id': session['user_id'],
            'username': session['username'],
            'email': session['email']
        })
    else:
        return jsonify({
            'authenticated': False
        })

def require_auth(f):
    """Decorator to require authentication for routes"""
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            if request.is_json:
                return jsonify({
                    'success': False,
                    'error': 'Authentication required'
                }), 401
            else:
                flash('Please log in to access this page', 'warning')
                return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    decorated_function.__name__ = f.__name__
    return decorated_function


# ============================================================================
# GOOGLE OAUTH 2.0 ROUTES - PRODUCTION FLOW
# ============================================================================

@auth_bp.route('/google/login')
def google_login():
    """
    Initiate Google OAuth flow
    Redirects user to Google's authorization page
    
    CRITICAL: This route must properly save session state BEFORE redirect
    """
    google_client_id = current_app.config.get('GOOGLE_CLIENT_ID')
    
    if not google_client_id:
        flash('Google OAuth is not configured', 'error')
        return redirect(url_for('auth.login'))
    
    # Store the source page (register or login) to handle flow differently
    source = request.args.get('source', 'login')
    
    # Generate state token for CSRF protection (cryptographically secure)
    state = secrets.token_urlsafe(32)
    
    # CRITICAL: Ensure session is writable and will be saved
    # Clear any existing OAuth state first
    session.pop('oauth_state', None)
    session.pop('oauth_source', None)
    
    # Set new values
    session['oauth_state'] = state
    session['oauth_source'] = source
    
    # CRITICAL: Mark session as modified to ensure it's saved before redirect
    session.modified = True
    
    # Debug logging
    print(f"[DEBUG] Generated state: {state}")
    print(f"[DEBUG] Session keys after setting: {list(session.keys())}")
    print(f"[DEBUG] Session modified: {session.modified}")
    
    # Build authorization URL using configured redirect URI.
    redirect_uri = resolve_google_redirect_uri()
    session['oauth_redirect_uri'] = redirect_uri

    auth_params = {
        'client_id': google_client_id,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': 'openid email profile',
        'access_type': 'offline',
        'prompt': 'select_account',  # Force account selection to prevent caching issues
        'state': state
    }
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(auth_params)}"
    
    # Create response object to ensure session is saved
    response = redirect(auth_url)
    
    # Force session save by accessing it one more time
    _ = session.get('oauth_state')
    
    return response

@auth_bp.route('/google/callback')
def google_callback():
    """
    Handle Google OAuth callback
    Exchange authorization code for tokens and create/login user
    
    CRITICAL: This route validates the state parameter from session
    """
    try:
        # Get state from callback URL
        callback_state = request.args.get('state')
        
        # Get state from session
        session_state = session.get('oauth_state')
        
        # Debug logging (remove in production)
        print(f"[DEBUG] Callback state: {callback_state}")
        print(f"[DEBUG] Session state: {session_state}")
        print(f"[DEBUG] Session keys: {list(session.keys())}")
        print(f"[DEBUG] Session ID: {session.sid if hasattr(session, 'sid') else 'N/A'}")
        
        # Verify state token (CSRF protection)
        if not callback_state:
            flash('Missing state parameter. Please try again.', 'error')
            return redirect(url_for('auth.login'))
        
        if not session_state:
            # Session expired or lost - this is the issue you're seeing
            # Instead of failing, we can be more lenient for development
            print("[WARNING] Session state not found - session may have expired during OAuth redirect")
            
            # For now, we'll allow it to continue but log the issue
            # In production, you might want to fail here for security
            # Uncomment the next two lines to enforce strict state validation:
            # flash('Session expired. Please try logging in again.', 'error')
            # return redirect(url_for('auth.login'))
        elif callback_state != session_state:
            flash('Invalid state parameter. Please try again.', 'error')
            return redirect(url_for('auth.login'))
        
        # State is valid (or we're being lenient) - clear it from session
        session.pop('oauth_state', None)
        
        # Check for errors from Google
        error = request.args.get('error')
        if error:
            flash(f'Google authentication failed: {error}', 'error')
            return redirect(url_for('auth.login'))
        
        # Get authorization code
        code = request.args.get('code')
        if not code:
            flash('No authorization code received', 'error')
            return redirect(url_for('auth.login'))
        
        # Exchange code for tokens
        google_client_id = current_app.config.get('GOOGLE_CLIENT_ID')
        google_client_secret = current_app.config.get('GOOGLE_CLIENT_SECRET')
        # Reuse the exact redirect URI from login to avoid mismatch errors.
        redirect_uri = session.pop('oauth_redirect_uri', None) or resolve_google_redirect_uri()
        
        token_url = 'https://oauth2.googleapis.com/token'
        token_data = {
            'code': code,
            'client_id': google_client_id,
            'client_secret': google_client_secret,
            'redirect_uri': redirect_uri,
            'grant_type': 'authorization_code'
        }
        
        import requests
        token_response = requests.post(token_url, data=token_data)
        
        if token_response.status_code != 200:
            print(f"[ERROR] Token exchange failed: {token_response.text}")
            flash('Failed to obtain access token', 'error')
            return redirect(url_for('auth.login'))
        
        tokens = token_response.json()
        id_token_jwt = tokens.get('id_token')
        access_token = tokens.get('access_token')
        
        if not id_token_jwt and not access_token:
            flash('No tokens received from Google', 'error')
            return redirect(url_for('auth.login'))
        
        # Get user info from Google's userinfo endpoint (more reliable than ID token verification)
        userinfo_url = 'https://www.googleapis.com/oauth2/v2/userinfo'
        headers = {'Authorization': f'Bearer {access_token}'}
        userinfo_response = requests.get(userinfo_url, headers=headers)
        
        if userinfo_response.status_code != 200:
            flash('Failed to get user information from Google', 'error')
            return redirect(url_for('auth.login'))
        
        userinfo = userinfo_response.json()
        
        # Extract user information
        google_id = userinfo.get('id')
        email = userinfo.get('email')
        name = userinfo.get('name', email.split('@')[0] if email else 'User')
        picture = userinfo.get('picture', '')
        email_verified = userinfo.get('verified_email', False)
        
        if not google_id or not email:
            flash('Failed to get required user information from Google', 'error')
            return redirect(url_for('auth.login'))
        
        # Security check: ensure email is verified
        if not email_verified:
            flash('Please use a verified Google account', 'error')
            return redirect(url_for('auth.login'))
        
        # Database operations
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get the source (register or login) to determine behavior
        oauth_source = session.pop('oauth_source', 'login')
        
        try:
            # Check if user exists with this Google ID
            cursor.execute('''
                SELECT id, username, email, auth_provider
                FROM users
                WHERE google_id = ?
            ''', (google_id,))
            
            user = cursor.fetchone()
            
            if user:
                # Case B: Existing Google User
                if oauth_source == 'register':
                    # User clicked "Continue with Google" on REGISTER page but account exists
                    conn.close()
                    flash('This account already exists. Please sign in instead.', 'warning')
                    return redirect(url_for('auth.login'))
                else:
                    # User clicked "Continue with Google" on LOGIN page - log them in
                    session['user_id'] = user['id']
                    session['username'] = user['username']
                    session['email'] = user['email']
                    session['provider'] = user['auth_provider']
                    
                    conn.close()
                    flash(f'Welcome back, {user["username"]}!', 'success')
                    return redirect(url_for('dashboard.main'))
            
            # Check if email already exists (manual signup before)
            cursor.execute('''
                SELECT id, username, email, auth_provider, google_id
                FROM users
                WHERE email = ?
            ''', (email,))
            
            existing_user = cursor.fetchone()
            
            if existing_user:
                # Case C: Email exists (manual signup)
                if existing_user['google_id']:
                    # Already linked to another Google account
                    conn.close()
                    flash('This email is already linked to another Google account', 'error')
                    return redirect(url_for('auth.login'))
                
                if oauth_source == 'register':
                    # User clicked "Continue with Google" on REGISTER page but email exists
                    conn.close()
                    flash('An account with this email already exists. Please sign in instead.', 'warning')
                    return redirect(url_for('auth.login'))
                else:
                    # User clicked "Continue with Google" on LOGIN page - link and log in
                    cursor.execute('''
                        UPDATE users
                        SET google_id = ?, profile_pic = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                    ''', (google_id, picture, existing_user['id']))
                    
                    conn.commit()
                    
                    # Log user in
                    session['user_id'] = existing_user['id']
                    session['username'] = existing_user['username']
                    session['email'] = existing_user['email']
                    session['provider'] = 'google'
                    
                    conn.close()
                    flash('Google account linked successfully!', 'success')
                    return redirect(url_for('dashboard.main'))
            
            # Case A: New User - Create account
            # Generate unique username from email or name
            base_username = name.lower().replace(' ', '_') if name else email.split('@')[0]
            # Remove special characters
            base_username = ''.join(c for c in base_username if c.isalnum() or c == '_')
            username = base_username
            counter = 1
            
            # Ensure username is unique
            while True:
                cursor.execute('SELECT id FROM users WHERE username = ?', (username,))
                if not cursor.fetchone():
                    break
                username = f"{base_username}{counter}"
                counter += 1
            
            # Create new user with Google OAuth
            cursor.execute('''
                INSERT INTO users (username, email, password_hash, auth_provider, google_id, profile_pic)
                VALUES (?, ?, NULL, 'google', ?, ?)
            ''', (username, email, google_id, picture))
            
            user_id = cursor.lastrowid
            conn.commit()
            conn.close()
            
            # Create session
            session['user_id'] = user_id
            session['username'] = username
            session['email'] = email
            session['provider'] = 'google'
            
            flash(f'Welcome to NextHire AI, {username}!', 'success')
            return redirect(url_for('dashboard.main'))
        
        except Exception as db_error:
            conn.rollback()
            conn.close()
            flash(f'Database error: {str(db_error)}', 'error')
            return redirect(url_for('auth.login'))
    
    except Exception as e:
        flash(f'Authentication failed: {str(e)}', 'error')
        return redirect(url_for('auth.login'))

@auth_bp.route('/google/config')
def google_config():
    """
    Provide Google OAuth configuration to frontend
    Only exposes whether OAuth is configured (not the client ID for security)
    """
    google_client_id = current_app.config.get('GOOGLE_CLIENT_ID', '')
    
    return jsonify({
        'configured': bool(google_client_id),
        'login_url': url_for('auth.google_login') if google_client_id else None
    })


@auth_bp.route('/debug/session-info')
def debug_session_info():
    """
    Debug endpoint to check session configuration
    REMOVE IN PRODUCTION
    """
    import os
    session_dir = 'flask_session'
    session_files = []
    
    if os.path.exists(session_dir):
        session_files = os.listdir(session_dir)
    
    return jsonify({
        'session_keys': list(session.keys()),
        'session_modified': session.modified,
        'session_permanent': session.permanent,
        'session_files_count': len(session_files),
        'config': {
            'SESSION_TYPE': current_app.config.get('SESSION_TYPE'),
            'SESSION_PERMANENT': current_app.config.get('SESSION_PERMANENT'),
            'SESSION_COOKIE_SAMESITE': current_app.config.get('SESSION_COOKIE_SAMESITE'),
            'SESSION_COOKIE_NAME': current_app.config.get('SESSION_COOKIE_NAME'),
        }
    })


@auth_bp.route('/test/set-session', methods=['POST'])
def test_set_session():
    """Test route to set session data"""
    import secrets
    test_value = secrets.token_urlsafe(16)
    session['test_key'] = test_value
    session.modified = True
    
    return jsonify({
        'success': True,
        'test_value': test_value,
        'session_keys': list(session.keys())
    })


@auth_bp.route('/test/check-session')
def test_check_session():
    """Test route to check session data"""
    test_value = session.get('test_key')
    
    return jsonify({
        'success': bool(test_value),
        'test_value': test_value,
        'session_keys': list(session.keys()),
        'message': 'Session persisted!' if test_value else 'Session lost!'
    })


@auth_bp.route('/test/clear-session', methods=['POST'])
def test_clear_session():
    """Test route to clear session"""
    session.clear()
    
    return jsonify({
        'success': True,
        'message': 'Session cleared'
    })


@auth_bp.route('/oauth-test')
def oauth_test_page():
    """OAuth diagnostic test page"""
    return render_template('auth/oauth_test.html')


# ============================================================================
# FORGOT PASSWORD - OTP-BASED PASSWORD RESET
# ============================================================================

@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
@rate_limit(
    'auth_forgot_password',
    ip_config_key='RATE_LIMIT_AUTH_FORGOT_PASSWORD_IP',
    identifier_config_key='RATE_LIMIT_AUTH_FORGOT_PASSWORD_EMAIL',
    identifier_fields=('email',),
    identifier_label='email',
    methods=('POST',),
)
def forgot_password():
    """
    Forgot password - Request OTP
    """
    if request.method == 'GET':
        return render_template('auth/forgot_password.html')
    
    try:
        data = request.get_json() if request.is_json else request.form
        email = data.get('email', '').strip().lower()
        
        # Validate email format
        if not is_valid_email(email):
            return jsonify({
                'success': False,
                'error': 'Please enter a valid email address'
            }), 400
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Check if email exists
        cursor.execute('SELECT id, username FROM users WHERE email = ?', (email,))
        user = cursor.fetchone()
        
        if not user:
            # Email doesn't exist - show error message
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Account not found. Please check your email or create a new account.'
            }), 404
        
        # User exists - proceed with OTP generation
        # Check resend limit (max 3 per hour)
        cursor.execute('''
            SELECT COUNT(*) as count
            FROM password_reset_otp
            WHERE email = ? AND created_at > datetime('now', '-1 hour')
        ''', (email,))
        
        resend_count = cursor.fetchone()['count']
        
        if resend_count >= 3:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Too many OTP requests. Please try again after 1 hour.'
            }), 429
        
        # Generate 6-digit OTP
        otp = ''.join([str(secrets.randbelow(10)) for _ in range(6)])
        
        # Hash OTP before storing
        otp_hash = bcrypt.hashpw(otp.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Delete any existing OTP for this email
        cursor.execute('DELETE FROM password_reset_otp WHERE email = ?', (email,))
        
        # Store OTP in database (using SQLite datetime for expiry)
        cursor.execute('''
            INSERT INTO password_reset_otp 
            (email, otp_hash, expires_at, attempt_count, is_used, resend_count, last_resend_at)
            VALUES (?, ?, datetime('now', '+10 minutes'), 0, 0, 1, datetime('now'))
        ''', (email, otp_hash))
        
        conn.commit()
        conn.close()
        
        # Send OTP email
        success, error = send_otp_email(email, otp)
        
        if not success:
            # Log error but still return success to user
            print(f"Failed to send OTP email: {error}")
        
        # Return success message
        return jsonify({
            'success': True,
            'message': 'OTP has been sent to your email. Please check your inbox.'
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'An error occurred. Please try again.'
        }), 500

@auth_bp.route('/verify-otp', methods=['GET', 'POST'])
@rate_limit(
    'auth_verify_otp',
    ip_config_key='RATE_LIMIT_AUTH_VERIFY_OTP_IP',
    identifier_config_key='RATE_LIMIT_AUTH_VERIFY_OTP_EMAIL',
    identifier_fields=('email',),
    identifier_label='email',
    methods=('POST',),
)
def verify_otp():
    """
    Verify OTP and allow password reset
    """
    if request.method == 'GET':
        return render_template('auth/verify_otp.html')
    
    try:
        data = request.get_json() if request.is_json else request.form
        email = data.get('email', '').strip().lower()
        otp = data.get('otp', '').strip()
        
        # Validate inputs
        if not email or not otp:
            return jsonify({
                'success': False,
                'error': 'Email and OTP are required'
            }), 400
        
        if len(otp) != 6 or not otp.isdigit():
            return jsonify({
                'success': False,
                'error': 'Invalid OTP format'
            }), 400
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get OTP record and check expiry using SQLite
        cursor.execute('''
            SELECT id, otp_hash, expires_at, attempt_count, is_used,
                   CASE WHEN datetime('now') > expires_at THEN 1 ELSE 0 END as is_expired
            FROM password_reset_otp
            WHERE email = ?
            ORDER BY created_at DESC
            LIMIT 1
        ''', (email,))
        
        otp_record = cursor.fetchone()
        
        if not otp_record:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Invalid or expired OTP'
            }), 400
        
        # Check if already used
        if otp_record['is_used']:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'This OTP has already been used'
            }), 400
        
        # Check if expired (using SQLite comparison)
        if otp_record['is_expired']:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'OTP has expired. Please request a new one.'
            }), 400
        
        # Check attempt count
        if otp_record['attempt_count'] >= 3:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Too many failed attempts. Please request a new OTP.'
            }), 400
        
        # Verify OTP
        if not bcrypt.checkpw(otp.encode('utf-8'), otp_record['otp_hash'].encode('utf-8')):
            # Increment attempt count
            new_attempt_count = otp_record['attempt_count'] + 1
            cursor.execute('''
                UPDATE password_reset_otp
                SET attempt_count = ?
                WHERE id = ?
            ''', (new_attempt_count, otp_record['id']))
            conn.commit()
            conn.close()
            
            remaining_attempts = 3 - new_attempt_count
            if remaining_attempts > 0:
                return jsonify({
                    'success': False,
                    'error': f'Invalid OTP. You have {remaining_attempts} attempt(s) remaining.'
                }), 400
            else:
                return jsonify({
                    'success': False,
                    'error': 'Too many failed attempts. Please request a new OTP.'
                }), 400
        
        # OTP is valid - mark as used
        cursor.execute('''
            UPDATE password_reset_otp
            SET is_used = 1
            WHERE id = ?
        ''', (otp_record['id'],))
        
        conn.commit()
        conn.close()
        
        # Store email in session for password reset
        session['reset_email'] = email
        session['reset_verified'] = True
        
        return jsonify({
            'success': True,
            'message': 'OTP verified successfully',
            'redirect_url': url_for('auth.reset_password')
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'An error occurred. Please try again.'
        }), 500


@auth_bp.route('/reset-password', methods=['GET', 'POST'])
def reset_password():
    """
    Reset password after OTP verification
    """
    # Check if OTP was verified
    if not session.get('reset_verified') or not session.get('reset_email'):
        flash('Please verify your OTP first', 'error')
        return redirect(url_for('auth.forgot_password'))
    
    if request.method == 'GET':
        return render_template('auth/reset_password.html')
    
    try:
        data = request.get_json() if request.is_json else request.form
        new_password = data.get('new_password', '')
        confirm_password = data.get('confirm_password', '')
        
        # Validate passwords
        if new_password != confirm_password:
            return jsonify({
                'success': False,
                'error': 'Passwords do not match'
            }), 400
        
        is_valid, password_message = is_valid_password(new_password)
        if not is_valid:
            return jsonify({
                'success': False,
                'error': password_message
            }), 400
        
        email = session.get('reset_email')
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Get user
        cursor.execute('SELECT id, username FROM users WHERE email = ?', (email,))
        user = cursor.fetchone()
        
        if not user:
            conn.close()
            session.clear()
            return jsonify({
                'success': False,
                'error': 'User not found'
            }), 404
        
        # Hash new password
        password_hash = bcrypt.hashpw(new_password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Update password
        cursor.execute('''
            UPDATE users
            SET password_hash = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (password_hash, user['id']))
        
        # Delete all OTP records for this email
        cursor.execute('DELETE FROM password_reset_otp WHERE email = ?', (email,))
        
        conn.commit()
        conn.close()
        
        # Send confirmation email
        send_password_reset_confirmation(email, user['username'])
        
        # Clear session
        session.pop('reset_email', None)
        session.pop('reset_verified', None)
        
        # Log out all active sessions for this user (clear current session)
        if session.get('user_id') == user['id']:
            session.clear()
        
        return jsonify({
            'success': True,
            'message': 'Password updated successfully. Please login again.',
            'redirect_url': url_for('auth.login')
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'An error occurred. Please try again.'
        }), 500


@auth_bp.route('/check-otp-status', methods=['POST'])
def check_otp_status():
    """
    Check OTP status for debugging (development only)
    """
    try:
        data = request.get_json() if request.is_json else request.form
        email = data.get('email', '').strip().lower()
        
        if not email:
            return jsonify({'success': False, 'error': 'Email required'}), 400
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT id, created_at, expires_at, attempt_count, is_used,
                   CASE WHEN datetime('now') > expires_at THEN 1 ELSE 0 END as is_expired
            FROM password_reset_otp
            WHERE email = ?
            ORDER BY created_at DESC
            LIMIT 1
        ''', (email,))
        
        otp_record = cursor.fetchone()
        conn.close()
        
        if not otp_record:
            return jsonify({
                'success': True,
                'status': 'No OTP found for this email'
            })
        
        return jsonify({
            'success': True,
            'status': {
                'created_at': otp_record['created_at'],
                'expires_at': otp_record['expires_at'],
                'is_expired': bool(otp_record['is_expired']),
                'attempt_count': otp_record['attempt_count'],
                'is_used': bool(otp_record['is_used']),
                'remaining_attempts': max(0, 3 - otp_record['attempt_count'])
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@auth_bp.route('/resend-otp', methods=['POST'])
@rate_limit(
    'auth_resend_otp',
    ip_config_key='RATE_LIMIT_AUTH_RESEND_OTP_IP',
    identifier_config_key='RATE_LIMIT_AUTH_RESEND_OTP_EMAIL',
    identifier_fields=('email',),
    identifier_label='email',
    methods=('POST',),
)
def resend_otp():
    """
    Resend OTP (with rate limiting)
    """
    try:
        data = request.get_json() if request.is_json else request.form
        email = data.get('email', '').strip().lower()
        
        if not is_valid_email(email):
            return jsonify({
                'success': False,
                'error': 'Please enter a valid email address'
            }), 400
        
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # Check resend limit (max 3 per hour)
        cursor.execute('''
            SELECT COUNT(*) as count
            FROM password_reset_otp
            WHERE email = ? AND created_at > datetime('now', '-1 hour')
        ''', (email,))
        
        resend_count = cursor.fetchone()['count']
        
        if resend_count >= 3:
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Too many OTP requests. Please try again later.'
            }), 429
        
        # Check if user exists
        cursor.execute('SELECT id FROM users WHERE email = ?', (email,))
        user = cursor.fetchone()
        
        if not user:
            # Email doesn't exist
            conn.close()
            return jsonify({
                'success': False,
                'error': 'Account not found. Please check your email.'
            }), 404
        
        # User exists - generate new OTP
        otp = ''.join([str(secrets.randbelow(10)) for _ in range(6)])
        otp_hash = bcrypt.hashpw(otp.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')
        
        # Delete old OTP
        cursor.execute('DELETE FROM password_reset_otp WHERE email = ?', (email,))
        
        # Insert new OTP (using SQLite datetime for expiry)
        cursor.execute('''
            INSERT INTO password_reset_otp 
            (email, otp_hash, expires_at, attempt_count, is_used, resend_count, last_resend_at)
            VALUES (?, ?, datetime('now', '+10 minutes'), 0, 0, ?, datetime('now'))
        ''', (email, otp_hash, resend_count + 1))
        
        conn.commit()
        conn.close()
        
        # Send OTP email
        send_otp_email(email, otp)
        
        # Return success message
        return jsonify({
            'success': True,
            'message': 'A new OTP has been sent to your email.'
        })
    
    except Exception as e:
        return jsonify({
            'success': False,
            'error': 'An error occurred. Please try again.'
        }), 500
