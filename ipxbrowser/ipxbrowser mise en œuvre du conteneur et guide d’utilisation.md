# &#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;&#32;ipxv5browser&#32;

# mise en œuvre du conteneur et guide d’utilisation

Version 0.15.0 · novembre 2026 · pour IPX800V5 (firmware 5.7.x), sous Linux, Windows et macOS

## 1. Présentation

**ipxbrowser** est un petit service web, livré sous forme de conteneur Docker, qui reprend les fonctions de l’outil Excel IpxBrowser (de @michel94) sans Excel : il télécharge la configuration de votre IPX800V5, l’analyse et l’affiche dans un navigateur.

Ce que vous obtenez :

- un **Sélecteur** : toutes les ressources, variables, connecteurs, règles, scènes, partages et étiquettes, avec leurs valeurs et leurs interconnexions ;
- un **Navigateur amont/aval** : qui commande quoi, de proche en proche, avec détection des boucles ;
- le **contrôle des règles** et la liste des **erreurs** de configuration ;
- des **valeurs en direct** (lecture seule) ;
- la **gestion des fichiers de configuration**, l’anonymisation et la **comparaison** de deux configurations ;
- des **graphiques** (8 voies analogiques, 16 booléennes) ;
- en option, l’**écriture** d’une variable (désactivée par défaut).

Schéma de fonctionnement :

```
Navigateur (n’importe quel poste du réseau)
        │  http://ADRESSE:8086
        ▼
Conteneur ipxbrowser (Docker)  ──── requêtes GET (lecture) ────▶  IPX800V5
        │
        └── dossier data/ (fichiers de configuration, graphiques, journal)
```

Le service ne modifie rien sur l’IPX tant que l’écriture n’est pas activée explicitement (partie 9.8).

## 2. Avant de commencer

| Élément | Détail |
| --- | --- |
| Docker | Docker Engine (Linux) ou Docker Desktop (Windows, macOS), avec le plugin **Compose** (commande `docker compose`) |
| Réseau | La machine qui héberge le conteneur doit joindre l’IPX800V5 sur le réseau local |
| Port | Le **8086** de la machine hôte (modifiable) |
| IPX800V5 | Son adresse IP, et une **clé API** avec les droits « 1-user », générée depuis l’interface GCE (procédure décrite par GCE) |
| Navigateur | Un navigateur récent (Firefox, Chrome, Edge, Safari) |
| Ressources | Très légères : le service n’utilise que la bibliothèque standard de Python |

Vous recevez l’archive **ipxbrowser\_core.zip**. Elle contient notamment `Dockerfile`, `docker-compose.yml`, `.env.example`, `README.md` et le dossier `ipxbrowser_core/` (le programme).

> **Note sur les tests.** L’installation sous Linux est celle qui a été exécutée sur un Raspberry Pi. Les parties Windows et macOS suivent le fonctionnement standard de Docker Desktop mais n’ont pas été testées par l’auteur : en cas de difficulté, la partie 8 (dépannage) couvre les cas les plus probables.

## 3. Installation sous Linux (Debian, Ubuntu, Raspberry Pi OS)

### 3.1 Installer Docker

Si Docker n’est pas installé, le script officiel d’installation convient pour un usage domestique :

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

Déconnectez-vous puis reconnectez-vous (pour que le groupe `docker` soit pris en compte), puis vérifiez :

```bash
docker --version
docker compose version
```

### 3.2 Récupérer les fichiers

```bash
mkdir -p ~/ipxv5browser && cd ~/ipxv5browser
unzip ~/Téléchargements/ipxbrowser_core.zip
ls -a
```

(Si `unzip` manque : `sudo apt install unzip`.) Vous devez voir `Dockerfile`, `docker-compose.yml`, `.env.example` et `ipxbrowser_core`.

### 3.3 Configurer

```bash
cp .env.example .env
nano .env
```

Renseignez au minimum `IPX_ADDR` et `IPX_API_KEY` (voir la partie 6 pour toutes les variables). Ne partagez jamais ce fichier `.env`.

