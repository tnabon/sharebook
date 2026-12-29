import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app, distance_m, name_key  # noqa: E402

PARIS = {"south": 48.80, "west": 2.25, "north": 48.92, "east": 2.42}
PLACE = {"name": "Café du Quai", "category": "Bar / Café", "address": "Quai de Valmy, 75010 Paris",
         "lat": "48.8710", "lng": "2.3655", "verdict": "up", "comment": "Terrasse au soleil.",
         "visibility": "public"}


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "CSRF_ENABLED": False, "SECRET_KEY": "test",
                       "DATABASE": str(tmp_path / "db.sqlite")})


def member(app, name):
    client = app.test_client()
    resp = client.post("/inscription", data={"name": name, "email": name.lower() + "@x.fr",
                                              "password": "secret1", "password2": "secret1"})
    assert resp.status_code == 302
    return client


def share(client, **extra):
    resp = client.post("/adresse/nouvelle", data=dict(PLACE, **extra))
    assert resp.status_code == 302, resp.get_data(as_text=True)
    return int(resp.headers["Location"].rsplit("/", 1)[-1])


def user_id(app, name):
    with app.app_context():
        from app import query
        return query("SELECT id FROM users WHERE name = ?", (name,), one=True)["id"]


def connect(app, a, name_a, b, name_b):
    """a demande b en contact, b accepte."""
    a.post("/contacts/demander/{}".format(user_id(app, name_b)))
    resp = b.post("/contacts/demander/{}".format(user_id(app, name_a)))       # la demande croisée accepte
    assert resp.status_code == 302


def places(client, **params):
    resp = client.get("/api/adresses", query_string=dict(PARIS, **params))
    assert resp.status_code == 200
    return resp.get_json()["places"]


def test_helpers():
    assert name_key("  Café du Quai !") == name_key("cafe du quai") == "cafe du quai"
    assert 1950 < distance_m((48.8566, 2.3522), (48.8738, 2.3610)) < 2100       # ~2 km
    assert distance_m((1, 1), (1, 1)) == 0


def test_share_and_see_on_map(app):
    alice = member(app, "Alice")
    place_id = share(alice)
    page = alice.get("/adresse/{}".format(place_id)).get_data(as_text=True)
    assert "Café du Quai" in page and "Terrasse au soleil." in page and "Modifier mon avis" in page

    anonymous = app.test_client()
    found = places(anonymous, lat=48.8566, lng=2.3522)
    assert [p["name"] for p in found] == ["Café du Quai"]
    assert found[0]["up"] == 1 and found[0]["rating"] == "up" and 1800 < found[0]["distance_m"] < 1950
    # hors de la zone affichée
    assert places(anonymous, south=47, north=47.5, west=-2, east=-1) == []
    # filtres
    assert places(anonymous, category="Restaurant") == []
    assert places(anonymous, rating="down") == []
    assert len(places(anonymous, rating="up", category="Bar / Café")) == 1


def test_visibility_contacts_only(app):
    alice, bruno, chloe = member(app, "Alice"), member(app, "Bruno"), member(app, "Chloé")
    connect(app, alice, "Alice", bruno, "Bruno")
    place_id = share(alice, visibility="contacts", comment="Secret de quartier.")

    assert len(places(bruno)) == 1 and places(bruno)[0]["contacts"] == ["Alice"]
    assert "Secret de quartier." in bruno.get("/adresse/{}".format(place_id)).get_data(as_text=True)
    for outsider in (chloe, app.test_client()):
        assert places(outsider) == []
        page = outsider.get("/adresse/{}".format(place_id)).get_data(as_text=True)
        assert "Secret de quartier." not in page and "1 autre avis réservé" in page
    assert "Secret de quartier." not in chloe.get("/membre/{}".format(user_id(app, "Alice"))).get_data(as_text=True)

    # Bruno retire Alice : il ne voit plus l'avis
    with app.app_context():
        from app import query
        contact_id = query("SELECT id FROM contacts", one=True)["id"]
    bruno.post("/contacts/{}/supprimer".format(contact_id))
    assert places(bruno) == []


def test_network_scope(app):
    alice, bruno, david = member(app, "Alice"), member(app, "Bruno"), member(app, "David")
    connect(app, alice, "Alice", bruno, "Bruno")
    share(alice)
    share(david, name="Le Comptoir", lat="48.8700", lng="2.3780", category="Restaurant")
    assert {p["name"] for p in places(bruno)} == {"Café du Quai", "Le Comptoir"}
    assert [p["name"] for p in places(bruno, scope="network")] == ["Café du Quai"]
    assert places(app.test_client(), scope="network") == []


