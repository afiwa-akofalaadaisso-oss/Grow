# Archive Phase 2 — Portails Banque & Bailleurs

Ce dossier contient les interfaces et routes mises en réserve pour la Phase 2 (partenariats signés avec des banques ou bailleurs/programmes) afin de concentrer le lancement sur le cœur de produit **Duo PME (WhatsApp) + Portail Cabinet Comptable**.

## Fichiers archivés
- `portail_banque.html` (ex `chat_grow/templates/portail_banque.html`)
- `portail_bailleur.html` (ex `chat_grow/templates/portail_bailleur.html`)
- `partenaires_routes_phase2.py` (routes `/portail-bailleur`, `/portail-banque`, `/api/partenaires/bilan-pdf`, `/api/partenaires/autorisation-banque`, `/api/partenaires/cohorte`)

## Prérequis avant réactivation en production
1. Authentification dédiée par compte Banque et compte Bailleur (aucun endpoint `/api/partenaires/*` public).
2. Consentement d'accès banque contrôlé **uniquement par la PME** (jamais via un bouton côté portail Banque).
3. Cloisonnement strict des cohortes par `programme_bailleur` et par banque autorisée.
