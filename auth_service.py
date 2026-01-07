import os
import json
import uuid
import requests
from flask import Blueprint, redirect, request, url_for, session, flash, render_template, jsonify
from flask_login import LoginManager, login_user, logout_user, current_user
from app import app, db
from models import User

login_manager = LoginManager(app)
login_manager.login_view = 'auth.login_page'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(user_id)

auth_bp = Blueprint('auth', __name__)

MAGIC_PUBLISHABLE_KEY = os.environ.get("MAGIC_PUBLISHABLE_KEY")
MAGIC_SECRET_KEY = os.environ.get("MAGIC_SECRET_KEY")

magic_instance = None
if MAGIC_SECRET_KEY:
    try:
        from magic_admin import Magic
        magic_instance = Magic(api_secret_key=MAGIC_SECRET_KEY)
    except Exception as e:
        print(f"Magic.link initialization error: {e}")


def sanitize_redirect_url(url):
    """Validate redirect URL to prevent open redirect attacks."""
    if not url:
        return '/dashboard'
    
    from urllib.parse import urlparse
    parsed = urlparse(url)
    
    if parsed.netloc:
        return '/dashboard'
    
    if not url.startswith('/'):
        return '/dashboard'
    
    if '//' in url:
        return '/dashboard'
    
    return url


@auth_bp.route('/login')
def login_page():
    if current_user.is_authenticated:
        return redirect('/dashboard')
    error = request.args.get('error')
    return render_template('login.html', error=error, magic_enabled=bool(MAGIC_PUBLISHABLE_KEY), magic_publishable_key=MAGIC_PUBLISHABLE_KEY)


@auth_bp.route('/signup')
def signup_page():
    if current_user.is_authenticated:
        return redirect('/dashboard')
    error = request.args.get('error')
    return render_template('signup.html', error=error, magic_enabled=bool(MAGIC_PUBLISHABLE_KEY), magic_publishable_key=MAGIC_PUBLISHABLE_KEY)


@auth_bp.route('/login/email', methods=['POST'])
def login_email():
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    
    if not email or not password:
        return redirect(url_for('auth.login_page', error='Please enter email and password'))
    
    user = User.query.filter_by(email=email).first()
    
    if not user:
        return redirect(url_for('auth.login_page', error='No account found with this email'))
    
    if user.auth_provider != 'email':
        return redirect(url_for('auth.login_page', error=f'This account uses {user.auth_provider.title()} login'))
    
    if not user.check_password(password):
        return redirect(url_for('auth.login_page', error='Incorrect password'))
    
    if not user.email_verified:
        return render_template('verify_email.html', pending=True, email=email, resend_available=True)
    
    if user.two_factor_enabled and user.two_factor_secret:
        session['pending_2fa_user_id'] = user.id
        session['pending_2fa_next_url'] = sanitize_redirect_url(session.pop('next_url', None))
        return redirect('/2fa-verify')
    
    login_user(user, remember=True)
    next_url = sanitize_redirect_url(session.pop('next_url', None))
    return redirect(next_url)


@auth_bp.route('/signup/email', methods=['POST'])
def signup_email():
    import secrets
    from datetime import datetime
    
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')
    first_name = request.form.get('first_name', '').strip()
    last_name = request.form.get('last_name', '').strip()
    marketing_emails = request.form.get('marketing_emails') == 'on'
    
    if not email or not password:
        return redirect(url_for('auth.signup_page', error='Please enter email and password'))
    
    if len(password) < 8:
        return redirect(url_for('auth.signup_page', error='Password must be at least 8 characters'))
    
    if password != confirm_password:
        return redirect(url_for('auth.signup_page', error='Passwords do not match'))
    
    existing_user = User.query.filter_by(email=email).first()
    if existing_user:
        return redirect(url_for('auth.signup_page', error='An account with this email already exists'))
    
    verification_token = secrets.token_urlsafe(32)
    
    user = User(
        id=str(uuid.uuid4()),
        email=email,
        first_name=first_name or None,
        last_name=last_name or None,
        auth_provider='email',
        email_verified=False,
        email_verification_token=verification_token,
        email_verification_sent_at=datetime.now(),
        subscription_tier='free',
        credits_limit=60,
        marketing_emails_opted_in=marketing_emails
    )
    user.set_password(password)
    
    db.session.add(user)
    db.session.commit()
    
    email_sent = send_verification_email(user, verification_token)
    
    if not email_sent:
        user.email_verified = True
        db.session.commit()
        login_user(user, remember=True)
        return redirect('/dashboard')
    
    return render_template('verify_email.html', pending=True, email=email)


