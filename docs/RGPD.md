# Workprint et la vie privée

> Ce document est une aide pratique, pas un avis juridique. En cas de doute, demandez à un DPO ou
> à un conseil.

## Le principe

Workprint tourne sur **un seul PC** et mesure le travail de **la personne qui l'utilise**. C'est
elle qui l'installe, choisit ce qui est noté et lance l'audit. Tout reste sur l'ordinateur : pas de
serveur, pas de compte, pas d'envoi sur internet. Le tableau de bord n'est joignable que depuis ce
PC (127.0.0.1, avec une clé locale tirée au hasard). Seule exception : pour nommer les sites, Workprint
demande leur nom au serveur DNS habituel du PC, comme le fait déjà le navigateur.

## Les trois niveaux

| Niveau | Ce qui est noté |
|---|---|
| **Essentiel** | logiciels utilisés et temps passé, passages d'un logiciel à l'autre, nombre de copier-coller, temps passé à taper (sans le texte), corrections juste après un collage |
| **Détaillé** (par défaut) | Essentiel, plus : titre des fenêtres et fichiers ouverts, sites visités, boutons cliqués |
| **Complet** | Détaillé, plus : texte copié, texte tapé, adresse des pages (sans ce qui suit le `?`, où se trouvent souvent des jetons), une capture de la seule fenêtre concernée quand un copier-coller entre les deux mêmes logiciels revient pour la 3e fois de la journée (au plus une toutes les 10 minutes pour ce copier-coller) |

Pour appliquer les exclusions de sites, l'adresse de la page est lue à tous les niveaux, mais
gardée en mémoire seulement : elle n'est écrite qu'au niveau Complet.

Le niveau se change à tout moment dans Paramètres. En baissant le niveau, on peut effacer ce qui
avait été noté en plus (titres, textes, adresses, captures). Le niveau est appliqué deux fois :
par la collecte, puis au moment d'écrire dans la base.

## Ce qui n'est jamais noté, à aucun niveau

- ce qui est tapé dans un **champ de mot de passe**. Le texte n'est gardé que dans un champ de
  saisie reconnu comme tel par UI Automation, vérifié à chaque touche ; si le champ ne peut pas être
  vérifié, ou s'il a changé entre la frappe et la vérification, le texte n'est pas gardé. Jamais de
  texte non plus dans une console ou un terminal, un bureau à distance ou une machine virtuelle, ni
  une application Java ;
- la **navigation privée** (Edge InPrivate, Chrome, Brave et Firefox en navigation privée) ; si
  Workprint ne peut pas savoir si une fenêtre Chrome ou Edge est privée, il ne note rien ;
- les **logiciels et sites exclus** dans Paramètres, et les gestionnaires de mots de passe (logiciels,
  extensions de navigateur et coffres en ligne) ;
- le texte copié depuis un logiciel qui le marque comme privé (les gestionnaires de mots de passe
  le font). Une copie est rattachée à la fenêtre d'où elle vient, pas à celle au premier plan, et
  n'est pas gardée si cette fenêtre est privée ou exclue ;
- le nom d'un bouton cliqué dans une fenêtre privée ou exclue, ou qui ressemble à un nom de fichier ;
- le tableau de bord de Workprint lui-même.

Les **IBAN**, **numéros de carte** et **numéros de sécurité sociale** sont remplacés par `[IBAN]`,
`[CARTE]` et `[N° SÉCU]` avant d'être écrits. Seuls les numéros dont la clé de contrôle est
valide sont masqués, pour ne pas toucher aux numéros de facture ou de commande. Les chiffres peuvent
être séparés par des espaces, des points, des tirets ou des tabulations, et l'IBAN écrit en
minuscules ou collé à un mot. Dans une ligne de tableau, chaque cellule est examinée à part. La date
d'expiration et le code qui suivent une carte sont masqués avec elle. Un n° de sécurité sociale
saisi sans sa clé est aussi masqué.

Limite : une **capture d'écran** (niveau Complet) montre la fenêtre telle qu'elle est ; un IBAN ou un
nom affiché n'y est pas masqué.

