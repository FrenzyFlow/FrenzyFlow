import eventlet
eventlet.monkey_patch()

import os
import sys

# Runtime check for SESSION_SECRET (build-time uses placeholder)
if not os.environ.get("SESSION_SECRET"):
    print("ERROR: SESSION_SECRET environment variable is required. Set it in Secrets.", file=sys.stderr)
    sys.exit(1)

from app import app, socketio
import routes
import socket_events

if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=True, use_reloader=False, log_output=True)
