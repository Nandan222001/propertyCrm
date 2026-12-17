"""cPanel / Passenger entry point for the FastAPI backend.

cPanel's "Setup Python App" loads ``application`` from this file. The API is ASGI, so it is wrapped with
``a2wsgi``. If the Python app is mounted at a sub-path (e.g. /api), Passenger strips that prefix into
SCRIPT_NAME; the API's routes already include ``/api/v1``, so the prefix is put back before routing.
"""

import os
import sys

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(APP_ROOT)                      # settings read ".env" from the working directory
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from a2wsgi import ASGIMiddleware  # noqa: E402

from app.main import app as asgi_app  # noqa: E402

_wsgi = ASGIMiddleware(asgi_app)


def application(environ, start_response):
    script_name = environ.get("SCRIPT_NAME", "")
    if script_name:
        environ["PATH_INFO"] = script_name + environ.get("PATH_INFO", "")
        environ["SCRIPT_NAME"] = ""
    return _wsgi(environ, start_response)
