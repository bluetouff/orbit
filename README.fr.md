# Orbit2

Favoris et carte de marché crypto, par l0g Lab. Logiciel sous [licence MIT](LICENSE).

[English](README.md) · [Application](https://orbit.l0g.fr/) · [Guide utilisateur FR](https://orbit.l0g.fr/docs/) · [User guide EN](https://orbit.l0g.fr/docs/en/)

## Utilisation

Sur l’[accueil](https://orbit.l0g.fr/?view=home), Orbit Pulse répartit le marché selon sa variation sur 24 h en dollars et face au bitcoin. Choisissez un groupe, puis un actif pour comparer les deux courbes et relire les relevés horaires. La [FAQ](https://orbit.l0g.fr/?view=faq) propose une recherche et un index thématique. Le bouton Analyses regroupe sept outils, dont Orbit Spreads pour comparer les places de marché. Dans la [vue Bulles](https://orbit.l0g.fr/?view=bubbles), le bitcoin sépare les deux groupes et affiche sa variation en USD. Sa position s’adapte à la place nécessaire de chaque côté. En Replay, sa variation provient du relevé archivé.

- Jusqu’à 50 favoris crypto, conservés sur votre appareil.
- Vue Crypto (jusqu’à 100 actifs), catalogue consultable par nom ou symbole.
- Pour les cryptos : variations sur 1H, 24H, 7D et 30D ; taille des tuiles selon la performance, la capitalisation ou le volume.
- Fiches de marché, dates des sources et états explicites lorsque les données sont anciennes ou indisponibles.
- Interface FR/EN, navigation au clavier, import et export JSON locaux.
- La vue Bulles sépare les actifs selon leur performance face au BTC. Un clic isole les hausses moins fortes ou les baisses plus modérées que celles du bitcoin. Sur 24 h, le Radar distingue les rebonds confirmés et les faux départs. Le lien `?view=bubbles` ouvre le marché directement.
- Le mode Signaux met en avant les convergences et les divergences. Le Replay reprend le top 100 de chaque relevé sur les 24 dernières heures UTC terminées, avec les variations sur 24 h en USD. Les heures manquantes restent vides.
- Vue liste avec recherche, tri et chiffres lisibles sur mobile ; symboles dans les tuiles assez grandes.
- Référence statistique filtrée optionnelle, exclusions partielles sourcées et datées, comparaison des nombres de signaux.
- Performance en USD ou face au BTC sur la carte, les bulles et la liste. Les compteurs excluent le BTC et exigent des cotations synchronisées.
- Rotations sur deux périodes successives de six jours et 24 heures. Zone neutre de ±0,5 % et quatre configurations prix et activité sur 24 h.
- Classement du ratio volume sur capitalisation sur 90 jours, volatilité quotidienne sur 7 et 30 jours et détection des sorties de faible volatilité.
- Les favoris montrent la variation, le recul depuis le plus haut et l’amplitude sur 24 h dès que les cours sont disponibles. Sur 30 ou 90 jours, le risque comprend bêta, corrélation au BTC, repli maximal et résistance les jours de baisse. Le navigateur sélectionne les paires de favoris.
- Bilan des nouveaux signaux à 24 heures et sept jours sur 30 jours glissants. Chaque échéance distingue les variations provisoires, les résultats mesurés et les mesures manquées.

Le collecteur constitue les séries au fil des observations, sans appel supplémentaire à CoinGecko. Une journée manquante interrompt le calcul. La base SQLite privée reste hors de la racine publique. Le flux contient les indicateurs calculés, les bilans agrégés et jusqu’à trois exemples récents par catégorie et par échéance. Les prix de départ restent sur le serveur. La méthode figure dans le [guide](web/docs/index.html).

Orbit ne passe aucun ordre et ne connecte aucun portefeuille.

## Orbit Radar

Le [radar](https://orbit.l0g.fr/#radar) indique le régime de marché, les retournements face au BTC et les faux départs. La vue [Secteurs](https://orbit.l0g.fr/#sectors) compare sept paniers distincts. La [méthode](web/docs/index.html#radar) précise leurs 48 membres et les seuils de couverture. La [comparaison des favoris](https://orbit.l0g.fr/#changes) utilise un seul relevé sur l’appareil, sous `orbit.visit.v1`. Vous pouvez l’effacer et la désactiver.

Le [replay](https://orbit.l0g.fr/#replay) reprend les signaux réellement enregistrés sur les 24 dernières heures terminées et jusqu’à 30 journées archivées. Le [rapport du jour](https://orbit.l0g.fr/#report) reste provisoire jusqu’à la clôture UTC. Le rapport daté se partage via `#report/AAAA-MM-JJ` et se télécharge en Markdown. Le bloc `indicators.research.radar` du flux public alimente ces vues sans nouvel appel aux fournisseurs.

## Observatoire des signaux

Le [briefing](https://orbit.l0g.fr/#briefing) présente jusqu’à quatre informations, dont les changements depuis votre dernière visite. Les alertes locales sont facultatives. La désactivation de la comparaison efface aussi les réglages `orbit.alerts.v1`. Elles fonctionnent uniquement quand Orbit est ouvert.

La [diffusion](https://orbit.l0g.fr/#breadth) compare la part des actifs devant le BTC avec ou sans les stablecoins et actifs tokenisés identifiés. Le radar distingue un effet de fenêtre, un rebond confirmé et un essoufflement. Les secteurs détaillent la participation et la concentration. Chaque fiche recherche des périodes comparables pour le même actif.

La [fragilité](https://orbit.l0g.fr/#fragility) détaille cinq critères et suit les périodes avec et sans alerte. La [fiabilité](https://orbit.l0g.fr/#reliability) compare les signaux au BTC et aux actifs de capitalisation proche, par régime et échéance. Le bloc `indicators.research.observatory` conserve sa propre date de départ. La [méthode](web/docs/index.html#observatory) sépare les relevés historiques des résultats prospectifs. Il faut dix périodes mesurées et 80 % de couverture pour publier des statistiques.

## Orbit Research

La vue [Rotations et recherche](https://orbit.l0g.fr/#research) permet de situer une rotation dans sa phase, de suivre les premiers rebonds après une faiblesse collective et de retrouver les résultats à 1 h, 24 h, 7 jours et 30 jours. Le [guide](web/docs/index.html#research) détaille les comparables, les seuils de publication et les limites. Chaque indice [l0g](https://l0g.fr/api/v1/risk.json) est daté et traité séparément. Les données de secours restent identifiables.

Le bloc `indicators.research` du [JSON commun](https://orbit.l0g.fr/data.json) fournit l’API v1. Chaque journée UTC clôturée possède une empreinte et un lien de la forme `#research/AAAA-MM-JJ` pendant les 90 journées disponibles les plus récentes. Le serveur MCP local en lecture seule se lance avec `python3 scripts/orbit_mcp.py`. Les [outils et leurs arguments](README.md#orbit-research-api) ne donnent aucun accès à la base privée.

## Architecture et confidentialité

Un collecteur Python, limité à la bibliothèque standard, récupère les données côté serveur. Un timer systemd déclenche les collectes ; Apache sert un instantané JSON commun et des logos locaux. Les visiteurs ne multiplient pas les appels aux fournisseurs.

Le navigateur contacte uniquement la même origine. Aucune clé API, police distante, publicité ou bibliothèque tierce n’est nécessaire côté client. Favoris, réglages et langue restent dans le stockage local du navigateur. Les journaux techniques du serveur sont décrits dans les [mentions de confidentialité](https://orbit.l0g.fr/legal/).

Le profil Demo collecte jusqu’à 250 cryptos toutes les 5 minutes et le contexte global CoinGecko toutes les heures. Les séries macroéconomiques FRED et les indices l0g conservent leurs propres dates. Un échec ne produit jamais de prix de remplacement.

## Sentiment de marché

La vue **Sentiment** affiche l’[indice de peur et d’avidité d’Alternative.me](https://alternative.me/crypto/fear-and-greed-index/) pour Bitcoin et ses écarts en points sur 7 et 30 jours. Chaque écart exige le relevé de la date UTC correspondante. Les [votes CoinGecko](https://docs.coingecko.com/demo/reference/coins-id) concernent BTC, ETH, SOL, LINK et TAO. L’heure affichée est celle du relevé. Le nombre de votants reste inconnu. Ces deux sources restent indépendantes du calcul des signaux de marché.

L’[attention sur Bluesky](RUNBOOK.md#hourly-bluesky-attention) suit dix actifs. Les pointillés bleus dans Bulles sur 24 h indiquent les signaux qualifiés après 24 heures de référence et une heure d’observation. Research mesure les nouveaux épisodes à +1 h, +24 h et +7 j. La tonalité reste privée. Le pilote initial de 14 jours reste indépendant.

## Aperçu local

Sans identifiants fournisseur, en réutilisant l’instantané public existant :

```bash
python3 scripts/preview.py --port 8767
```

Ouvrir <http://127.0.0.1:8767/web/>. Le serveur écoute uniquement sur la boucle locale et n’expose pas les fichiers du dépôt. Pour utiliser un instantané réel déjà généré :

```bash
python3 scripts/preview.py --port 8767 --snapshot /chemin/orbit.json --logos /chemin/logos
```

Les dates d’origine sont préservées. Un fichier ancien reste signalé comme ancien.

## Vérification

```bash
node --check web/core.js
node --check web/insights.js
node --check web/radar.js
node --check web/observatory.js
node --check web/bubbles.js
node --check web/app.js
node --check web/i18n.js
node --test tests/*.test.cjs
python3 -m unittest discover -s tests -p 'test_*.py'
npm ci --ignore-scripts
npx --no-install playwright install chromium
npm run test:browser
```

Les suites navigateur utilisent une installation existante de Playwright : `tests/browser.cjs`, `tests/experience-browser.cjs`, `tests/crypto-only-browser.cjs`, `tests/docs-browser.cjs` et `tests/outage-browser.cjs`. Démarrer l’aperçu auparavant. La suite crypto vérifie aussi l’exclusion des anciens tokens. Les données synthétiques sont réservées aux tests isolés des erreurs et des protections.

Avant publication, appliquer les contrôles de [SECURITY.md](SECURITY.md), dont le scan de secrets du répertoire de travail et de l’historique Git complet.

## Déploiement et documentation

Le [RUNBOOK.md](RUNBOOK.md) détaille l’installation et les mises à jour. `scripts/deploy_release.py` coordonne le collecteur et les quatre pages publiques : application, mentions légales, guide FR et guide EN. Il vérifie le serveur, sauvegarde les fichiers, valide une nouvelle collecte réelle, publie les assets immuables et fournit une commande de retour arrière. L’administrateur effectue l’activation privilégiée.

Ne jamais copier les données d’aperçu, les logos générés ou les identifiants dans un commit ou une archive publique. Le fichier `env.example` décrit les paramètres ; les secrets restent dans l’environnement du serveur. Une publication Git ne suffit pas : le SHA et les données effectivement servis doivent être vérifiés après activation.

Les guides utilisateur sont dans `web/docs/index.html` et `web/docs/en/index.html`. Ils fonctionnent sans JavaScript et sont versionnés avec l’application. Le README anglais décrit plus précisément le contrat des données, les formules et les limites des signaux.

En cas de réponse HTTP 429 de CoinGecko, le collecteur diffère tous les appels
à ce fournisseur et respecte `Retry-After`. La temporisation persiste entre
les passages du timer ; les prix et leurs dates de collecte réussie restent
inchangés. Un nouvel instantané peut publier l’échec et actualiser les autres
sources. Les appels CoinGecko sont espacés d’au moins deux secondes ; les pages
crypto sont mises en cache 5 minutes avec le profil Demo, 60 secondes avec les anciens réglages sans profil.
Un échec de page conserve l’univers crypto précédent au complet. Le fichier
privé de temporisation ne contient qu’une date de reprise et un compteur, hors du webroot et
ignorés par Git. Le [runbook](RUNBOOK.md#coingecko-http-429-recovery) précise les
attentes bornées du déploiement et la reprise après restauration.

Les pages crypto sont publiées atomiquement dès leur collecte complète, avant les requêtes de sentiment, les séries macroéconomiques et les logos. Une seconde publication complète le contexte sans changer les dates des prix ni de la collecte crypto.

Le déploiement arrête et désactive l’ancien timer Kraken, puis retire son service et son collecteur. Le timer et le fichier de secrets sont conservés. Le profil Demo règle séparément la cadence et la taille de l’univers. Les anciens tokens sont exclus des données publiées et du navigateur, y compris à partir d’un cache. Les caches privés devenus inutiles restent hors de la racine web et ne sont plus lus. Le retour arrière restaure les fichiers et l’état précédent des unités. Après activation, `python3 scripts/verify_collection.py --radar --sentiment` vérifie deux renouvellements crypto et l’absence de tokens, en lisant seulement le site public.

Lorsqu’un flux de marché est indisponible ou périmé, les prix et performances ne
sont plus présentés comme actuels : les tuiles deviennent neutres et les valeurs
sont indisponibles. Le panneau des sources affiche le code HTTP connu. Après un
refus 401/403, le flux concerné attend au moins 15 minutes avant une nouvelle
tentative, davantage si le fournisseur le demande. Les dates d’origine et la
cadence des collectes réussies sont conservées.

Le profil gratuit s’active avec `--demo-250` lors du déploiement décrit dans le
[runbook](RUNBOOK.md#free-demo-profile-and-outage-recovery). Il utilise la clé
Demo existante sans la recopier. Le fichier `/opt/orbit/collection.profile` ne
contient que le nom du profil ; il est inclus dans le retour arrière.

Avec cinq relevés de votes quotidiens, le rythme nominal représente 9 827 appels sur 31 jours, avant les appels
manuels ou supplémentaires, pour un [quota Demo de 10 000 appels mensuels](https://www.coingecko.com/en/api/pricing).
Les votes sont suspendus si le budget restant ne couvre plus les collectes de marché prévues et une réserve de 96 appels.
Un compteur privé réserve chaque appel avant son envoi, échecs compris, et
bloque les appels au plafond jusqu’au mois UTC suivant. Il ne connaît que les
appels de cette installation depuis son activation, pas ceux d’autres applications
ni la consommation antérieure de la clé. Un compteur corrompu bloque la collecte.

Le profil exige une collecte réussie de moins de 7 minutes, ce qui laisse
2 minutes de tolérance au-delà de l’intervalle prévu de 5 minutes. Chaque prix
doit être daté de moins de 10 minutes ; sinon il reste indisponible, sans
couleur de performance ni signal. L’ancien profil conserve son seuil de
3 minutes. Le déploiement exige au moins 90 % de prix récents, Bitcoin compris,
et au moins 20 actifs. Les favoris hors du nouvel univers restent enregistrés
et sont signalés comme indisponibles.

La suite `npm run test:browser`, exécutée en CI, couvre FR/EN, quatre largeurs
d’écran, recherche et tri, références statistiques, navigation clavier,
import/export, persistance et reprise après panne. Ses données synthétiques
restent isolées dans le processus de test et ne sont jamais publiées. Playwright
est uniquement une dépendance de développement verrouillée.

Le collecteur contrôle la couverture avant chaque publication. Un recul de plus
de 10 % du nombre d’actifs, un univers trop petit ou une couverture Demo
insuffisante conserve le dernier univers et signale un échec. Le rapport de santé
privé et les alertes de quota dans le journal sont décrits dans le
[runbook](RUNBOOK.md#runtime-health-coverage-and-budget-alerts).
