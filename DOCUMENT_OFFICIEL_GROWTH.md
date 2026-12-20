# Document Officiel de Growth

> Document de référence vivant du système comptable et vocal **Growth (SYSCOHADA / SMT)** — mis à jour au fur et à mesure de l'avancement des piliers.

---

## 1. Pilier Encaissements & Ventes (Verrouillé ✅)

- **Compréhension vocale directe (Live / Orus)** : le commerçant dicte naturellement sa vente (*article, quantité/unité, montant, mode de paiement*).
- **Impact automatique** :
  - **Journal (`701` · Entrée)** : enregistrement de la vente au montant brut payé par le client.
  - **Stock** : vérification du stock disponible et mise à jour automatique des quantités.
  - **Trésorerie (Caisse principale Growth)** : augmentation du solde du canal concerné (`Espèces`, `Wave Business`, `OM Business` — pas de Wave perso ni Orange perso en caisse principale).
  - **Autres moyens de paiement & Soldes initiaux (`configurer_canal_ou_solde_direct`)** : si le commerçant reçoit ou paie via un autre moyen (ex. *Mixx by Yas*, *Free Money*, *Djamo*, *Banque*, *Chèque*), Growth crée automatiquement un espace dédié dans **États > Trésorerie** et permet aussi d'enregistrer le solde déjà présent dans n'importe quel compte (*« j'avais X F dans tel compte »*).
  - **Point Flash & Reçu** : affichage de la confirmation avec possibilité de générer/envoyer le reçu client ou d'annuler en direct (`5 s`).

---

## 2. Frais Marchands Wave Business & Orange Money Business (`631`)

- **Paramétrage initial (Paramètres)** :
  - Le commerçant indique s'il possède un compte **Marchand / Business** (Oui / Non) et renseigne son taux de commission (ex. `1 %` Wave Business, `1 %` à `1,5 %` Orange Money Business).
- **Règle selon le canal utilisé** :
  - **`Wave` / `Orange Money` (compte perso simple)** : **0 F de frais** prélevés à l'encaissement.
  - **`Wave Business` / `Orange Money Business`** (si activé dans Paramètres) :
    - Orus annonce le **brut**, les **frais déduits** et le **net encaissé** (*ex. : 10 000 F brut, 100 F de frais, 9 900 F nets*).
    - Dans le **Journal**, **2 écritures distinctes** sont enregistrées :
      1. La vente (`701` · Entrée) pour le montant brut.
      2. La commission (`631` · Sortie) pour les frais prélevés par l'opérateur.

---

## 3. Virements Internes & Retraits Espèces (`585` + `631`)

Pour que les soldes réels de chaque canal (`Wave`, `Wave Business`, `Orange Money`, `OM Business`, `Banque`, `Espèces`) restent toujours exacts :
- **Virement interne (`585`)** : ex. transfert de `Wave Business` / `OM Business` vers `Banque` (avec frais éventuels en `631`).
- **Retrait d'espèces (`585`)** : retrait depuis `Wave` ou `Orange Money` vers la `Caisse Espèces` (avec frais d'agent éventuels en `631`).
- **Aide-mémoire dans l'interface Live** : la barre *« À ne pas oublier de préciser »* rappelle ces opérations (*Charges, Virements internes, Retrait espèces, Mode de paiement, Pièce justificative*).

---

## 4. Pilier Charges d'Exploitation (Dépenses SMT)