### 3.4 Préparer le dossier de données

Le conteneur tourne avec l’utilisateur 1000 : le dossier `data` doit lui appartenir.

```bash
mkdir -p data
sudo chown -R 1000:1000 data
```

### 3.5 Démarrer

```bash
docker compose up -d --build
docker compose ps
curl http://localhost:8086/api/health
```

La construction de l’image prend une à deux minutes la première fois. `docker compose ps` doit afficher l’état **healthy** au bout d’une dizaine de secondes, et la commande `curl` renvoie un petit document JSON contenant `"status": "ok"`. Ouvrez ensuite `http://localhost:8086/` (ou `http://ADRESSE_DE_LA_MACHINE:8086/` depuis un autre poste).

Le conteneur redémarre automatiquement avec la machine (`restart: unless-stopped`).

## 4. Installation sous Windows 10 / 11

### 4.1 Installer Docker Desktop

1. Vérifiez que la virtualisation est activée dans le BIOS (c’est le cas sur la plupart des machines récentes).
2. Installez **Docker Desktop for Windows** avec l’option **WSL 2** (proposée par défaut), puis redémarrez Windows si l’installateur le demande.
3. Lancez Docker Desktop et attendez que l’icône indique que le moteur fonctionne.
4. Ouvrez **PowerShell** et vérifiez :

```powershell
docker --version
docker compose version
```

Pour que le service redémarre avec votre session, cochez dans Docker Desktop (Réglages) « Start Docker Desktop when you sign in ».

### 4.2 Récupérer les fichiers

Clic droit sur `ipxbrowser_core.zip` puis **Extraire tout…**, dans un dossier simple, par exemple `C:\ipxv5browser` (évitez les dossiers synchronisés par OneDrive et les chemins très longs). Le dossier doit contenir directement `Dockerfile` et `docker-compose.yml`.

### 4.3 Configurer

```powershell
cd C:\ipxv5browser
Copy-Item .env.example .env
notepad .env
```

Renseignez `IPX_ADDR` et `IPX_API_KEY`, enregistrez. (Si le Bloc-notes ajoute une extension `.txt`, renommez le fichier en `.env`.)

### 4.4 Démarrer

```powershell
docker compose up -d --build
docker compose ps
Invoke-RestMethod http://localhost:8086/api/health
```

Le dossier `data` est créé automatiquement ; aucune commande `chown` n’est nécessaire sous Windows. Ouvrez `http://localhost:8086/` dans le navigateur.

### 4.5 Accès depuis un autre poste du réseau

Par défaut le pare-feu Windows peut bloquer les connexions entrantes. Dans un PowerShell **lancé en administrateur** :

```powershell
New-NetFirewallRule -DisplayName 'ipxbrowser 8086' -Direction Inbound -Protocol TCP -LocalPort 8086 -Action Allow -Profile Private
```

Les autres postes utilisent alors `http://ADRESSE_IP_DU_PC:8086/`. N’ouvrez ce port que sur un réseau privé de confiance (voir la partie 7).

## 5. Installation sous macOS (Apple Silicon et Intel)

### 5.1 Installer Docker

Installez **Docker Desktop for Mac** (choisissez la version Apple Silicon ou Intel selon votre Mac), lancez-le et attendez que le moteur démarre. Des alternatives plus légères (OrbStack, Colima) utilisent les mêmes commandes mais n’ont pas été essayées ici. Dans le Terminal :

```bash
docker --version
docker compose version
```

L’image de base (Python 3.12) existe en version ARM : la construction se fait nativement sur Apple Silicon.

### 5.2 Récupérer les fichiers et configurer

```bash
mkdir -p ~/ipxv5browser && cd ~/ipxv5browser
unzip ~/Downloads/ipxbrowser_core.zip
cp .env.example .env
nano .env
```

Renseignez `IPX_ADDR` et `IPX_API_KEY`.

### 5.3 Démarrer

