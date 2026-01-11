import eventlet
eventlet.monkey_patch()

import os
import sys
import secrets

# Allow startup without SESSION_SECRET for Reserved VM provisioning
# Secrets are mounted after process starts on Reserved VMs
if not os.environ.get("SESSION_SECRET"):
    # Generate temporary secret for provisioning - will be overwritten when secrets mount
    os.environ["SESSION_SECRET"] = secrets.token_hex(32)
    print("WARNING: Using temporary SESSION_SECRET. Ensure SESSION_SECRET is set in production secrets.", file=sys.stderr)

from app import app, socketio
import routes
import socket_events

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True, use_reloader=False, log_output=True)
