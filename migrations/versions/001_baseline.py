"""Baseline migration - stamps existing database schema

Revision ID: 001_baseline
Revises: 
Create Date: 2025-12-29

This migration represents the existing database schema.
It doesn't make any changes - just marks the database as being at this version.
"""
from alembic import op
import sqlalchemy as sa

revision = '001_baseline'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    """No changes - this migration represents the existing schema."""
    pass


def downgrade():
    """No changes - this is a baseline migration."""
    pass