```bash
docker compose up -d --build
docker compose ps
curl http://localhost:8086/api/health
open http://localhost:8086/
```

Aucun `chown` n’est nécessaire : Docker Desktop gère les droits du dossier `data`.

### 5.4 Points propres à macOS

- Sur les versions récentes de macOS, une autorisation **Réseau local** peut être demandée à Docker ou au Terminal. Si l’IPX reste injoignable depuis le conteneur, vérifiez dans Réglages Système → Confidentialité et sécurité → Réseau local que Docker est autorisé.
- Si macOS demande d’autoriser les connexions entrantes pour Docker, acceptez pour permettre l’accès depuis les autres appareils du réseau.

## 6. Configuration : le fichier .env

Le fichier `.env` (dans le même dossier que `docker-compose.yml`) règle le service. Après toute modification, relancez avec `docker compose up -d` : un simple `restart` ne relit pas ce fichier.

| Variable | Valeur par défaut | Rôle |
| --- | --- | --- |
| `IPXBROWSER_HOST_PORT` | 8086 | Port de la machine hôte pour atteindre le service |
| `IPX_ADDR` | 192.168.1.120 | Adresse (et port éventuel) de l’IPX800V5 |
| `IPX_API_KEY` | (vide) | Clé API de l’IPX (droits « 1-user »). Elle n’est jamais affichée ni écrite dans les journaux |
| `IPXBROWSER_ACCESS_KEY` | (vide) | Clé d’accès au service : si elle est définie, la page la demande et l’API exige l’en-tête `X-Access-Key`. Vide = aucune authentification |
| `IPXBROWSER_ALLOW_RAW` | 0 | À 1, autorise le téléchargement d’un fichier **non anonymisé** |
| `IPXBROWSER_REFRESH_MIN_INTERVAL` | 1.5 | Intervalle minimal (secondes) entre deux actualisations des valeurs |
| `IPXBROWSER_ALLOW_WRITE` | 0 | À 1, autorise l’écriture de variables (exige aussi `IPXBROWSER_ACCESS_KEY`) |
| `LOG_LEVEL` | INFO | Niveau des journaux du conteneur |
| `TZ` | Europe/Paris | Fuseau horaire |

Pour fabriquer une clé d’accès : `openssl rand -hex 24` (Linux, macOS) ; sous PowerShell, une phrase de passe longue de votre choix convient.

### Le dossier data

Tout ce qui est produit est rangé dans `data/` à côté de `docker-compose.yml` :

- `data/configs/` : les fichiers de configuration (`.json`) ;
- `data/graphs/` et `data/graphs/Templates/` : graphiques sauvegardés et modèles de capture (`.csv`) ;
- `data/writes.log` : journal des écritures sur l’IPX (si l’écriture est activée).

Pour **sauvegarder**, copiez simplement ce dossier.

## 7. Exploitation au quotidien et sécurité

| Action | Commande (dans le dossier du projet) |
| --- | --- |
| Voir l’état | `docker compose ps` |
| Suivre les journaux | `docker compose logs -f` |
| Arrêter | `docker compose down` |
| Redémarrer après modification du `.env` | `docker compose up -d` |
| Mettre à jour | Extraire la nouvelle archive **par-dessus** le dossier (en conservant `.env` et `data`), puis `docker compose up -d --build` |
| Désinstaller | `docker compose down --rmi local`, puis supprimer le dossier |

**Sécurité.** Le service est prévu pour un réseau local de confiance. Ne l’exposez jamais directement sur Internet. Si d’autres personnes ont accès au réseau, définissez `IPXBROWSER_ACCESS_KEY` : sans elle, toute personne qui atteint la page peut lire votre configuration. Les fichiers téléchargés sont **anonymisés par défaut** (voir 9.2) ; relisez-les avant de les partager.

## 8. Dépannage

