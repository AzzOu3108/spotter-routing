"""gunicorn settings for production (DEV-34). gunicorn reads this file from its working
directory; each value can be changed with an environment variable.

The analysis spends most of its time waiting for the routing and weather providers, so
each worker process runs several threads.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
worker_class = "gthread"
# Worker processes. Each has its own in-memory cache (settings.CACHES).
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
# The slowest analysis (provider timeouts and one retry) stays well under this; the
# frontend gives up after 60 s too.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))
accesslog = "-"
# gunicorn's control socket (for the gunicornc tool) is not used in a container, and the
# image's user has no home folder to put it in: "Permission denied: '/home/app'" (DEV-35).
control_socket_disable = True
