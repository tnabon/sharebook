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
