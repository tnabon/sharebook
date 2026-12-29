"""Point d'entrée du serveur en ligne (PythonAnywhere) : le site y est servi en HTTPS."""
from werkzeug.middleware.proxy_fix import ProxyFix

from app import create_app

application = create_app({"SESSION_COOKIE_SECURE": True, "PREFERRED_URL_SCHEME": "https"})
# derrière le serveur frontal : l'adresse de retour de Google / Facebook doit être en https
application.wsgi_app = ProxyFix(application.wsgi_app, x_proto=1, x_host=1)
