"""Point d'entrée du serveur en ligne (PythonAnywhere) : le site y est servi en HTTPS."""
from app import create_app

application = create_app({"SESSION_COOKIE_SECURE": True})
