# ipxbrowser

Service web, livré sous forme de conteneur Docker, qui télécharge la configuration d’un **IPX800V5** (GCE Electronics), l’analyse et l’affiche dans un navigateur : ressources, variables, connecteurs, règles, scènes, partages et étiquettes, avec leurs valeurs et leurs interconnexions.

Il reprend les fonctions de l’outil Excel ipxbrowser (@michel94 https://forum.gce-electronics.com/t/utilitaire-ipxbrowser-pour-ipx800-v5/18868?u=cce66), sans Excel, utilisable depuis n’importe quel poste du réseau local.

```
Navigateur (n’importe quel poste du réseau)
        │  http://ADRESSE:8086
        ▼
Conteneur ipxbrowser (Docker)  ──── requêtes HTTP GET ────▶  IPX800V5
        │
        └── dossier data/ (configurations, graphiques, journal)
```

## Sommaire

1. [Fonctions](#fonctions)
2. [Prérequis](#prérequis)
3. [Installation](#installation) : Linux, Windows, macOS
4. [Configuration](#configuration)
5. [Exploitation](#exploitation)
6. [Utilisation](#utilisation)
7. [Sécurité](#sécurité)
8. [Interface HTTP](#interface-http)
9. [Organisation du code et des fichiers](#organisation-du-code-et-des-fichiers)
10. [Développement](#développement)
11. [Limites connues](#limites-connues)
12. [Origine](#origine)

## Fonctions

- **Accueil** : état du service, informations de l’IPX (produit, nom d’hôte, firmware, date de compilation), choix ou envoi d’un fichier de configuration, téléchargement depuis l’IPX, synthèse chiffrée.
- **Sélecteur** : pavés par type d’élément, cartes de ressources colorées (valeurs, paramètres, états), pastilles d’interconnexion cliquables, vues dédiées aux connecteurs, règles, scènes, partages et étiquettes, recherche, filtres, ressources « libres » (non interconnectées).
- **Navigateur amont/aval** : pour un élément, tout ce qui le commande et tout ce qu’il commande, de proche en proche, par colonnes de rang, avec détection des boucles.
- **Contrôles** : syntaxe des règles (évènements et actions), connecteurs incomplets, variables orphelines, éléments inconnus ; compteur d’erreurs dans le menu.
- **Valeurs en direct** : actualisation manuelle ou automatique des valeurs et des états (lecture seule), détection d’un changement de configuration.
- **Configurations** : fichiers conservés, téléchargement intelligent, copie, renommage, suppression, anonymisation, **comparaison** de deux configurations.
- **Graphiques** : capture de 8 voies analogiques et 16 voies booléennes, deux échelles, analyse avec curseur et zoom, graphiques et modèles enregistrés, export CSV.
- **Écriture d’une variable** (option, désactivée par défaut) : prévisualisation, confirmation, relecture, journal.

## Prérequis

| Élément | Détail |
|---|---|
| Docker | Docker Engine (Linux) ou Docker Desktop (Windows, macOS), avec le plugin Compose (`docker compose`) |
| Réseau | La machine hôte doit joindre l’IPX800V5 sur le réseau local |
| Port | 8086 sur la machine hôte (modifiable) |
| IPX800V5 | Son adresse IP et une clé API avec les droits « 1-user », générée depuis l’interface GCE |
| Navigateur | Firefox, Chrome, Edge ou Safari récents |

Le service n’utilise que la bibliothèque standard de Python : le conteneur est léger et ne télécharge aucune dépendance au démarrage.

## Installation

L’archive `ipxbrowser_core.zip` contient `Dockerfile`, `docker-compose.yml`, `.env.example`, `README.md`, le dossier `ipxbrowser_core/` (le programme) et `tests/`.

### Linux (Debian, Ubuntu, Raspberry Pi OS)

```bash
# 1. Docker (script officiel d'installation)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER          # puis se déconnecter / reconnecter
docker --version && docker compose version

# 2. Fichiers
mkdir -p ~/ipxbrowser && cd ~/ipxbrowser
unzip ~/Téléchargements/ipxbrowser_core.zip       # sudo apt install unzip si nécessaire

# 3. Configuration
cp .env.example .env
nano .env                                          # IPX_ADDR et IPX_API_KEY au minimum

# 4. Dossier de données (le conteneur tourne avec l'utilisateur 1000)
mkdir -p data && sudo chown -R 1000:1000 data

# 5. Démarrage
docker compose up -d --build
docker compose ps                                  # état « healthy » au bout d'une dizaine de secondes
curl http://localhost:8086/api/health
```

### Windows 10 / 11

1. Installez **Docker Desktop for Windows** avec le moteur **WSL 2** (proposé par défaut), redémarrez si demandé, puis lancez Docker Desktop. Pour qu’il démarre avec votre session, cochez « Start Docker Desktop when you sign in » dans ses réglages.
2. Faites un clic droit sur `ipxbrowser_core.zip`, **Extraire tout…**, dans un dossier simple (par exemple `C:\ipxbrowser`, hors OneDrive).
3. Dans PowerShell :

```powershell
cd C:\ipxbrowser
Copy-Item .env.example .env
notepad .env                                   # IPX_ADDR et IPX_API_KEY au minimum
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8086/api/health
```

Le dossier `data` est créé automatiquement ; aucun `chown` n’est nécessaire. Pour autoriser l’accès depuis un autre poste, ouvrez le port dans le pare-feu (PowerShell lancé en administrateur) :

```powershell
New-NetFirewallRule -DisplayName 'ipxbrowser 8086' -Direction Inbound -Protocol TCP -LocalPort 8086 -Action Allow -Profile Private
```

### macOS (Apple Silicon et Intel)

1. Installez **Docker Desktop for Mac** (version Apple Silicon ou Intel selon le Mac) et lancez-le. OrbStack ou Colima fonctionnent avec les mêmes commandes.
2. Dans le Terminal :

```bash
mkdir -p ~/ipxbrowser && cd ~/ipxbrowser
unzip ~/Downloads/ipxbrowser_core.zip
cp .env.example .env
nano .env                                      # IPX_ADDR et IPX_API_KEY au minimum
docker compose up -d --build
docker compose ps
open http://localhost:8086/
```

Aucun `chown` n’est nécessaire. Sur les versions récentes de macOS, une autorisation **Réseau local** peut être demandée à Docker ou au Terminal : si l’IPX reste injoignable depuis le conteneur, vérifiez-la dans Réglages Système → Confidentialité et sécurité → Réseau local.

### Premier lancement

Ouvrez `http://ADRESSE_DE_LA_MACHINE:8086/` (ou `http://localhost:8086/`), puis cliquez sur **Télécharger depuis l’IPX** sur la page d’accueil.

## Configuration

Le fichier `.env` (à côté de `docker-compose.yml`) règle le service. Après toute modification, relancez avec `docker compose up -d` : un simple `restart` ne relit pas ce fichier.

| Variable | Défaut | Rôle |
|---|---|---|
| `IPXBROWSER_HOST_PORT` | 8086 | Port de la machine hôte |
| `IPX_ADDR` | 192.168.1.120 | Adresse (et port éventuel) de l’IPX800V5 |
| `IPX_API_KEY` | (vide) | Clé API de l’IPX (droits « 1-user »). Jamais affichée ni écrite dans les journaux |
| `IPXBROWSER_ACCESS_KEY` | (vide) | Clé d’accès au service : si elle est définie, la page la demande et l’API exige l’en-tête `X-Access-Key`. Vide = aucune authentification |
| `IPXBROWSER_ALLOW_RAW` | 0 | À 1, autorise le téléchargement d’un fichier non anonymisé |
| `IPXBROWSER_REFRESH_MIN_INTERVAL` | 1.5 | Intervalle minimal (secondes) entre deux actualisations des valeurs |
| `IPXBROWSER_ALLOW_WRITE` | 0 | À 1, autorise l’écriture de variables (exige aussi `IPXBROWSER_ACCESS_KEY`) |
| `LOG_LEVEL` | INFO | Niveau des journaux |
| `TZ` | Europe/Paris | Fuseau horaire (utilisé pour l’affichage des dates) |

Variables supplémentaires lues par le service (non listées dans `docker-compose.yml`) : `SERVICE_HOST` (0.0.0.0), `SERVICE_PORT` (8081, port interne au conteneur), `IPXBROWSER_DATA_DIR` (/app/data), `IPXBROWSER_CORS_ORIGIN` (vide), `IPX_TIMEOUT` (20 s).

### Dossier data

```
data/
├── configs/             fichiers de configuration (.json) et rapports (.report.txt)
├── graphs/              graphiques enregistrés (.csv), dernière capture (current_Graph.csv)
│   └── Templates/       modèles de capture (.csv)
└── writes.log           journal des écritures sur l'IPX (si l'écriture est activée)
```

Pour **sauvegarder**, copiez ce dossier.

## Exploitation

Commandes à lancer dans le dossier du projet :

| Action | Commande |
|---|---|
| Voir l’état | `docker compose ps` |
| Suivre les journaux | `docker compose logs -f` |
| Arrêter | `docker compose down` |
| Relire le `.env` | `docker compose up -d` |
| Mettre à jour | extraire la nouvelle archive par-dessus le dossier (en conservant `.env` et `data`), puis `docker compose up -d --build` |
| Désinstaller | `docker compose down --rmi local`, puis supprimer le dossier |
| Tester la connexion du conteneur à l’IPX | `docker compose exec ipxbrowser python -c "import os,urllib.request as u; print(u.urlopen('http://'+os.environ['IPX_ADDR']+'/', timeout=5).status)"` |
| Chercher l’API d’un plugin inconnu | `docker compose exec ipxbrowser python -m ipxbrowser_core.downloader --probe` (adresse et clé API lues dans l’environnement du conteneur ; n’affiche que des noms de clés) |

Dépannage rapide :

| Symptôme | Cause probable et solution |
|---|---|
| La page ne s’ouvre pas | Conteneur arrêté ou port pris : `docker compose ps`, `docker compose logs`, ou changer `IPXBROWSER_HOST_PORT` |
| Le conteneur redémarre en boucle (état « Restarting ») | `docker compose logs --tail 50 ipxbrowser` donne la cause. Fréquent : dossier `data` non inscriptible (`sudo chown -R 1000:1000 data`, puis `docker compose up -d`) ; fichiers du programme incomplets après une mise à jour (`ls ipxbrowser_core/*.py \| wc -l` doit donner 13 : ré-extraire l’archive avec `unzip -o`) |
| Windows/macOS : erreur de connexion au moteur Docker | Docker Desktop n’est pas démarré (ou WSL 2 non activé sous Windows) |
| Linux : erreur de droits sur `data` | `sudo chown -R 1000:1000 data` puis `docker compose up -d` |
| Boutons « Télécharger » et ⟳ inactifs | `IPX_ADDR` ou `IPX_API_KEY` vide : corriger le `.env` puis `docker compose up -d` |
| Délai dépassé vers l’IPX | Adresse, réseau ou pare-feu ; test de connexion ci-dessus |
| L’IPX répond 401 ou 403 | Clé API incorrecte ou droits insuffisants |
| La page redemande la clé d’accès | La clé saisie ne correspond pas à `IPXBROWSER_ACCESS_KEY` |
| Boutons d’écriture inactifs | `IPXBROWSER_ALLOW_WRITE=1` **et** `IPXBROWSER_ACCESS_KEY` sont nécessaires |

## Utilisation

Le menu propose : **Accueil**, **Sélecteur**, **Navigateur**, **Graphique**, **Configurations**, **Erreurs**.

### Charger une configuration

Une **configuration** est un instantané de ce que l’IPX sait de lui-même (ressources, variables, connecteurs, règles…), enregistré dans un fichier `.json` de `data/configs/`.

- Sur l’**Accueil**, **Télécharger depuis l’IPX** récupère la configuration (1 à 2 secondes) et la charge. Le rapport indique les valeurs masquées par l’**anonymisation** (adresses, ports, clés, mails, adresse MAC, codes). Les noms d’éléments et de variables ne sont pas masqués : cochez « masquer aussi les noms » avant de partager un fichier.
- Le fichier **`current_xxx_v<firmware>.json`** est toujours le dernier téléchargement. Une **copie datée** (`xxx_v5.7.2 26-11-21 (14-04).json`) n’est conservée que si la configuration a changé depuis la dernière copie datée ; les valeurs et les états ne comptent pas. Le message affiché dit si la configuration est identique ou combien d’éléments ont changé.
- Préfixes de nom : `xxx_` anonymisé, `Ipx_` brut (seulement si `IPXBROWSER_ALLOW_RAW=1`), `copy_` copie conservée, `current_` dernier téléchargement.
- On peut aussi envoyer un fichier (par exemple produit par IpxBrowser) ou en charger un déjà présent.

### Sélecteur

À gauche, des **pavés** par type avec leur nombre : jaune pour les variables virtuelles (IO, Analog, String), bleu pour les interfaces (IPX800, X-4VR, X-8R, Ecodevice3…), vert pour les objets (Calendar, Delay, MQTT, Push, Mail…). Les pavés **Connector**, **Scene**, **Rule**, **Share**, **Tag** et **Free** ouvrent les vues d’interconnexion ; **Variable…** permet de choisir une variable par type et référence ou par identifiant.

- **Cartes** : valeur io **on** en vert / **off** en gris, valeur analogique en jaune avec son unité, texte en bleu ; paramètres en vert, états, composants communs, ressources enfants (plannings et calendriers d’un X-Pool) imbriquées dans la carte du parent, étiquettes contenues dans un texte. Une variable string qui contient du JSON est présentée en JSON indenté (vue Variable, éditeur, infobulle). Les cartes s’affichent en grille ; une valeur analogique qui est un horodatage Unix s’affiche en date locale (valeur brute en infobulle).
- **Filtres** : Tout, Sans paramètres, Interconnectées. **Recherche** par fragments de nom, dans n’importe quel ordre.
- **Double-clic** sur une carte : ouvre son Navigateur.
- **Free** : ressources reliées à rien, candidates au nettoyage.

#### Lire les pastilles d’interconnexion

Une variable est **interconnectée** si elle est reliée à un lien, si elle participe à un évènement ou une action de règle, ou si elle est partagée entre ressources. Le premier nombre d’une pastille est la référence de l’interconnexion ; le clic ouvre l’élément correspondant.

| Pastille | Signification |
|---|---|
| `3 -` | Lien n°3 : branche source d’un lien simple, ou branche commune d’un lien à plusieurs sources ou destinations |
| `21 -6` | Branche commune d’un lien multiple : 6 sources ou destinations |
| `6 =` | Lien direct |
| `21 not` | Lien inversé |
| `6 Ø` | Branche du lien désactivée |
| `16 set` | Action setVal du lien (variables analogiques) |
| `69 -0` | Le connecteur n’a pas de source ou pas de destination |
| `3 evt2` | Règle n°3 : la variable est le 2e élément de la partie évènement |
| `3 on1`, `3 off2`, `3 n/f3`, `3 sw4` | Règle n°3 : action on, off, on/off ou switch appliquée à la variable ; le chiffre est la position de l’action |
| `29 src1` | Règle n°29 : la variable analogique est la source d’une action setVal |
| `shr 1`, `*shr 1` | Partage n°1 ; `*` = affiché dans la ressource propriétaire, sans `*` = dans une ressource hôte |
| `tag 3`, `*tag 3` | Même principe pour une étiquette `$id$` utilisée dans un texte |
| `scn 4` | Scène n°4 |

Couleurs : violet = lien, orange = règle, rose = scène, vert = partage ou étiquette.

### Navigateur amont/aval

Ouvert par le lien « navigateur » d’une carte ou par double-clic. L’élément choisi est au centre ; ceux qui le **commandent** sont à gauche (amont), ceux qu’il **commande** à droite (aval), par colonnes de rang 1, 2, 3…

- Le panneau de focus indique le nombre d’éléments en amont, en aval et de boucles. La limite d’affichage de chaque côté est réglable (30 par défaut, 150 au plus).
- Les pastilles qui ne font pas partie de la chaîne sont grisées ; un **clic** sur une pastille surligne toutes celles de la même interconnexion (barre ◀ ▶ pour les parcourir) ; un **double-clic** sur une carte ou une pastille recentre la chaîne.
- Les **boucles** sont repérées par `<1=` (début), `=1>` (fin), `<=1=>` (boucle interne) et `=1=` (membre).
- Le point de départ peut être une ressource, une règle, une scène, un connecteur, un partage ou une étiquette.

### Règles et erreurs

La page **Erreurs** regroupe les anomalies par type avec un lien vers chaque élément. Le compteur du menu est **rouge** s’il y a des erreurs de configuration, **orange** s’il n’y a que des erreurs d’identification.

| Message (règles) | Signification |
|---|---|
| events list empty | La règle n’a aucun évènement |
| io/ana mixed | Mélange d’évènements io et analogiques |
| AND or OR missing | Deux conditions sans opérateur entre elles |
| ana operator missing | Comparaison analogique sans opérateur |
| more than 3 items in ana events list | Plus de 3 éléments dans un évènement analogique |
| action missing | Variable d’action sans type d’action |
| incomplete configuration | Élément supprimé ou configuration incomplète |
| variable(s) missing | Opérateur sans variable |

Erreurs d’**identification** : *ghost variable* (variable qui n’appartient à aucune ressource), *Instruction missing* (composant absent de la table des consignes), *API missing* (élément dont l’API est inconnue). Erreurs de **configuration** : *No assigned variable*, *Variable missing*, connecteur sans source ou sans destination, erreurs de règle.

### Valeurs en direct

Le bouton **⟳** relit les valeurs et les états depuis l’IPX (lecture seule) ; la case **auto** le fait toutes les N secondes (5 s au minimum). Les valeurs modifiées clignotent. Si des variables apparaissent ou disparaissent côté IPX, ou si un texte de paramétrage change, un bandeau propose de télécharger à nouveau la configuration.

### Configurations

Charger, renommer, copier (`copy_…`), anonymiser (`xxx_…`), supprimer un ou **plusieurs fichiers cochés à la fois** (la case d’en-tête sélectionne tout sauf la configuration chargée, qui ne peut pas être supprimée), envoyer un fichier, sauvegarder la configuration courante. **Comparer** : cochez deux fichiers ; le rapport, classé par section (informations, variables, ressources, connecteurs, scènes, règles), distingue les éléments présents d’un seul côté et les champs modifiés, et se télécharge en `.txt`. Seule la **configuration** est comparée : états, valeurs de variables io et analogiques et textes de sortie sont ignorés.

### Graphiques

1. Cliquez sur **+ graphe** à côté d’une variable io ou analogique (voie A1 à A8 ou D1 à D16).
2. Page **Graphique** : choisissez l’intervalle (1 s minimum ; 10 s par défaut) puis **Démarrer la capture**.
3. La capture est faite **par le service** : elle continue si le navigateur est fermé. Elle s’arrête à 5000 relevés par courbe ou après trois échecs de lecture consécutifs.
4. Deux échelles **Y1** et **Y2** (automatiques ou manuelles) ; voies booléennes en bandes.
5. **Analyser** gèle l’affichage : un curseur marque la valeur de chaque courbe (point et valeur sur la courbe, état sur les bandes booléennes), zoom au-delà de 200 relevés. **Afficher les données** donne un tableau, **Télécharger le CSV** exporte tout.
6. **Enregistrer sous** sauvegarde le graphique sous un nom proposé par défaut (nom du modèle ou « Graph », date, heures de début et de fin) ; **Enregistrer le modèle** mémorise seulement les voies.
7. **Importer un CSV** (par exemple produit par IpxBrowser) ajoute un graphique ou un modèle : le fichier est validé avant d’être enregistré (UTF-8 ou ANSI, virgules décimales et « Vrai »/« Faux » acceptés).

Format des fichiers (séparateur `;`) : une ligne d’en-tête (intervalle, nom du modèle, dates des relevés au format Excel), 8 lignes analogiques (unité, Y1, Y2, identifiant, nom, valeurs), 16 lignes booléennes (identifiant, nom, valeurs 0/1). Un modèle a la même forme sans les valeurs.

### Écrire une valeur sur l’IPX (option)

Seule fonction qui **modifie** quelque chose sur l’IPX ; désactivée tant que `IPXBROWSER_ALLOW_WRITE=1` **et** `IPXBROWSER_ACCESS_KEY` ne sont pas tous deux définis.

Requêtes envoyées (format de l’API Deck IPX800V5) : variable io → `PUT /api/core/io/<id>` avec `{"toggle": true}` (seulement si la valeur demandée diffère de l’actuelle) ; analogique → `PUT /api/core/ana/<id>` avec `{"value": n}` ; string → `PUT /api/core/str/<id>` avec `{"value": "texte"}`. Le nom, l’unité et les décimales d’une variable analogique ne sont pas modifiables.

Garde-fous : bouton ✎ sur les lignes de variables et « Modifier la valeur… » dans la vue Variable ; **prévisualisation obligatoire** (requête exacte, avertissement si la variable est liée à l’installation) ; **case de confirmation** à chaque envoi (`confirm: true` côté API) ; **relecture** après l’envoi ; un envoi à la fois, 0,3 s minimum entre deux ; **journal** `data/writes.log` (date, client, variable, avant, demandé, après, vérifié ; jamais la clé API).

Première utilisation recommandée : créer dans l’interface GCE une variable virtuelle reliée à rien (elle apparaît dans « Free »), l’écrire et contrôler le résultat avant toute variable de l’installation. Si l’IPX refuse l’écriture (droits de la clé API), l’erreur est affichée telle quelle.

## Sécurité

- Le service est prévu pour un **réseau local de confiance** ; ne l’exposez jamais directement sur Internet.
- Si d’autres personnes ont accès au réseau, définissez `IPXBROWSER_ACCESS_KEY` : sans elle, toute personne qui atteint la page peut lire la configuration. La clé est transmise dans l’en-tête `X-Access-Key` (ou `Authorization: Bearer`) et conservée en mémoire de l’onglet seulement.
- La clé API de l’IPX n’est jamais renvoyée par l’API, jamais écrite dans les journaux ni sur disque.
- Les fichiers téléchargés sont **anonymisés par défaut** (règles de IpxBrowser) ; relisez-les avant de les partager. Un contrôle des restes signale les données ressemblant à des informations sensibles.
- La page est servie avec une politique de sécurité de contenu restrictive ; les données sont insérées en texte, jamais en HTML.
- Les noms de fichiers sont validés (lettres, chiffres, espaces, `. _ - ( )`, jamais de séparateur de chemin).

## Interface HTTP

Toutes les routes, sauf `GET /` et `GET /api/health`, exigent l’en-tête `X-Access-Key` si `IPXBROWSER_ACCESS_KEY` est définie. Les réponses sont en JSON.

| Route | Rôle |
|---|---|
| `GET /` | Interface web (page unique) |
| `GET /api/health` | État du service, fichier chargé, erreurs par gravité, informations de l’IPX, droits d’écriture |
| `GET /api/configs`, `POST /api/configs?name=[&overwrite=1]` | Liste des fichiers ; envoi d’un fichier (corps brut) |
| `POST /api/load` `{file}` | Charge un fichier |
| `POST /api/download` `{anonymize, maskNames, extra[]}` | Télécharge depuis l’IPX (téléchargement intelligent) |
| `POST /api/configs/rename`, `/delete`, `/copy`, `/anonymize` | Gestion des fichiers |
| `POST /api/compare` `{file1, file2}` | Comparaison de deux configurations |
| `GET /api/stats`, `/api/errors?level=&kind=`, `/api/free`, `/api/search?q=` | Synthèse, erreurs, ressources libres, recherche |
| `GET /api/tiles`, `/api/cards?type=&category=&free=1&keys=&q=&limit=` | Pavés ; cartes de ressources avec variables, valeurs et pastilles |
| `GET /api/containers[?type=&category=]`, `/api/containers/<clé>`, `/api/variables/<id>` | Consultation |
| `GET /api/connectors[/<réf>]`, `/api/scenes[/<réf>]`, `/api/shares`, `/api/tags` | Vues d’interconnexion |
| `GET /api/rules[?errors=1&full=1]`, `/api/rules/<réf>` | Règles et contrôle de syntaxe |
| `GET /api/chain/<clé>[?cards=1&limit=30]` | Chaîne amont/aval |
| `POST /api/refresh` | Actualise valeurs et états depuis l’IPX (GET uniquement) |
| `POST /api/variables/<id>/write` `{value, dryRun, confirm}` | Écriture d’une variable (désactivée par défaut) |
| `GET /api/graph`, `/api/graph/data?since=`, `/api/graph/files`, `/api/graph/csv` | État, données, fichiers et export des graphiques |
| `POST /api/graph/add\|remove\|clear\|axes\|start\|stop\|save\|load\|template/save\|template/load\|delete\|rename`, `POST /api/graph/import?name=&kind=graph\|template&overwrite=1` (corps CSV brut) | Capture et fichiers de graphiques |

Clés d’éléments : ressource `<id>_<groupe>_<filtre>` (par exemple `9437184_4_1`), règle `<réf>_rl`, scène `<réf>_sc`, connecteur `<réf>_lk`, partage `<clé>_shr`, étiquette `<réf>_tag`.

## Organisation du code et des fichiers

### Arborescence

```
ipxbrowser/
├── Dockerfile                    image du service (python:3.12-slim, utilisateur 1000, vérification de santé)
├── docker-compose.yml            service, port, volume data/, variables d'environnement
├── .env.example                  modèle du fichier .env
├── .dockerignore, .gitignore
├── README.md                     ce document
├── ipxbrowser_core/              le programme (bibliothèque standard Python uniquement)
│   ├── __init__.py               API publique : load_config, load_file, build_config, parse_lines
│   ├── __main__.py               ligne de commande : rapport de synthèse d'un fichier de configuration
│   ├── rawconfig.py              lecture du fichier de configuration (une ligne JSON par requête)
│   ├── tables.py                 chargement des tables JSON embarquées
│   ├── builder.py                construction du modèle à partir des réponses de l'IPX
│   ├── model.py                  modèle objet (conteneurs, variables, connecteurs…) et API de consultation
│   ├── views.py                  vues JSON pour l'interface (cartes, règles, connecteurs, chaîne limitée)
│   ├── chain.py                  chaînes amont/aval, rangs et boucles
│   ├── compare.py                comparaison de deux configurations
│   ├── downloader.py             téléchargement depuis l'IPX, anonymisation, sonde d'API
│   ├── live.py                   actualisation des valeurs et des états
│   ├── graph.py                  capture de courbes, fichiers CSV de graphiques
│   ├── server.py                 service HTTP, routes, écriture contrôlée, téléchargement intelligent
│   ├── data/                     tables de paramétrage (JSON)
│   │   ├── mapping.json          types d'éléments : identifiant de type → API, nom, catégorie
│   │   ├── requests.json         requêtes envoyées à l'IPX, dans l'ordre
│   │   ├── instructions.json     interprétation de chaque clé de chaque API
│   │   ├── groups.json           groupes de composants par API
│   │   └── filters.json          motifs de reconnaissance et types d'écrans X-Display
│   └── web/
│       └── index.html            interface web (page unique : HTML, CSS et JavaScript)
└── tests/                        tests automatiques
```

### Modules Python

| Module | Lignes | Rôle |
|---|---|---|
| `rawconfig.py` | ≈ 70 | Lit un fichier de configuration (en-tête puis une ligne JSON par API : chemin, nom, option, réponse). Accepte les fichiers produits par ipxbrowser et par IpxBrowser 5.6.x |
| `tables.py` | ≈ 100 | Charge `data/*.json` en structures immuables (`Tables`, `Instruction`, `MapType`…) |
| `builder.py` | ≈ 640 | Construit le modèle : variables, ressources selon les consignes, variables orphelines, connecteurs, scènes, règles (avec contrôle de syntaxe), partages, étiquettes, indicateurs d’interconnexion, erreurs |
| `model.py` | ≈ 290 | Classes `Config`, `Container`, `Variable`, `Connector`, `Rule`, `Scene`, `Share`, `Tag`… ; recherche, statistiques, ressources libres, calcul des ressources fonctionnelles |
| `views.py` | ≈ 230 | Transforme le modèle en JSON pour l’interface : cartes, pastilles, règles décodées, connecteurs, scènes, chaîne limitée avec le contenu de chaque élément ; dates des horodatages Unix |
| `chain.py` | ≈ 510 | Découverte amont/aval : traversée liens, règles, partages, étiquettes, scènes ; rangs, relations, boucles, limites (300 par côté, 500 au total) |
| `compare.py` | ≈ 130 | Comparaison de deux configurations : n’examine que le contenu de configuration, produit un rapport par section |
| `downloader.py` | ≈ 540 | Requêtes GET vers l’IPX, anonymisation (règles et contrôle des restes), sonde d’API, écriture des fichiers. Exécutable seul : `python -m ipxbrowser_core.downloader` |
| `live.py` | ≈ 90 | Relit `core/io`, `core/ana`, `core/str` et les APIs à états, met à jour le modèle, détecte un changement de configuration |
| `graph.py` | ≈ 320 | Voies, échantillonnage dans un fil d’exécution, capacité, CSV de graphiques et de modèles (lecture tolérante, import) |
| `server.py` | ≈ 860 | Serveur HTTP (`http.server`), authentification, routes, gestion des fichiers, téléchargement intelligent, écriture d’une variable, journal |
| `__main__.py` | ≈ 70 | `python -m ipxbrowser_core fichier.json [--errors] [--free] [--search TEXTE] [--rules] [--chain CLÉ]` |

### Tables de données (`ipxbrowser_core/data/`)

Elles reprennent les tables d’IpxBrowser et se complètent sans toucher au code : un élément inconnu de l’IPX est déclaré en ajoutant des lignes.

| Fichier | Contenu |
|---|---|
| `mapping.json` | Pour chaque identifiant de type (octet de poids fort d’un identifiant) : type d’élément, API qui le décrit, nom, catégorie (virtuel, interface, objet) |
| `requests.json` | Les requêtes à envoyer à l’IPX pour obtenir la configuration, avec leur option (`filter_id`…) et leur ordre |
| `instructions.json` | Pour chaque clé de chaque API : nature de la donnée (variable, paramètre, état, ressource enfant, pas d’affichage…), libellé, groupe, règle d’anonymisation, énumération des valeurs |
| `groups.json` | Groupes de composants d’un élément (par exemple relais, entrées) et leur mode de rattachement |
| `filters.json` | Motifs de reconnaissance (étiquettes `$id$`, clés API dans les URL…) et types d’écrans X-Display |

L’Ecodevice3 est décrit ainsi : `plugin/ecodevice3` dans `requests.json`, type 49 dans `mapping.json`, 11 clés relevées et 35 consignes de rattachement des variables par nom de fonction dans `instructions.json`.

### Interface web

`web/index.html` est un fichier unique, sans compilation ni dépendance : styles (thème clair et sombre selon le système), logique JavaScript et composition des pages (Accueil, Sélecteur, Navigateur, Graphique, Configurations, Erreurs). Les graphiques sont dessinés sur un `canvas`. Le service le sert à `GET /` avec une politique de sécurité de contenu stricte.

### Tests (`tests/`)

| Fichier | Couvre |
|---|---|
| `test_core.py` | Lecture, tables, construction du modèle, erreurs, recherche, ressources libres |
| `test_chain.py` | Contrôle de syntaxe des règles, chaînes amont/aval, boucles, limites |
| `test_views.py` | Cartes, pastilles, règles décodées, connecteurs, scènes, ressources enfants, dates |
| `test_server.py` | Routes HTTP, authentification, fichiers, téléchargement, santé |
| `test_smart_download.py` | Fichier courant, copies datées, références |
| `test_configs.py` | Renommage, copie, suppression, anonymisation, comparaison |
| `test_live.py` | Actualisation des valeurs et des états |
| `test_graph.py` | Voies, capture, capacité, CSV, modèles, routes |
| `test_write.py` | Écriture : activation, confirmation, relecture, journal, erreurs de l’IPX |
| `test_ecodevice3.py` | API Ecodevice3, ordre des API, anonymisation |

### Flux de traitement

```
IPX800V5 ──GET──▶ downloader.py ──▶ fichier .json (une ligne par requête, anonymisé)
                                              │
                          rawconfig.py ◀──────┘   lecture
                                │
                          builder.py  ◀── tables.py (data/*.json)
                                │
                          model.py (Config en mémoire)
              ┌─────────┬───────┼──────────┬───────────┐
          views.py   chain.py  compare.py  live.py    graph.py
              └─────────┴───────┴──────────┴───────────┘
                                │
                          server.py  ──▶  web/index.html (navigateur)
```

Le constructeur traite, dans l’ordre : les variables io, analogiques et string ; les APIs de ressources (selon les consignes et les groupes) ; les variables restantes (orphelines ou rattachées par nom) ; puis les connecteurs, les scènes et les règles ; enfin les partages, les étiquettes et les indicateurs d’interconnexion, d’où sortent les erreurs et les ressources libres.

### Conventions

- **Identifiant IPX** : 3 octets ; l’octet de poids fort est le type (1 = variable io, 3 = ana8, 19 = compteur, 160 = connecteur, 162 = règle…), les deux autres la référence dans ce type.
- **Fichier de configuration** : une ligne d’en-tête (`ipxVersion`, version du programme), puis une ligne par requête (`apiPath`, `apiName`, `apiOption`, `response`).
- **Noms de fichiers** : `current_xxx_v<firmware>.json`, `xxx_v<firmware> aa-mm-jj (hh-mm).json`, `copy_…`, rapports `.report.txt` ; graphiques `.csv`.
- **Dates des CSV de graphiques** : jours Excel, base 1970 = 25569.

## Développement

Lancer le service sans Docker (Python 3.12 recommandé) :

```bash
SERVICE_PORT=8081 IPXBROWSER_DATA_DIR=./data IPX_ADDR=192.168.1.120 IPX_API_KEY=... python -m ipxbrowser_core.server
```

Lancer les tests (106 fonctions de test, 125 cas) :

```bash
pip install pytest
python -m pytest tests
# facultatif : un fichier de configuration réel pour les tests de non-régression
IPX_TEST_CONFIG="/chemin/xxx_v5.7.2 ....json" python -m pytest tests
```

Analyser un fichier en ligne de commande :

```bash
python -m ipxbrowser_core "data/configs/current_xxx_v5.7.2.json" --errors --rules
python -m ipxbrowser_core "data/configs/current_xxx_v5.7.2.json" --chain 3_rl
```

## Limites connues

- Les **écrans X-Display** ne sont pas affichés.
- **Ecodevice3** : GCE n’a publié aucune documentation de l’API de ce plugin. La prise en charge repose sur un relevé réel de `plugin/ecodevice3` (Server, Port, Api key, Status) ; le libellé des valeurs de Status est supposé identique à celui du plugin IPX800 v4.
- Les valeurs ne sont à jour qu’après un téléchargement ou une actualisation.
- L’écriture suit le format de l’API Deck IPX800V5 ; à valider sur votre IPX avec une variable virtuelle avant tout usage réel.
- Les installations Windows et macOS suivent le fonctionnement standard de Docker Desktop mais n’ont pas été testées par l’auteur.
- Un seul IPX à la fois ; pas de comptes utilisateurs (une clé d’accès unique).

## Origine

Ce programme s’inspire de **IpxBrowser 5.6.2** (classeur Excel/VBA pour IPX800V5, par @michel94), dont il reprend les règles d’interprétation, les tables de paramétrage, les contrôles et le principe d’affichage. Avant toute redistribution publique, demandez l’accord de son auteur.