| Symptôme | Cause probable et solution |
| --- | --- |
| La page ne s’ouvre pas | Le conteneur ne tourne pas ou le port est pris. `docker compose ps`, `docker compose logs`, ou changez `IPXBROWSER_HOST_PORT` |
| Windows/macOS : `docker` introuvable ou erreur de connexion au moteur | Docker Desktop n’est pas démarré (ou WSL 2 non activé sous Windows) |
| Linux : erreur de droits sur `data` | `sudo chown -R 1000:1000 data` puis `docker compose up -d` |
| Linux : `permission denied` sur le socket Docker | Ajoutez votre utilisateur au groupe `docker` (partie 3.1) et reconnectez-vous |
| « IPX non configuré » ou boutons ⟳ et Télécharger inactifs | `IPX_ADDR` ou `IPX_API_KEY` vide, ou `.env` mal placé. Corrigez puis `docker compose up -d` |
| Délai dépassé / connexion refusée vers l’IPX | Testez depuis le conteneur : `docker compose exec ipxbrowser python -c "import urllib.request as u; print(u.urlopen('http://ADRESSE_IPX/', timeout=5).status)"`. Vérifiez l’adresse, le réseau, le pare-feu (et l’autorisation « Réseau local » sous macOS) |
| L’IPX répond 401 ou 403 | Clé API incorrecte ou droits insuffisants : régénérez-la depuis l’interface GCE |
| La page redemande la clé d’accès | La clé saisie ne correspond pas à `IPXBROWSER_ACCESS_KEY` |
| Les boutons d’écriture restent inactifs | Il faut **à la fois** `IPXBROWSER_ALLOW_WRITE=1` et `IPXBROWSER_ACCESS_KEY` (l’accueil indique la raison) |
| Modification du `.env` sans effet | Utilisez `docker compose up -d` (et non `restart`) |
| `docker-compose` (avec un tiret) introuvable | Utilisez la commande moderne `docker compose` (sans tiret) |

## 9. Utiliser le programme

### 9.1 Principe

Tout part d’une **configuration** : un instantané de ce que l’IPX800V5 sait de lui-même (ses ressources, ses variables, ses connecteurs, ses règles…), enregistré dans un fichier `.json` du dossier `data/configs/`. Le service l’analyse et vous la présente. Les **valeurs** affichées sont celles du dernier téléchargement, sauf si vous utilisez l’actualisation en direct (9.6).

Le menu du haut propose : **Accueil**, **Sélecteur**, **Navigateur**, **Graphique**, **Configurations**, **Erreurs**.

### 9.2 Première utilisation : charger une configuration

Sur la page **Accueil** :

1. Cliquez sur **Télécharger depuis l’IPX**. En une ou deux secondes, le fichier courant current\_xxx\_v5.7.2.json est mis à jour et chargé ; une copie datée, par exemple `xxx_v5.7.2 26-10-26 (09-50).json`, n’est ajoutée que si la configuration a changé.
2. Le rapport indique les valeurs masquées par l’**anonymisation** (adresses, ports, clés, adresses mail, adresse MAC, codes…). Les **noms** de variables et d’éléments ne sont pas masqués : cochez « masquer aussi les noms » si vous voulez partager le fichier.
3. La **synthèse** affiche les chiffres clés : variables, ressources, connecteurs, règles, scènes, erreurs. Chaque tuile est un lien vers la vue correspondante.

Vous pouvez aussi **envoyer un fichier** (par exemple un fichier produit par IpxBrowser) ou **charger** un fichier déjà présent dans la liste.

Le préfixe du nom indique l’origine : `xxx_` = anonymisé, `copy_` = copie sauvegardée, `Ipx_` = brut (uniquement si `IPXBROWSER_ALLOW_RAW=1`).

**Téléchargement intelligent.** Le fichier `current_…` est toujours le plus récent téléchargement, remplacé à chaque fois : c’est lui qui est chargé (la liste des configurations l’indique par « courante »). Une copie datée n’est conservée que si la **configuration** a changé depuis la dernière copie datée de même nature (anonymisée ou brute) ; les valeurs et les états ne comptent pas dans cette comparaison. Le message affiché après le téléchargement dit si la configuration est identique ou combien d’éléments ont changé, ce qui évite que le dossier se remplisse de copies inutiles.

