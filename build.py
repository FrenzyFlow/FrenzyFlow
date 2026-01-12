#!/usr/bin/env python3
"""Build script for deployment - creates directories and runs migrations."""
import os
import sys

dirs = [
    'renders', 'thumbnails', 'clip_thumbnails', 'uploads',
    'voiceovers', 'recordings', 'downloads', 'frames', 'static/demo'
]

for d in dirs:
    os.makedirs(d, exist_ok=True)
    print(f"Created directory: {d}")

from app import app, db
from flask_migrate import upgrade

with app.app_context():
    upgrade()
    print("Database migrations applied successfully")

print("Build complete")