- **Informations recueillies** :
  - **Nature de la dépense** (dictionnaire SMT des charges d'exploitation : transport/livraison `612`, eau/électricité/carburant `605`, loyer `622`, entretien `624`, télécom/internet `628`, frais bancaires/Wave/OM `631`, salaires `661`, etc.).
  - **Montant en FCFA**.
  - **Mode de paiement** (`Espèces`, `Wave`, `Wave Business`, `Orange Money`, `OM Business`, `Banque`, ou `Caisse extérieure`).
  - **Origine des fonds** :
    - **Trésorerie Growth (`true`)** : vérifie le solde du canal choisi et soustrait la dépense de la trésorerie Growth.
    - **Caisse extérieure (`false` / `CAISSE_EXTERIEURE`)** : enregistre dans le Journal avec la mention *Paiement fait par caisse extérieure*, **sans** soustraire de la trésorerie Growth.
- **Pièces justificatives & Anti-fraude Vision** :
  - Envoi direct par photo/fichier via le bouton **Trombone** (mobile & ordinateur) ou plus tard via une **notification de rappel** cliquable.
  - Analyse automatique (date du jour, cohérence montant/nature) et retour **à haute voix par Orus** en temps réel dans le Live.
  - Toutes les pièces justificatives proviennent exclusivement du commerçant et sont archivées dans la section **Pièces justificatives** (aucun justificatif généré par Growth).

---

## 5. Pilier Immobilisations (SYSCOHADA Révisé / DGID)

- **Dictionnaire SYSCOHADA Révisé & Taux DGID (`immo_antifraude.py`)** :
  - Classification automatique selon la nature du bien :
    - `213` : Logiciels & sites durables (`2 à 3 ans`, `50 % / 33,33 %`)
    - `2442` : Matériel informatique — tablettes, PC, smartphones pro, TPV (`3 ans`, `33,33 %`)
    - `245` : Matériel de transport — motos/utilitaires (`4 ans`, `25 %`) et véhicules légers (`5 ans`, `20 %`)
    - `241` : Matériel et outillage (`5 à 10 ans`, `10 à 20 %`)
    - `2441` : Matériel de bureau (`5 à 10 ans`, `10 à 20 %`)
    - `2444` : Mobilier de bureau & magasin (`10 ans`, `10 %`)
    - `234` : Agencements & installations (`5 à 10 ans`, `10 à 20 %`)
    - `231` : Bâtiments (`20 ans`, `5 %`)
    - `22` / `275` : Terrains et Dépôts/Cautions (`0 %`, non amortissables)
    - Reclassement automatique : frais de constitution (`6324`/`6325`/`646`) et abonnements SaaS (`634`) ne sont jamais immobilisés en Classe 2.
- **Règle stricte Date & Origine (`enregistrer_immobilisation_direct`)** :
  - **Date d'acquisition obligatoire** : Orus demande toujours la date exacte (aujourd'hui, hier ou date passée), sans jamais inventer « aujourd'hui ».
  - **Nouvel achat** : Orus demande si le paiement vient de la **trésorerie Growth** (soustrait du canal après vérification du solde) ou d'une **caisse extérieure** (inscrit au Journal sans toucher à la trésorerie Growth), puis rappelle de joindre la facture via le trombone.
  - **Ancienne immobilisation (acquise avant Growth, ex. `25/12/2002`)** : enregistrée au patrimoine (`est_initiale=true`, sans décaisser la trésorerie actuelle), avec calcul automatique de l'**amortissement cumulé**, de la **dotation de l'exercice (`681`)** et de la **VNC** jusqu'à aujourd'hui.
  - **Clôture annuelle automatique chaque 31 décembre (`annual_amortissement_681_31dec`)** : conformément au **SYSCOHADA Révisé (SMT)**, Growth recalcule la VNC d'année en année, inscrit automatiquement le 31 décembre la dotation annuelle **`681`** dans le Journal en mode **`PATRIMOINE`** (non-cash, `0` impact sur la trésorerie), et recalcule le **`CA Annuel` réel (`7xx`, hors avances `4191` et `PATRIMOINE`)** pour remplacer automatiquement l'estimation de départ (`ca_annuel_estime_fcfa` / `ca_annuel_fcfa`) avec rattrapage au réveil si besoin.
- **Vitesse RAM (`0 ms`) & Carte Point Flash** :
  - Lecture et calcul en RAM (`_live_ob_cache`, `_live_tx_cache`) + écriture en base en arrière-plan.
  - Carte Point Flash dédiée **🏢 Immobilisation** affichant compte, durée, dotation `681` et VNC, avec bouton **Immobilisations →** ouvrant directement **États > Immobilisations** (`#etatsImmoCard`).

  