@auth_bp.route('/magic/callback', methods=['POST'])
def magic_callback():
    if not magic_instance:
        return jsonify({'success': False, 'error': 'Magic.link is not configured'}), 500
    
    data = request.get_json()
    did_token = data.get('didToken')
    
    if not did_token:
        return jsonify({'success': False, 'error': 'Missing DID token'}), 400
    
    try:
        magic_instance.Token.validate(did_token)
        user_info = magic_instance.User.get_metadata_by_token(did_token)
        
        issuer = user_info.data.get('issuer')
        email = user_info.data.get('email')
        public_address = user_info.data.get('public_address')
        
        if not email:
            return jsonify({'success': False, 'error': 'Email not provided by Magic.link'}), 400
        
        email = email.lower()
        user = User.query.filter_by(email=email).first()
        
        if user:
            if not user.magic_issuer:
                user.magic_issuer = issuer
            if public_address and not user.wallet_address:
                user.wallet_address = public_address
            user.email_verified = True
            db.session.commit()
        else:
            user = User(
                id=str(uuid.uuid4()),
                email=email,
                auth_provider='magic',
                magic_issuer=issuer,
                wallet_address=public_address,
                email_verified=True,
                subscription_tier='free',
                credits_limit=60
            )
            db.session.add(user)
            db.session.commit()
        
        if user.two_factor_enabled and user.two_factor_secret:
            session['pending_2fa_user_id'] = user.id
            session['pending_2fa_next_url'] = sanitize_redirect_url(session.pop('next_url', None))
            return jsonify({'success': True, 'requires_2fa': True, 'redirect': '/2fa-verify'})
        
        login_user(user, remember=True)
        next_url = sanitize_redirect_url(session.pop('next_url', None))
        return jsonify({'success': True, 'redirect': next_url})
        
    except Exception as e:
        print(f"Magic.link auth error: {e}")
        return jsonify({'success': False, 'error': 'Authentication failed'}), 401


@auth_bp.route('/2fa-verify', methods=['GET'])
def twofa_verify_page():
    if 'pending_2fa_user_id' not in session:
        return redirect('/')
    return render_template('2fa_verify.html')


twofa_attempt_tracker = {}

@auth_bp.route('/2fa-verify', methods=['POST'])
def twofa_verify():
    import pyotp
    import time
    
    user_id = session.get('pending_2fa_user_id')
    if not user_id:
        return jsonify({'success': False, 'error': 'Session expired. Please login again.'}), 401
    
    current_time = time.time()
    rate_key = f"2fa_{user_id}"
    attempts = twofa_attempt_tracker.get(rate_key, [])
    attempts = [t for t in attempts if current_time - t < 60]
    
    if len(attempts) >= 5:
        return jsonify({'success': False, 'error': 'Too many attempts. Please wait a minute before trying again.'}), 429
    
    data = request.get_json()
    code = data.get('code', '').strip()
    
    if not code:
        return jsonify({'success': False, 'error': 'Verification code is required'}), 400
    
    user = User.query.get(user_id)
    if not user:
        session.pop('pending_2fa_user_id', None)
        session.pop('pending_2fa_next_url', None)
        return jsonify({'success': False, 'error': 'User not found'}), 404
    
    totp = pyotp.TOTP(user.two_factor_secret)
    if totp.verify(code, valid_window=1):
        twofa_attempt_tracker.pop(rate_key, None)
        session.pop('pending_2fa_user_id', None)
        next_url = session.pop('pending_2fa_next_url', '/dashboard')
        login_user(user, remember=True)
        return jsonify({'success': True, 'redirect': next_url})
    else:
        attempts.append(current_time)
        twofa_attempt_tracker[rate_key] = attempts
        remaining = 5 - len(attempts)
        return jsonify({'success': False, 'error': f'Invalid verification code. {remaining} attempts remaining.'}), 400


