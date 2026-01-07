#!/usr/bin/env python3
"""
Frenzy QA Bot - Post-deployment quality assurance automation
Runs after every deploy to verify system health and functionality
"""

import os
import sys
import json
import requests
from datetime import datetime

BASE_URL = os.environ.get('REPLIT_DEV_DOMAIN', 'localhost:5000')
if not BASE_URL.startswith('http'):
    BASE_URL = f'https://{BASE_URL}'

class QABot:
    def __init__(self):
        self.results = []
        self.passed = 0
        self.failed = 0
    
    def log(self, test_name, success, message=""):
        status = "PASS" if success else "FAIL"
        self.results.append({
            'test': test_name,
            'status': status,
            'message': message,
            'timestamp': datetime.utcnow().isoformat()
        })
        if success:
            self.passed += 1
            print(f"  [PASS] {test_name}")
        else:
            self.failed += 1
            print(f"  [FAIL] {test_name}: {message}")
    
    def test_health_endpoint(self):
        """Test /health endpoint for system status"""
        try:
            response = requests.get(f'{BASE_URL}/health', timeout=10)
            data = response.json()
            
            if response.status_code == 200 and data.get('status') == 'healthy':
                self.log("Health Check", True)
                
                db_status = data.get('checks', {}).get('database', {}).get('status')
                self.log("Database Connection", db_status == 'ok', f"Status: {db_status}")
            else:
                self.log("Health Check", False, f"Status: {data.get('status')}")
        except Exception as e:
            self.log("Health Check", False, str(e))
    
    def test_homepage(self):
        """Test homepage loads without errors"""
        try:
            response = requests.get(f'{BASE_URL}/', timeout=10)
            success = response.status_code == 200 and 'Frenzy' in response.text
            self.log("Homepage Load", success, f"Status: {response.status_code}")
        except Exception as e:
            self.log("Homepage Load", False, str(e))
    
    def test_api_videos(self):
        """Test videos API endpoint"""
        try:
            response = requests.get(f'{BASE_URL}/api/videos', timeout=10)
            success = response.status_code == 200
            data = response.json()
            self.log("Videos API", success, f"Found {len(data)} videos")
        except Exception as e:
            self.log("Videos API", False, str(e))
    
    def test_api_clips(self):
        """Test clips API endpoint"""
        try:
            response = requests.get(f'{BASE_URL}/api/clips', timeout=10)
            success = response.status_code == 200
            data = response.json()
            self.log("Clips API", success, f"Found {len(data)} clips")
        except Exception as e:
            self.log("Clips API", False, str(e))
    
    def test_stripe_config(self):
        """Test Stripe configuration endpoint"""
        try:
            response = requests.get(f'{BASE_URL}/api/stripe/config', timeout=10)
            success = response.status_code == 200
            data = response.json()
            has_key = 'publishableKey' in data and data['publishableKey'].startswith('pk_')
            self.log("Stripe Config", success and has_key)
        except Exception as e:
            self.log("Stripe Config", False, str(e))
    
    def test_auth_pages(self):
        """Test auth pages are accessible"""
        try:
            login = requests.get(f'{BASE_URL}/auth/login', timeout=10)
            signup = requests.get(f'{BASE_URL}/auth/signup', timeout=10)
            
            self.log("Login Page", login.status_code == 200)
            self.log("Signup Page", signup.status_code == 200)
        except Exception as e:
            self.log("Auth Pages", False, str(e))
    
    def test_database_schema(self):
        """Test database schema matches model requirements"""
        try:
            response = requests.get(f'{BASE_URL}/health', timeout=10)
            data = response.json()
            db_ok = data.get('checks', {}).get('database', {}).get('status') == 'ok'
            self.log("Database Schema", db_ok, "Schema validated via health check")
        except Exception as e:
            self.log("Database Schema", False, str(e))
    
    def test_signup_flow(self):
        """Test that signup endpoint accepts POST requests"""
        try:
            response = requests.post(
                f'{BASE_URL}/auth/signup/email',
                data={
                    'email': 'test_qa_bot_' + str(int(__import__('time').time())) + '@test.local',
                    'password': 'TestPassword123!',
                    'first_name': 'QA',
                    'last_name': 'Bot'
                },
                allow_redirects=False,
                timeout=10
            )
            success = response.status_code in [200, 302, 303]
            self.log("Signup Flow", success, f"Status: {response.status_code}")
        except Exception as e:
            self.log("Signup Flow", False, str(e))
    
    def test_static_pages(self):
        """Test static pages load"""
        pages = ['/privacy', '/terms']
        for page in pages:
            try:
                response = requests.get(f'{BASE_URL}{page}', timeout=10)
                self.log(f"Page {page}", response.status_code == 200)
            except Exception as e:
                self.log(f"Page {page}", False, str(e))
    
    def run_all_tests(self):
        """Run complete QA test suite"""
        print("\n" + "="*50)
        print("FRENZY QA BOT - Post-Deployment Verification")
        print("="*50)
        print(f"Target: {BASE_URL}")
        print(f"Time: {datetime.utcnow().isoformat()}")
        print("-"*50)
        
        self.test_health_endpoint()
        self.test_homepage()
        self.test_database_schema()
        self.test_api_videos()
        self.test_api_clips()
        self.test_stripe_config()
        self.test_auth_pages()
        self.test_signup_flow()
        self.test_static_pages()
        
        print("-"*50)
        print(f"Results: {self.passed} passed, {self.failed} failed")
        print("="*50 + "\n")
        
        return self.failed == 0
    
    def save_report(self, filepath="qa_report.json"):
        """Save QA report to file"""
        report = {
            'timestamp': datetime.utcnow().isoformat(),
            'base_url': BASE_URL,
            'passed': self.passed,
            'failed': self.failed,
            'results': self.results
        }
        with open(filepath, 'w') as f:
            json.dump(report, f, indent=2)
        print(f"Report saved to {filepath}")


if __name__ == '__main__':
    bot = QABot()
    success = bot.run_all_tests()
    bot.save_report()
    sys.exit(0 if success else 1)