**Icônes des sites.** Pour afficher l'icône d'un site déjà noté (Gmail, un portail…), le tableau de
bord la lit dans le cache d'icônes que le navigateur garde sur le PC (Chrome, Edge, Brave, Vivaldi,
Firefox), en lecture seule. Il n'y lit que les sites que Workprint a déjà notés, jamais
l'historique ni autre chose. Rien n'est téléchargé et l'icône n'est pas écrite dans la base : elle
est gardée en mémoire tant que le tableau de bord tourne. Au niveau Essentiel, sans sites, et pour
un site exclu, il n'y a pas d'icône.

## Les noms à masquer

Les titres de fenêtres et les noms de fichiers contiennent souvent des noms de clients ou de patients. On
peut donner à Workprint une liste de noms à masquer, sur l'écran de démarrage ou dans Paramètres, en la
collant ou en ouvrant un fichier texte ou CSV. Chaque nom est remplacé par `[CLIENT]` avant d'être écrit,
à tous les niveaux : titres, texte copié et tapé, boutons cliqués, adresses. Dans un nom de site, la marque
est `client-masque`.

**Un nom qui n'est pas dans la liste n'est pas masqué.**

- « Marie Dupont » masque aussi « Dupont, Marie », « DUPONT_Marie.pdf », « marie.dupont@… » et « Marie%20Dupont »
  dans une adresse copiée, avec ou sans accents ni majuscules. « Martin » ne touche pas à « Martinique ».
- L'initiale et la forme juridique sont facultatives : « Marie Dupont » masque aussi « Marie A. Dupont », et
  « SARL Nordet » ou « Nordet S.E.N.C.R.L. » masquent aussi « Nordet ». Exception : « SA » est aussi un nom de
  famille, « Nordet SA » ne masque donc pas « Nordet ». « Bois & Fils » masque aussi « Bois et Fils ».
- Si la liste contient « Marie A. Dupont » ou « Dupont, Marie A », « Marie Dupont » est masqué aussi. Les lettres
  d'une entreprise ne s'enlèvent pas : « Gestion R & L inc. » ne masque pas « gestion et », et « Plan B Conseil »
  ne masque pas « plan conseil ». Un nom avec « & », « et » ou une forme juridique est lu comme une entreprise.
- « Marie Dupont » ou « M. Dupont » ne masquent pas « Dupont » tout seul : il faut l'ajouter à part.
- Ne sont pas reconnus : un nom abrégé (« M. Dup. »), mal orthographié, collé à d'autres mots sans changement de
  casse (`cabinetdupont.fr`, `FACTUREDUPONT.pdf`), ou corrigé pendant la frappe à la souris, avec les flèches ou
  après une pause. Les captures d'écran et le nom des logiciels ne sont pas masqués non plus.
- Un nom de domaine accentué est lu aussi sous sa forme codée : « Côté » masque `xn--ct-cja6b.ca`. Un mot codé qui
  contient un nom est masqué en entier.
- Un nom tapé en plusieurs fois (une pause, un clic) est masqué quand la suite arrive : jusque-là, son début est
  noté tel quel. Si « Dupont » est aussi seul dans la liste, il est masqué tout de suite, et « Marie » tapé ensuite
  reste en clair.
- Un tableau doit garder sa ligne de titres (« Nom », « Prénom », « Client »…) : Workprint dit quelles colonnes il a
  laissées de côté. Sans titres, il demande si les deux colonnes sont un nom et un prénom, et refuse une liste de
  trois colonnes ou plus.
- Un nom de moins de trois lettres, un mot courant ou un nom présent dans plus d'un titre sur quatre (à partir de
  40 titres notés) masquerait trop de choses : il est mis de côté et n'est masqué qu'après confirmation.
- **Ce qui a déjà été noté est masqué aussi**, dès l'ajout du nom et pour de bon : la base est réécrite. Retirer
  un nom de la liste ne le fait pas réapparaître. Si la base ne peut pas être réécrite (disque plein), les noms sont
  masqués, mais un morceau de l'ancien texte peut rester dans le fichier : Workprint le dit, et réessaie au prochain
  changement de la liste ou au prochain lancement.
- Un long texte est coupé quand il est noté, parfois au milieu d'un nom. Ce début de nom est masqué aussi quand on
  ajoute le nom à la liste. « […] » montre alors où le texte a été coupé.
