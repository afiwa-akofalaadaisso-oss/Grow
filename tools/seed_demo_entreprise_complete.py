"""Seed d'une entreprise de démonstration complète (toutes données DGID/SMT/CGU/Stock/Crédits/Courriers)."""
import os
import sys
import uuid
from datetime import datetime
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

load_dotenv(os.path.join(BASE_DIR, ".env"))

from chat_grow.database import (
    get_sqlite_conn,
    get_entreprise_by_phone_resilient,
    save_or_update_entreprise_resilient,
    save_transaction_resilient,
)
from chat_grow.main import (
    get_supabase,
    _hash_pme_pin,
    _ensure_courriers_table,
    update_onboarding_state_batch,
)


DEMO_PHONE = "221779990001"
DEMO_PIN = "1234"


def run_seed():
    ex = get_entreprise_by_phone_resilient(DEMO_PHONE, force_remote=True)
    ent_id = (ex or {}).get("id") or "11111111-2222-3333-4444-555555550001"

    stock_catalogue = [
        {"id": "stk-riz-25", "nom": "Riz parfumé 25 kg", "categorie": "Alimentation", "quantite": 48, "unite": "sac", "prix_achat_unitaire": 11500, "prix_vente_unitaire": 13500, "seuil_alerte": 10},
        {"id": "stk-huile-5", "nom": "Huile végétale 5 L", "categorie": "Alimentation", "quantite": 65, "unite": "bidon", "prix_achat_unitaire": 5200, "prix_vente_unitaire": 6200, "seuil_alerte": 15},
        {"id": "stk-sucre-50", "nom": "Sucre en poudre 50 kg", "categorie": "Alimentation", "quantite": 22, "unite": "sac", "prix_achat_unitaire": 28500, "prix_vente_unitaire": 32000, "seuil_alerte": 5},
        {"id": "stk-lait-25", "nom": "Lait en poudre 2,5 kg", "categorie": "Produits laitiers", "quantite": 34, "unite": "boîte", "prix_achat_unitaire": 8500, "prix_vente_unitaire": 10200, "seuil_alerte": 8},
        {"id": "stk-savon-5", "nom": "Savon liquide multi-usage 5 L", "categorie": "Hygiène", "quantite": 40, "unite": "bidon", "prix_achat_unitaire": 3200, "prix_vente_unitaire": 4500, "seuil_alerte": 10},
        {"id": "stk-eau-pack", "nom": "Eau minérale 1,5 L (Pack x12)", "categorie": "Boissons", "quantite": 90, "unite": "pack", "prix_achat_unitaire": 2100, "prix_vente_unitaire": 2800, "seuil_alerte": 20},
        {"id": "stk-cafe-1", "nom": "Café Touba moulu 1 kg", "categorie": "Boissons", "quantite": 28, "unite": "paquet", "prix_achat_unitaire": 2800, "prix_vente_unitaire": 3800, "seuil_alerte": 8},
        {"id": "stk-tomate-c", "nom": "Concentré de tomate (Carton x24)", "categorie": "Alimentation", "quantite": 19, "unite": "carton", "prix_achat_unitaire": 14500, "prix_vente_unitaire": 17500, "seuil_alerte": 5},
    ]

    immos = [
        {"id": "immo-1", "nom": "Véhicule utilitaire livraison Kangoo", "categorie": "Matériel de transport", "compte": "245", "valeur_fcfa": 4500000, "date_acquisition": "2025-02-10", "duree_ans": 5},
        {"id": "immo-2", "nom": "Groupe électrogène 15 kVA", "categorie": "Matériel industriel", "compte": "241", "valeur_fcfa": 850000, "date_acquisition": "2025-06-15", "duree_ans": 5},
        {"id": "immo-3", "nom": "PC Caisse + Imprimante thermique", "categorie": "Matériel informatique", "compte": "244", "valeur_fcfa": 420000, "date_acquisition": "2026-01-20", "duree_ans": 3},
    ]

    fiscal_meta = {
        "regime_fiscal": "CGU",
        "systeme_comptable": "SMT",
        "centre_fiscal": "CSF Dakar Plateau",
        "adresse_fiscale": "Rue Félix Faure x Avenue Pompidou, Dakar Plateau",
        "compte_contribuable_sentax": "009876543-SENTAX",
        "obligations_fiscales": [
            "CGU (Contribution Globale Unique)",
            "Retenue à la source VRS (salaires)",
            "Contribution Économique Locale (CEL)",
        ],
        "cgu_impot_du_fcfa": 360000,
        "historique_fiscal": "CGU 2024 soldée (Quittance #Q-2024-8812). CGU 2025 soldée.",
        "situation_fiscale": "À jour — 1er acompte CGU 2026 prêt (120 000 FCFA)",
    }

    ob_payload = {
        "nom_entreprise": "TERANGA DISTRIBUTION SARL",
        "ninea": "009876543 2G3",
        "rccm": "SN-DKR-2024-B-18420",
        "secteur_activite": "Commerce général & Distribution alimentaire",
        "activite_principale": "Commerce général & Distribution alimentaire",
        "forme_juridique": "SARL",
        "capital_social_fcfa": 2000000,
        "adresse_siege": "Rue Félix Faure x Avenue Pompidou, Dakar Plateau",
        "onboarding_complete": True,
        "onboarding_step": 99,
        "code_pin_hash": _hash_pme_pin(DEMO_PIN),
        "abonnement_actif": True,
        "abonnement_plan": "Growth PME 3500",
        "abonnement_expire_at": "2027-12-31T23:59:59",
        "voice_quota_remaining_seconds": 18900,
        "soldes_initiaux_canaux": {
            "ESPECES": 450000,
            "WAVE": 820000,
            "ORANGE_MONEY": 310000,
            "BANQUE": 1500000,
        },
        "catalogue_stock_articles": stock_catalogue,
        "immobilisations_registre": immos,
        "fiscal_meta_interne": fiscal_meta,
    }

    ent_record = {
        "id": ent_id,
        "telephone_whatsapp": DEMO_PHONE,
        "nom_entreprise": "TERANGA DISTRIBUTION SARL",
        "ninea": "009876543 2G3",
        "rccm": "SN-DKR-2024-B-18420",
        "secteur_activite": "Commerce général & Distribution alimentaire",
        "forme_juridique": "SARL",
        "capital_social_fcfa": 2000000,
        "adresse_siege": "Rue Félix Faure x Avenue Pompidou, Dakar Plateau",
        "donnees_onboarding": ob_payload,
    }
    save_or_update_entreprise_resilient(ent_record)
    update_onboarding_state_batch(DEMO_PHONE, ob_payload)

    # Transactions 2026 complètes (id déterministes pour idempotence)
    tx_specs = [
        ("tx-demo-01", "2026-01-12", "Vente gros riz & huile (Boutique Almadies)", "701", "ENTREE", 1850000, "WAVE"),
        ("tx-demo-02", "2026-01-18", "Approvisionnement Riz & Sucre (Grossiste)", "601", "SORTIE", 2400000, "BANQUE"),
        ("tx-demo-03", "2026-01-20", "Achat PC Caisse + Imprimante thermique", "244", "SORTIE", 420000, "ESPECES"),
        ("tx-demo-04", "2026-01-31", "Salaires personnel Janvier 2026", "661", "SORTIE", 400000, "WAVE"),
        ("tx-demo-05", "2026-02-05", "Ventes comptoir Février (Espèces)", "701", "ENTREE", 1620000, "ESPECES"),
        ("tx-demo-06", "2026-02-14", "Vente restaurant Plateau (Orange Money)", "701", "ENTREE", 1280000, "ORANGE_MONEY"),
        ("tx-demo-07", "2026-02-20", "Loyer magasin Février + Électricité Senelec", "622", "SORTIE", 310000, "BANQUE"),
        ("tx-demo-08", "2026-02-28", "Salaires personnel Février 2026", "661", "SORTIE", 400000, "WAVE"),
        ("tx-demo-09", "2026-03-08", "Vente commande entreprise (Virement Banque)", "701", "ENTREE", 3450000, "BANQUE"),
        ("tx-demo-10", "2026-03-10", "Frais marchands Wave & Orange Money Q1", "631", "SORTIE", 45000, "WAVE"),
        ("tx-demo-11", "2026-03-15", "Approvisionnement Huile, Lait & Tomate", "601", "SORTIE", 3100000, "BANQUE"),
        ("tx-demo-12", "2026-03-25", "Ventes détail Mars (Wave)", "701", "ENTREE", 2150000, "WAVE"),
        ("tx-demo-13", "2026-04-12", "Ventes détail Avril (Espèces + OM)", "701", "ENTREE", 2480000, "ORANGE_MONEY"),
        ("tx-demo-14", "2026-04-20", "Transport livraison & Carburant Kangoo", "618", "SORTIE", 195000, "ESPECES"),
        ("tx-demo-15", "2026-05-09", "Ventes Mai gros & demi-gros (Wave)", "701", "ENTREE", 2890000, "WAVE"),
        ("tx-demo-16", "2026-05-18", "Réapprovisionnement stock Mai", "601", "SORTIE", 2650000, "WAVE"),
        ("tx-demo-17", "2026-06-14", "Ventes Juin (Espèces)", "701", "ENTREE", 2730000, "ESPECES"),
        ("tx-demo-18", "2026-06-25", "Loyer & Internet Fibre Q2", "622", "SORTIE", 480000, "BANQUE"),
        ("tx-demo-19", "2026-06-28", "Salaires personnel Q2", "661", "SORTIE", 1200000, "BANQUE"),
        ("tx-demo-20", "2026-06-30", "Virement interne Espèces vers Banque", "585", "SORTIE", 500000, "ESPECES"),
    ]
    for tid, dt, lib, cpt, flux, mnt, src in tx_specs:
        save_transaction_resilient({
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, tid)),
            "entreprise_id": ent_id,
            "date_operation": dt,
            "libelle": lib,
            "compte_syscohada": cpt,
            "type_flux": flux,
            "est_professionnel": True,
            "montant_fcfa": mnt,
            "source_paiement": src,
            "statut_validation": "VALIDE_PME",
        })

    # Créances clients (411) & Dettes fournisseurs (401)
    dc_rows = [
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "dc-demo-1")),
            "entreprise_id": ent_id,
            "type": "CREANCE_CLIENT",
            "tiers_nom": "Boutique Aminata (Médina)",
            "montant_initial_fcfa": 450000,
            "montant_restant_fcfa": 275000,
            "date_echeance": "2026-07-15",
            "statut": "EN_COURS",
            "notes": "20 sacs de riz + 10 bidons huile",
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "dc-demo-2")),
            "entreprise_id": ent_id,
            "type": "CREANCE_CLIENT",
            "tiers_nom": "Restaurant Le Lagon",
            "montant_initial_fcfa": 240000,
            "montant_restant_fcfa": 140000,
            "date_echeance": "2026-07-20",
            "statut": "EN_COURS",
            "notes": "Facture F-2026-044",
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "dc-demo-3")),
            "entreprise_id": ent_id,
            "type": "DETTE_FOURNISSEUR",
            "tiers_nom": "Moulin Sentenac",
            "montant_initial_fcfa": 980000,
            "montant_restant_fcfa": 480000,
            "date_echeance": "2026-07-30",
            "statut": "EN_COURS",
            "notes": "Lot riz & sucre BL-884",
            "created_at": datetime.utcnow().isoformat(),
        },
        {
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, "dc-demo-4")),
            "entreprise_id": ent_id,
            "type": "DETTE_FOURNISSEUR",
            "tiers_nom": "Importateur Ndiaye & Fils",
            "montant_initial_fcfa": 620000,
            "montant_restant_fcfa": 320000,
            "date_echeance": "2026-08-05",
            "statut": "EN_COURS",
            "notes": "Cartons tomate & lait",
            "created_at": datetime.utcnow().isoformat(),
        },
    ]
    sp = get_supabase()
    if sp:
        sp.table("dettes_creances").upsert(dc_rows).execute()
    conn = get_sqlite_conn()
    try:
        _ensure_courriers_table(conn)
        courriers_demo = [
            (
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "courrier-demo-1")),
                DEMO_PHONE,
                "TO_PME",
                "Dossier CGU 2026 & Acompte du 15 Mars prêt",
                "Bonjour TERANGA DISTRIBUTION, votre dossier CGU/SENTAX 2026 est préparé. 1er acompte estimé : 120 000 FCFA.",
                "",
                "",
                "2026-06-29T10:00:00",
            ),
            (
                str(uuid.uuid5(uuid.NAMESPACE_DNS, "courrier-demo-2")),
                DEMO_PHONE,
                "FROM_PME",
                "Relevé Wave Business & Quittance loyer Q2",
                "Veuillez trouver ci-joint nos justificatifs du 2e trimestre pour le classement SMT.",
                "",
                "",
                "2026-06-30T14:15:00",
            ),
        ]
        for cid, ph, drc, tit, msg, furl, fname, cat in courriers_demo:
            conn.execute(
                """
                INSERT OR IGNORE INTO courriers_fiscaux_pme (id, phone, direction, titre, message, file_url, file_name, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, ph, drc, tit, msg, furl, fname, cat),
            )
        conn.commit()
    finally:
        conn.close()

    print(f"DEMO_SEED_OK ent_id={ent_id} phone={DEMO_PHONE} pin={DEMO_PIN} tx={len(tx_specs)} dc={len(dc_rows)}")


if __name__ == "__main__":
    run_seed()
