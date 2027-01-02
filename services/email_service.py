"""
Email service for sending OTP and confirmation emails via Gmail SMTP
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import os
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

def send_email(to_email, subject, body_html, body_text=None):
    """
    Send email via Gmail SMTP
    
    Args:
        to_email: Recipient email address
        subject: Email subject
        body_html: HTML email body
        body_text: Plain text email body (optional)
    
    Returns:
        tuple: (success: bool, error_message: str or None)
    """
    try:
        # Get email credentials from environment
        from_email = os.environ.get('EMAIL_ADDRESS')
        app_password = os.environ.get('EMAIL_APP_PASSWORD')
        
        if not from_email or not app_password:
            return False, "Email configuration missing in environment variables"
        
        # Create message
        msg = MIMEMultipart('alternative')
        msg['From'] = f"NextHire AI <{from_email}>"
        msg['To'] = to_email
        msg['Subject'] = subject
        
        # Add plain text version if provided
        if body_text:
            part1 = MIMEText(body_text, 'plain')
            msg.attach(part1)
        
        # Add HTML version
        part2 = MIMEText(body_html, 'html')
        msg.attach(part2)
        
        # Connect to Gmail SMTP server
        timeout_smtp = int(os.environ.get('SMTP_REQUEST_TIMEOUT', '10')) # Default to 10 seconds if not set
        server = smtplib.SMTP('smtp.gmail.com', 587, timeout=timeout_smtp)
        server.starttls()
        
        # Login
        server.login(from_email, app_password)
        
        # Send email
        server.send_message(msg)
        server.quit()
        
        return True, None
        
    except smtplib.SMTPAuthenticationError:
        return False, "Email authentication failed. Check your app password."
    except smtplib.SMTPException as e:
        return False, f"SMTP error: {str(e)}"
    except Exception as e:
        return False, f"Failed to send email: {str(e)}"


def send_otp_email(to_email, otp):
    """
    Send OTP email for password reset
    
    Args:
        to_email: Recipient email address
        otp: 6-digit OTP code
    
    Returns:
        tuple: (success: bool, error_message: str or None)
    """
    subject = "NextHire AI Password Reset OTP"
    
    # HTML email body
    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{
                font-family: Arial, sans-serif;
                line-height: 1.6;
                color: #333;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 20px;
            }}
            .header {{
                background-color: #4CAF50;
                color: white;
                padding: 20px;
                text-align: center;
                border-radius: 5px 5px 0 0;
            }}
            .content {{
                background-color: #f9f9f9;
                padding: 30px;
                border: 1px solid #ddd;
                border-radius: 0 0 5px 5px;
            }}
            .otp-box {{
                background-color: #fff;
                border: 2px solid #4CAF50;
                border-radius: 5px;
                padding: 20px;
                text-align: center;
                margin: 20px 0;
            }}
            .otp-code {{
                font-size: 32px;
                font-weight: bold;
                color: #4CAF50;
                letter-spacing: 5px;
            }}
            .warning {{
                color: #666;
                font-size: 14px;
                margin-top: 20px;
            }}
            .footer {{
                text-align: center;
                margin-top: 20px;
                color: #666;
                font-size: 12px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Password Reset Request</h1>
            </div>
            <div class="content">
                <p>Hello,</p>
                <p>You have requested to reset your NextHire AI password. Use the OTP code below to proceed:</p>
                
                <div class="otp-box">
                    <div class="otp-code">{otp}</div>
                </div>
                
                <p><strong>This OTP is valid for 10 minutes.</strong></p>
                
                <div class="warning">
                    <p>If you did not request this password reset, please ignore this email. Your password will remain unchanged.</p>
                    <p>For security reasons, never share this OTP with anyone.</p>
                </div>
                
                <p>Best regards,<br>NextHire AI Security Team</p>
            </div>
            <div class="footer">
                <p>This is an automated email. Please do not reply.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    # Plain text version
    body_text = f"""
Hello,

Your OTP for resetting your NextHire AI password is:

{otp}

This OTP is valid for 10 minutes.

If you did not request this, please ignore this email.

– NextHire AI Security Team
    """
    
    return send_email(to_email, subject, body_html, body_text)


def send_password_reset_confirmation(to_email, username):
    """
    Send confirmation email after password reset
    
    Args:
        to_email: Recipient email address
        username: User's username
    
    Returns:
        tuple: (success: bool, error_message: str or None)
    """
    subject = "Your NextHire AI password has been updated"
    
    # HTML email body
    body_html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <style>
            body {{
                font-family: Arial, sans-serif;
                line-height: 1.6;
                color: #333;
            }}
            .container {{
                max-width: 600px;
                margin: 0 auto;
                padding: 20px;
            }}
            .header {{
                background-color: #2196F3;
                color: white;
                padding: 20px;
                text-align: center;
                border-radius: 5px 5px 0 0;
            }}
            .content {{
                background-color: #f9f9f9;
                padding: 30px;
                border: 1px solid #ddd;
                border-radius: 0 0 5px 5px;
            }}
            .alert {{
                background-color: #fff3cd;
                border: 1px solid #ffc107;
                border-radius: 5px;
                padding: 15px;
                margin: 20px 0;
            }}
            .footer {{
                text-align: center;
                margin-top: 20px;
                color: #666;
                font-size: 12px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Password Updated Successfully</h1>
            </div>
            <div class="content">
                <p>Hello {username},</p>
                <p>Your NextHire AI password was successfully updated on {datetime.now().strftime('%B %d, %Y at %I:%M %p')}.</p>
                
                <div class="alert">
                    <strong>⚠️ If this was not you:</strong>
                    <p>Please reset your password immediately or contact our support team.</p>
                </div>
                
                <p>For your security:</p>
                <ul>
                    <li>Never share your password with anyone</li>
                    <li>Use a strong, unique password</li>
                    <li>Enable two-factor authentication if available</li>
                </ul>
                
                <p>Best regards,<br>NextHire AI Security Team</p>
            </div>
            <div class="footer">
                <p>This is an automated email. Please do not reply.</p>
            </div>
        </div>
    </body>
    </html>
    """
    
    # Plain text version
    body_text = f"""
Hello {username},

Your password was successfully updated.

If this was not you, please reset your password immediately or contact support.

– NextHire AI Security Team
    """
    
    return send_email(to_email, subject, body_html, body_text)
