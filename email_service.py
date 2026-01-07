"""
Email Service for Frenzy
Handles transactional emails for subscription notifications, alerts, and user communications.
Uses Replit Resend Connector for secure credential management.
"""
import os
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

import requests
import resend


def get_resend_credentials_sync():
    """Fetch Resend credentials from Replit Connector (synchronous version)."""
    hostname = os.environ.get('REPLIT_CONNECTORS_HOSTNAME')
    repl_identity = os.environ.get('REPL_IDENTITY')
    web_repl_renewal = os.environ.get('WEB_REPL_RENEWAL')
    
    if repl_identity:
        x_replit_token = f'repl {repl_identity}'
    elif web_repl_renewal:
        x_replit_token = f'depl {web_repl_renewal}'
    else:
        return None, None
    
    if not hostname:
        return None, None
    
    try:
        response = requests.get(
            f'https://{hostname}/api/v2/connection?include_secrets=true&connector_names=resend',
            headers={
                'Accept': 'application/json',
                'X_REPLIT_TOKEN': x_replit_token
            }
        )
        data = response.json()
        connection = data.get('items', [{}])[0] if data.get('items') else {}
        settings = connection.get('settings', {})
        return settings.get('api_key'), settings.get('from_email')
    except Exception as e:
        logging.error(f"Failed to fetch Resend credentials: {e}")
        return None, None


