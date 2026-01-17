#!/usr/bin/env python3
"""
QA Seed Script - Creates test data for frontend QA testing
Run with: python qa_seed.py

Creates:
- Test user with email/password
- Sample Video record
- Sample Clip record (for /editor/<clip_id>)
- Sample ClipEdit record (for /ai-editor/<clip_id>)
- Sample Avatar and AvatarSession (for /avatar-studio)

This script is idempotent - safe to run multiple times.
"""
import os
import uuid
from datetime import datetime

QA_EMAIL = os.environ.get('QA_TEST_EMAIL', 'qa-test@frenzy.local')
QA_PASSWORD = os.environ.get('QA_TEST_PASSWORD', 'TestPassword123!')
QA_SESSION_MARKER = 'qa-seed-session-001'

def seed_qa_data():
    from app import app, db
    from models import User, Video, Clip, ClipEdit, Avatar, AvatarSession
    
    with app.app_context():
        print("Starting QA seed process...")
        
        user = User.query.filter_by(email=QA_EMAIL).first()
        if user:
            print(f"QA user already exists: {user.id}")
            user.credits_used = 0
            user.credits_limit = 60
            user.avatar_minutes_balance = 30.0
            user.subscription_tier = 'starter'
            db.session.commit()
            print("  -> Reset user credits to fresh state")
        else:
            user = User(
                id=str(uuid.uuid4()),
                email=QA_EMAIL,
                first_name='QA',
                last_name='Tester',
                auth_provider='email',
                email_verified=True,
                subscription_tier='starter',
                credits_used=0,
                credits_limit=60,
                avatar_minutes_balance=30.0
            )
            user.set_password(QA_PASSWORD)
            db.session.add(user)
            db.session.commit()
            print(f"Created QA user: {user.id}")
        
        video = Video.query.filter_by(user_id=user.id, title='QA Test Video').first()
        if video:
            print(f"QA video already exists: {video.id}")
        else:
            video = Video(
                user_id=user.id,
                url='https://example.com/qa-test-video.mp4',
                title='QA Test Video',
                filename='qa_test_video.mp4',
                file_path=None,
                thumbnail=None,
                duration=120.0,
                status='ready'
            )
            db.session.add(video)
            db.session.commit()
            print(f"Created QA video: {video.id}")
        
        clip = Clip.query.filter_by(video_id=video.id, title='QA Test Clip').first()
        if clip:
            print(f"QA clip already exists: {clip.id}")
        else:
            clip = Clip(
                video_id=video.id,
                clip_number=1,
                title='QA Test Clip',
                theme='test',
                hook_line='This is a test hook line for QA testing',
                file_path=None,
                start_time=0.0,
                end_time=30.0,
                duration=30.0,
                transcript_text='This is a sample transcript for QA testing. It contains example text.',
                hook_score=85.0,
                status='ready'
            )
            db.session.add(clip)
            db.session.commit()
            print(f"Created QA clip: {clip.id}")
        
        edit = ClipEdit.query.filter_by(clip_id=clip.id).first()
        if edit:
            print(f"QA clip edit already exists: {edit.id}")
        else:
            edit = ClipEdit(
                clip_id=clip.id,
                edit_type='trim',
                params={'start': 0.5, 'end': 29.5},
                order_index=0,
                enabled=True
            )
            db.session.add(edit)
            db.session.commit()
            print(f"Created QA clip edit: {edit.id}")
        
        avatar = Avatar.query.filter_by(user_id=user.id, name='QA Avatar').first()
        if avatar:
            print(f"QA avatar already exists: {avatar.id}")
        else:
            avatar = Avatar(
                user_id=user.id,
                name='QA Avatar',
                description='Test avatar for QA',
                image_path='/avatars/aria_chrome.png',
                thumbnail_path='/avatars/thumb_aria_chrome.png',
                avatar_type='custom',
                category='general',
                is_public=False
            )
            db.session.add(avatar)
            db.session.commit()
            print(f"Created QA avatar: {avatar.id}")
        
        session = AvatarSession.query.filter_by(
            user_id=user.id, 
            avatar_id=avatar.id,
            session_id=QA_SESSION_MARKER
        ).first()
        if session:
            print(f"QA avatar session already exists: {session.id}")
        else:
            session = AvatarSession(
                session_id=QA_SESSION_MARKER,
                user_id=user.id,
                avatar_id=avatar.id,
                status='completed',
                total_duration_seconds=60.0,
                segments_count=1,
                minutes_consumed=1.0,
                resolution='720p',
                mode='animation',
                started_at=datetime.now(),
                completed_at=datetime.now()
            )
            db.session.add(session)
            db.session.commit()
            print(f"Created QA avatar session: {session.id}")
        
        print("\n" + "=" * 50)
        print("QA SEED COMPLETE")
        print("=" * 50)
        print(f"\nTest Credentials:")
        print(f"  Email: {QA_EMAIL}")
        print(f"  Password: {QA_PASSWORD}")
        print(f"\nTest URLs:")
        print(f"  Video Editor: /editor/{clip.id}")
        print(f"  AI Editor: /ai-editor/{clip.id}")
        print(f"  Avatar Studio: /avatar-studio")
        print(f"\nIDs:")
        print(f"  User ID: {user.id}")
        print(f"  Video ID: {video.id}")
        print(f"  Clip ID: {clip.id}")
        print(f"  Avatar ID: {avatar.id}")
        print("=" * 50)


if __name__ == '__main__':
    seed_qa_data()
