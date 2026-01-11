"""Add missing columns to ensure schema completeness

Revision ID: 002_add_missing_columns
Revises: 001_baseline
Create Date: 2025-12-29

This migration adds any columns that may be missing from older databases.
Uses IF NOT EXISTS logic to be idempotent.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text

revision = '002_add_missing_columns'
down_revision = '001_baseline'
branch_labels = None
depends_on = None


def column_exists(connection, table_name, column_name):
    """Check if a column exists in a table."""
    result = connection.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = :table AND column_name = :column"
    ), {"table": table_name, "column": column_name})
    return result.fetchone() is not None


VALID_TABLES = {'users', 'clips', 'videos', 'showcase_items', 'music_library', 'flask_dance_oauth', 'community_showcase'}
VALID_COLUMN_PATTERN = r'^[a-z_][a-z0-9_]*$'
VALID_COL_TYPE_PATTERN = r'^[A-Z]+(\s+(DEFAULT\s+[A-Z0-9._\-]+|\(\d+\)))*$'

def add_column_if_not_exists(connection, table, column, col_type):
    """Add column only if it doesn't exist. Uses whitelist validation for safety."""
    import re
    if table not in VALID_TABLES:
        raise ValueError(f"Invalid table name: {table}")
    if not re.match(VALID_COLUMN_PATTERN, column):
        raise ValueError(f"Invalid column name: {column}")
    if not re.match(VALID_COL_TYPE_PATTERN, col_type):
        raise ValueError(f"Invalid column type: {col_type}")
    
    if not column_exists(connection, table, column):
        ddl = 'ALTER TABLE "{table}" ADD COLUMN "{column}" {col_type}'.format(
            table=table, column=column, col_type=col_type
        )
        connection.execute(text(ddl))
        print(f"Added column {column} to {table}")


