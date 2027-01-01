"""
Test script to verify Flask session configuration for OAuth
Run this to ensure sessions persist correctly
"""

from flask import Flask, session, redirect, url_for, request
from flask_session import Session
from datetime import timedelta
import secrets
import os

app = Flask(__name__)

def _env_flag(name, default=False):
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {'1', 'true', 'yes', 'on'}


# Same configuration as main app
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or 'local-session-test-only'
app.config['SESSION_TYPE'] = 'filesystem'
app.config['SESSION_PERMANENT'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=24)
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_SECURE'] = _env_flag('SESSION_COOKIE_SECURE', default=False)
app.config['SESSION_COOKIE_HTTPONLY'] = True


Session(app)

@app.route('/')
def index():
    return '''
    <h1>Flask Session Test</h1>
    <p><a href="/set-state">Step 1: Set State (simulates /google/login)</a></p>
    <p><a href="/check-state">Step 2: Check State (simulates /google/callback)</a></p>
    <p><a href="/clear">Clear Session</a></p>
    '''

@app.route('/set-state')
def set_state():
    """Simulates the /google/login route"""
    state = secrets.token_urlsafe(32)
    
    # Mark session as modified (CRITICAL for persistence)
    session.modified = True
    session['oauth_state'] = state
    session['test_data'] = 'This should persist'
    
    print(f"✅ State set: {state}")
    print(f"✅ Session keys: {list(session.keys())}")
    
    return f'''
    <h1>State Set Successfully</h1>
    <p><strong>State Token:</strong> {state}</p>
    <p><strong>Session Keys:</strong> {list(session.keys())}</p>
    <p><a href="/check-state">Check if state persists (simulates callback)</a></p>
    <p><a href="/">Back to Home</a></p>
    '''

@app.route('/check-state')
def check_state():
    """Simulates the /google/callback route"""
    stored_state = session.get('oauth_state')
    test_data = session.get('test_data')
    
    print(f"🔍 Checking state...")
    print(f"🔍 Stored state: {stored_state}")
    print(f"🔍 Session keys: {list(session.keys())}")
    
    if stored_state:
        result = f'''
        <h1 style="color: green;">✅ SUCCESS - Session Persisted!</h1>
        <p><strong>State Token:</strong> {stored_state}</p>
        <p><strong>Test Data:</strong> {test_data}</p>
        <p><strong>Session Keys:</strong> {list(session.keys())}</p>
        <p style="color: green; font-weight: bold;">OAuth will work correctly!</p>
        '''
    else:
        result = f'''
        <h1 style="color: red;">❌ FAILURE - Session Lost!</h1>
        <p><strong>State Token:</strong> None</p>
        <p><strong>Session Keys:</strong> {list(session.keys())}</p>
        <p style="color: red; font-weight: bold;">OAuth will fail with "Invalid state parameter"</p>
        '''
    
    return result + '<p><a href="/">Back to Home</a></p>'

@app.route('/clear')
def clear():
    """Clear session"""
    session.clear()
    return '<h1>Session Cleared</h1><p><a href="/">Back to Home</a></p>'

if __name__ == '__main__':
    print("=" * 60)
    print("Flask Session Test Server")
    print("=" * 60)
    print("1. Go to http://localhost:5001")
    print("2. Click 'Set State' to simulate OAuth login")
    print("3. Click 'Check State' to simulate OAuth callback")
    print("4. If state persists, OAuth will work!")
    print("=" * 60)
    app.run(
        debug=_env_flag('FLASK_DEBUG', default=False),
        host=os.environ.get('HOST', '127.0.0.1'),
        port=int(os.environ.get('PORT', '5001')),
    )