@auth_bp.route('/logout')
def logout():
    logout_user()
    return redirect('/')


@auth_bp.route('/verify-email/<token>')
def verify_email(token):
    user = User.query.filter_by(email_verification_token=token).first()
    
    if not user:
        return render_template('verify_email.html', error='Invalid or expired verification link. Please try signing up again.')
    
    from datetime import datetime, timedelta
    if user.email_verification_sent_at:
        token_age = datetime.now() - user.email_verification_sent_at
        if token_age > timedelta(hours=24):
            return render_template('verify_email.html', error='Verification link has expired. Please request a new one.')
    
    user.email_verified = True
    user.email_verification_token = None
    
    if not user.welcome_email_sent:
        from email_service import email_service
        user_name = user.first_name or user.email.split('@')[0]
        if email_service.send_welcome_email(user.email, user_name):
            user.welcome_email_sent = True
    
    db.session.commit()
    
    return render_template('verify_email.html', verified=True)


@auth_bp.route('/resend-verification')
def resend_verification():
    import secrets
    from datetime import datetime
    
    email = request.args.get('email', '').strip().lower()
    if not email:
        return redirect(url_for('auth.login_page', error='Email address required'))
    
    user = User.query.filter_by(email=email).first()
    if not user:
        return render_template('verify_email.html', pending=True, email=email)
    
    if user.email_verified:
        return redirect(url_for('auth.login_page', error='Email is already verified. Please log in.'))
    
    verification_token = secrets.token_urlsafe(32)
    user.email_verification_token = verification_token
    user.email_verification_sent_at = datetime.now()
    db.session.commit()
    
    send_verification_email(user, verification_token)
    
    return render_template('verify_email.html', pending=True, email=email)


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'GET':
        return render_template('forgot_password.html')
    
    import secrets
    from datetime import datetime
    
    email = request.form.get('email', '').strip().lower()
    if not email:
        return render_template('forgot_password.html', error='Please enter your email address')
    
    user = User.query.filter_by(email=email).first()
    
    if user and user.auth_provider == 'email':
        reset_token = secrets.token_urlsafe(32)
        user.password_reset_token = reset_token
        user.password_reset_sent_at = datetime.now()
        db.session.commit()
        
        send_password_reset_email(user, reset_token)
    
    return render_template('forgot_password.html', 
                          success='If an account exists with that email, we\'ve sent password reset instructions.')


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    from datetime import datetime, timedelta
    
    user = User.query.filter_by(password_reset_token=token).first()
    
    if not user:
        return render_template('reset_password.html', 
                              error='Invalid or expired reset link. Please request a new one.',
                              invalid_token=True, token=token)
    
    if user.password_reset_sent_at:
        token_age = datetime.now() - user.password_reset_sent_at
        if token_age > timedelta(hours=1):
            return render_template('reset_password.html',
                                  error='Reset link has expired. Please request a new one.',
                                  invalid_token=True, token=token)
    
    if request.method == 'GET':
        return render_template('reset_password.html', token=token)
    
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')
    
    if len(password) < 8:
        return render_template('reset_password.html', token=token,
                              error='Password must be at least 8 characters')
    
    if password != confirm_password:
        return render_template('reset_password.html', token=token,
                              error='Passwords do not match')
    
    user.set_password(password)
    user.password_reset_token = None
    user.password_reset_sent_at = None
    db.session.commit()
    
    return render_template('reset_password.html', token=token,
                          success='Password reset successfully! You can now log in with your new password.')


