# Licences — guide vendeur (ne pas donner au client)

Principe : 1 licence = 1 appareil. Si le client lance le bot sur un 2e
appareil, ce 2e appareil est bloqué avec le message « payer le reste pour
débloquer ». Le 1er continue de marcher. Quand le client a payé, tu cliques
« Reste payé : +1 appareil » et c'est débloqué tout de suite.

## 1. Mettre le serveur de licences en ligne (une seule fois)

1. Génère les clés : `python -m license_server.keygen`
   - `LICENSE_SIGNING_KEY` et `LICENSE_ADMIN_TOKEN` → variables du serveur (secrètes).
   - `LICENSE_PUBLIC_KEY` → dans `sniper/license_settings.py` du bot.
2. Héberge le dossier sur Render avec `render.yaml` (plan payant obligatoire :
   le disque qui garde les licences n'existe pas en gratuit, sinon tout est
   effacé à chaque redémarrage).
3. Mets l'adresse du serveur dans `sniper/license_settings.py` :
   `LICENSE_SERVER_URL = "https://ton-serveur.onrender.com"`.

## 2. Vendre une licence

1. Ouvre `https://ton-serveur.onrender.com/admin` sur ton téléphone.
2. Colle ton code admin, écris le nom du client, « Créer une licence ».
3. Donne la clé au client (il la colle pendant `./install.sh`).

## 3. Les boutons

- **Reste payé : +1 appareil** : le client a payé, son 2e appareil marche.
- **Changement d'ordinateur** : il a changé de PC, le prochain qui lance le bot est lié.
- **Révoquer** : le bot arrête d'acheter chez ce client (ses ventes en cours continuent).
- La page montre les **tentatives refusées** sur un autre appareil.

## À savoir (honnêtement)

- **Dis les conditions au client avant la vente** (elles sont dans GUIDE.md).
  Le blocage ne touche jamais son wallet ni ses fonds : il bloque seulement le bot.
- Le bot est en Python : quelqu'un de technique peut modifier le code pour
  retirer la vérification. Pour rendre ça beaucoup plus dur, on peut livrer un
  `.exe` compilé (à faire sur un PC Windows avec PyInstaller ou Nuitka).
- Si le serveur est hors ligne, le bot continue jusqu'à 48 h avec la dernière
  validation, pour qu'une panne ne bloque pas un client qui a payé.
- Le serveur ne reçoit jamais la clé privée du client, ni ses fonds, ni son solde.