- **Rappels automatiques & Mémoire Live des Notifications (`0 ms`)** :
  - Toute opération des 8 piliers (charges `6xx`, achats/stock `601`, immobilisations `2xx`, carnets/tiers `4xx`, virements/retraits `585`, prélèvements `104`, hors encaissements/ventes `7xx`, commissions auto `631` et patrimoine initial) sans justificatif génère automatiquement une notification de rappel dans **Rappels** avec le libellé, le montant, le mode de paiement et la date.
  - Cliquer sur la notification ouvre directement le détail complet de l'opération + l'envoi photo/PDF.
  - Toutes les notifications (**en attente/non lues** et **déjà lues/validées**) sont préchargées en **RAM (`0 ms`)** dans la session Live (`_notif_snap_block` + `consulter_notifications_direct`) pour qu'Orus puisse répondre instantanément sur n'importe quelle notification.

---

## 6. Architecture Vitesse Universelle (RAM `0–2 ms` & Base de données)

- **Préchargement parallèle au démarrage (`asyncio.gather`)** : dès l'ouverture du Live, `live_ob_cache` charge en parallèle `onboarding_state`, `transactions`, `dettes_creances`, `immobilisations_registre` (avec calcul `immo_calc`), `soldes` et `notifications`.
- **Lecture / Calcul universel en RAM (`interroger_donnees_growth_direct`)** : toute question sur le Journal, ventes, charges, achats, stock, carnets (`411`/`401`), immobilisations, virements (`585`) ou bilan est filtrée et calculée directement en RAM (`< 2 ms`) sans requête Supabase ni 2e LLM.
- **Écriture asynchrone (*write-behind*)** : toutes les écritures mettent à jour la RAM immédiatement (`0 ms`) pendant qu'Orus répond, puis persistent en base via `asyncio.create_task`.
- **Appels d'outils `NON_BLOCKING` + `thinking_budget=0`** : la boucle audio Gemini Live ne se bloque jamais pendant l'exécution d'un outil.

---

## 7. Pilier Avances, Acomptes & Comptes Tiers (`4191` / `4091` / `421` / `411` / `401` / `104`)

- **Types d'opérations gérées en direct (`0 ms` RAM via `enregistrer_carnet_direct`)** :
  - **Avance reçue d'un client (`4191`)** : entrée sur la caisse principale (`Espèces`, `Wave Business`, `OM Business`) ou canal personnalisé, **exclue du Chiffre d'affaires (`701`)** tant que la livraison/vente finale n'est pas faite.
  - **Avance versée à un fournisseur (`4091`)** et **Avance sur salaire (`421`)** : sortie avec les **mêmes règles strictes** que les charges/immobilisations :
    - Demande préalable : **Caisse principale Growth** (`Espèces`, `Wave Business`, `OM Business` — avec vérification du solde) vs **Caisse extérieure** (*Paiement fait par caisse extérieure*, sans soustraire de la trésorerie Growth).
  - **Crédit client (`411`)** & **Dette fournisseur (`401`)** : inscription immédiate au Carnet + échéances & relances structurées.
  - **Prélèvement personnel (`104`)** : suivi hors charges d'exploitation.