La carte **Informations de l’IPX** (la page Setting de IpxBrowser) donne le produit, le nom d’hôte, le firmware, la date de compilation, l’adresse MAC (masquée dans un fichier anonymisé), le fichier chargé avec sa date et la durée de chargement. Dans le menu, le compteur à côté de **Erreurs** est **rouge** s’il y a au moins une erreur de configuration, **orange** s’il n’y a que des erreurs d’identification.

### 9.3 Le Sélecteur

À gauche, des **pavés** par type d’élément avec leur nombre : jaune pour les variables virtuelles (IO, Analog, String), bleu pour les interfaces (IPX800, X-4VR, X-8R…), vert pour les objets (Calendar, Delay, MQTT, Push, Mail…). Les pavés **Connector**, **Scene**, **Rule**, **Share**, **Tag** et **Free** ouvrent les vues d’interconnexion.

- **Cartes de ressources.** Chaque carte regroupe les variables d’une ressource : valeur **on** en vert / **off** en gris, valeur **analogique** en jaune avec son unité, texte en bleu. Les paramètres sont en vert, les états en bleu. Un petit coin rouge sur une valeur indique qu’une infobulle donne le nom, l’identifiant et la fonction.
- **Pastilles d’interconnexion** (cliquables) : violet = lien (connecteur), orange = règle, rose = scène, vert = partage ou étiquette. Une étoile `*` signale la ressource propriétaire d’un partage.
- **Free** : les ressources qui ne sont connectées à rien. Ce sont des candidates au nettoyage de votre configuration.
- **Filtres** : Tout, Sans paramètres, Interconnectées. **Recherche** par fragments de nom, dans n’importe quel ordre (ressources, règles, scènes).
- **Variable…** : choisissez un type et une référence, ou saisissez l’identifiant, et naviguez avec ◀ ▶.
- **Double-clic** sur une carte : ouvre son Navigateur. Les boutons ◀ ▶ de la barre reprennent l’historique du navigateur.

Une variable string qui contient du **JSON** est présentée en JSON indenté : dans la vue Variable, dans l’éditeur et en infobulle sur la valeur.

Les **ressources enfants** (le plan de filtration, la planification de l’éclairage et les calendriers du chauffage d’un X-Pool, par exemple) sont affichées **dans la carte de leur parent**, en retrait, sur deux niveaux au plus ; elles restent aussi listées dans leur propre type.

Les cartes sont disposées en **grille** : plusieurs colonnes selon la largeur de l’écran, les ressources volumineuses comme l’IPX800 occupant toute la largeur. Une variable analogique brute (unité RAW) dont la valeur est un horodatage Unix, comme `[IPX]CLOCK`, s’affiche en **date et heure locale** ; la valeur brute est visible en infobulle.

### 9.3.1 Lire les pastilles d’interconnexion

Une variable est **interconnectée** si elle est reliée à un lien, si elle participe à un évènement ou à une action d’une règle, ou si elle est partagée entre plusieurs ressources (partage ou étiquette). Une ressource est interconnectée dès qu’elle contient une variable interconnectée. Le premier nombre d’une pastille est la **référence** de l’interconnexion.

| Pastille | Signification |
| --- | --- |
| `3 -` | Lien n°3 : branche source d’un lien simple, ou branche commune d’un lien à plusieurs sources ou destinations |
| `21 -6` | Branche commune d’un lien multiple : 6 sources ou destinations |
| `6 =` | Lien direct |
| `21 not` | Lien inversé |
| `6 Ø` | Branche du lien désactivée |
| `16 set` | Action setVal du lien (variables analogiques) |
| `69 -0` | Le connecteur n’a pas de source ou pas de destination : les variables de l’autre extrémité portent cette pastille |
| `3 evt2` | Règle n°3 : la variable est le 2e élément de la partie évènement (un éventuel not apparaît dans la carte de la règle) |
| `3 on1`, `3 off2`, `3 n/f3`, `3 sw4` | Règle n°3 : action on, off, on/off ou switch appliquée à la variable ; le chiffre est la position de l’action |
| `29 src1` | Règle n°29 : la variable analogique est la source d’une action setVal |
| `shr 1`, `*shr 1` | Partage n°1 ; avec `*`, la variable est affichée dans sa ressource propriétaire, sans `*` dans une ressource hôte |
| `tag 3`, `*tag 3` | Même principe pour une étiquette `$id$` utilisée dans un texte (formule, URL de push ou de mail) |
| `scn 4` | Scène n°4 (pastille rose) |

