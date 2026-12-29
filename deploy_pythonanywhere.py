"""Déploie Sharebook sur PythonAnywhere via leur API (site en HTTPS, utilisable sur iPhone).

Prérequis : un compte PythonAnywhere et un jeton d'API (Account > API token).

    PA_USERNAME=moi PA_TOKEN=xxxx python3 deploy_pythonanywhere.py

Variables optionnelles :
    PA_HOST    www.pythonanywhere.com (défaut) ou eu.pythonanywhere.com
    PA_PYTHON  version Python de l'application web (défaut : python312)

Le script peut être relancé pour mettre le site à jour : les comptes, contacts et avis
(dossier instance/ sur le serveur) ne sont jamais écrasés.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
FILES = ["app.py", "wsgi.py", "requirements.txt"]
FOLDERS = ["templates", "static"]

USERNAME = os.environ.get("PA_USERNAME", "")
TOKEN = os.environ.get("PA_TOKEN", "")
HOST = os.environ.get("PA_HOST", "www.pythonanywhere.com")
PYTHON = os.environ.get("PA_PYTHON", "python312")
DOMAIN = "{}.{}".format(USERNAME, HOST.replace("www.", "", 1)).lower()
REMOTE_DIR = "/home/{}/sharebook".format(USERNAME)
API = "https://{}/api/v0/user/{}/".format(HOST, USERNAME)


def call(method, path, data=None, files=None):
    headers = {"Authorization": "Token " + TOKEN}
    body = None
    if files is not None:
        boundary = uuid.uuid4().hex
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        body = b""
        for name, (filename, content) in files.items():
            body += ("--{}\r\nContent-Disposition: form-data; name=\"{}\"; filename=\"{}\"\r\n"
                     "Content-Type: application/octet-stream\r\n\r\n").format(boundary, name, filename).encode()
            body += content + b"\r\n"
        body += "--{}--\r\n".format(boundary).encode()
    elif data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request(API + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read()
    except urllib.error.HTTPError as err:
        sys.exit("Erreur API {} {} : {} {}".format(method, path, err.code, err.read().decode(errors="replace")))
    return json.loads(raw) if raw.strip().startswith((b"{", b"[")) else raw


def upload(remote_path, content):
    call("POST", "files/path" + remote_path, files={"content": ("file", content)})


def main():
    if not USERNAME or not TOKEN:
        sys.exit(__doc__)

    local_files = list(FILES)
    for folder in FOLDERS:
        for dirpath, _, filenames in os.walk(os.path.join(ROOT, folder)):
            local_files += [os.path.relpath(os.path.join(dirpath, f), ROOT) for f in filenames
                            if not f.startswith(".")]
    for rel in local_files:
        with open(os.path.join(ROOT, rel), "rb") as f:
            upload("{}/{}".format(REMOTE_DIR, rel), f.read())
        print("  envoyé", rel)
    # identifiants Google / Facebook : jamais dans git, envoyés à part s'ils existent
    oauth = os.path.join(ROOT, "instance", "oauth.json")
    if os.path.exists(oauth):
        with open(oauth, "rb") as f:
            upload(REMOTE_DIR + "/instance/oauth.json", f.read())
        print("  envoyé instance/oauth.json (connexion Google / Facebook)")

    if not any(w["domain_name"] == DOMAIN for w in call("GET", "webapps/")):
        print("Création de l'application web", DOMAIN)
        call("POST", "webapps/", {"domain_name": DOMAIN, "python_version": PYTHON})

    wsgi = ("import sys\n"
            "path = '{}'\n"
            "if path not in sys.path:\n"
            "    sys.path.insert(0, path)\n"
            "from wsgi import application  # noqa\n").format(REMOTE_DIR)
    upload("/var/www/{}_wsgi.py".format(DOMAIN.replace(".", "_")), wsgi.encode())

    if not any(s["url"] == "/static/" for s in call("GET", "webapps/{}/static_files/".format(DOMAIN))):
        call("POST", "webapps/{}/static_files/".format(DOMAIN), {"url": "/static/", "path": REMOTE_DIR + "/static"})
    call("PATCH", "webapps/{}/".format(DOMAIN), {"force_https": "true"})
    call("POST", "webapps/{}/reload/".format(DOMAIN))
    print("\nEn ligne : https://{}".format(DOMAIN))


if __name__ == "__main__":
    main()
