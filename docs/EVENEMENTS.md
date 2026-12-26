# Le fichier des événements bruts

Page Données, lien « les événements bruts ». Les exports CSV et JSON sont faits pour être lus : heures
arrondies, libellés en français, colonnes réunies. Ce fichier est fait pour un outil d'analyse : chaque
relevé y est seul, avec son heure exacte et un type qui ne change pas.

Avant d'enregistrer, la page montre tous les textes du fichier, ses premières lignes et, si tu veux, le
fichier entier. Tu décoches les jours et les logiciels à en retirer. Workprint n'envoie le fichier nulle part.

Le fichier ne contient que ce qui était dans la base à l'ouverture de la page. Les dernières minutes peuvent
y manquer : certains relevés sont écrits un peu après. Si le niveau ou les exclusions ont changé depuis, la
page se montre de nouveau avant d'enregistrer. S'ils changent pendant l'enregistrement, ou si tu effaces
tout, le fichier s'arrête là et se termine par « Fichier incomplet » : un outil ne peut plus le lire.

Tes choix ne passent pas dans l'adresse de la page, que le navigateur garde dans son historique : elle ne
porte qu'un code tiré au hasard.

## Forme

Un fichier `workprint-2026-06.recording.json`, en UTF-8 : un objet JSON, avec un événement par ligne, dans
l'ordre du temps. Le schéma complet est dans [recording-v1.schema.json](recording-v1.schema.json).

```json
{"format": "taskmining.recording", "format_version": 1, "id": "r-3826b0d6", "person": "p-1cf42195", "recorder": {"name": "Workprint", "version": "2.0.0"}, "level": "detailed", "time_zone": "UTC+02:00", "start": 1780264800.0, "end": 1780351200.0, "masked": ["iban", "card", "fr_nir", "email", "long_number", "path"], "excluded": {"apps": 1, "sites": 0}, "events": [
{"id": "e1", "type": "focus", "start": 1780293600.0, "end": 1780293642.5, "app": "excel.exe", "app_name": "Microsoft Excel", "title": "Commandes.xlsx - Excel", "doc_ext": "xlsx"},
{"id": "e2", "type": "copy", "start": 1780293630.25, "app": "excel.exe"}
]}
```

| En-tête | Sens |
|---|---|
| `id`, `person` | étiquettes tirées au hasard à chaque enregistrement, sans lien avec un nom |
| `level` | niveau actuel : `essential`, `detailed` ou `complete` |
| `time_zone` | décalage de ce PC avec l'heure UTC ; si l'heure a changé pendant l'audit, le lieu réglé dans Windows (`Europe/Paris`) |
| `start`, `end` | période couverte, en secondes depuis le 1er janvier 1970 (UTC) |
| `masked` | ce qui est remplacé dans les textes : IBAN, cartes, n° de sécurité sociale, adresses e-mail, numéros de 9 chiffres ou plus, dossiers |
| `excluded` | combien de logiciels ont été décochés sur la page ou exclus dans Paramètres, et combien de sites exclus ; jamais lesquels |

## Événements

`start` est toujours là. `end` l'est pour ce qui dure. Un champ absent veut dire « pas connu ».

| `type` | Champs | Niveau |
|---|---|---|
| `focus` : fenêtre au premier plan | `end`, `app`, `app_name` ; `title`, `doc_ext` dès Détaillé ; `url` au niveau Complet | tous |
| `copy`, `paste` | `app` ; `control` dès Détaillé | tous |
| `typing` : saisie au clavier | `end`, `app`, `keys`, `deletes` (nombres de touches) ; `control` dès Détaillé | tous |
| `idle` : ni clavier ni souris | `end` | tous |
| `session` | `kind` : `start`, `stop`, `lock` ou `unlock` | tous |
| `click` | `app`, `control` | dès Détaillé |
| `site` : site contacté par un logiciel | `end`, `app`, `host`, `source` (`connection`) | dès Détaillé |

`control` décrit un bouton ou un champ : `type` (nom Windows UI Automation, `button`, `edit`…), et s'ils sont
connus `name`, `automation_id` et `parent`. Pour les copies, les collages et la saisie, il n'est écrit que si
la base le contient.

## Ce qui n'y est jamais

- Le texte copié ou tapé et les captures, même au niveau Complet.
- Ce que le niveau **actuel** ne permet pas, même si la base en garde d'un niveau plus élevé.
- Ce qui est exclu dans Paramètres, même si on ne l'a pas effacé. Un site se reconnaît au titre de la fenêtre,
  à l'adresse ou aux connexions notées, et ce que le même logiciel faisait à ce moment-là est retiré aussi,
  comme quand on l'efface ; au niveau Essentiel, rien de tout cela n'est noté.
- Dans une adresse de page : l'identifiant, ce qui suit `?`, `;` ou `#`, et chaque morceau qui ressemble à un
  code ou contient autre chose que des lettres sans accent, des chiffres et `. _ ~ -`. Il est écrit `[CODE]`.
- Dans `host` et `url` : le nom d'un ordinateur du réseau local. Il se reconnaît s'il n'a pas de point, s'il
  finit par `.local`, `.lan`… ou si une connexion notée montre qu'il est sur ce réseau.
- La fin d'un titre ou d'une adresse que la base a dû couper (300 et 500 caractères), et le nom d'un bouton
  coupé (80) : le début d'une adresse e-mail ou d'un numéro ne se reconnaît plus.

## Limites

- Un titre de fenêtre peut contenir le nom d'un client ou d'une personne : Workprint ne sait pas le
  reconnaître. Relis les textes sur la page, et retire le logiciel concerné si besoin.
- Même sans nom, des horaires et des habitudes de travail peuvent suffire à reconnaître quelqu'un.
- Les pauses de Workprint ne sont pas signalées : elles apparaissent comme des moments sans relevé.
- Si le niveau a changé pendant l'audit, seul le niveau actuel est indiqué.
