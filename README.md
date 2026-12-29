# Sharebook

Un réseau où l'on partage avec ses contacts les adresses qu'on recommande, et celles qu'on déconseille,
sur une carte.

- **Partager une adresse** : on cherche le lieu (« Crêperie Nantes », une adresse…) ou on clique sur
  la carte. Le nom, l'adresse et souvent la catégorie se remplissent seuls. On donne son avis :
  👍 recommandé ou 👎 déconseillé, avec un commentaire, et on choisit qui peut le lire :
  **tout le monde** ou **mes contacts seulement**.
- **Carte** : les adresses de la zone affichée, avec la liste triée par distance. **📍 Autour de moi**
  centre la carte sur votre position (géolocalisation du navigateur). Filtres : catégorie,
  recommandés / déconseillés, avis de tout le monde ou de **mon réseau seulement**. Les adresses
  proches sont regroupées en pastilles numérotées quand on dézoome.
- **Fiche d'une adresse** : verdict d'ensemble, avis de vos contacts en premier, itinéraire, et votre
  propre avis à donner, modifier ou supprimer. Un membre a un seul avis par adresse.
- **Contacts** : recherche d'un membre par nom ou par e-mail exact, demande de contact, acceptation,
  refus, retrait. Deux contacts lisent tous les avis l'un de l'autre, y compris ceux réservés au
  réseau.
- **Profil d'un membre** et **Mes avis**.

Quand deux membres partagent le même nom de lieu à moins de 100 m l'un de l'autre, c'est la même
adresse : les avis s'y ajoutent.

## Connexion avec Google ou Facebook

Les boutons « Continuer avec Google / Facebook » n'apparaissent que si les identifiants de
l'application sont réglés dans `instance/oauth.json`. Ce fichier n'est jamais versionné, et
`deploy_pythonanywhere.py` l'envoie sur le serveur :

```json
{"GOOGLE_CLIENT_ID": "…", "GOOGLE_CLIENT_SECRET": "…",
 "FACEBOOK_CLIENT_ID": "…", "FACEBOOK_CLIENT_SECRET": "…"}
```

Adresses de retour à déclarer chez Google et chez Facebook :

- `https://sharebook.pythonanywhere.com/connexion/google/retour` et `…/connexion/facebook/retour`
- en local, `http://localhost:8767/connexion/google/retour` (le port du raccourci Mac)

Chez Facebook, déclarez aussi la page de suppression des données :
`https://sharebook.pythonanywhere.com/confidentialite#suppression`.

Un membre qui se connecte avec Google ou Facebook est reconnu par l'identifiant de son compte chez
eux. Si son e-mail vérifié est déjà inscrit, son compte existant est relié. Sinon, un nouveau
membre est créé. Depuis **Mon compte**, un membre déjà connecté peut relier ses comptes Google et
Facebook, ou supprimer son compte.

## Lancer

```bash
cd sharebook
pip install -r requirements.txt                     # Flask, pytest
flask --app app seed                                # optionnel : données de démo
flask --app app run --debug --port 5050             # http://127.0.0.1:5050
```

Comptes de démo, avec le mot de passe `demo1234` :

- `demo@sharebook.fr` (Camille) : en contact avec Alice et Bruno, une demande de Chloé à accepter.
- `alice@sharebook.fr`, `bruno@sharebook.fr`, `chloe@sharebook.fr`, `david@sharebook.fr`.

Il y a 13 adresses à Paris, Nantes et Lyon.

Tests : `python -m pytest -q`

## Technique

- **Base** : Flask et SQLite, sans autre dépendance Python. La base est dans `instance/`, qui n'est
  pas versionné.
- **Carte** : Leaflet et les tuiles OpenStreetMap.
- **Recherche de lieux** : [Photon](https://photon.komoot.io), géocodeur OpenStreetMap gratuit et
  sans clé.
- **Votre position** : elle reste dans votre navigateur. Elle sert à centrer la carte et à calculer
  les distances, et n'est jamais enregistrée sur le serveur.
- **Géolocalisation sur téléphone** : le navigateur ne la permet que sur `localhost` ou en HTTPS.
  Pour l'essayer sur un téléphone, il faut déployer le site en HTTPS (PythonAnywhere, Render…).

## Sur Mac et sur iPhone

- **Mac** : l'application **Sharebook** de `~/Applications` démarre le site et l'ouvre sur
  http://localhost:8767. Elle est créée par `mac_shortcuts/install.sh`, dans le dossier iCloud `claude`.
- **iPhone** : le site doit être en ligne en HTTPS, sans quoi la géolocalisation ne marche pas.
  1. Créez un compte gratuit sur [PythonAnywhere](https://www.pythonanywhere.com), puis un jeton
     d'API (Account → API token).
  2. Lancez `PA_USERNAME=moi PA_TOKEN=xxxx python3 deploy_pythonanywhere.py`, le même script
     sert pour les mises à jour.
  3. Sur l'iPhone, ouvrez `https://moi.pythonanywhere.com` dans Safari, puis Partager →
     **Sur l'écran d'accueil** : Sharebook s'ouvre alors comme une application, avec son icône.
