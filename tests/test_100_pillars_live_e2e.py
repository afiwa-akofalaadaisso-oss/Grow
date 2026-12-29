"""Suite de 100 tests E2E GROWTH PME : 8 Piliers, Live Audio, Carnets, Stock, Registre, États & Vitesse DB/RAM."""
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from chat_grow.database import get_sqlite_conn
from chat_grow.main import (
    app,
    creer_fiche_carnet_depuis_live,
    finaliser_operation_locale,
    get_supabase,
    update_onboarding_state,
    update_onboarding_state_batch,
)
from chat_grow.stock_catalogue import sauvegarder_catalogue_stock, charger_catalogue_stock
from chat_grow.tiers_antifraude import calculer_etats_tiers_et_balance_agee
from chat_grow.treso_antifraude import calculer_soldes_canaux_smt


def run_100_tests():
    phone = "221779990100"
    ent_id = str(uuid.uuid4())
    today = datetime.now().strftime("%Y-%m-%d")

    sp = get_supabase()
    if sp:
        try:
            old_ents = sp.table("entreprises").select("id").eq("telephone_whatsapp", phone).execute().data or []
            for oe in old_ents:
                sp.table("dettes_creances").delete().eq("entreprise_id", oe["id"]).execute()
                sp.table("transactions").delete().eq("entreprise_id", oe["id"]).execute()
                sp.table("entreprises").delete().eq("id", oe["id"]).execute()
        except Exception:
            pass

    conn = get_sqlite_conn()
    try:
        conn.execute("DELETE FROM transactions WHERE entreprise_id = ? OR entreprise_id IN (SELECT id FROM entreprises WHERE telephone_whatsapp = ?)", (ent_id, phone))
        conn.execute("DELETE FROM entreprises WHERE telephone_whatsapp = ? OR id = ?", (phone, ent_id))
        conn.execute(
            """INSERT INTO entreprises (id, nom_entreprise, telephone_whatsapp, statut_juridique, forme_juridique, ninea, date_inscription, updated_at)
               VALUES (?, ?, ?, 'SOCIETE', 'SARL', '009988776', ?, ?)""",
            (ent_id, "TEST 100 PILIERS SARL", phone, datetime.now().isoformat(), datetime.now().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    if sp:
        try:
            sp.table("entreprises").upsert({
                "id": ent_id,
                "nom_entreprise": "TEST 100 PILIERS SARL",
                "telephone_whatsapp": phone,
                "statut_juridique": "SOCIETE",
                "forme_juridique": "SARL",
                "ninea": "009988776",
            }).execute()
        except Exception:
            pass

    update_onboarding_state_batch(phone, {
        "canaux_tresorerie_custom": {
            "mixx_by_yas": {"label": "Mixx by Yas", "solde_initial": 0}
        },
        "module_stock_actif": True,
        "immobilisations_registre": [],
    })

    sauvegarder_catalogue_stock(
        phone,
        [
            {"id": "art_farine", "produit": "Farine 25kg", "categorie": "Alimentation", "quantite": 200, "unite": "sac", "prix_achat_unitaire": 10000, "prix_vente_unitaire": 12000, "seuil_alerte": 10},
            {"id": "art_lait", "produit": "Lait Bidon", "categorie": "Alimentation", "quantite": 150, "unite": "bidon", "prix_achat_unitaire": 1200, "prix_vente_unitaire": 1500, "seuil_alerte": 10},
            {"id": "art_sucre", "produit": "Sucre 50kg", "categorie": "Alimentation", "quantite": 100, "unite": "sac", "prix_achat_unitaire": 25000, "prix_vente_unitaire": 30000, "seuil_alerte": 5},
        ],
        [],
        {"entreprise_nom": "TEST 100 PILIERS SARL"},
        update_onboarding_state,
    )

    passed = 0
    t_start_all = time.perf_counter()

    # =========================================================================
    # TESTS 1-20 : PILIER 1 & 2 (Ventes, Stock, Canaux Custom & Frais 631)
    # =========================================================================
    canaux_v = ["ESPECES", "WAVE_BUSINESS", "ORANGE_BUSINESS", "CUSTOM_MIXX_BY_YAS", "BANQUE"]
    for i in range(1, 21):
        canal = canaux_v[(i - 1) % len(canaux_v)]
        prod = "Farine 25kg" if i % 2 == 1 else "Lait Bidon"
        qty = 5 if canal == "ESPECES" and prod == "Farine 25kg" else 1
        mnt = (12000 if prod == "Farine 25kg" else 1500) * qty
        op_v = {
            "type_flux": "ENTREE",
            "libelle": f"Vente #{i} {prod}",
            "libelle_base": f"Vente #{i} {prod}",
            "montant_fcfa": mnt,
            "compte_syscohada": "701",
            "source_paiement": canal,
            "source_mentionnee": True,
            "besoin_justificatif": False,
            "date_operation": today,
            "articles_vendus": [{"produit": prod, "quantite": qty}],
        }
        res = finaliser_operation_locale(phone, f"Vente 1 {prod} à {mnt} F par {canal}", op_v, "fr")
        assert isinstance(res, str) and len(res) > 0, f"Test {i} failed: {res}"
        passed += 1

    # =========================================================================
    # TESTS 21-40 : PILIER 4 (Charges 6xx + Caisse Extérieure)
    # =========================================================================
    charges_spec = [
        ("601", "Achat emballages", 5000, "ESPECES"),
        ("605", "Facture Senelec", 15000, "ORANGE_BUSINESS"),
        ("622", "Loyer boutique", 100000, "WAVE_BUSINESS"),
        ("624", "Livraison Dakar", 3500, "ESPECES"),
        ("661", "Salaire vendeur", 75000, "CAISSE_EXTERIEURE"),
    ]
    for j in range(21, 41):
        cpt, lbl, mnt, src = charges_spec[(j - 21) % len(charges_spec)]
        op_c = {
            "type_flux": "SORTIE",
            "libelle": f"{lbl} #{j}",
            "libelle_base": f"{lbl} #{j}",
            "montant_fcfa": mnt,
            "compte_syscohada": cpt,
            "source_paiement": src,
            "source_mentionnee": True,
            "date_operation": today,
        }
        res = finaliser_operation_locale(phone, f"{lbl} {mnt} F", op_c, "fr")
        assert isinstance(res, str) and len(res) > 0, f"Test {j} failed: {res}"
        passed += 1

    # =========================================================================
    # TESTS 41-55 : PILIER 8 (Carnets Dettes 401 & Créances 411 via Live helper)
    # =========================================================================
    for k in range(41, 56):
        is_creance = (k % 2 == 1)
        tp = "CREANCE_CLIENT" if is_creance else "DETTE_FOURNISSEUR"
        mnt_init = 20000 + (k * 100)
        created_dc = None
        for _attempt in range(3):
            try:
                created_dc = creer_fiche_carnet_depuis_live(
                    phone=phone,
                    type_carnet=tp,
                    tiers_nom=f"Tiers {k}",
                    montant_fcfa=mnt_init,
                    motif=f"Carnet #{k}",
                    date_echeance=today,
                )
                break
            except Exception as _e_dc:
                if _attempt == 2:
                    raise _e_dc
                time.sleep(0.25)
        assert created_dc is not None or not sp, f"Test {k} carnet creation failed"
        passed += 1

    # =========================================================================
    # TESTS 56-70 : PILIER 7 (Avances & Acomptes 4191 / 4091 / 421)
    # =========================================================================
    for m in range(56, 71):
        mod3 = (m - 56) % 3
        if mod3 == 0:
            cpt, fx, lbl, src = "4191", "ENTREE", f"Client {m} - Acompte commande", "WAVE_BUSINESS"
        elif mod3 == 1:
            cpt, fx, lbl, src = "4091", "SORTIE", f"Fournisseur {m} - Avance", "ESPECES"
        else:
            cpt, fx, lbl, src = "421", "SORTIE", f"Employé {m} - Avance salaire", "ESPECES"
        op_av = {
            "type_flux": fx,
            "libelle": lbl,
            "libelle_base": lbl,
            "montant_fcfa": 10000,
            "compte_syscohada": cpt,
            "source_paiement": src,
            "source_mentionnee": True,
            "date_operation": today,
        }
        res = finaliser_operation_locale(phone, f"{lbl} 10000 F", op_av, "fr")
        assert isinstance(res, str) and len(res) > 0, f"Test {m} failed: {res}"
        passed += 1

    # =========================================================================
    # TESTS 71-85 : PILIER 5 (Immobilisations SYSCOHADA Classe 2)
    # =========================================================================
    immo_cpts = [("241", "Machine presse"), ("244", "Ordinateur Dell"), ("245", "Moto livraison")]
    for n in range(71, 86):
        cpt, lbl = immo_cpts[(n - 71) % len(immo_cpts)]
        op_im = {
            "type_flux": "SORTIE",
            "libelle": f"{lbl} #{n}",
            "libelle_base": f"{lbl} #{n}",
            "montant_fcfa": 350000,
            "compte_syscohada": cpt,
            "source_paiement": "BANQUE",
            "source_mentionnee": True,
            "besoin_justificatif": True,
            "date_operation": today,
        }
        res = finaliser_operation_locale(phone, f"Achat {lbl} 350000 F", op_im, "fr")
        assert isinstance(res, str) and len(res) > 0, f"Test {n} failed: {res}"
        passed += 1

    # =========================================================================
    # TESTS 86-95 : PILIER 3 (Virements internes & Retraits 585)
    # =========================================================================
    for p_idx in range(86, 96):
        op_tr = {
            "type_flux": "TRANSFERT",
            "libelle": f"Virement interne #{p_idx} Wave -> Caisse",
            "libelle_base": f"Virement interne #{p_idx} Wave -> Caisse",
            "montant_fcfa": 25000,
            "compte_syscohada": "585",
            "source_paiement": "WAVE_BUSINESS",
            "source_mentionnee": True,
            "besoin_justificatif": False,
            "date_operation": today,
        }
        res = finaliser_operation_locale(phone, f"Transfert Wave vers Caisse 25000 F", op_tr, "fr")
        assert isinstance(res, str) and len(res) > 0, f"Test {p_idx} failed: {res}"
        passed += 1

    # =========================================================================
    # TESTS 96-100 : Routes PME (Registre, États, Stock, Carnets) + Vitesse + Live Lock
    # =========================================================================
    client = TestClient(app)

    # Test 96 : /api/pme/journal-data (Registre + États + Trésorerie + Immobilisations + Avances)
    t0 = time.perf_counter()
    rj = client.get(f"/api/pme/journal-data?phone={phone}")
    dt_journal_ms = (time.perf_counter() - t0) * 1000.0
    assert rj.status_code == 200
    dj = rj.json()
    assert dj["status"] == "success"
    pme = dj["pme"]
    assert len(pme["ecritures"]) >= 60, f"Expected >=60 ecritures, got {len(pme['ecritures'])}"
    assert len(pme["tableau_amortissement"]) == 15, f"Expected 15 immo, got {len(pme['tableau_amortissement'])}"
    assert pme["immobilisations_brut_total"] == 15 * 350000
    assert pme["etats_tiers_smt"]["passif_circulant"]["avances_clients_4191"] > 0
    assert pme["etats_tiers_smt"]["actif_circulant"]["avances_fournisseurs_4091"] > 0
    passed += 1

    # Test 97 : /api/stock-catalogue (Stock déduit automatiquement par les ventes)
    t0 = time.perf_counter()
    rs = client.get(f"/api/stock-catalogue?phone={phone}")
    dt_stock_ms = (time.perf_counter() - t0) * 1000.0
    assert rs.status_code == 200
    ds = rs.json()
    arts = {a["produit"]: a for a in ds.get("articles") or []}
    assert arts["Farine 25kg"]["quantite"] == 182, f"Expected 182 Farine, got {arts['Farine 25kg']['quantite']}"
    assert arts["Lait Bidon"]["quantite"] == 140, f"Expected 140 Lait, got {arts['Lait Bidon']['quantite']}"
    passed += 1

    # Test 98 : /api/carnet-dettes (15 dettes/créances visibles)
    t0 = time.perf_counter()
    rc = client.get(f"/api/carnet-dettes?phone={phone}")
    dt_carnet_ms = (time.perf_counter() - t0) * 1000.0
    assert rc.status_code == 200
    dc_json = rc.json()
    assert len(dc_json.get("items") or dc_json.get("dettes_creances") or []) >= 15
    passed += 1

    # Test 99 : Vitesse fulgurante (30 requêtes consécutives < 250 ms/req en moyenne)
    t_bench0 = time.perf_counter()
    for _ in range(30):
        r_fast = client.get(f"/api/pme/journal-data?phone={phone}")
        assert r_fast.status_code == 200
    avg_ms = ((time.perf_counter() - t_bench0) * 1000.0) / 30.0
    assert avg_ms < 250.0, f"Slow DB/RAM response: {avg_ms:.2f}ms"
    passed += 1

    # Test 100 : Verrou Live Audio 48kHz / 10ms fade-in / NON_BLOCKING / VAD
    live_src = (ROOT / "chat_grow" / "live_pipecat_agent.py").read_text(encoding="utf-8")
    assert "48000" in live_src
    assert "n_ramp" in live_src
    assert "NON_BLOCKING" in live_src
    assert "AutomaticActivityDetection" in live_src
    assert "SessionResumptionConfig" in live_src
    passed += 1

    # Cleanup
    if sp:
        try:
            sp.table("dettes_creances").delete().eq("entreprise_id", ent_id).execute()
            sp.table("transactions").delete().eq("entreprise_id", ent_id).execute()
            sp.table("entreprises").delete().eq("id", ent_id).execute()
        except Exception:
            pass
    conn = get_sqlite_conn()
    try:
        conn.execute("DELETE FROM transactions WHERE entreprise_id = ? OR entreprise_id IN (SELECT id FROM entreprises WHERE telephone_whatsapp = ?)", (ent_id, phone))
        conn.execute("DELETE FROM entreprises WHERE telephone_whatsapp = ? OR id = ?", (phone, ent_id))
        conn.commit()
    finally:
        conn.close()

    total_ms = (time.perf_counter() - t_start_all) * 1000.0
    print(
        f"ALL_100_PILLARS_LIVE_E2E_PASSED={passed}/100 "
        f"| total_ms={total_ms:.1f}ms "
        f"| journal_ms={dt_journal_ms:.1f}ms "
        f"| stock_ms={dt_stock_ms:.1f}ms "
        f"| carnet_ms={dt_carnet_ms:.1f}ms "
        f"| avg_30_reads_ms={avg_ms:.2f}ms"
    )


if __name__ == "__main__":
    run_100_tests()