Les références de partage et d’étiquette sont propres au programme. L’identifiant d’un élément de l’IPX800V5 tient sur 3 octets : l’octet de poids fort donne son type (1 = variable io, 3 = variable ana8, 19 = compteur, 160 = connecteur, 162 = règle…), les deux autres sa référence dans ce type, ce qui permet d’atteindre une variable par type et référence dans le Sélecteur.

### 9.4 Le Navigateur amont/aval

Il répond à la question « d’où vient ce signal et où va-t-il ? ». Ouvrez-le par le lien « navigateur » d’une carte ou par double-clic.

- L’élément choisi est au centre ; ceux qui le **commandent** sont à gauche (amont), ceux qu’il **commande** à droite (aval), par colonnes de rang 1, 2, 3…
- Le panneau de focus indique le nombre d’éléments en amont, en aval et de boucles ; vous réglez le nombre d’éléments affichés de chaque côté (30 par défaut, 150 au plus).
- Les pastilles qui ne font pas partie de la chaîne sont **grisées**. Un **clic** sur une pastille surligne toutes les pastilles de la même interconnexion (barre ◀ ▶ pour les parcourir). Un **double-clic** sur une carte ou une pastille recentre la chaîne.
- Les **boucles** (un élément qui, de proche en proche, se commande lui-même) sont repérées par les marqueurs `<1=` (début), `=1>` (fin), `<=1=>` (boucle interne) et `=1=` (membre).
- Le point de départ peut être une ressource, une règle, une scène, un connecteur, un partage ou une étiquette.

### 9.5 Règles et erreurs

La page **Erreurs** regroupe les anomalies par type, avec un lien vers chaque élément. Le pavé **Rule** du Sélecteur montre chaque règle (activation, évènements, actions) avec le résultat du contrôle de syntaxe :

| Message | Signification |
| --- | --- |
| events list empty | La règle n’a aucun évènement |
| io/ana mixed | Mélange d’évènements io et analogiques |
| AND or OR missing | Deux conditions sans opérateur entre elles |
| ana operator missing | Comparaison analogique sans opérateur (>, <, ==…) |
| more than 3 items in ana events list | Plus de 3 éléments dans un évènement analogique |
| action missing | Une variable d’action sans type d’action (On, Off…) |
| incomplete configuration | Élément supprimé ou configuration incomplète |
| variable(s) missing | Un opérateur sans variable |

Autres erreurs courantes : *ghost variable* (une variable existe mais n’est rattachée à aucune ressource), *No assigned variable*, *Variable missing*, et les connecteurs *sans source* ou *sans destination*. Beaucoup sont sans conséquence (restes d’éléments supprimés), mais elles signalent les endroits à vérifier.

**Erreurs d’identification.** Elles signalent un élément ou un composant que le programme ne connaît pas, ou rangé selon une logique inconnue. Le contrôle compare la liste des variables avec le contenu des ressources : une variable qui n’appartient à aucune ressource est une *ghost variable* (variable orpheline) ; un composant absent de la table des consignes donne *Instruction missing* (par exemple une variable ajoutée à une sonde par une mise à jour du firmware) ; un élément dont l’API est inconnue donne *API missing*, par exemple pour l’**Ecodevice3** (voir 9.10). Ces erreurs se résolvent en principe par une mise à jour du programme ou par la suppression des éléments fautifs ; une ressource par défaut est créée pour que les variables restent visibles. Les erreurs de configuration (règles, connecteurs) sont plus graves : le compteur du menu devient rouge.