- Un site dont le titre ou l'adresse contient un nom masqué ne peut plus être exclu : il faut l'exclure avant
  d'ajouter le nom. L'exclusion garde alors ce nom en clair, dans la base et dans Paramètres : c'est lui qui
  permet de reconnaître le site. Exclure un site n'efface pas ce qui y a été noté sous un nom
  masqué : `dupont.ca` et `tremblay.ca` sont devenus la même adresse, et Workprint ne sait plus laquelle effacer.

La liste est elle-même sensible. Elle est gardée avec les relevés, dans la base locale
(`%LOCALAPPDATA%\Workprint\workprint.sqlite`). Cette base n'est pas chiffrée : un programme lancé avec le
même compte Windows peut la lire, comme les relevés. La liste n'est ni exportée, ni écrite dans le journal, ni
incluse dans une page ou un rapport. Le tableau de bord ne la montre que sur demande (« Voir la liste »), avec la
clé locale. « Tout effacer maintenant » et « Effacer à la fin » la suppriment avec le reste ; un changement
de niveau la garde. Le fichier d'origine n'est ni copié ni supprimé par Workprint.

## Durée et effacement

- L'audit commence au clic sur « Lancer l'audit » : ce jour-là est le Jour 1, même un week-end ou le
  soir. Il dure 5 ou 10 jours, 1 ou 6 mois ; après le Jour 1, les week-ends et jours fériés ne
  comptent pas. Puis la collecte s'arrête seule, à minuit après le dernier jour. Les jours de
  l'audit, la collecte tourne sur 24 h. Rien n'est écrit avant le clic, pendant une pause, après la
  fin ou après un arrêt, même ce que Workprint avait encore en mémoire.
- La pause se prend depuis l'icône ou Paramètres : 15 minutes (Paramètres), 1 heure, jusqu'à demain
  (reprise à minuit, au prochain jour de l'audit) ou jusqu'à ce que tu cliques sur « Reprendre ».
- On exclut un logiciel ou un site en le cochant parmi ceux déjà vus sur le PC (un nom jamais vu
  n'exclurait rien). Exclure un logiciel ou un site efface aussi ce qui y avait déjà été noté : temps, frappe, copies,
  collages, clics, captures. Pour un site, Workprint retrouve les moments passés dessus par le titre
  des fenêtres, l'adresse ou les connexions notées ; au niveau Essentiel, sans titres ni sites, ou si le nom
  du site est masqué, ce qui a été fait sur ce site avant l'exclusion ne peut pas être retrouvé.
- « Effacer à la fin », activé par défaut, supprime tous les relevés 30 jours après la fin (au
  prochain lancement de Workprint si le PC était éteint ce jour-là).
- « Tout effacer maintenant », dans Paramètres, supprime tout tout de suite, y compris la liste des noms à masquer. L'effacement est
  définitif : la base est réécrite et son journal vidé, les captures et le journal de Workprint
  supprimés, et ce que Workprint avait encore en mémoire est jeté. Les captures sont supprimées
  comme des fichiers ordinaires : un outil de récupération de disque pourrait encore les retrouver.
- L'export (CSV ou JSON, page Données) contient les relevés notés : fenêtres, copies, collages,
  frappe, clics et sites. Il ne contient ni les captures ni les périodes d'inactivité.
- Désinstaller : `.\deploy\try-on-this-pc.ps1 -Uninstall -PurgeData`.

## Si le PC n'est pas le tien

Workprint est fait pour mesurer **son propre travail**. Si un employeur souhaite l'utiliser sur
le poste d'un salarié, c'est un traitement de données personnelles encadré par le RGPD et le Code
du travail :

- le salarié doit être informé **avant** (art. 13 RGPD, L1222-4 C. trav.) et c'est lui qui
  remplit l'écran de démarrage ; l'icône reste visible ;
- dans les entreprises de 50 salariés et plus, le CSE doit être informé et consulté (L2312-38) ;
- le traitement va au registre (art. 30) ; une analyse d'impact (AIPD, art. 35) est recommandée ;
- les résultats ne doivent pas servir à évaluer ou sanctionner la personne ;
- le niveau **Complet n'est pas adapté** à ce cas : la CNIL considère l'enregistrement des frappes
  et les captures d'écran régulières comme disproportionnés pour surveiller un salarié. S'en tenir
  à Essentiel ou Détaillé.