class EmailService:
    def __init__(self):
        self.from_name = 'Frenzy'
        self._cached_credentials = None
        self._credentials_fetched_at = None
        self._cache_duration = 300
    
    def _get_credentials(self):
        """Get Resend credentials, using cache if available and fresh."""
        now = datetime.now()
        if (self._cached_credentials and self._credentials_fetched_at and 
            (now - self._credentials_fetched_at).seconds < self._cache_duration):
            return self._cached_credentials
        
        api_key, from_email = get_resend_credentials_sync()
        if api_key:
            self._cached_credentials = (api_key, from_email or 'noreply@frenzyflow.app')
            self._credentials_fetched_at = now
            return self._cached_credentials
        
        return None, 'noreply@frenzyflow.app'
    
    def is_configured(self) -> bool:
        api_key, _ = self._get_credentials()
        return api_key is not None
    
    def send_email(self, to_email: str, subject: str, html_content: str, text_content: Optional[str] = None) -> bool:
        api_key, from_email = self._get_credentials()
        
        if not api_key:
            logging.info(f"[EMAIL MOCK] To: {to_email}, Subject: {subject}")
            logging.info(f"[EMAIL MOCK] Content preview: {html_content[:200]}...")
            return True
        
        try:
            resend.api_key = api_key
            response = resend.Emails.send({
                "from": f"{self.from_name} <{from_email}>",
                "to": [to_email],
                "subject": subject,
                "html": html_content,
                "text": text_content or self._strip_html(html_content)
            })
            logging.info(f"Email sent via Resend to {to_email}: {response}")
            return True
                
        except Exception as e:
            logging.error(f"Failed to send email to {to_email}: {e}")
            return False
    
    def _strip_html(self, html: str) -> str:
        import re
        clean = re.sub('<[^<]+?>', '', html)
        return clean.strip()
    
    def _get_base_template(self, content: str) -> str:
        return f'''
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body {{ font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif; background: #0a0a14; color: #ffffff; margin: 0; padding: 20px; }}
        .container {{ max-width: 600px; margin: 0 auto; background: linear-gradient(135deg, rgba(0, 212, 255, 0.1), rgba(255, 0, 128, 0.1)); border: 1px solid rgba(0, 212, 255, 0.3); border-radius: 16px; padding: 40px; }}
        .logo {{ font-size: 32px; font-weight: 800; background: linear-gradient(135deg, #00D4FF, #FF0080); -webkit-background-clip: text; -webkit-text-fill-color: transparent; margin-bottom: 30px; }}
        h1 {{ color: #ffffff; font-size: 24px; margin-bottom: 20px; }}
        p {{ color: #a0a0a0; line-height: 1.6; margin-bottom: 16px; }}
        .highlight {{ color: #00D4FF; font-weight: 600; }}
        .warning {{ color: #FF0080; font-weight: 600; }}
        .btn {{ display: inline-block; background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 14px 28px; text-decoration: none; border-radius: 8px; font-weight: 600; margin: 20px 0; }}
        .footer {{ margin-top: 40px; padding-top: 20px; border-top: 1px solid rgba(255,255,255,0.1); font-size: 12px; color: #666; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="logo">FRENZY</div>
        {content}
        <div class="footer">
            <p>Frenzy - Go Viral with AI</p>
            <p>If you have questions, reply to this email or contact support@frenzyflow.app</p>
        </div>
    </div>
</body>
</html>
'''
    
    def send_subscription_canceled(self, user_email: str, user_name: str, grace_period_ends: datetime) -> bool:
        content = f'''
        <h1>Your Frenzy Subscription Has Been Canceled</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>We're sorry to see you go. Your Frenzy subscription has been canceled.</p>
        <p><span class="highlight">Good news:</span> Your videos and clips are <span class="highlight">always available</span> - you own your content!</p>
        <p>Even without an active subscription, you can:</p>
        <ul style="color: #a0a0a0;">
            <li>View and download all your existing clips</li>
            <li>Access your video library anytime</li>
            <li>Export your content whenever you want</li>
        </ul>
        <p>To create new clips, simply reactivate your subscription.</p>
        <a href="https://frenzyflow.app/dashboard" class="btn">Reactivate Subscription</a>
        <p>If you have any feedback about why you canceled, we'd love to hear it. Just reply to this email.</p>
'''
        return self.send_email(
            user_email,
            "Your Frenzy Subscription Has Been Canceled",
            self._get_base_template(content)
        )
    
    def send_subscription_reminder(self, user_email: str, user_name: str) -> bool:
        content = f'''
        <h1>We Miss You at Frenzy!</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>Just a friendly reminder that your Frenzy content is still waiting for you.</p>
        <p><span class="highlight">Your videos and clips are safe</span> - we never delete your content.</p>
        <p>Ready to start creating viral clips again?</p>
        <a href="https://frenzyflow.app/dashboard" class="btn">Reactivate & Create Clips</a>
        <p>We'd love to have you back!</p>
'''
        return self.send_email(user_email, "Your Frenzy Content is Waiting", self._get_base_template(content))
    
    def send_subscription_reactivated(self, user_email: str, user_name: str, tier: str) -> bool:
        content = f'''
        <h1>Welcome Back to Frenzy!</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>Great news! Your Frenzy subscription has been reactivated.</p>
        <p>You're now on the <span class="highlight">{tier.title()}</span> plan with full access to all features.</p>
        <p>Your content is safe and ready to use. Get back to creating viral clips!</p>
        <a href="https://frenzyflow.app/dashboard" class="btn">Go to Dashboard</a>
'''
        return self.send_email(
            user_email,
            "Welcome Back to Frenzy!",
            self._get_base_template(content)
        )
    
    def send_payment_success(self, user_email: str, user_name: str, tier: str, amount: str, next_billing_date: str) -> bool:
        content = f'''
        <h1>Payment Successful</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>Your payment of <span class="highlight">{amount}</span> for the <span class="highlight">{tier.title()}</span> plan has been processed successfully.</p>
        <p>Your subscription is active and your credits have been refreshed for this billing period.</p>
        <p>Next billing date: <span class="highlight">{next_billing_date}</span></p>
        <a href="https://frenzyflow.app/dashboard" class="btn">Go to Dashboard</a>
        <p style="font-size: 12px; color: #666;">Need to update your payment method or manage your subscription? <a href="https://frenzyflow.app/billing" style="color: #00D4FF;">Manage Billing</a></p>
'''
        return self.send_email(
            user_email,
            f"Payment Confirmed - {tier.title()} Plan",
            self._get_base_template(content)
        )
    
    def send_payment_failed(self, user_email: str, user_name: str, tier: str, retry_date: str) -> bool:
        content = f'''
        <h1><span class="warning">Payment Failed</span></h1>
        <p>Hi {user_name or 'there'},</p>
        <p>We were unable to process your payment for the <span class="highlight">{tier.title()}</span> plan.</p>
        <p>Don't worry - your content is safe and we'll automatically retry on <span class="highlight">{retry_date}</span>.</p>
        <p>To avoid any interruption to your service, please update your payment method:</p>
        <a href="https://frenzyflow.app/billing" class="btn">Update Payment Method</a>
        <p style="font-size: 14px; color: #a0a0a0;">Common reasons for failed payments:</p>
        <ul style="color: #a0a0a0; font-size: 14px;">
            <li>Expired card</li>
            <li>Insufficient funds</li>
            <li>Card declined by bank</li>
        </ul>
        <p>If you have any questions, just reply to this email.</p>
'''
        return self.send_email(
            user_email,
            "Action Required: Payment Failed",
            self._get_base_template(content)
        )
    
    def send_renewal_reminder(self, user_email: str, user_name: str, tier: str, amount: str, renewal_date: str) -> bool:
        content = f'''
        <h1>Subscription Renewal Reminder</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>Your <span class="highlight">{tier.title()}</span> subscription will renew in 3 days.</p>
        <p>Renewal details:</p>
        <ul style="color: #a0a0a0;">
            <li>Plan: <span class="highlight">{tier.title()}</span></li>
            <li>Amount: <span class="highlight">{amount}</span></li>
            <li>Renewal date: <span class="highlight">{renewal_date}</span></li>
        </ul>
        <p>No action needed - your subscription will renew automatically.</p>
        <a href="https://frenzyflow.app/billing" class="btn">Manage Subscription</a>
        <p style="font-size: 12px; color: #666;">Want to cancel or change plans? You can do so anytime from your billing page.</p>
'''
        return self.send_email(
            user_email,
            f"Subscription Renewal in 3 Days",
            self._get_base_template(content)
        )
    
    def send_low_credits_warning(self, user_email: str, user_name: str, remaining_credits: int, total_credits: int, tier: str) -> bool:
        percentage = round((remaining_credits / total_credits) * 100) if total_credits > 0 else 0
        content = f'''
        <h1>Running Low on Credits</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>You have <span class="warning">{remaining_credits} credits remaining</span> ({percentage}% of your {total_credits} monthly credits).</p>
        <p>At your current usage rate, you may run out before your next billing cycle.</p>
        <p>Options to keep creating:</p>
        <ul style="color: #a0a0a0;">
            <li><span class="highlight">Upgrade your plan</span> for more monthly credits</li>
            <li>Wait for your credits to refresh on your next billing date</li>
        </ul>
        <a href="https://frenzyflow.app/pricing" class="btn">Upgrade Plan</a>
        <p style="font-size: 12px; color: #666;">You're currently on the {tier.title()} plan.</p>
'''
        return self.send_email(
            user_email,
            "Low Credits Warning - Upgrade to Keep Creating",
            self._get_base_template(content)
        )
    
    def send_credits_exhausted(self, user_email: str, user_name: str, tier: str, renewal_date: str) -> bool:
        content = f'''
        <h1>Credits Exhausted</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>You've used all your credits for this billing period.</p>
        <p>Your credits will refresh on <span class="highlight">{renewal_date}</span>.</p>
        <p>Want to keep creating now?</p>
        <a href="https://frenzyflow.app/pricing" class="btn">Upgrade for More Credits</a>
        <p style="font-size: 12px; color: #666;">Your existing videos and clips are always available - you own your content!</p>
'''
        return self.send_email(
            user_email,
            "Credits Exhausted - Upgrade to Continue",
            self._get_base_template(content)
        )
    
    def send_welcome_email(self, user_email: str, user_name: str) -> bool:
        content = f'''
        <h1>Welcome to Frenzy! Let's Go Viral</h1>
        <p>Hi {user_name or 'there'},</p>
        <p>You're in! Welcome to the creator revolution. Frenzy uses AI to turn your long videos into viral-ready clips in minutes.</p>
        
        <div style="background: rgba(0, 212, 255, 0.1); border-radius: 12px; padding: 24px; margin: 24px 0;">
            <h2 style="color: #00D4FF; font-size: 18px; margin: 0 0 16px 0;">Get Started in 3 Easy Steps</h2>
            <table style="width: 100%; border-collapse: collapse;">
                <tr>
                    <td style="padding: 8px 0; color: #ffffff;">
                        <span style="background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 4px 10px; border-radius: 20px; font-weight: 600; margin-right: 12px;">1</span>
                        Upload any video or paste a YouTube link
                    </td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #ffffff;">
                        <span style="background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 4px 10px; border-radius: 20px; font-weight: 600; margin-right: 12px;">2</span>
                        Our AI finds the most viral-worthy moments
                    </td>
                </tr>
                <tr>
                    <td style="padding: 8px 0; color: #ffffff;">
                        <span style="background: linear-gradient(135deg, #00D4FF, #FF0080); color: white; padding: 4px 10px; border-radius: 20px; font-weight: 600; margin-right: 12px;">3</span>
                        Export with captions, ready for TikTok, Reels & Shorts
                    </td>
                </tr>
            </table>
        </div>
        
        <div style="background: rgba(255, 0, 128, 0.1); border-radius: 12px; padding: 20px; margin: 24px 0;">
            <p style="color: #FF0080; font-weight: 600; margin: 0 0 8px 0;">Your Free Account Includes:</p>
            <p style="color: #ffffff; margin: 0;"><span class="highlight">60 minutes</span> of video processing each month - that's enough for multiple viral clips!</p>
        </div>
        
        <a href="https://frenzyflow.app/dashboard" class="btn">Create Your First Clip</a>
        
        <p style="margin-top: 30px; color: #a0a0a0;">Got questions? Just reply to this email - we're real humans and we love helping creators succeed.</p>
        
        <p style="color: #ffffff;">Let's make something viral,<br><span class="highlight">The Frenzy Team</span></p>
'''
        return self.send_email(
            user_email,
            "Welcome to Frenzy - Let's Create Your First Viral Clip!",
            self._get_base_template(content)
        )


email_service = EmailService()