### 9.6 Valeurs en direct

En haut de page, le bouton **⟳** relit les valeurs et les états depuis l’IPX (lecture seule) ; la case **auto** le fait toutes les N secondes (5 s au minimum, mémorisé dans le navigateur). Les valeurs modifiées clignotent brièvement. Si des variables apparaissent ou disparaissent côté IPX, ou si un texte de paramétrage change, un bandeau vous propose de **télécharger la configuration à nouveau**. Ces boutons sont inactifs sans `IPX_ADDR` et `IPX_API_KEY`.

### 9.7 Gérer et comparer les configurations

La page **Configurations** liste les fichiers et permet de :

- **Charger**, **Renommer**, **Supprimer** : un fichier, ou plusieurs fichiers cochés à la fois avec « Supprimer la sélection » (la case d’en-tête sélectionne tout sauf la configuration chargée, qui ne peut pas être supprimée) ;
- **Copier** : crée une copie `copy_…` qu’aucun téléchargement n’écrasera ;
- **Anonymiser** un fichier existant : crée un fichier `xxx_…` ;
- **Envoyer** un fichier ou **sauvegarder la configuration courante** ;
- **Comparer** : cochez deux fichiers puis « Comparer ». Le rapport est classé par section (informations, variables, ressources, connecteurs, scènes, règles) et distingue les éléments présents d’un seul côté et les champs modifiés. Seule la **configuration** est comparée : les états, les valeurs de variables io et analogiques et les textes de sortie sont ignorés. Le rapport se télécharge en `.txt`.

### 9.8 Graphiques

1. Dans le Sélecteur ou le Navigateur, cliquez sur **+ graphe** à côté d’une variable io ou analogique. Elle prend la première voie libre : A1 à A8 (analogiques) ou D1 à D16 (booléennes).
2. Ouvrez la page **Graphique**, choisissez l’**intervalle** (1 s au minimum ; 10 s par défaut est un bon compromis pour ménager l’IPX) puis **Démarrer la capture**.
3. La capture est faite **par le service** : elle continue si vous fermez le navigateur. Elle s’arrête à 5000 relevés par courbe ou après trois échecs de lecture consécutifs. Une barre indique la durée maximale et la durée disponible.
4. Les courbes analogiques utilisent deux échelles **Y1** et **Y2** (automatiques ou manuelles) ; les voies booléennes sont tracées en bandes.
5. **Analyser** gèle l’affichage : un curseur marque la valeur de chaque courbe (un point et la valeur sur la courbe, l’état sur les bandes booléennes) ; le zoom est disponible au-delà de 200 relevés. **Afficher les données** donne un tableau, **Télécharger le CSV** exporte tout.
6. **Enregistrer sous** sauvegarde le graphique sous un nom proposé par défaut (nom du modèle ou « Graph », date, heures de début et de fin) ; **Enregistrer le modèle** mémorise seulement les voies pour recommencer une autre capture avec la même sélection.

Les fichiers sont des CSV au format de IpxBrowser, dans `data/graphs/`.

**Importer un CSV** (par exemple un graphique produit par IpxBrowser) l’ajoute à la liste : le fichier est validé avant d’être enregistré, en UTF-8 ou ANSI, avec virgules décimales et « Vrai »/« Faux ». Un fichier produit ailleurs peut aussi être simplement copié dans `data/graphs/`.

Format d’un fichier de graphique : une ligne d’en-tête (intervalle, nom du modèle, dates des relevés au format Excel), 8 lignes analogiques (unité, échelles Y1 et Y2, identifiant, nom, valeurs), puis 16 lignes booléennes (identifiant, nom, valeurs 0 ou 1), séparées par des points-virgules. Un modèle de capture a la même forme sans les valeurs. Un fichier produit ailleurs peut être copié dans `data/graphs/`.