def test_same_place_merges_and_review_updates(app):
    alice, bruno = member(app, "Alice"), member(app, "Bruno")
    first = share(alice)
    second = share(bruno, name="cafe du quai", lat="48.8712", lng="2.3657", verdict="down")   # ~25 m plus loin
    assert first == second
    other = share(bruno, lat="48.8800")                                                     # 1 km : autre adresse
    assert other != first
    [p] = [p for p in places(alice) if p["id"] == first]
    assert (p["up"], p["down"], p["rating"]) == (1, 1, "mixed")

    # une seule note par membre et par adresse : la deuxième la remplace
    alice.post("/adresse/{}/avis".format(first), data={"verdict": "down", "visibility": "public", "comment": ""})
    [p] = [p for p in places(alice) if p["id"] == first]
    assert (p["up"], p["down"], p["mine"]) == (0, 2, -1)


def test_delete_last_review_removes_place(app):
    alice, bruno = member(app, "Alice"), member(app, "Bruno")
    place_id = share(alice)
    bruno.post("/adresse/{}/avis".format(place_id), data={"verdict": "up", "visibility": "public"})
    alice.post("/adresse/{}/avis/supprimer".format(place_id))
    assert alice.get("/adresse/{}".format(place_id)).status_code == 200
    bruno.post("/adresse/{}/avis/supprimer".format(place_id))
    assert alice.get("/adresse/{}".format(place_id)).status_code == 404


def test_form_errors(app):
    alice = member(app, "Alice")
    resp = alice.post("/adresse/nouvelle", data=dict(PLACE, lat="", lng=""))
    assert resp.status_code == 200 and "Placez l" in resp.get_data(as_text=True)
    resp = alice.post("/adresse/nouvelle", data=dict(PLACE, verdict=""))
    assert "recommandez ou déconseillez" in resp.get_data(as_text=True)
    resp = alice.post("/adresse/nouvelle", data=dict(PLACE, category="Garage"))
    assert "catégorie" in resp.get_data(as_text=True)
    assert app.test_client().get("/api/adresses").status_code == 400


def test_contacts_flow(app):
    alice, bruno = member(app, "Alice"), member(app, "Bruno")
    page = alice.get("/contacts?q=bru").get_data(as_text=True)
    assert "Bruno" in page and "Ajouter en contact" in page
    alice.post("/contacts/demander/{}".format(user_id(app, "Bruno")))
    assert "Demande envoyée" in alice.get("/contacts?q=bru").get_data(as_text=True)

    page = bruno.get("/contacts").get_data(as_text=True)
    assert "Demandes reçues (1)" in page and 'class="badge">1<' in page
    with app.app_context():
        from app import query
        contact_id = query("SELECT id FROM contacts", one=True)["id"]
    alice.post("/contacts/{}/accepter".format(contact_id))          # seul le destinataire accepte
    assert "Mes contacts (0)" in alice.get("/contacts").get_data(as_text=True)
    bruno.post("/contacts/{}/accepter".format(contact_id))
    assert "Mes contacts (1)" in alice.get("/contacts").get_data(as_text=True)
    assert alice.post("/contacts/demander/{}".format(user_id(app, "Alice"))).status_code == 404


def test_pages_need_login(app):
    anonymous = app.test_client()
    for path in ("/adresse/nouvelle", "/mes-avis", "/contacts"):
        assert anonymous.get(path).status_code == 302
    assert anonymous.get("/").status_code == 200


def test_csrf_required(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "test", "DATABASE": str(tmp_path / "db.sqlite")})
    resp = app.test_client().post("/connexion", data={"email": "a@x.fr", "password": "x"})
    assert resp.status_code == 400


def test_seed(app):
    result = app.test_cli_runner().invoke(args=["seed"])
    assert "Démo prête" in result.output
    demo = app.test_client()
    demo.post("/connexion", data={"email": "demo@sharebook.fr", "password": "demo1234"})
    names = {p["name"] for p in places(demo)}
    assert "Hôtel des Deux Canaux" in names                    # avis d'Alice réservé à ses contacts
    assert "Hôtel des Deux Canaux" not in {p["name"] for p in places(app.test_client())}
    assert "Demandes reçues (1)" in demo.get("/contacts").get_data(as_text=True)
