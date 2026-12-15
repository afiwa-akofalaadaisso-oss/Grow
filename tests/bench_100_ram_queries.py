"""Benchmark de 100 demandes variées en RAM (tous piliers) pour vérifier la latence < 1 seconde (1 doigt)."""
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow.immo_antifraude import determiner_fiche_compte_immo
from chat_grow.main import calculer_tableau_amortissement
from chat_grow.notifications_push import collecter_notifications_pme
from chat_grow.treso_antifraude import calculer_soldes_canaux_smt


def run_100_queries_bench():
    ym = datetime.now().strftime("%Y-%m")
    today = datetime.now().strftime("%Y-%m-%d")
    txs = [
        {"id": f"v_{i}", "type_flux": "ENTREE", "compte_syscohada": "701", "libelle": f"Vente lait {i}", "montant_fcfa": 3500 + i * 100, "source_paiement": "WAVE_BUSINESS" if i % 2 == 0 else "ESPECES", "date_operation": today}
        for i in range(40)
    ] + [
        {"id": f"c_{i}", "type_flux": "SORTIE", "compte_syscohada": "612" if i % 3 == 0 else ("622" if i % 3 == 1 else "605"), "libelle": f"Charge {'transport' if i % 3 == 0 else ('loyer' if i % 3 == 1 else 'carburant')} {i}", "montant_fcfa": 2000 + i * 250, "source_paiement": "CAISSE_EXTERIEURE" if i % 2 == 0 else "ORANGE_BUSINESS", "date_operation": today, "justificatif_url": "" if i % 2 == 0 else "/static/ok.jpg"}
        for i in range(30)
    ] + [
        {"id": f"a_{i}", "type_flux": "SORTIE", "compte_syscohada": "601", "libelle": f"Achat stock riz {i}", "montant_fcfa": 50000, "source_paiement": "WAVE_BUSINESS", "date_operation": today, "justificatif_url": ""}
        for i in range(10)
    ] + [
        {"id": f"tr_{i}", "type_flux": "SORTIE", "compte_syscohada": "585", "libelle": "Retrait espèces Wave", "montant_fcfa": 25000, "source_paiement": "WAVE_BUSINESS", "date_operation": today}
        for i in range(5)
    ] + [
        {"id": f"im_{i}", "type_flux": "SORTIE", "compte_syscohada": "2442", "libelle": f"Tablette Samsung {i}", "montant_fcfa": 350000, "source_paiement": "WAVE_BUSINESS", "date_operation": today, "justificatif_url": ""}
        for i in range(5)
    ]
    dettes = [
        {"id": f"d_{i}", "type": "CREANCE_CLIENT" if i % 2 == 0 else "DETTE_FOURNISSEUR", "tiers_nom": f"Tiers {i}", "libelle": "Crédit marchandises", "montant_restant_fcfa": 15000 + i * 500, "statut": "EN_COURS"}
        for i in range(20)
    ]
    reg_immo = [
        {"id": f"r_{i}", "designation": "Tablette Samsung" if i % 2 == 0 else "Table bureau", "compte": "2442" if i % 2 == 0 else "2444", "valeur_achat_fcfa": 350000 if i % 2 == 0 else 150000, "date_acquisition": today if i % 2 == 0 else "2002-12-25", "duree_ans": 3 if i % 2 == 0 else 10, "taux_pct": 33.33 if i % 2 == 0 else 10.0, "amortissable": True}
        for i in range(10)
    ]
    soldes_init = {"banque": 100000, "wave": 50000}
    custom_ch = {"mixx_by_yas": {"label": "Mixx by Yas", "solde_initial": 25000}}

    # Préchargement RAM (simule _refresh_live_ob_cache)
    soldes_ram = calculer_soldes_canaux_smt(txs, soldes_initiaux=soldes_init, custom_channels=custom_ch)
    immo_ram = calculer_tableau_amortissement(reg_immo, raw_txs=txs)
    notifs_ram = collecter_notifications_pme(None, "221770000000", {"id": "e1"}, {}, stock_articles=[], dettes_rows=dettes, txs_rows=txs)

    latencies_ms = []
    for idx in range(100):
        q_type = idx % 10
        t0 = time.perf_counter()
        if q_type == 0:  # Ventes du jour / mois
            res = [t for t in txs if t["type_flux"] == "ENTREE" and t["compte_syscohada"].startswith("7") and t["date_operation"].startswith(ym)]
            _ = sum(t["montant_fcfa"] for t in res)
        elif q_type == 1:  # Charges du mois
            res = [t for t in txs if t["type_flux"] == "SORTIE" and t["compte_syscohada"].startswith("6") and t["date_operation"].startswith(ym)]
            _ = sum(t["montant_fcfa"] for t in res)
        elif q_type == 2:  # Charges filtrées par mot-clé (transport/loyer/carburant)
            kw = ("transport", "loyer", "carburant")[idx % 3]
            res = [t for t in txs if t["compte_syscohada"].startswith("6") and kw in t["libelle"].lower()]
            _ = sum(t["montant_fcfa"] for t in res)
        elif q_type == 3:  # Trésorerie & canaux personnalisés
            _ = soldes_ram["total_tresorerie"], soldes_ram["wave_5212"], soldes_ram["custom_channels"]
        elif q_type == 4:  # Bilan rapide (CA - Charges)
            ca = sum(t["montant_fcfa"] for t in txs if t["compte_syscohada"].startswith("7"))
            ch = sum(t["montant_fcfa"] for t in txs if t["compte_syscohada"].startswith("6"))
            _ = ca - ch
        elif q_type == 5:  # Carnets / Dettes / Crédits
            _ = sum(d["montant_restant_fcfa"] for d in dettes if d["type"] == "CREANCE_CLIENT")
        elif q_type == 6:  # Immobilisations actuelles (Brut, VNC, Dotation 681)
            _ = immo_ram["total_brut"], immo_ram["total_vnc"], immo_ram["total_dotation_exercice"]
        elif q_type == 7:  # Classification SYSCOHADA nouvelle immo
            _ = determiner_fiche_compte_immo(("Tablette Pro", "Frigo congélateur", "Moto Jakarta")[idx % 3])
        elif q_type == 8:  # Notifications (Rappels + lues/non lues)
            _ = [n for n in notifs_ram["items"] if n["category"] == "RAPPEL"]
        else:  # Virements 585 / Achats 601
            _ = sum(t["montant_fcfa"] for t in txs if t["compte_syscohada"].startswith(("585", "601")))
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    latencies_ms.sort()
    avg_ms = sum(latencies_ms) / len(latencies_ms)
    p95_ms = latencies_ms[94]
    max_ms = latencies_ms[-1]
    tot_ms = sum(latencies_ms)
    assert max_ms < 1000.0, f"Latence > 1000 ms détectée: {max_ms}"
    print(f"BENCH_100_QUERIES_OK count=100 avg_ms={avg_ms:.4f} p95_ms={p95_ms:.4f} max_ms={max_ms:.4f} total_100_ms={tot_ms:.2f}")


if __name__ == "__main__":
    run_100_queries_bench()
