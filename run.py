import eventlet
eventlet.monkey_patch()

import os
import sys
import secrets
import subprocess
import atexit

# Allow startup without SESSION_SECRET for Reserved VM provisioning
# Secrets are mounted after process starts on Reserved VMs
if not os.environ.get("SESSION_SECRET"):
    # Generate temporary secret for provisioning - will be overwritten when secrets mount
    os.environ["SESSION_SECRET"] = secrets.token_hex(32)
    print("WARNING: Using temporary SESSION_SECRET. Ensure SESSION_SECRET is set in production secrets.", file=sys.stderr)

from app import app, socketio
import routes
import socket_events

worker_process = None

def start_worker():
    """Start the RQ worker as a subprocess for production deployments."""
    global worker_process
    if os.environ.get('REPLIT_DEPLOYMENT') == '1' and os.environ.get('REDIS_URL'):
        print("Starting background worker subprocess for production...", file=sys.stderr)
        worker_process = subprocess.Popen(
            [sys.executable, 'worker.py'],
            stdout=sys.stdout,
            stderr=sys.stderr
        )
        atexit.register(stop_worker)
        print(f"Background worker started with PID {worker_process.pid}", file=sys.stderr)

def stop_worker():
    """Stop the worker subprocess on exit."""
    global worker_process
    if worker_process:
        print("Stopping background worker...", file=sys.stderr)
        worker_process.terminate()
        worker_process.wait(timeout=5)

if __name__ == "__main__":
    start_worker()
    socketio.run(app, host="0.0.0.0", port=5000, debug=True, use_reloader=False, log_output=True)
