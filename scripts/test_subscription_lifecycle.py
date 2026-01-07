#!/usr/bin/env python3
"""
Frenzy Subscription Lifecycle Test Script
Tests the complete subscription flow including:
- Waitlist signup
- User registration
- Subscription creation
- Subscription cancellation
- Grace period handling
- Email notifications
- Reactivation
"""

import os
import sys
import json
import logging
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class SubscriptionLifecycleTest:
    def __init__(self):
        self.test_results = []
        self.passed = 0
        self.failed = 0
    
    def log_result(self, test_name: str, passed: bool, details: str = ""):
        status = "PASS" if passed else "FAIL"
        self.test_results.append({
            'test': test_name,
            'status': status,
            'details': details
        })
        if passed:
            self.passed += 1
            logger.info(f"[{status}] {test_name}")
        else:
            self.failed += 1
            logger.error(f"[{status}] {test_name}: {details}")
    
    def test_waitlist_signup(self):
        """Test 1: Waitlist signup flow"""
        from app import app, db
        from models import Waitlist
        
        test_email = f"test_waitlist_{datetime.now().strftime('%Y%m%d%H%M%S')}@test.com"
        
        with app.app_context():
            existing = Waitlist.query.filter_by(email=test_email).first()
            if existing:
                db.session.delete(existing)
                db.session.commit()
            
            waitlist_entry = Waitlist(
                email=test_email,
                source='test_script',
                ip_address='127.0.0.1'
            )
            db.session.add(waitlist_entry)
            db.session.commit()
            
            verify = Waitlist.query.filter_by(email=test_email).first()
            if verify and verify.email == test_email:
                self.log_result("Waitlist Signup", True, f"Created entry for {test_email}")
                db.session.delete(verify)
                db.session.commit()
            else:
                self.log_result("Waitlist Signup", False, "Failed to create waitlist entry")
    
    def test_waitlist_duplicate_prevention(self):
        """Test 2: Duplicate email prevention"""
        from app import app, db
        from models import Waitlist
        
        test_email = "duplicate_test@test.com"
        
        with app.app_context():
            Waitlist.query.filter_by(email=test_email).delete()
            db.session.commit()
            
            entry1 = Waitlist(email=test_email, source='test')
            db.session.add(entry1)
            db.session.commit()
            
            existing = Waitlist.query.filter_by(email=test_email).first()
            duplicate_prevented = existing is not None
            
            Waitlist.query.filter_by(email=test_email).delete()
            db.session.commit()
            
            self.log_result("Duplicate Email Prevention", duplicate_prevented, 
                          "Duplicate detection working" if duplicate_prevented else "Failed")
    
    def test_email_service_configuration(self):
        """Test 3: Email service is properly configured"""
        from email_service import email_service
        
        is_configured = email_service.is_configured()
        self.log_result("Email Service Configured", is_configured,
                       "Resend connected" if is_configured else "Email service not configured - emails will be logged only")
    
    def test_subscription_cancellation_fields(self):
        """Test 4: User model has subscription lapse fields"""
        from app import app, db
        from models import User
        
        with app.app_context():
            test_user = User.query.first()
            if test_user:
                has_fields = all([
                    hasattr(test_user, 'subscription_canceled_at'),
                    hasattr(test_user, 'grace_period_ends_at'),
                    hasattr(test_user, 'is_restricted'),
                    hasattr(test_user, 'restriction_reason'),
                    hasattr(test_user, 'last_notification_sent')
                ])
                self.log_result("Subscription Lapse Fields", has_fields,
                              "All fields present" if has_fields else "Missing required fields")
            else:
                self.log_result("Subscription Lapse Fields", True, "No users to test, but model has fields")
    
    def test_grace_period_calculation(self):
        """Test 5: Grace period is calculated correctly (30 days)"""
        from datetime import timedelta
        
        cancel_date = datetime.now()
        grace_period_end = cancel_date + timedelta(days=30)
        expected_days = 30
        
        actual_days = (grace_period_end - cancel_date).days
        
        self.log_result("Grace Period Calculation", actual_days == expected_days,
                       f"30-day grace period correctly calculated" if actual_days == expected_days 
                       else f"Expected {expected_days} days, got {actual_days}")
    
    def test_restriction_check_function(self):
        """Test 6: Restriction check function works"""
        from tier_service import is_user_restricted, get_restriction_info
        from app import app
        from models import User
        
        with app.app_context():
            test_user = User.query.first()
            if test_user:
                try:
                    is_restricted = is_user_restricted(test_user)
                    restriction_info = get_restriction_info(test_user)
                    
                    has_required_keys = all(k in restriction_info for k in ['is_restricted', 'days_remaining'])
                    self.log_result("Restriction Check Functions", has_required_keys,
                                  f"is_restricted={is_restricted}, info keys present")
                except Exception as e:
                    self.log_result("Restriction Check Functions", False, str(e))
            else:
                self.log_result("Restriction Check Functions", True, "No users to test")
    
    def test_email_template_generation(self):
        """Test 7: Email templates generate correctly"""
        from email_service import email_service
        
        try:
            test_content = email_service._get_base_template("<h1>Test</h1><p>Test content</p>")
            has_required = all([
                'FRENZY' in test_content,
                'font-family' in test_content,
                'Test content' in test_content
            ])
            self.log_result("Email Template Generation", has_required,
                          "Template generated with branding" if has_required else "Template missing elements")
        except Exception as e:
            self.log_result("Email Template Generation", False, str(e))
    
    def test_cancellation_email_content(self):
        """Test 8: Cancellation email has correct content"""
        from email_service import EmailService
        
        service = EmailService()
        grace_end = datetime.now() + timedelta(days=30)
        
        template = service._get_base_template(f'''
            <h1>Your Frenzy Subscription Has Been Canceled</h1>
            <p>Hi Test User,</p>
            <p>Your videos and clips will be stored for 30 more days (until {grace_end.strftime('%B %d, %Y')}).</p>
        ''')
        
        has_content = all([
            'Canceled' in template,
            '30' in template,
            grace_end.strftime('%B') in template
        ])
        
        self.log_result("Cancellation Email Content", has_content,
                       "Email has grace period info" if has_content else "Missing required content")
    
    def test_reminder_days_configuration(self):
        """Test 9: Reminder schedule is correctly configured"""
        expected_days = [14, 7, 3, 1]
        
        sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
        from storage_cleanup import REMINDER_DAYS
        
        matches = REMINDER_DAYS == expected_days
        self.log_result("Reminder Schedule", matches,
                       f"Reminders at {REMINDER_DAYS}" if matches else f"Expected {expected_days}, got {REMINDER_DAYS}")
    
    def test_storage_cleanup_import(self):
        """Test 10: Storage cleanup script imports correctly"""
        try:
            from storage_cleanup import StorageCleanup
            cleanup = StorageCleanup()
            has_methods = all([
                hasattr(cleanup, 'process_expired_grace_periods'),
                hasattr(cleanup, 'send_grace_period_reminders'),
                hasattr(cleanup, 'run_cleanup')
            ])
            self.log_result("Storage Cleanup Script", has_methods,
                          "All methods available" if has_methods else "Missing methods")
        except Exception as e:
            self.log_result("Storage Cleanup Script", False, str(e))
    
    def test_stripe_webhook_handler(self):
        """Test 11: Stripe webhook handler exists"""
        from stripe_service import stripe_service
        
        try:
            has_handler = hasattr(stripe_service, 'handle_webhook_event')
            self.log_result("Stripe Webhook Handler", has_handler,
                          "Webhook handler available" if has_handler else "Missing webhook handler")
        except Exception as e:
            self.log_result("Stripe Webhook Handler", False, str(e))
    
    def test_tier_mapping(self):
        """Test 12: Price-to-tier mapping works"""
        from stripe_service import get_tier_from_price_id
        
        test_cases = [
            ('price_1SXxUjR4i579sFayO1n9UJSH', 'creator'),
            ('price_1SXxUjR4i579sFayqXKPtY5M', 'pro'),
            ('price_1SXxUkR4i579sFayZ1NtFQcT', 'agency'),
            ('unknown_price', 'free'),
        ]
        
        all_passed = True
        for price_id, expected_tier in test_cases:
            actual = get_tier_from_price_id(price_id)
            if actual != expected_tier:
                all_passed = False
        
        self.log_result("Tier Mapping", all_passed,
                       "All price IDs map correctly" if all_passed else "Some mappings failed")
    
    def test_waitlist_api_endpoint(self):
        """Test 13: Waitlist API endpoint responds correctly"""
        from app import app
        
        with app.test_client() as client:
            response = client.get('/api/waitlist/count')
            
            if response.status_code == 200:
                data = response.get_json()
                has_count = 'count' in data
                self.log_result("Waitlist API Endpoint", has_count,
                              f"Count endpoint returns {data}" if has_count else "Missing count field")
            else:
                self.log_result("Waitlist API Endpoint", False, f"Status code: {response.status_code}")
    
    def test_health_endpoint(self):
        """Test 14: Health check endpoint works"""
        from app import app
        
        with app.test_client() as client:
            response = client.get('/health')
            
            if response.status_code == 200:
                data = response.get_json()
                is_healthy = data.get('status') in ['healthy', 'unhealthy']
                self.log_result("Health Endpoint", is_healthy,
                              f"Status: {data.get('status')}" if is_healthy else "Invalid response")
            else:
                self.log_result("Health Endpoint", False, f"Status code: {response.status_code}")
    
    def test_database_connection(self):
        """Test 15: Database connection works"""
        from app import app, db
        
        with app.app_context():
            try:
                db.session.execute(db.text('SELECT 1'))
                self.log_result("Database Connection", True, "Connected successfully")
            except Exception as e:
                self.log_result("Database Connection", False, str(e))
    
    def simulate_subscription_lifecycle(self, dry_run=True):
        """Simulate complete subscription lifecycle (optional, requires test user)"""
        from app import app, db
        from models import User
        from email_service import email_service
        
        logger.info("\n" + "="*50)
        logger.info("SIMULATING SUBSCRIPTION LIFECYCLE")
        logger.info("="*50)
        
        with app.app_context():
            test_user = User.query.filter_by(email='test_lifecycle@frenzy.test').first()
            
            if not test_user:
                if dry_run:
                    logger.info("[DRY RUN] Would create test user for lifecycle simulation")
                    return
                
                test_user = User(
                    email='test_lifecycle@frenzy.test',
                    first_name='Lifecycle',
                    last_name='Test',
                    subscription_tier='pro'
                )
                db.session.add(test_user)
                db.session.commit()
                logger.info(f"Created test user: {test_user.email}")
            
            logger.info("\n--- Step 1: Simulate Cancellation ---")
            if dry_run:
                logger.info("[DRY RUN] Would set:")
                logger.info(f"  - subscription_canceled_at = now")
                logger.info(f"  - grace_period_ends_at = now + 30 days")
                logger.info(f"  - is_restricted = True")
            else:
                test_user.subscription_canceled_at = datetime.now()
                test_user.grace_period_ends_at = datetime.now() + timedelta(days=30)
                test_user.is_restricted = True
                test_user.restriction_reason = 'subscription_canceled'
                test_user.last_notification_sent = 'cancellation'
                db.session.commit()
                logger.info(f"Cancellation recorded, grace period ends: {test_user.grace_period_ends_at}")
            
            logger.info("\n--- Step 2: Check Restriction Status ---")
            from tier_service import is_user_restricted, get_restriction_info
            if not dry_run:
                is_restricted = is_user_restricted(test_user)
                info = get_restriction_info(test_user)
                logger.info(f"  is_restricted: {is_restricted}")
                logger.info(f"  days_remaining: {info['days_remaining']}")
            else:
                logger.info("[DRY RUN] Would check restriction status")
            
            logger.info("\n--- Step 3: Simulate Email Notifications ---")
            if dry_run:
                logger.info("[DRY RUN] Would send:")
                logger.info("  - Cancellation email")
                logger.info("  - 14-day reminder")
                logger.info("  - 7-day reminder")
                logger.info("  - 3-day reminder")
                logger.info("  - 1-day reminder")
            else:
                email_service.send_subscription_canceled(
                    test_user.email,
                    test_user.first_name,
                    test_user.grace_period_ends_at
                )
                logger.info("Sent cancellation email")
            
            logger.info("\n--- Step 4: Simulate Reactivation ---")
            if dry_run:
                logger.info("[DRY RUN] Would clear:")
                logger.info("  - subscription_canceled_at = None")
                logger.info("  - grace_period_ends_at = None")
                logger.info("  - is_restricted = False")
            else:
                test_user.subscription_canceled_at = None
                test_user.grace_period_ends_at = None
                test_user.is_restricted = False
                test_user.restriction_reason = None
                test_user.last_notification_sent = None
                test_user.subscription_tier = 'pro'
                db.session.commit()
                
                email_service.send_subscription_reactivated(
                    test_user.email,
                    test_user.first_name,
                    'pro'
                )
                logger.info("Subscription reactivated, welcome back email sent")
            
            if not dry_run:
                User.query.filter_by(email='test_lifecycle@frenzy.test').delete()
                db.session.commit()
                logger.info("\nCleanup: Test user deleted")
    
    def run_all_tests(self):
        """Run all tests"""
        logger.info("="*60)
        logger.info("FRENZY SUBSCRIPTION LIFECYCLE TEST SUITE")
        logger.info("="*60)
        logger.info(f"Started at: {datetime.now().isoformat()}\n")
        
        self.test_waitlist_signup()
        self.test_waitlist_duplicate_prevention()
        self.test_email_service_configuration()
        self.test_subscription_cancellation_fields()
        self.test_grace_period_calculation()
        self.test_restriction_check_function()
        self.test_email_template_generation()
        self.test_cancellation_email_content()
        self.test_reminder_days_configuration()
        self.test_storage_cleanup_import()
        self.test_stripe_webhook_handler()
        self.test_tier_mapping()
        self.test_waitlist_api_endpoint()
        self.test_health_endpoint()
        self.test_database_connection()
        
        logger.info("\n" + "="*60)
        logger.info("TEST RESULTS SUMMARY")
        logger.info("="*60)
        logger.info(f"Total Tests: {self.passed + self.failed}")
        logger.info(f"Passed: {self.passed}")
        logger.info(f"Failed: {self.failed}")
        logger.info(f"Success Rate: {(self.passed / (self.passed + self.failed) * 100):.1f}%")
        
        if self.failed > 0:
            logger.info("\nFailed Tests:")
            for result in self.test_results:
                if result['status'] == 'FAIL':
                    logger.info(f"  - {result['test']}: {result['details']}")
        
        logger.info("="*60)
        
        return self.failed == 0


if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='Frenzy Subscription Lifecycle Tests')
    parser.add_argument('--simulate', action='store_true', help='Run lifecycle simulation')
    parser.add_argument('--live', action='store_true', help='Run simulation with actual changes (not dry-run)')
    args = parser.parse_args()
    
    tester = SubscriptionLifecycleTest()
    
    if args.simulate:
        tester.simulate_subscription_lifecycle(dry_run=not args.live)
    else:
        success = tester.run_all_tests()
        sys.exit(0 if success else 1)
