"""Entry point for WSGI hosts (PythonAnywhere, gunicorn, waitress): exposes `application`."""
from app import app as application  # noqa: F401
