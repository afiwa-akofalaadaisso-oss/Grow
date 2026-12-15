"""Test complet du pilier Immobilisations + Notifications Rappel Pièces & RAM (exécuté 3 fois)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow.immo_antifraude import determiner_fiche_compte_immo
from chat_grow.main import calculer_tableau_amortissement
from chat_grow.notifications_push import collecter_notifications_pme

AGENT_SRC = (ROOT / "chat_grow" / "live_pipecat_agent.py").read_text(encoding="utf-8")


def run_full_immo_and_notif_pass(pass_num: int):
    # 1. Dictionnaire SYSCOHADA Révisé
    f_tab = determiner_fiche_compte_immo("Tablette Samsung")
    assert f_tab["compte"] == "2442" and f_tab["duree_ans"] == 3 and f_tab["est_immobilisable"] is True
    f_moto = determiner_fiche_compte_immo("Moto Jakarta livraison")
    assert f_moto["compte"] == "245" and f_moto["duree_ans"] == 4
    f_saas = determiner_fiche_compte_immo("Abonnement logiciel mensuel")
    assert f_saas["est_immobilisable"] is False and f_saas["compte"] == "634"
    f_const = determiner_fiche_compte_immo("Frais de constitution greffe RCCM")
    assert f_const["est_immobilisable"] is False and f_const["compte"] == "6325"

    # 2. Amortissements : nouvel achat vs ancien bien (25/12/2002)
    calc_new = calculer_tableau_amortissement([{
        "id": f"new_{pass_num}",
        "designation": "Tablette Samsung",
        "compte": "2442",
        "valeur_achat_fcfa": 350000,
        "date_acquisition": "2026-12-15",
        "duree_ans": 3,
        "taux_pct": 33.33,
        "amortissable": True,
    }])
    l_new = calc_new["lignes"][0]
    assert l_new["dotation_exercice"] > 0 and l_new["vnc"] < 350000

    calc_old = calculer_tableau_amortissement([{
        "id": f"old_{pass_num}",
        "designation": "Table bureau",
        "compte": "2444",
        "valeur_achat_fcfa": 150000,
        "date_acquisition": "2002-12-25",
        "duree_ans": 10,
        "taux_pct": 10.0,
        "amortissable": True,
    }])
    l_old = calc_old["lignes"][0]
    assert l_old["amort_cumule"] == 150000 and l_old["vnc"] == 0 and l_old["statut_conformite"] == "AMORTI_100"

    # 3. Rappels pièces justificatives manquantes (tous les 8 piliers sauf ventes 7xx, PATRIMOINE & 631)
    txs_sample = [
        {"id": "tx_immo_no_doc", "type_flux": "SORTIE", "compte_syscohada": "2442", "libelle": "Tablette Samsung", "montant_fcfa": 350000, "source_paiement": "WAVE", "date_operation": "2026-12-15", "justificatif_url": ""},
        {"id": "tx_dep_no_doc", "type_flux": "SORTIE", "compte_syscohada": "612", "libelle": "Transport colis", "montant_fcfa": 5000, "source_paiement": "CAISSE_EXTERIEURE", "date_operation": "2026-12-15", "justificatif_url": ""},
        {"id": "tx_stock_no_doc", "type_flux": "SORTIE", "compte_syscohada": "601", "libelle": "Achat riz stock", "montant_fcfa": 100000, "source_paiement": "ESPECES", "date_operation": "2026-12-15", "justificatif_url": ""},
        {"id": "tx_vente_701", "type_flux": "ENTREE", "compte_syscohada": "701", "libelle": "Vente lait", "montant_fcfa": 3500, "source_paiement": "ESPECES", "date_operation": "2026-12-15", "justificatif_url": ""},
        {"id": "tx_immo_ok", "type_flux": "SORTIE", "compte_syscohada": "2442", "libelle": "PC HP", "montant_fcfa": 250000, "source_paiement": "ESPECES", "date_operation": "2026-12-15", "justificatif_url": "/static/uploads/preuves/ok.jpg"},
        {"id": "tx_patrimoine", "type_flux": "SORTIE", "compte_syscohada": "2444", "libelle": "Table 2002", "montant_fcfa": 150000, "source_paiement": "PATRIMOINE", "date_operation": "2002-12-25", "justificatif_url": ""},
        {"id": "tx_frais_631", "type_flux": "SORTIE", "compte_syscohada": "631", "libelle": "Commission Wave Business", "montant_fcfa": 100, "source_paiement": "WAVE_BUSINESS", "date_operation": "2026-12-15", "justificatif_url": ""},
    ]
    notif_res = collecter_notifications_pme(None, "221770000000", {"id": "ent_1"}, {}, stock_articles=[], dettes_rows=[], txs_rows=txs_sample)
    rappel_ids = {it["id"] for it in notif_res["items"] if it["category"] == "RAPPEL"}
    assert "live_justif_dep_tx_immo_no_doc" in rappel_ids
    assert "live_justif_dep_tx_dep_no_doc" in rappel_ids
    assert "live_justif_dep_tx_stock_no_doc" in rappel_ids
    assert "live_justif_dep_tx_vente_701" not in rappel_ids
    assert "live_justif_dep_tx_immo_ok" not in rappel_ids
    assert "live_justif_dep_tx_patrimoine" not in rappel_ids
    assert "live_justif_dep_tx_frais_631" not in rappel_ids

    # 4. Vérification cache RAM dans live_pipecat_agent.py (aucune référence cassée _live_ob_cache)
    import re as _re_t
    assert not _re_t.search(r"\b_live_ob_cache\b", AGENT_SRC), "Référence cassée _live_ob_cache détectée !"
    assert "consulter_notifications_direct" in AGENT_SRC
    assert "_notif_snap_block" in AGENT_SRC


if __name__ == "__main__":
    for i in range(1, 4):
        run_full_immo_and_notif_pass(i)
        print(f"IMMO_PILLAR_PASS_{i}_OK")
    print("ALL_3_IMMO_PILLAR_E2E_RUNS_PASSED")