def upgrade():
    connection = op.get_bind()
    
    # =========================================
    # USER TABLE COLUMNS
    # =========================================
    user_columns = [
        ('subscription_canceled_at', 'TIMESTAMP'),
        ('grace_period_ends_at', 'TIMESTAMP'),
        ('is_restricted', 'BOOLEAN DEFAULT FALSE'),
        ('restriction_reason', 'VARCHAR(255)'),
        ('last_notification_sent', 'VARCHAR(255)'),
        ('billing_cycle_start', 'TIMESTAMP'),
        ('billing_cycle_end', 'TIMESTAMP'),
        ('credits_rollover', 'INTEGER DEFAULT 0'),
        ('avatar_minutes_balance', 'FLOAT DEFAULT 0.0'),
        ('avatar_minutes_used_this_period', 'FLOAT DEFAULT 0.0'),
        ('avatar_minutes_overage', 'FLOAT DEFAULT 0.0'),
        ('payment_failed_at', 'TIMESTAMP'),
        ('low_credits_notified_at', 'TIMESTAMP'),
        ('email_verification_token', 'VARCHAR(255)'),
        ('email_verification_sent_at', 'TIMESTAMP'),
        ('password_reset_token', 'VARCHAR(255)'),
        ('password_reset_sent_at', 'TIMESTAMP'),
        ('marketing_emails_opted_in', 'BOOLEAN DEFAULT FALSE'),
        ('welcome_email_sent', 'BOOLEAN DEFAULT FALSE'),
        ('custom_logo_path', 'VARCHAR(500)'),
        ('is_admin', 'BOOLEAN DEFAULT FALSE'),
    ]
    
    for col_name, col_type in user_columns:
        add_column_if_not_exists(connection, 'users', col_name, col_type)
    
    # =========================================
    # CLIPS TABLE COLUMNS
    # =========================================
    clip_columns = [
        ('hook', 'FLOAT'),
        ('flow', 'FLOAT'),
        ('value', 'FLOAT'),
        ('trend', 'FLOAT'),
        ('visual_engagement', 'FLOAT'),
        ('visual_quality', 'FLOAT'),
        ('visual_dynamics', 'FLOAT'),
        ('visual_score', 'FLOAT'),
        ('visual_notes', 'TEXT'),
        ('trend_enhanced', 'FLOAT'),
        ('best_platform', 'VARCHAR(50)'),
        ('trend_matches', 'TEXT'),
        ('trend_opportunities', 'TEXT'),
        ('hook_line', 'TEXT'),
        ('reasons', 'TEXT'),
        ('platform_fit', 'TEXT'),
        ('category', 'VARCHAR(50)'),
        ('original_file_path', 'VARCHAR(500)'),
        ('rendered_file_path', 'VARCHAR(500)'),
        ('edit_hash', 'VARCHAR(255)'),
    ]
    
    for col_name, col_type in clip_columns:
        add_column_if_not_exists(connection, 'clips', col_name, col_type)
    
    # =========================================
    # VIDEOS TABLE COLUMNS
    # =========================================
    video_columns = [
        ('download_progress', 'INTEGER DEFAULT 0'),
        ('download_speed', 'VARCHAR(100)'),
        ('download_eta', 'VARCHAR(100)'),
        ('downloaded_bytes', 'BIGINT DEFAULT 0'),
        ('total_bytes', 'BIGINT'),
        ('detected_footage_type', 'VARCHAR(100)'),
        ('footage_confidence', 'FLOAT'),
        ('footage_signals', 'TEXT'),
        ('footage_override', 'VARCHAR(100)'),
        ('perception_analyzed', 'BOOLEAN DEFAULT FALSE'),
        ('perception_data', 'JSONB'),
        ('audio_energy_avg', 'FLOAT'),
        ('scene_change_count', 'INTEGER'),
        ('filler_word_count', 'INTEGER'),
        ('silence_ratio', 'FLOAT'),
        ('cloud_storage_key', 'VARCHAR'),
    ]
    
    for col_name, col_type in video_columns:
        add_column_if_not_exists(connection, 'videos', col_name, col_type)
    
    # =========================================
    # COMMUNITY SHOWCASE COLUMNS
    # =========================================
    showcase_columns = [
        ('category', 'VARCHAR(50)'),
        ('tags', 'JSONB'),
        ('effects_used', 'JSONB'),
        ('ai_model_used', 'VARCHAR(100)'),
    ]
    
    for col_name, col_type in showcase_columns:
        add_column_if_not_exists(connection, 'community_showcase', col_name, col_type)
    
    # =========================================
    # ENSURE IMPORTANT TABLES EXIST
    # =========================================
    
    # ClipEdit table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS clip_edits (
            id SERIAL PRIMARY KEY,
            clip_id INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
            edit_type VARCHAR(100) NOT NULL,
            params JSONB,
            order_index INTEGER DEFAULT 0,
            enabled BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # UserAudio table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS user_audio (
            id SERIAL PRIMARY KEY,
            user_id VARCHAR(255) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title VARCHAR(255) NOT NULL,
            file_path VARCHAR(500) NOT NULL,
            source_url VARCHAR(1000),
            duration FLOAT DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # AvatarCreditLedger table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS avatar_credit_ledger (
            id SERIAL PRIMARY KEY,
            user_id VARCHAR(255) NOT NULL REFERENCES users(id),
            change_amount FLOAT NOT NULL,
            balance_after FLOAT NOT NULL,
            transaction_type VARCHAR(50) NOT NULL,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # DownloadJob table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS download_jobs (
            id VARCHAR(255) PRIMARY KEY,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            user_id VARCHAR(255) REFERENCES users(id),
            status VARCHAR(50) DEFAULT 'pending',
            stage VARCHAR(50) DEFAULT 'queued',
            progress INTEGER DEFAULT 0,
            downloaded_bytes BIGINT DEFAULT 0,
            total_bytes BIGINT,
            speed VARCHAR(100),
            eta VARCHAR(100),
            error_message TEXT,
            started_at TIMESTAMP,
            completed_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # JobEvent table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS job_events (
            id SERIAL PRIMARY KEY,
            job_id VARCHAR(255) NOT NULL REFERENCES download_jobs(id) ON DELETE CASCADE,
            event_type VARCHAR(100) NOT NULL,
            data JSONB,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    # AIEditorUsage table
    connection.execute(text('''
        CREATE TABLE IF NOT EXISTS ai_editor_usage (
            id SERIAL PRIMARY KEY,
            user_id VARCHAR(255) NOT NULL REFERENCES users(id),
            clip_id INTEGER REFERENCES clips(id),
            operation_type VARCHAR(255) NOT NULL,
            duration_seconds FLOAT DEFAULT 0.0,
            estimated_cost_usd FLOAT DEFAULT 0.0,
            billing_month VARCHAR(20) NOT NULL,
            status VARCHAR(50) DEFAULT 'completed',
            occurred_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    '''))
    
    print("Migration complete - all missing columns and tables added")


def downgrade():
    """Downgrade is not supported for this migration.
    
    Since this migration only adds columns that may or may not exist,
    and we don't want to risk dropping user data, downgrade is a no-op.
    """
    pass