### 9.9 Écrire une valeur sur l’IPX (option)

Cette fonction est la seule qui **modifie** quelque chose sur l’IPX. Elle est désactivée tant que `IPXBROWSER_ALLOW_WRITE=1` **et** `IPXBROWSER_ACCESS_KEY` ne sont pas tous deux définis.

**Première fois : testez sur une variable sans danger.** Dans l’interface GCE, créez une variable virtuelle (io, analogique, string) reliée à rien ; elle apparaîtra dans **Free**. Activez l’écriture, ouvrez cette variable dans le Sélecteur et cliquez sur **Modifier la valeur…** (ou sur le crayon ✎ d’une ligne de variable).

- Choisissez la valeur, puis **Prévisualiser** : la requête exacte est affichée. Un message **vert** indique une variable virtuelle non interconnectée (sans effet sur l’installation) ; un message **orange** signale que l’envoi peut agir sur l’installation (relais, volets…) et en donne les raisons.
- Cochez la case de confirmation puis **Envoyer à l’IPX**. Le service **relit** la variable pour vérifier que la valeur a bien été prise.
- Chaque envoi est consigné dans `data/writes.log`.

Limites : le nom, l’unité et le nombre de décimales d’une variable analogique ne sont pas modifiables ; une variable io n’est basculée que si sa valeur diffère de celle demandée. Les requêtes suivent le format de votre API Deck IPX800V5 mais n’ont pas pu être validées sur votre IPX par l’auteur : si l’IPX refuse (droits de la clé) ou ne change pas la valeur, l’interface l’indique.

### 9.10 Limites connues

- Les **écrans X-Display** ne sont pas affichés.
- Le **plugin Ecodevice3** (EcoDevices 3, nom défini dans l’IPX800V5) est pris en charge d’après un **relevé réel** de son API (`plugin/ecodevice3`, firmware 5.7.2), GCE n’ayant publié aucune documentation. Sa carte affiche Server, Port, Api key et Status, et ses 35 variables sont rattachées par leur nom de fonction, car l’API ne donne pas leurs identifiants. Le libellé des valeurs de Status est supposé identique à celui du plugin IPX800 v4. Une configuration téléchargée sans cette API reste lisible, sans paramètres ni état : téléchargez-la à nouveau. Server, Port et Api key sont masqués par l’anonymisation.
- Les valeurs ne sont à jour qu’après un téléchargement ou une actualisation.
- Le service est une adaptation de IpxBrowser 5.6.2 : avant toute redistribution publique, demandez l’accord de son auteur.

Comme IpxBrowser, le programme interprète l’IPX à l’aide de deux tables : celle des requêtes à envoyer et celle des consignes qui expliquent le contenu des réponses. Elles sont au format JSON dans `ipxbrowser_core/data/` (`requests.json`, `instructions.json`, `groups.json`, `mapping.json`). C’est là qu’un nouvel élément, comme l’Ecodevice3, est déclaré lorsque son API est connue.

### 9.11 Aide-mémoire

| Je veux… | Je fais… |
| --- | --- |
| Récupérer la configuration | Accueil → Télécharger depuis l’IPX |
| Voir tout ce qui est inutilisé | Sélecteur → pavé Free |
| Savoir ce qui commande un relais | Sélecteur → type IPX800 → lien « navigateur » de la ressource |
| Vérifier mes règles | Sélecteur → pavé Rule, ou page Erreurs |
| Suivre une grandeur dans le temps | « + graphe » puis page Graphique |
| Voir ce qui a changé entre deux dates | Configurations → cocher deux fichiers → Comparer |
| Partager une configuration | Configurations → Anonymiser (puis relire le fichier) |

Clés utilisables dans le Navigateur : ressource `<id>_<groupe>_<filtre>` (par exemple `9437184_4_1`), règle `<réf>_rl`, scène `<réf>_sc`, connecteur `<réf>_lk`, partage `<clé>_shr`, étiquette `<réf>_tag`.