def send_verification_email(user, token):
    try:
        from email_service import email_service
        
        base_url = os.environ.get('REPLIT_DEV_DOMAIN', '')
        if base_url:
            verify_url = f"https://{base_url}/auth/verify-email/{token}"
        else:
            verify_url = f"/auth/verify-email/{token}"
        
        user_name = user.first_name or user.email.split('@')[0]
        
        html_content = f"""
        <div style="font-family: 'Inter', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #0a0a14; padding: 40px; border-radius: 16px;">
            <div style="text-align: center; margin-bottom: 30px;">
                <h1 style="color: #00D4FF; font-size: 28px; margin: 0;">Welcome to Frenzy!</h1>
            </div>
            <p style="color: #ffffff; font-size: 16px; line-height: 1.6;">
                Hi {user_name},
            </p>
            <p style="color: rgba(255,255,255,0.7); font-size: 16px; line-height: 1.6;">
                Thanks for signing up! Please verify your email address to activate your account.
            </p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="{verify_url}" style="display: inline-block; background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 14px 32px; border-radius: 12px; text-decoration: none; font-weight: 600; font-size: 16px;">
                    Verify Email Address
                </a>
            </div>
            <p style="color: rgba(255,255,255,0.5); font-size: 14px; line-height: 1.6;">
                This link will expire in 24 hours. If you didn't create an account, you can safely ignore this email.
            </p>
            <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.1); margin: 30px 0;">
            <p style="color: rgba(255,255,255,0.4); font-size: 12px; text-align: center;">
                Frenzy - Go Viral with AI
            </p>
        </div>
        """
        
        result = email_service.send_email(
            to_email=user.email,
            subject="Verify your Frenzy account",
            html_content=html_content,
            text_content=f"Welcome to Frenzy! Click here to verify your email: {verify_url}"
        )
        return result
    except Exception as e:
        print(f"Failed to send verification email: {e}")
        return False


def send_password_reset_email(user, token):
    try:
        from email_service import email_service
        
        base_url = os.environ.get('REPLIT_DEV_DOMAIN', '')
        if base_url:
            reset_url = f"https://{base_url}/auth/reset-password/{token}"
        else:
            reset_url = f"/auth/reset-password/{token}"
        
        user_name = user.first_name or user.email.split('@')[0]
        
        html_content = f"""
        <div style="font-family: 'Inter', Arial, sans-serif; max-width: 600px; margin: 0 auto; background: #0a0a14; padding: 40px; border-radius: 16px;">
            <div style="text-align: center; margin-bottom: 30px;">
                <h1 style="color: #00D4FF; font-size: 28px; margin: 0;">Reset Your Password</h1>
            </div>
            <p style="color: #ffffff; font-size: 16px; line-height: 1.6;">
                Hi {user_name},
            </p>
            <p style="color: rgba(255,255,255,0.7); font-size: 16px; line-height: 1.6;">
                We received a request to reset your password. Click the button below to create a new password.
            </p>
            <div style="text-align: center; margin: 30px 0;">
                <a href="{reset_url}" style="display: inline-block; background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 14px 32px; border-radius: 12px; text-decoration: none; font-weight: 600; font-size: 16px;">
                    Reset Password
                </a>
            </div>
            <p style="color: rgba(255,255,255,0.5); font-size: 14px; line-height: 1.6;">
                This link will expire in 1 hour. If you didn't request a password reset, you can safely ignore this email.
            </p>
            <hr style="border: none; border-top: 1px solid rgba(255,255,255,0.1); margin: 30px 0;">
            <p style="color: rgba(255,255,255,0.4); font-size: 12px; text-align: center;">
                Frenzy - Go Viral with AI
            </p>
        </div>
        """
        
        email_service.send_email(
            to_email=user.email,
            subject="Reset your Frenzy password",
            html_content=html_content,
            text_content=f"Reset your password: {reset_url}"
        )
    except Exception as e:
        print(f"Failed to send password reset email: {e}")


def require_login(f):
    from functools import wraps
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            session['next_url'] = request.url
            return redirect(url_for('auth.login_page'))
        return f(*args, **kwargs)
    return decorated_function
