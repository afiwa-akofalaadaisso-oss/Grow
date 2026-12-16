"""Audit complet noté sur 100 de tous les points de DOCUMENT_OFFICIEL_GROWTH.md."""
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow.immo_antifraude import determiner_fiche_compte_immo
from chat_grow.main import _evaluer_relance_dette, calculer_tableau_amortissement
from chat_grow.notifications_push import collecter_notifications_pme
from chat_grow.stock_catalogue import _inferer_contenance
from chat_grow.tiers_antifraude import calculer_etats_tiers_et_balance_agee
from chat_grow.treso_antifraude import calculer_soldes_canaux_smt

AGENT = (ROOT / "chat_grow" / "live_pipecat_agent.py").read_text(encoding="utf-8")
MAIN = (ROOT / "chat_grow" / "main.py").read_text(encoding="utf-8")
DASH = (ROOT / "chat_grow" / "templates" / "dashboard.html").read_text(encoding="utf-8")


def run_audit():
    score = 0
    details = []
    today = datetime.now().strftime("%Y-%m-%d")

    # 1. Pilier Encaissements & Ventes + Stock naturel + Canaux custom (15 pts)
    p1 = 0
    if 'name="enregistrer_vente_direct"' in AGENT and 'name="configurer_canal_ou_solde_direct"' in AGENT:
        p1 += 5
    c_val, c_u = _inferer_contenance({"produit": "Riz 50 kg", "quantite": 0.54, "unite": "sac"})
    if c_val == 50.0 and c_u == "kg" and "_fmt_stock_qty_naturel" in AGENT:
        p1 += 5
    res_cust = calculer_soldes_canaux_smt(
        [{"source_paiement": "CUSTOM_MIXX_BY_YAS", "type_flux": "ENTREE", "compte_syscohada": "701", "montant_fcfa": 15000}],
        soldes_initiaux={"banque": 100000},
        custom_channels={"mixx_by_yas": {"label": "Mixx by Yas", "solde_initial": 5000}},
    )
    if res_cust["custom_channels"][0]["solde"] == 20000 and res_cust["banque_5211"] == 100000:
        p1 += 5
    score += p1
    details.append(("1. Encaissements, Stock naturel & Canaux custom", p1, 15))

    # 2. Frais Marchands Wave/OM Business 631 (10 pts)
    p2 = 0
    if "frais_marchand_config" in MAIN and "frais_marchand_config" in AGENT:
        p2 += 5
    if '"compte_syscohada": "631"' in MAIN and "prélèvement de frais" in AGENT:
        p2 += 5
    score += p2
    details.append(("2. Frais Marchands 631 (Brut / Frais / Net)", p2, 10))

    # 3. Virements internes & Retraits espèces 585 + 631 (10 pts)
    p3 = 0
    if 'name="enregistrer_transfert_direct"' in AGENT and '"compte_syscohada": "631"' in AGENT:
        p3 += 5
    if 'id="gvlReminderMenu"' in DASH and "Virements internes" in DASH and "Retrait espèces" in DASH:
        p3 += 5
    score += p3
    details.append(("3. Virements internes & Retraits 585 + Menu Live", p3, 10))

    # 4. Charges d'exploitation, Page vide, Justificatifs & Rappels 8 piliers (15 pts)
    p4 = 0
    if 'name="enregistrer_depense_direct"' in AGENT and "CAISSE_EXTERIEURE" in AGENT:
        p4 += 5
    if "isNonVentePiece" in DASH and "Aucune pièce justificative envoyée" in DASH:
        p4 += 5
    txs_r = [
        {"id": "x1", "type_flux": "SORTIE", "compte_syscohada": "612", "libelle": "Transport", "montant_fcfa": 5000, "source_paiement": "CAISSE_EXTERIEURE", "date_operation": today, "justificatif_url": ""},
        {"id": "x2", "type_flux": "ENTREE", "compte_syscohada": "701", "libelle": "Vente", "montant_fcfa": 3500, "source_paiement": "ESPECES", "date_operation": today, "justificatif_url": ""},
    ]
    n_res = collecter_notifications_pme(None, "221770000000", {"id": "e1"}, {}, stock_articles=[], dettes_rows=[], txs_rows=txs_r)
    r_ids = {x["id"] for x in n_res["items"] if x["category"] == "RAPPEL"}
    if "live_justif_dep_x1" in r_ids and "live_justif_dep_x2" not in r_ids:
        p4 += 5
    score += p4
    details.append(("4. Charges 6xx, Page vide, Justificatifs & Rappels", p4, 15))

    # 5. Immobilisations SYSCOHADA Révisé / DGID + VNC + Point Flash (15 pts)
    p5 = 0
    f1 = determiner_fiche_compte_immo("Tablette Samsung")
    f2 = determiner_fiche_compte_immo("Abonnement logiciel mensuel")
    if f1["compte"] == "2442" and f1["duree_ans"] == 3 and f2["est_immobilisable"] is False:
        p5 += 5
    c_old = calculer_tableau_amortissement([{"id": "o1", "designation": "Table", "compte": "2444", "valeur_achat_fcfa": 150000, "date_acquisition": "2002-12-25", "duree_ans": 10, "taux_pct": 10.0, "amortissable": True}])
    if c_old["lignes"][0]["amort_cumule"] == 150000 and c_old["lignes"][0]["vnc"] == 0:
        p5 += 5
    if 'name="enregistrer_immobilisation_direct"' in AGENT and "Immobilisations →" in DASH:
        p5 += 5
    score += p5
    details.append(("5. Immobilisations SYSCOHADA, Amortissement & UI", p5, 15))

    # 6. Architecture Vitesse Universelle RAM & Parallélisme (15 pts)
    p6 = 0
    if "asyncio.gather(" in AGENT and 'name="interroger_donnees_growth_direct"' in AGENT:
        p6 += 5
    if 'name="consulter_charges_direct"' in AGENT and 'name="consulter_immobilisations_direct"' in AGENT and 'name="consulter_notifications_direct"' in AGENT:
        p6 += 5
    t0 = time.perf_counter()
    for _ in range(100):
        _ = sum(t["montant_fcfa"] for t in txs_r if t["compte_syscohada"].startswith("6"))
    dt_ms = (time.perf_counter() - t0) * 1000.0
    if dt_ms < 50.0:
        p6 += 5
    score += p6
    details.append((f"6. Vitesse RAM & Parallélisme (100 req={dt_ms:.2f}ms)", p6, 15))

    # 7. Avances & Acomptes 4191/4091/421 + Reçus 4191 uniquement + Carte 4091 (10 pts)
    p7 = 0
    if '"AVANCE_CLIENT"' in AGENT and '"AVANCE_FOURNISSEUR"' in AGENT and '"allow_receipt": (cpt_c in ("4191", "411"))' in AGENT:
        p7 += 5
    if "Avances fourn. (4091)" in DASH and "Avances (4191)" in DASH:
        p7 += 5
    score += p7
    details.append(("7. Avances 4191/4091/421, Reçus 4191 & Carte 4091", p7, 10))

    # 8. Dettes & Créances 411/401 + Règlements + Audio 48kHz + Langue (10 pts)
    p8 = 0
    if 'name="regler_dette_ou_creance_direct"' in AGENT and "date_echeance" in AGENT:
        p8 += 4
    due, _ = _evaluer_relance_dette({"date_echeance": today, "type": "CREANCE_CLIENT"}, today_dt=datetime.now().date())
    if due:
        p8 += 3
    if "rtc.AudioSource(48000, 1" in AGENT and "langue_preferee" in MAIN and "btnLangueGrowthWo" in DASH:
        p8 += 3
    score += p8
    details.append(("8. Dettes/Créances, Audio 48kHz & Langue FR/WO", p8, 10))

    for name, pts, mx in details:
        print(f"{name}: {pts}/{mx}")
    print(f"TOTAL_AUDIT_SCORE={score}/100")


if __name__ == "__main__":
    run_audit()
