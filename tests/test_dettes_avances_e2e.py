"""Test de fond en comble : Dettes & Créances (411/401), Avances (4191/4091/421), Trésorerie & Rappels."""
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow.main import _evaluer_relance_dette
from chat_grow.notifications_push import collecter_notifications_pme
from chat_grow.tiers_antifraude import calculer_etats_tiers_et_balance_agee
from chat_grow.treso_antifraude import calculer_soldes_canaux_smt


def run_dettes_avances_e2e():
    today_iso = datetime.now().strftime("%Y-%m-%d")

    # 1. Dettes & Créances (411 / 401) + échéance Jour J
    dc_rows = [
        {"id": "dc_c1", "type": "CREANCE_CLIENT", "tiers_nom": "Fatou", "montant_initial_fcfa": 25000, "montant_restant_fcfa": 15000, "date_echeance": today_iso, "statut": "PARTIELLEMENT_REMBOURSE", "created_at": today_iso},
        {"id": "dc_f1", "type": "DETTE_FOURNISSEUR", "tiers_nom": "Alioune", "montant_initial_fcfa": 80000, "montant_restant_fcfa": 50000, "date_echeance": "2099-12-31", "statut": "PARTIELLEMENT_REMBOURSE", "created_at": today_iso},
    ]
    due_today, badge_today = _evaluer_relance_dette(dc_rows[0], today_dt=datetime.now().date())
    assert due_today is True and "Échéance aujourd'hui" in badge_today
    due_future, _ = _evaluer_relance_dette(dc_rows[1], today_dt=datetime.now().date())
    assert due_future is False

    # 2. Avances (4191 client, 4091 fournisseur, 421 salaire) + Tiers + Balance âgée
    txs = [
        {"id": "t1", "type_flux": "ENTREE", "compte_syscohada": "419100", "libelle": "Moussa - Avance commande", "montant_fcfa": 30000, "source_paiement": "WAVE_BUSINESS", "date_operation": today_iso, "justificatif_url": ""},
        {"id": "t2", "type_flux": "SORTIE", "compte_syscohada": "409100", "libelle": "Alioune - Avance fournisseur", "montant_fcfa": 45000, "source_paiement": "CAISSE_EXTERIEURE", "date_operation": today_iso, "justificatif_url": ""},
        {"id": "t3", "type_flux": "SORTIE", "compte_syscohada": "421000", "libelle": "Modou - Avance salaire", "montant_fcfa": 20000, "source_paiement": "ESPECES", "date_operation": today_iso, "justificatif_url": ""},
        {"id": "t4", "type_flux": "ENTREE", "compte_syscohada": "411", "libelle": "Remboursement Fatou", "montant_fcfa": 10000, "source_paiement": "ORANGE_BUSINESS", "date_operation": today_iso, "justificatif_url": ""},
        {"id": "t5", "type_flux": "SORTIE", "compte_syscohada": "401", "libelle": "Règlement Alioune", "montant_fcfa": 30000, "source_paiement": "CAISSE_EXTERIEURE", "date_operation": today_iso, "justificatif_url": ""},
    ]
    tiers_res = calculer_etats_tiers_et_balance_agee(dc_rows, transactions=txs)
    assert tiers_res["actif_circulant"]["total_clients_brut"] == 15000
    assert tiers_res["passif_circulant"]["dettes_fournisseurs_401"] == 50000
    assert tiers_res["passif_circulant"]["avances_clients_4191"] == 30000
    assert tiers_res["actif_circulant"]["avances_fournisseurs_4091"] == 45000
    assert tiers_res["actif_circulant"]["avances_personnel_421"] == 20000

    # 3. Trésorerie : CAISSE_EXTERIEURE ne touche PAS à caisse_571 / wave_5212 / orange_5213
    soldes = calculer_soldes_canaux_smt(txs)
    assert soldes["wave_5212"] == 30000
    assert soldes["orange_5213"] == 10000
    assert soldes["caisse_571"] == -20000

    # 4. Notifications RAPPEL pour 4091, 421, 401 (toutes pièces manquantes hors ventes 7xx)
    notifs = collecter_notifications_pme(None, "221770000000", {"id": "e1"}, {}, stock_articles=[], dettes_rows=dc_rows, txs_rows=txs)
    rappel_ids = {it["id"] for it in notifs["items"] if it["category"] == "RAPPEL"}
    assert "live_justif_dep_t2" in rappel_ids
    assert "live_justif_dep_t3" in rappel_ids
    assert "live_justif_dep_t5" in rappel_ids
    print("ALL_DETTES_AVANCES_E2E_PASSED", tiers_res["actif_circulant"], tiers_res["passif_circulant"])


if __name__ == "__main__":
    run_dettes_avances_e2e()