- **Justificatifs, Reçus & Rappels automatiques** :
  - **Avance client (`4191`)** : Growth propose de générer et envoyer le **reçu d'avance client** (bouton `📄 Reçu` sur la carte Point Flash).
  - **Avance fournisseur (`4091`), Avance salaire (`421`), Dette (`401`), Prélèvement (`104`)** : **aucun faux reçu généré par Growth** (c'est le fournisseur qui remet sa propre pièce). Page blanche vide dans Pièces Justificatives jusqu'à l'envoi par le commerçant, et **notification `RAPPEL` immédiate** dans **Rappels** (+ mémoire RAM `0 ms` pour Aoede).
- **Carte Point Flash & États** : lien direct vers l'onglet **Carnets** (ou **Journal** pour `104`), et cartes **`Avances (4191)`** + **`Avances fourn. (4091)`** dans **États > Trésorerie & Tiers**.
- **Conseiller Financier Sectoriel (`0 ms` RAM)** : Aoede analyse l'activité réelle (`secteur_smt`), la trésorerie, les marges, les charges, le stock et les créances/avances pour donner des conseils financiers concrets et chiffrés.

---

## 8. Pilier Dettes & Créances (`411` / `401`)

- **Création rapide (`enregistrer_carnet_direct`, `0 ms` RAM)** :
  - **Crédit client (`411`)** et **Dette fournisseur (`401`)** avec nom du tiers, libellé, montant et **`date_echeance` optionnelle** (pour les relances automatiques le Jour J).
- **Remboursements & Règlements (`regler_dette_ou_creance_direct`, `0 ms` RAM)** :
  - Gère les paiements **totaux (`SOLDE`)** ou **acomptes partiels (`PARTIELLEMENT_REMBOURSE`)** en mettant à jour instantanément `live_ob_cache["dettes"]` et le Journal en arrière-plan (`_appliquer_paiement_carnet_supabase`).
  - **Remboursement client (`411`)** : encaissé sur la caisse principale (`Espèces`, `Wave Business`, `OM Business` ou canal custom) + **proposition de reçu** (`allow_receipt: true`).
  - **Paiement dette fournisseur (`401`)** : demande préalable **Caisse principale Growth** (vérification du solde) vs **Caisse extérieure** (*Paiement fait par caisse extérieure*, `0` impact sur la trésorerie Growth) ; **aucun reçu généré par Growth** + **notification `RAPPEL`** + page vide tant que la pièce fournisseur n'est pas envoyée.
- **Consultation instantanée (`0 ms` RAM)** : `interroger_donnees_growth_direct` (`domaine="CARNETS"`) donne à tout moment le total `411` / `401`, le reste dû par tiers et les échéances.

---

## 9. Pilier Stock & Inventaire (`0 ms` RAM)

- **Catalogue préchargé en RAM (`STOCK EN MAIN`)** :
  - Dès l'ouverture du Live, tout le catalogue (`stock_catalogue`) est injecté en RAM dans le contexte d'Aoede : pour toute question simple sur un prix, une disponibilité ou une quantité d'un article listé, la réponse est immédiate (`0 ms`, sans appel d'outil).
- **Vérification & Calculs instantanés (`verifier_stock_direct` & `interroger_donnees_growth_direct` domaine `STOCK`)** :
  - Recherche floue tolérante aux erreurs vocales (`_rechercher_produit_ram`), calcul de la valeur totale du stock et détection automatique des ruptures / stocks bas en `0 ms` RAM (sans passer par `handle_incoming_message`).
- **Affichage naturel des quantités (`_fmt_stock_qty_naturel` / `_inferer_contenance`)** :
  - Pour les fractions de **sacs** ou **cartons**, Growth convertit automatiquement en poids ou unités détaillées (*ex. `27 kg` au lieu de `0,54 sac`*).
  - Pour les **liquides / litres**, les décimales restent conservées (*ex. `0,2 litre`*).
- **Mise à jour automatique à la hausse (`601`) et à la baisse (`701`) en RAM (`0 ms`) & Base** :
  - **Vente (`701`, `enregistrer_vente_direct`)** : vérification instantanée en RAM (`verifier_garde_fou_stock_vente`) avec conversion d'unités (`sac ↔ kg`, `carton ↔ pièce`, `bidon ↔ litre`), blocage en cas de stock insuffisant ou unité sans équivalence, déduction immédiate en RAM (`live_ob_cache["state"]`) puis sauvegarde SQLite/Supabase en arrière-plan (`deduire_stock_sur_vente_texte`).
  - **Achat / Réapprovisionnement (`601`, `enregistrer_depense_direct`)** : incrémentation automatique des quantités en RAM (`0 ms`) et en base (`incrementer_stock_sur_achat_texte`) avec traçabilité `REAPPROVISIONNEMENT` et synchronisation de `valeur_stock_fcfa`.
  - **Modèles imprimables & exportables** : téléchargement direct du **Modèle Excel (`.xlsx`)** et du **Modèle PDF (`.pdf`)** depuis l'écran Stock.

---

*Prochains piliers / règles à ajouter au fil de nos échanges :*
- *(En attente de tes prochaines instructions)*
