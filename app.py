"""Sharebook - les bonnes (et les mauvaises) adresses de vos contacts, sur une carte.

Chaque membre donne son avis sur des adresses : recommandé ou déconseillé, un commentaire, et
pour chaque avis, qui peut le lire (tout le monde, ou ses contacts seulement). La carte montre
les adresses autour de soi (géolocalisation du navigateur) ou d'un lieu cherché, filtrées par
catégorie, par avis et par cercle (mon réseau / tout le monde).

On se connecte avec un e-mail et un mot de passe, ou avec Google ou Facebook quand leurs
identifiants d'application sont réglés (instance/oauth.json ou variables d'environnement
GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, FACEBOOK_CLIENT_ID, FACEBOOK_CLIENT_SECRET).

Lancer :
    flask --app app seed                  # optionnel : comptes et adresses de démo
    flask --app app run --debug --port 5050
"""
import json
import math
import os
import re
import secrets
import sqlite3
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from functools import wraps

import click
from flask.cli import with_appcontext
from flask import (Blueprint, Flask, abort, current_app, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

CATEGORY_ICONS = {"Restaurant": "🍽️", "Bar / Café": "☕", "Boulangerie / Épicerie": "🥖", "Commerce": "🛍️",
                  "Hébergement": "🛏️", "Santé / Bien-être": "🌿", "Artisan / Services": "🔧",
                  "Loisirs / Culture": "🎭", "Autre": "📍"}
CATEGORIES = list(CATEGORY_ICONS)
VISIBILITY = {"public": "Tout le monde", "contacts": "Mes contacts seulement"}
VERDICTS = {"up": 1, "down": -1}
# même nom à moins de 100 m : c'est la même adresse, l'avis s'y ajoute
MERGE_DISTANCE_M = 100
MAX_RESULTS = 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    addressee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    UNIQUE (requester_id, addressee_id)
);
CREATE TABLE IF NOT EXISTS places (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    category TEXT NOT NULL,
    address TEXT NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS places_position ON places (lat, lng);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id INTEGER NOT NULL REFERENCES places(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    verdict INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    visibility TEXT NOT NULL DEFAULT 'public',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (place_id, user_id)
);
"""

# Connexion par un compte Google ou Facebook (OAuth 2, « code d'autorisation »)
PROVIDERS = {
    "google": {
        "label": "Google",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "profile": "https://openidconnect.googleapis.com/v1/userinfo",
        "scope": "openid email profile",
    },
    "facebook": {
        "label": "Facebook",
        "authorize": "https://www.facebook.com/dialog/oauth",
        "token": "https://graph.facebook.com/oauth/access_token",
        "profile": "https://graph.facebook.com/me?fields=id,name,email",
        "scope": "public_profile,email",
    },
}
OAUTH_KEYS = ["{}_CLIENT_{}".format(p.upper(), k) for p in PROVIDERS for k in ("ID", "SECRET")]

bp = Blueprint("main", __name__)


# --------------------------------------------------------------------------- app

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    app.config.update(
        DATABASE=os.path.join(app.instance_path, "sharebook.sqlite"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=365),
        CSRF_ENABLED=True,
    )
    oauth_file = os.path.join(app.instance_path, "oauth.json")
    if os.path.exists(oauth_file):
        with open(oauth_file) as f:
            app.config.update({k: v for k, v in json.load(f).items() if k in OAUTH_KEYS})
    app.config.update({k: os.environ[k] for k in OAUTH_KEYS if os.environ.get(k)})
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = os.environ.get("SHAREBOOK_SECRET") or _load_or_create_secret(app.instance_path)

    app.register_blueprint(bp)
    app.teardown_appcontext(close_db)
    app.add_template_filter(day)
    app.cli.add_command(seed_command)
    with app.app_context():
        db = get_db()
        db.executescript(SCHEMA)
        migrate(db)
    return app


def migrate(db):
    """Colonnes ajoutées après la première version : les bases existantes sont mises à jour."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    for provider in PROVIDERS:
        if provider + "_id" not in columns:
            db.execute("ALTER TABLE users ADD COLUMN {}_id TEXT".format(provider))
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_{0} ON users ({0}_id)".format(provider))
    db.commit()


def _load_or_create_secret(instance_path):
    path = os.path.join(instance_path, "secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


# ---------------------------------------------------------------------------- db

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, args=(), one=False):
    rows = [dict(r) for r in get_db().execute(sql, args).fetchall()]
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def now():
    return datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ small helpers

MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def day(iso):
    d = datetime.fromisoformat(iso)
    return "{} {} {}".format(d.day, MONTHS[d.month - 1], d.year)


def name_key(name):
    """Nom comparable : sans accents, casse ni ponctuation ("Café du Quai" = "cafe du quai")."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def distance_m(a, b):
    """Distance en mètres entre deux points (lat, lng)."""
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def safe_next(default):
    target = request.form.get("next") or request.args.get("next", "")
    if not target.startswith("/") or target.startswith("//"):
        return default
    return target


# ------------------------------------------------------------- session, auth, csrf

@bp.before_app_request
def load_context():
    session.permanent = True
    session.setdefault("csrf", secrets.token_hex(16))
    user_id = session.get("user_id")
    g.user = query("""SELECT id, email, name, city, google_id, facebook_id, password_hash != '' AS has_password
                      FROM users WHERE id = ?""", (user_id,), one=True) if user_id else None
    if user_id and g.user is None:          # compte supprimé entre-temps
        session.pop("user_id", None)
    g.contacts = contact_ids(g.user["id"]) if g.user else set()
    if (request.method == "POST" and current_app.config["CSRF_ENABLED"]
            and request.form.get("csrf") != session["csrf"]):
        abort(400, "Jeton de sécurité invalide, rechargez la page.")


@bp.app_context_processor
def inject_globals():
    pending = 0
    if g.get("user"):
        pending = query("SELECT COUNT(*) AS n FROM contacts WHERE addressee_id = ? AND status = 'pending'",
                        (g.user["id"],), one=True)["n"]
    return {"csrf_token": session.get("csrf", ""), "CATEGORIES": CATEGORIES, "CATEGORY_ICONS": CATEGORY_ICONS,
            "VISIBILITY": VISIBILITY, "pending_requests": pending,
            "oauth_providers": [(p, PROVIDERS[p]["label"]) for p in configured_providers()]}


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Connectez-vous pour continuer.", "info")
            return redirect(url_for("main.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def hash_password(password):
    # pbkdf2 plutôt que scrypt (par défaut) : absent du Python système de macOS
    return generate_password_hash(password, method="pbkdf2:sha256")


@bp.route("/inscription", methods=["GET", "POST"])
def register():
    form = request.form
    if request.method == "POST":
        name, email = form.get("name", "").strip(), form.get("email", "").strip().lower()
        password = form.get("password", "")
        error = None
        if not name or "@" not in email:
            error = "Nom et e-mail valides requis."
        elif len(password) < 6:
            error = "Le mot de passe doit faire au moins 6 caractères."
        elif password != form.get("password2"):
            error = "Les mots de passe ne correspondent pas."
        elif query("SELECT 1 FROM users WHERE email = ?", (email,), one=True):
            error = "Un compte existe déjà avec cet e-mail."
        if error is None:
            user_id = execute("INSERT INTO users (email, name, city, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                              (email, name, form.get("city", "").strip(), hash_password(password), now()))
            session["user_id"] = user_id
            flash("Bienvenue sur Sharebook, {} ! Ajoutez vos contacts et partagez vos adresses.".format(name),
                  "success")
            return redirect(url_for("main.contacts"))
        flash(error, "error")
    return render_template("register.html", form=form)


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = query("SELECT * FROM users WHERE email = ?", (email,), one=True)
        # un compte créé par Google ou Facebook n'a pas de mot de passe
        if user and user["password_hash"] and check_password_hash(user["password_hash"],
                                                                  request.form.get("password", "")):
            session["user_id"] = user["id"]
            return redirect(safe_next(url_for("main.index")))
        flash("E-mail ou mot de passe incorrect.", "error")
    return render_template("login.html")


@bp.post("/deconnexion")
def logout():
    session.pop("user_id", None)
    return redirect(url_for("main.index"))


# ------------------------------------------------------------ google, facebook

def configured_providers():
    config = current_app.config
    return [p for p in PROVIDERS
            if config.get(p.upper() + "_CLIENT_ID") and config.get(p.upper() + "_CLIENT_SECRET")]


def provider_or_404(provider):
    if provider not in configured_providers():
        abort(404)
    prefix = provider.upper() + "_CLIENT_"
    return dict(PROVIDERS[provider], client_id=current_app.config[prefix + "ID"],
                client_secret=current_app.config[prefix + "SECRET"],
                redirect_uri=url_for("main.oauth_callback", provider=provider, _external=True))


def http_json(url, data=None, token=None):
    """GET (ou POST de ``data``) vers l'API d'un fournisseur, réponse JSON."""
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=15) as resp:
        return json.loads(resp.read())


@bp.route("/connexion/<provider>")
def oauth_start(provider):
    conf = provider_or_404(provider)
    state = secrets.token_urlsafe(24)
    session["oauth"] = {"provider": provider, "state": state, "next": safe_next(url_for("main.index"))}
    params = {"client_id": conf["client_id"], "redirect_uri": conf["redirect_uri"], "response_type": "code",
              "scope": conf["scope"], "state": state}
    if provider == "google":
        params["prompt"] = "select_account"
    return redirect(conf["authorize"] + "?" + urllib.parse.urlencode(params))


def fetch_identity(provider, conf, code):
    """Échange le code contre un jeton, puis lit le profil : id, nom, e-mail (s'il est vérifié)."""
    token = http_json(conf["token"], data={"code": code, "client_id": conf["client_id"],
                                           "client_secret": conf["client_secret"],
                                           "redirect_uri": conf["redirect_uri"], "grant_type": "authorization_code"})
    profile = http_json(conf["profile"], token=token["access_token"])
    # Facebook ne donne que des e-mails confirmés ; Google le précise
    verified = provider == "facebook" or profile.get("email_verified") in (True, "true")
    return {"id": str(profile.get("sub") or profile["id"]), "name": (profile.get("name") or "").strip(),
            "email": (profile.get("email") or "").strip().lower() if verified else ""}


def oauth_user(provider, identity):
    """Le membre de cette identité Google / Facebook : celui qui l'a déjà reliée, sinon celui qui
    a le même e-mail (le compte est alors relié), sinon un nouveau membre. Connecté, on la
    relie à son propre compte. Renvoie (id du membre, est-il nouveau)."""
    column = provider + "_id"
    owner = query("SELECT id FROM users WHERE {} = ?".format(column), (identity["id"],), one=True)
    if g.user:
        if owner and owner["id"] != g.user["id"]:
            raise ValueError("Ce compte {} est déjà relié à un autre membre.".format(PROVIDERS[provider]["label"]))
        execute("UPDATE users SET {} = ? WHERE id = ?".format(column), (identity["id"], g.user["id"]))
        return g.user["id"], False
    if owner:
        return owner["id"], False
    same_email = identity["email"] and query("SELECT id FROM users WHERE email = ?", (identity["email"],), one=True)
    if same_email:
        execute("UPDATE users SET {} = ? WHERE id = ?".format(column), (identity["id"], same_email["id"]))
        return same_email["id"], False
    # sans e-mail transmis, une adresse interne unique (l'e-mail sert seulement à la connexion)
    email = identity["email"] or "{}-{}@sans-email.sharebook".format(provider, identity["id"])
    user_id = execute("""INSERT INTO users (email, name, city, password_hash, created_at, {})
                         VALUES (?, ?, '', '', ?, ?)""".format(column),
                      (email, identity["name"] or "Membre", now(), identity["id"]))
    return user_id, True


@bp.route("/connexion/<provider>/retour")
def oauth_callback(provider):
    conf = provider_or_404(provider)
    label = PROVIDERS[provider]["label"]
    pending = session.pop("oauth", None) or {}
    fallback = url_for("main.account") if g.user else url_for("main.login")
    if request.args.get("error"):
        flash("Connexion avec {} annulée.".format(label), "info")
        return redirect(fallback)
    if pending.get("provider") != provider or request.args.get("state") != pending.get("state"):
        flash("La connexion avec {} a expiré, réessayez.".format(label), "error")
        return redirect(fallback)
    try:
        identity = fetch_identity(provider, conf, request.args.get("code", ""))
    except Exception:
        current_app.logger.exception("connexion %s", provider)
        flash("La connexion avec {} n'a pas abouti, réessayez.".format(label), "error")
        return redirect(fallback)
    linking = g.user is not None
    try:
        user_id, is_new = oauth_user(provider, identity)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(fallback)
    session["user_id"] = user_id
    if linking:
        flash("Votre compte {} est relié : vous pourrez l'utiliser pour vous connecter.".format(label), "success")
        return redirect(url_for("main.account"))
    if is_new:
        flash("Bienvenue sur Sharebook, {} ! Ajoutez vos contacts et partagez vos adresses.".format(
            identity["name"] or "nouveau membre"), "success")
        return redirect(url_for("main.contacts"))
    return redirect(pending.get("next") or url_for("main.index"))


# ----------------------------------------------------------------------- account

@bp.route("/compte", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Le nom ne peut pas être vide.", "error")
        else:
            execute("UPDATE users SET name = ?, city = ? WHERE id = ?",
                    (name[:80], request.form.get("city", "").strip()[:80], g.user["id"]))
            flash("Profil enregistré.", "success")
            return redirect(url_for("main.account"))
    counts = query("""SELECT (SELECT COUNT(*) FROM reviews WHERE user_id = :me) AS reviews,
                             (SELECT COUNT(*) FROM contacts WHERE status = 'accepted'
                              AND :me IN (requester_id, addressee_id)) AS contacts""", {"me": g.user["id"]}, one=True)
    linked = {p: bool(g.user[p + "_id"]) for p in PROVIDERS}
    return render_template("account.html", counts=counts, linked=linked,
                           real_email=not g.user["email"].endswith("@sans-email.sharebook"))


@bp.post("/compte/supprimer")
@login_required
def account_delete():
    execute("DELETE FROM users WHERE id = ?", (g.user["id"],))      # avis et contacts partent avec
    execute("DELETE FROM places WHERE id NOT IN (SELECT place_id FROM reviews)")
    session.pop("user_id", None)
    flash("Votre compte et tous vos avis sont supprimés.", "info")
    return redirect(url_for("main.index"))


@bp.route("/confidentialite")
def privacy():
    return render_template("privacy.html")


# ---------------------------------------------------------------------- contacts

def contact_ids(user_id):
    rows = query("""SELECT CASE WHEN requester_id = ? THEN addressee_id ELSE requester_id END AS other
                    FROM contacts WHERE status = 'accepted' AND ? IN (requester_id, addressee_id)""",
                 (user_id, user_id))
    return {r["other"] for r in rows}


def find_contact(a, b):
    return query("""SELECT * FROM contacts WHERE (requester_id = ? AND addressee_id = ?)
                    OR (requester_id = ? AND addressee_id = ?)""", (a, b, b, a), one=True)


def relation(other_id):
    """Lien entre l'utilisateur connecté et ``other_id`` : 'me', 'contact', 'sent' (demande
    envoyée), 'received' (demande reçue) ou None ; et la ligne de la table contacts."""
    if g.user is None:
        return None, None
    if other_id == g.user["id"]:
        return "me", None
    row = find_contact(g.user["id"], other_id)
    if row is None:
        return None, None
    if row["status"] == "accepted":
        return "contact", row
    return ("sent" if row["requester_id"] == g.user["id"] else "received"), row


@bp.route("/contacts")
@login_required
def contacts():
    me = g.user["id"]
    rows = query("""SELECT c.*, u.id AS other_id, u.name, u.city,
                           (SELECT COUNT(*) FROM reviews r WHERE r.user_id = u.id) AS n_reviews
                    FROM contacts c
                    JOIN users u ON u.id = CASE WHEN c.requester_id = ? THEN c.addressee_id ELSE c.requester_id END
                    WHERE ? IN (c.requester_id, c.addressee_id) ORDER BY u.name""", (me, me))
    q = request.args.get("q", "").strip()
    results = []
    if len(q) >= 2:
        results = query("""SELECT id, name, city FROM users WHERE id != ? AND (name LIKE ? OR email = ?)
                           ORDER BY name LIMIT 20""", (me, "%{}%".format(q), q.lower()))
        for r in results:
            r["relation"], contact = relation(r["id"])
            r["contact_id"] = contact["id"] if contact else None
    return render_template(
        "contacts.html", q=q, results=results,
        accepted=[r for r in rows if r["status"] == "accepted"],
        received=[r for r in rows if r["status"] == "pending" and r["addressee_id"] == me],
        sent=[r for r in rows if r["status"] == "pending" and r["requester_id"] == me])


@bp.post("/contacts/demander/<int:user_id>")
@login_required
def contact_request(user_id):
    me = g.user["id"]
    if user_id == me or not query("SELECT 1 FROM users WHERE id = ?", (user_id,), one=True):
        abort(404)
    row = find_contact(me, user_id)
    if row is None:
        execute("INSERT INTO contacts (requester_id, addressee_id, status, created_at) VALUES (?, ?, 'pending', ?)",
                (me, user_id, now()))
        flash("Demande de contact envoyée.", "success")
    elif row["status"] == "pending" and row["addressee_id"] == me:
        execute("UPDATE contacts SET status = 'accepted' WHERE id = ?", (row["id"],))
        flash("Vous êtes maintenant en contact.", "success")
    return redirect(safe_next(url_for("main.contacts")))


@bp.post("/contacts/<int:contact_id>/accepter")
@login_required
def contact_accept(contact_id):
    row = query("SELECT * FROM contacts WHERE id = ? AND addressee_id = ? AND status = 'pending'",
                (contact_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    execute("UPDATE contacts SET status = 'accepted' WHERE id = ?", (contact_id,))
    flash("Vous êtes maintenant en contact.", "success")
    return redirect(safe_next(url_for("main.contacts")))


@bp.post("/contacts/<int:contact_id>/supprimer")
@login_required
def contact_remove(contact_id):
    """Refuse une demande reçue, annule une demande envoyée ou retire un contact."""
    row = query("SELECT * FROM contacts WHERE id = ? AND ? IN (requester_id, addressee_id)",
                (contact_id, g.user["id"]), one=True)
    if row is None:
        abort(404)
    execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
    flash("Contact retiré." if row["status"] == "accepted" else "Demande supprimée.", "info")
    return redirect(safe_next(url_for("main.contacts")))


@bp.route("/membre/<int:user_id>")
def member(user_id):
    person = query("SELECT id, name, city, created_at FROM users WHERE id = ?", (user_id,), one=True)
    if person is None:
        abort(404)
    rel, contact = relation(user_id)
    reviews = visible(query("""SELECT r.*, p.name AS place_name, p.category, p.address
                               FROM reviews r JOIN places p ON p.id = r.place_id
                               WHERE r.user_id = ? ORDER BY r.updated_at DESC""", (user_id,)))
    return render_template("member.html", person=person, relation=rel, contact=contact, reviews=reviews,
                           **summarize(reviews))


# ---------------------------------------------------------------- reviews, places

def visible(reviews, scope="all"):
    """Les avis que l'utilisateur connecté peut lire : les publics, les siens et tous ceux de
    ses contacts. scope='network' : seulement les siens et ceux de ses contacts."""
    me = g.user["id"] if g.user else None
    circle = g.contacts | {me} if me else set()
    out = []
    for r in reviews:
        if r["user_id"] in circle or (scope != "network" and r["visibility"] == "public"):
            r["mine"], r["from_contact"] = r["user_id"] == me, r["user_id"] in g.contacts
            out.append(r)
    return out


def summarize(reviews):
    up = sum(r["verdict"] > 0 for r in reviews)
    down = len(reviews) - up
    rating = "up" if up > down else "down" if down > up else "mixed"
    return {"up": up, "down": down, "count": len(reviews), "rating": rating}


def load_place(place_id):
    place = query("SELECT * FROM places WHERE id = ?", (place_id,), one=True)
    if place is None:
        abort(404)
    return place


def parse_place(form):
    name, address = form.get("name", "").strip(), form.get("address", "").strip()
    category = form.get("category", "")
    if not name:
        raise ValueError("Donnez le nom de l'adresse.")
    if category not in CATEGORIES:
        raise ValueError("Choisissez une catégorie.")
    try:
        lat, lng = float(form.get("lat", "")), float(form.get("lng", ""))
    except ValueError:
        raise ValueError("Placez l'adresse sur la carte : cherchez-la ou cliquez sur la carte.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("Position sur la carte invalide.")
    return {"name": name[:120], "category": category, "address": address[:250], "lat": lat, "lng": lng}


def parse_review(form):
    verdict, visibility = VERDICTS.get(form.get("verdict")), form.get("visibility")
    if verdict is None:
        raise ValueError("Dites si vous recommandez ou déconseillez cette adresse.")
    if visibility not in VISIBILITY:
        raise ValueError("Choisissez qui peut lire votre avis.")
    return {"verdict": verdict, "comment": form.get("comment", "").strip()[:2000], "visibility": visibility}


def find_same_place(place):
    """Une adresse déjà partagée sous le même nom à moins de MERGE_DISTANCE_M."""
    dlat = MERGE_DISTANCE_M / 111000
    dlng = dlat / max(math.cos(math.radians(place["lat"])), 0.01)
    candidates = query("""SELECT * FROM places WHERE name_key = ? AND lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?""",
                       (name_key(place["name"]), place["lat"] - dlat, place["lat"] + dlat,
                        place["lng"] - dlng, place["lng"] + dlng))
    candidates = [c for c in candidates
                  if distance_m((c["lat"], c["lng"]), (place["lat"], place["lng"])) <= MERGE_DISTANCE_M]
    return min(candidates, key=lambda c: distance_m((c["lat"], c["lng"]), (place["lat"], place["lng"])),
               default=None)


def save_review(place_id, user_id, review):
    stamp = now()
    execute("""INSERT INTO reviews (place_id, user_id, verdict, comment, visibility, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (place_id, user_id) DO UPDATE SET verdict = excluded.verdict,
                   comment = excluded.comment, visibility = excluded.visibility, updated_at = excluded.updated_at""",
            (place_id, user_id, review["verdict"], review["comment"], review["visibility"], stamp, stamp))


def create_place(place, user_id):
    return execute("""INSERT INTO places (name, name_key, category, address, lat, lng, created_by, created_at)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                   (place["name"], name_key(place["name"]), place["category"], place["address"],
                    place["lat"], place["lng"], user_id, now()))


@bp.route("/")
def index():
    return render_template("index.html")


@bp.get("/api/adresses")
def api_places():
    """Adresses de la zone de carte (south, west, north, east) qui ont au moins un avis lisible,
    triées par distance au point (lat, lng) ou au centre de la zone."""
    try:
        south, west, north, east = (float(request.args[k]) for k in ("south", "west", "north", "east"))
    except (KeyError, ValueError):
        abort(400, "Zone de carte manquante.")
    try:
        center = (float(request.args["lat"]), float(request.args["lng"]))
    except (KeyError, ValueError):
        center = ((south + north) / 2, (west + east) / 2)
    category, rating = request.args.get("category", ""), request.args.get("rating", "")
    sql = """SELECT r.place_id, r.user_id, r.verdict, r.visibility, u.name AS author,
                    p.name, p.category, p.address, p.lat, p.lng
             FROM reviews r JOIN places p ON p.id = r.place_id JOIN users u ON u.id = r.user_id
             WHERE p.lat BETWEEN ? AND ? AND p.lng BETWEEN ? AND ?"""
    args = [south, north, west, east]
    if category in CATEGORIES:
        sql, args = sql + " AND p.category = ?", args + [category]

    grouped = {}
    for r in visible(query(sql, args), request.args.get("scope", "all")):
        grouped.setdefault(r["place_id"], []).append(r)
    places = []
    for place_id, reviews in grouped.items():
        first = reviews[0]
        place = dict({k: first[k] for k in ("name", "category", "address", "lat", "lng")}, id=place_id,
                     **summarize(reviews))
        if rating and place["rating"] != rating:
            continue
        place["contacts"] = sorted({r["author"] for r in reviews if r["from_contact"]})
        place["mine"] = next((r["verdict"] for r in reviews if r["mine"]), 0)
        place["distance_m"] = round(distance_m(center, (place["lat"], place["lng"])))
        place["url"] = url_for("main.place_detail", place_id=place_id)
        place["icon"] = CATEGORY_ICONS.get(place["category"], "📍")
        places.append(place)
    places.sort(key=lambda p: p["distance_m"])
    return jsonify(total=len(places), places=places[:MAX_RESULTS])


@bp.route("/adresse/<int:place_id>")
def place_detail(place_id):
    place = load_place(place_id)
    every = query("""SELECT r.*, u.name AS author FROM reviews r JOIN users u ON u.id = r.user_id
                     WHERE r.place_id = ? ORDER BY r.updated_at DESC""", (place_id,))
    reviews = visible(every)
    reviews.sort(key=lambda r: (not r["mine"], not r["from_contact"]))     # le mien, mes contacts, les autres
    mine = next((r for r in reviews if r["mine"]), None)
    return render_template("place.html", place=place, reviews=reviews, mine=mine, hidden=len(every) - len(reviews),
                           summary=summarize(reviews))


@bp.route("/adresse/nouvelle", methods=["GET", "POST"])
@login_required
def place_new():
    form = request.form
    if request.method == "POST":
        try:
            place, review = parse_place(form), parse_review(form)
        except ValueError as exc:
            flash(str(exc), "error")
        else:
            existing = find_same_place(place)
            place_id = existing["id"] if existing else create_place(place, g.user["id"])
            save_review(place_id, g.user["id"], review)
            flash("Cette adresse était déjà partagée : votre avis y est ajouté." if existing
                  else "Adresse partagée, merci !", "info" if existing else "success")
            return redirect(url_for("main.place_detail", place_id=place_id))
    return render_template("place_form.html", form=form)


@bp.post("/adresse/<int:place_id>/avis")
@login_required
def review_save(place_id):
    load_place(place_id)
    try:
        review = parse_review(request.form)
    except ValueError as exc:
        flash(str(exc), "error")
    else:
        save_review(place_id, g.user["id"], review)
        flash("Votre avis est enregistré.", "success")
    return redirect(url_for("main.place_detail", place_id=place_id))


@bp.post("/adresse/<int:place_id>/avis/supprimer")
@login_required
def review_delete(place_id):
    load_place(place_id)
    execute("DELETE FROM reviews WHERE place_id = ? AND user_id = ?", (place_id, g.user["id"]))
    flash("Votre avis est supprimé.", "info")
    if not query("SELECT 1 FROM reviews WHERE place_id = ?", (place_id,), one=True):
        execute("DELETE FROM places WHERE id = ?", (place_id,))      # plus aucun avis : l'adresse disparaît
        return redirect(url_for("main.my_reviews"))
    return redirect(url_for("main.place_detail", place_id=place_id))


@bp.route("/mes-avis")
@login_required
def my_reviews():
    reviews = query("""SELECT r.*, p.name AS place_name, p.category, p.address
                       FROM reviews r JOIN places p ON p.id = r.place_id
                       WHERE r.user_id = ? ORDER BY r.updated_at DESC""", (g.user["id"],))
    return render_template("my_reviews.html", reviews=reviews, **summarize(reviews))


# -------------------------------------------------------------------------- demo

DEMO_USERS = [
    ("demo@sharebook.fr", "Camille", "Paris"),
    ("alice@sharebook.fr", "Alice", "Paris"),
    ("bruno@sharebook.fr", "Bruno", "Nantes"),
    ("chloe@sharebook.fr", "Chloé", "Lyon"),
    ("david@sharebook.fr", "David", "Paris"),
]
# (nom, catégorie, adresse, lat, lng, [(membre, avis, visibilité, commentaire)])
DEMO_PLACES = [
    ("Boulangerie des Récollets", "Boulangerie / Épicerie", "Rue des Récollets, 75010 Paris", 48.8738, 2.3610,
     [("Camille", "up", "public", "Le meilleur pain au levain du quartier, et les croissants sont top."),
      ("Alice", "up", "contacts", "Allez-y avant 9 h, après il n'y a plus de tradition.")]),
    ("Café du Quai", "Bar / Café", "Quai de Valmy, 75010 Paris", 48.8710, 2.3655,
     [("Alice", "up", "public", "Terrasse au soleil face au canal, café correct."),
      ("David", "down", "public", "Service très lent le week-end.")]),
    ("Trattoria Nonna Lina", "Restaurant", "Rue de Lancry, 75010 Paris", 48.8686, 2.3628,
     [("Alice", "up", "contacts", "Pâtes fraîches maison, réservez le soir."),
      ("Camille", "up", "public", "")]),
    ("Le Comptoir Saint-Maur", "Restaurant", "Rue Saint-Maur, 75011 Paris", 48.8700, 2.3780,
     [("David", "up", "public", "Bistrot simple, plat du jour à 15 €.")]),
    ("Atelier Vélo Belleville", "Artisan / Services", "Rue du Faubourg du Temple, 75011 Paris", 48.8705, 2.3720,
     [("Camille", "up", "public", "Réparation rapide et pas chère, ils expliquent ce qu'ils font.")]),
    ("Hôtel des Deux Canaux", "Hébergement", "Rue de la Grange aux Belles, 75010 Paris", 48.8760, 2.3680,
     [("Alice", "down", "contacts", "Chambres bruyantes côté rue, à éviter.")]),
    ("Sushi Express Opéra", "Restaurant", "Rue Sainte-Anne, 75002 Paris", 48.8680, 2.3360,
     [("Camille", "down", "contacts", "Poisson pas frais, j'ai été malade."),
      ("David", "down", "public", "Décevant.")]),
    ("Librairie La Page Blanche", "Commerce", "Rue Saint-Jacques, 75005 Paris", 48.8480, 2.3440,
     [("David", "up", "public", "Libraires de bon conseil, beau rayon BD.")]),
    ("Cinéma Le Studio Bleu", "Loisirs / Culture", "Rue des Abbesses, 75018 Paris", 48.8845, 2.3375,
     [("Alice", "up", "public", "Petite salle, programmation art et essai.")]),
    ("Crêperie de la Fosse", "Restaurant", "Quai de la Fosse, 44000 Nantes", 47.2100, -1.5620,
     [("Bruno", "up", "public", "Galettes au blé noir excellentes, cidre fermier."),
      ("Camille", "up", "contacts", "Testée avec Bruno, je confirme !")]),
    ("Brasserie du Bouffay", "Restaurant", "Place du Bouffay, 44000 Nantes", 47.2150, -1.5530,
     [("Bruno", "down", "contacts", "Attrape-touristes, plats réchauffés.")]),
    ("Pharmacie du Commerce", "Santé / Bien-être", "Place du Commerce, 44000 Nantes", 47.2130, -1.5590,
     [("Bruno", "up", "public", "Ouverte tard, équipe sympa.")]),
    ("Bouchon des Pentes", "Restaurant", "Montée de la Grande Côte, 69001 Lyon", 45.7700, 4.8300,
     [("Chloé", "up", "public", "Vrai bouchon lyonnais, quenelles maison.")]),
]


@click.command("seed")
@with_appcontext
def seed_command():
    """Comptes de démo (mot de passe demo1234) et quelques adresses à Paris, Nantes et Lyon."""
    if query("SELECT 1 FROM users WHERE email = ?", (DEMO_USERS[0][0],), one=True):
        click.echo("Données de démo déjà présentes.")
        return
    ids = {}
    for email, name, city in DEMO_USERS:
        ids[name] = execute("INSERT INTO users (email, name, city, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                            (email, name, city, hash_password("demo1234"), now()))
    for a, b, status in [("Camille", "Alice", "accepted"), ("Bruno", "Camille", "accepted"),
                         ("Chloé", "Camille", "pending")]:
        execute("INSERT INTO contacts (requester_id, addressee_id, status, created_at) VALUES (?, ?, ?, ?)",
                (ids[a], ids[b], status, now()))
    for name, category, address, lat, lng, reviews in DEMO_PLACES:
        place = {"name": name, "category": category, "address": address, "lat": lat, "lng": lng}
        place_id = create_place(place, ids[reviews[0][0]])
        for author, verdict, visibility, comment in reviews:
            save_review(place_id, ids[author], {"verdict": VERDICTS[verdict], "comment": comment,
                                                "visibility": visibility})
    click.echo("Démo prête : demo@sharebook.fr / demo1234 (Camille), et alice@, bruno@, chloe@, david@sharebook.fr.")
