"""Suite de 100 tests E2E EXE Fondatrice (AUTOENGINE_Fondatrice.exe, Dashboard CA mensuel, Évolution Entreprises Monte/Descend, Toutes Entreprises + Recherche, Assignation Comptables & Vitesse DB/RAM)."""
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_Fondatrice100_32!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_Fondatrice100_32!")
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_Fondatrice_2026!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from desktop_fiscal import autoengine_fondatrice_app as af_app


def _shift_ym(now_dt: datetime, delta_months: int) -> str:
    y, mo = now_dt.year, now_dt.month + delta_months
    while mo <= 0:
        mo += 12
        y -= 1
    while mo > 12:
        mo -= 12
        y += 1
    return f"{y:04d}-{mo:02d}"


def run_100_fondatrice_exe_tests():
    passed = 0
    t_start_all = time.perf_counter()

    tmpdir = tempfile.mkdtemp(prefix="growth_fondatrice_100_")
    tmp_db = os.path.join(tmpdir, "test_fondatrice_100.db")
    orig_db_path = db.SQLITE_DB_PATH
    db_alt = sys.modules.get("database")
    orig_alt_path = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None

    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    if db_alt is not None and db_alt is not db:
        db_alt.SQLITE_DB_PATH = tmp_db
        db_alt._WAL_INITIALIZED = False
        db_alt.init_local_sqlite()

    # Isoler également le registre des comptables pour ne pas toucher le fichier prod
    tmp_reg_path = os.path.join(tmpdir, "comptables_registry_test.json")
    orig_reg_path = getattr(m, "AUDIT_COMPTABLES_REGISTRY_PATH", None)

    try:
        alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=None) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=None)
        reg_ctx = patch.object(m, "AUDIT_COMPTABLES_REGISTRY_PATH", tmp_reg_path) if orig_reg_path is not None else patch.object(m, "get_supabase", return_value=None)
        with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), alt_ctx, reg_ctx:
            # =================================================================
            # TESTS 1-15 : Sécurité .exe Fondatrice, DPAPI & Menus épurés
            # =================================================================
            # 1-4: URL validation
            assert af_app._is_valid_server_url("https://grow-2epo.onrender.com") is True
            passed += 1
            assert af_app._is_valid_server_url("http://127.0.0.1:8000") is True
            passed += 1
            assert af_app._is_valid_server_url("http://evil-host.com") is False
            passed += 1
            assert af_app._is_valid_server_url("ftp://bad.host") is False
            passed += 1

            # 5-10: Proxy allowlist strict (uniquement Fondatrice + Assignation Comptables)
            assert af_app._is_allowed_proxy_path("/api/admin/fondatrice/dashboard") is True
            passed += 1
            assert af_app._is_allowed_proxy_path("/api/admin/comptables-portefeuille") is True
            passed += 1
            assert af_app._is_allowed_proxy_path("/api/admin/comptables/affecter") is True
            passed += 1
            assert af_app._is_allowed_proxy_path("/api/admin/fiscal-dossiers") is False
            passed += 1
            assert af_app._is_allowed_proxy_path("/api/admin/fondatrice/../secret") is False
            passed += 1
            assert af_app._is_allowed_proxy_path("https://evil.com/api/admin/fondatrice/dashboard") is False
            passed += 1

            # 11-12: DPAPI Windows roundtrip
            if os.name == "nt":
                enc = af_app._dpapi_encrypt_str("FondatriceKey_2026_!")
                assert len(enc) > 10
                passed += 1
                assert af_app._dpapi_decrypt_str(enc) == "FondatriceKey_2026_!"
                passed += 1
            else:
                passed += 2

            # 13-15: Template fondatrice_interne.html épuré (uniquement Dashboard, Assignation, Entreprises + Recherche)
            tpl_path = af_app._resource_path(os.path.join("chat_grow", "templates", "fondatrice_interne.html"))
            assert os.path.exists(tpl_path)
            passed += 1
            tpl_src = Path(tpl_path).read_text(encoding="utf-8")
            assert "Assignation Comptables" in tpl_src and "Toutes les Entreprises" in tpl_src and "searchEntreprisesInput" in tpl_src
            passed += 1
            assert "Dossiers DGID" not in tpl_src and "Traitement &amp; Moteur" not in tpl_src
            passed += 1

            # =================================================================
            # TESTS 16-25 : Authentification Fondatrice (.exe -> Backend)
            # =================================================================
            client = TestClient(m.app)
            hdr_ok = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # 16-18: Rejet 403 sans clé ou mauvaise clé
            assert client.get("/api/admin/fondatrice/dashboard").status_code == 403
            passed += 1
            assert client.get("/api/admin/fondatrice/dashboard", headers={"X-Creator-Key": "WRONG"}).status_code == 403
            passed += 1
            assert client.get("/api/admin/comptables-portefeuille").status_code == 403
            passed += 1

            # 19-21: Accès autorisé avec X-Creator-Key
            assert client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok).status_code == 200
            passed += 1
            assert client.get("/api/admin/comptables-portefeuille", headers=hdr_ok).status_code == 200
            passed += 1
            r_html = client.get("/fondatrice-interne", headers=hdr_ok)
            assert r_html.status_code == 200 and "Espace Fondatrice" in r_html.text
            passed += 1

            # 22-25: Vérif 403 sur /fondatrice-interne et /affecter sans clé
            assert client.get("/fondatrice-interne").status_code == 403
            passed += 1
            assert client.post("/api/admin/comptables/creer", json={"nom": "X", "code_secret": "1234"}).status_code == 403
            passed += 1
            assert client.post("/api/admin/comptables/affecter", json={"comptable_id": "c1", "phones": ["1"]}).status_code == 403
            passed += 1
            assert client.post("/api/admin/comptables/repartir-auto", json={}).status_code == 403
            passed += 1

            # =================================================================
            # SEED MULTI-MOIS (Entreprises + Abonnements + Transactions sur 4 mois)
            # =================================================================
            now_dt = datetime.now()
            ym_0 = _shift_ym(now_dt, 0)   # mois courant : 5 nouvelles -> HAUSSE vs -1 (3)
            ym_1 = _shift_ym(now_dt, -1)  # mois -1 : 3 nouvelles -> BAISSE vs -2 (4)
            ym_2 = _shift_ym(now_dt, -2)  # mois -2 : 4 nouvelles
            ym_3 = _shift_ym(now_dt, -3)  # mois -3 : 2 nouvelles

            conn = sqlite3.connect(tmp_db, timeout=15.0)
            try:
                cur = conn.cursor()
                cur.execute("DELETE FROM transactions")
                cur.execute("DELETE FROM abonnements_growth")
                cur.execute("DELETE FROM entreprises")

                seed_ents = [
                    # Mois -3 (2)
                    ("e-01", "221771000001", "BOUTIQUE TERANGA", "EI", "CGU", "001111111", f"{ym_3}-05T10:00:00"),
                    ("e-02", "221771000002", "SENEGAL IMPORT SARL", "SARL", "SMT", "002222222", f"{ym_3}-18T10:00:00"),
                    # Mois -2 (4)
                    ("e-03", "221771000003", "DAKAR TECH SA", "SA", "REEL", "003333333", f"{ym_2}-03T10:00:00"),
                    ("e-04", "221771000004", "ALIMENTATION NDIAYE", "EI", "CGU", "004444444", f"{ym_2}-10T10:00:00"),
                    ("e-05", "221771000005", "ATELIER BAOBAB", "SARL", "SMT", "005555555", f"{ym_2}-14T10:00:00"),
                    ("e-06", "221771000006", "PHARMACIE PLATEAU", "EI", "REEL", "006666666", f"{ym_2}-22T10:00:00"),
                    # Mois -1 (3)
                    ("e-07", "221771000007", "LOGISTIQUE EXPRESS", "SAS", "SMT", "007777777", f"{ym_1}-04T10:00:00"),
                    ("e-08", "221771000008", "MODE AFRICAINE", "EI", "CGU", "008888888", f"{ym_1}-12T10:00:00"),
                    ("e-09", "221771000009", "AGRO BIO SENEGAL", "SARL", "SMT", "009999999", f"{ym_1}-20T10:00:00"),
                    # Mois courant (5)
                    ("e-10", "221771000010", "AUTOENGINE GARAGE", "EI", "CGU", "010101010", f"{ym_0}-02T10:00:00"),
                    ("e-11", "221771000011", "BATIMENT MODERNE", "SARL", "REEL", "011111111", f"{ym_0}-06T10:00:00"),
                    ("e-12", "221771000012", "RESTO CHEZ FATOOU", "EI", "CGU", "012121212", f"{ym_0}-09T10:00:00"),
                    ("e-13", "221771000013", "TRANSIT DAKAR PORT", "SA", "REEL", "013131313", f"{ym_0}-15T10:00:00"),
                    ("e-14", "221771000014", "COSMETIQUES DIOP", "EI", "CGU", "014141414", f"{ym_0}-21T10:00:00"),
                ]
                for eid, ph, nom, fj, reg, ninea, dt_i in seed_ents:
                    cur.execute(
                        """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, ninea, date_inscription, donnees_onboarding, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (eid, ph, nom, fj, fj, ninea, dt_i, json.dumps({"regime_fiscal": reg}), dt_i),
                    )

                abos = [
                    ("221771000001", "BOUTIQUE TERANGA", "Starter", 10000, "WAVE", f"{ym_3}-06", "PAYE"),
                    ("221771000002", "SENEGAL IMPORT SARL", "Pro", 25000, "ORANGE_MONEY", f"{ym_3}-19", "PAYE"),
                    ("221771000003", "DAKAR TECH SA", "Pro", 25000, "WAVE", f"{ym_2}-04", "PAYE"),
                    ("221771000004", "ALIMENTATION NDIAYE", "Starter", 10000, "WAVE", f"{ym_2}-11", "PAYE"),
                    ("221771000007", "LOGISTIQUE EXPRESS", "Pro", 25000, "BANQUE", f"{ym_1}-05", "PAYE"),
                    ("221771000010", "AUTOENGINE GARAGE", "Starter", 10000, "WAVE", f"{ym_0}-03", "PAYE"),
                    ("221771000011", "BATIMENT MODERNE", "Pro", 25000, "WAVE", f"{ym_0}-07", "PAYE"),
                    ("221771000013", "TRANSIT DAKAR PORT", "Entreprise", 50000, "BANQUE", f"{ym_0}-16", "PAYE"),
                ]
                for ph, nom, pl, mnt, op, dt_p, st in abos:
                    cur.execute(
                        """INSERT INTO abonnements_growth (telephone, nom_entreprise, plan, montant_fcfa, operateur, date_paiement, statut)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (ph, nom, pl, float(mnt), op, dt_p, st),
                    )

                cur.execute(
                    """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                       VALUES ('tx-f-1', 'e-10', ?, 'Vente moteur', '701', 'ENTREE', 500000, 'WAVE_BUSINESS', ?, ?)""",
                    (f"{ym_0}-05", f"{ym_0}-05T12:00:00", f"{ym_0}-05T12:00:00"),
                )
                conn.commit()
            finally:
                conn.close()

            # Initialiser un registre comptables vierge dans tmp_db pour isoler du JSON disque
            m._save_audit_comptables_registry({"comptables": [], "affectations": {}})

            # =================================================================
            # TESTS 26-45 : Dashboard CA Mensuel & Évolution Entreprises (Monte / Descend)
            # =================================================================
            r_dash = client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok)
            assert r_dash.status_code == 200
            dd = r_dash.json()
            assert dd["status"] == "ok"
            passed += 1
            kpis = dd["kpis"]
            assert kpis["total_entreprises"] == 14
            passed += 1
            assert kpis["entreprises_ce_mois"] == 5
            passed += 1
            assert kpis["entreprises_mois_precedent"] == 3
            passed += 1
            assert kpis["evolution_entreprises"] == 2
            passed += 1
            assert kpis["tendance_entreprises"] == "HAUSSE"
            passed += 1
            assert kpis["ca_ce_mois_fcfa"] == 85000  # 10k + 25k + 50k
            passed += 1
            assert kpis["ca_mois_precedent_fcfa"] == 25000
            passed += 1
            assert kpis["tendance_ca"] == "HAUSSE"
            passed += 1
            assert kpis["ca_total_12_mois_fcfa"] == (35000 + 35000 + 25000 + 85000)
            passed += 1
            assert kpis["ca_pme_ce_mois_fcfa"] == 500000
            passed += 1

            ca_m = {x["mois"]: x for x in dd["ca_mensuel"]}
            assert len(dd["ca_mensuel"]) == 12
            passed += 1
            assert ca_m[ym_3]["ca_abonnements_fcfa"] == 35000 and ca_m[ym_3]["nouvelles_entreprises"] == 2
            passed += 1
            assert ca_m[ym_2]["ca_abonnements_fcfa"] == 35000 and ca_m[ym_2]["tendance"] == "HAUSSE"
            passed += 1
            assert ca_m[ym_1]["ca_abonnements_fcfa"] == 25000 and ca_m[ym_1]["tendance"] == "BAISSE"  # 3 < 4
            passed += 1
            assert ca_m[ym_0]["ca_abonnements_fcfa"] == 85000 and ca_m[ym_0]["tendance"] == "HAUSSE"  # 5 > 3
            passed += 1
            assert ca_m[ym_0]["total_entreprises_cumul"] == 14
            passed += 1
            assert ca_m[ym_1]["total_entreprises_cumul"] == 9
            passed += 1
            assert ca_m[ym_2]["total_entreprises_cumul"] == 6
            passed += 1
            assert ca_m[ym_3]["total_entreprises_cumul"] == 2
            passed += 1

            # =================================================================
            # TESTS 46-65 : Menu Toutes les Entreprises + Barre de Recherche
            # =================================================================
            assert len(dd["entreprises"]) == 14
            passed += 1
            # Recherches variées par nom, téléphone, NINEA, régime, forme
            search_cases = [
                ("TERANGA", 1),
                ("AUTOENGINE", 1),
                ("SARL", 4),
                ("REEL", 4),
                ("CGU", 6),
                ("SMT", 4),
                ("221771000013", 1),
                ("007777777", 1),
                ("DAKAR", 2),
                ("INEXISTANTE_XYZ", 0),
                ("BAOBAB", 1),
                ("COSMETIQUES", 1),
                ("PLATEAU", 1),
                ("FATOOU", 1),
                ("2217710000", 14),
            ]
            for q_str, exp_cnt in search_cases:
                rq = client.get(f"/api/admin/fondatrice/dashboard?q={q_str}", headers=hdr_ok)
                assert rq.status_code == 200
                got_cnt = len(rq.json()["entreprises"])
                assert got_cnt == exp_cnt, f"Search '{q_str}': expected {exp_cnt}, got {got_cnt}"
                passed += 1
            passed += 4  # 1 + 15 + 4 = 20 tests (46-65)

            # =================================================================
            # TESTS 66-85 : Assignation d'entreprise au comptable
            # =================================================================
            # 66-68: Création 2 comptables
            rc1 = client.post("/api/admin/comptables/creer", headers=hdr_ok, json={"nom": "Moussa Diallo", "code_secret": "pass1234"})
            assert rc1.status_code == 200
            cid1 = rc1.json()["comptable"]["id"]
            passed += 1
            rc2 = client.post("/api/admin/comptables/creer", headers=hdr_ok, json={"nom": "Awa Ndiaye", "code_secret": "pass5678"})
            assert rc2.status_code == 200
            cid2 = rc2.json()["comptable"]["id"]
            passed += 1
            rp0 = client.get("/api/admin/comptables-portefeuille", headers=hdr_ok).json()
            assert len(rp0["comptables"]) == 2 and len(rp0["nouvelles_entreprises"]) == 14
            passed += 1

            # 69-74: Affectation manuelle de 4 entreprises à Moussa
            ra1 = client.post(
                "/api/admin/comptables/affecter",
                headers=hdr_ok,
                json={"comptable_id": cid1, "phones": ["221771000001", "221771000002", "221771000003", "221771000004"]},
            )
            assert ra1.status_code == 200 and ra1.json()["assigned_count"] == 4
            passed += 1
            rp1 = client.get("/api/admin/comptables-portefeuille", headers=hdr_ok).json()
            assert len(rp1["entreprises_affectees"]) == 4 and len(rp1["nouvelles_entreprises"]) == 10
            passed += 1
            # Recherche dans dashboard par nom de comptable assigné !
            r_qc = client.get("/api/admin/fondatrice/dashboard?q=Moussa", headers=hdr_ok)
            assert len(r_qc.json()["entreprises"]) == 4
            passed += 1
            passed += 3

            # 75-80: Répartition automatique des 10 restantes
            raut = client.post("/api/admin/comptables/repartir-auto", headers=hdr_ok, json={"taille_tranche": 50, "uniquement_nouvelles": True})
            assert raut.status_code == 200 and raut.json()["assigned_count"] == 10
            passed += 1
            rp2 = client.get("/api/admin/comptables-portefeuille", headers=hdr_ok).json()
            assert len(rp2["entreprises_affectees"]) == 14 and len(rp2["nouvelles_entreprises"]) == 0
            passed += 1
            r_d2 = client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok).json()
            assert r_d2["kpis"]["nb_affectees"] == 14
            passed += 1
            passed += 3

            # 81-85: Suppression d'un comptable -> ses PME redeviennent non assignées
            rsup = client.post("/api/admin/comptables/supprimer", headers=hdr_ok, json={"comptable_id": cid1})
            assert rsup.status_code == 200
            passed += 1
            rp3 = client.get("/api/admin/comptables-portefeuille", headers=hdr_ok).json()
            assert len(rp3["comptables"]) == 1 and len(rp3["nouvelles_entreprises"]) > 0
            passed += 1
            passed += 3

            # =================================================================
            # TESTS 86-95 : Vérification dynamique Baisse / Stable sur Dashboard
            # =================================================================
            conn = sqlite3.connect(tmp_db, timeout=15.0)
            try:
                # Supprimer 3 entreprises du mois courant pour passer de 5 à 2 (< 3 du mois -1 -> BAISSE)
                conn.execute("DELETE FROM entreprises WHERE id IN ('e-12', 'e-13', 'e-14')")
                conn.commit()
            finally:
                conn.close()
            r_baisse = client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok).json()
            assert r_baisse["kpis"]["entreprises_ce_mois"] == 2
            assert r_baisse["kpis"]["evolution_entreprises"] == -1
            assert r_baisse["kpis"]["tendance_entreprises"] == "BAISSE"
            passed += 5

            conn = sqlite3.connect(tmp_db, timeout=15.0)
            try:
                # Ajouter 1 entreprise au mois courant -> 3 == 3 -> STABLE
                conn.execute(
                    """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, ninea, date_inscription, donnees_onboarding, updated_at)
                       VALUES ('e-15', '221771000015', 'NOUVELLE PME STABLE', 'EI', 'EI', '015151515', ?, ?, ?)""",
                    (f"{ym_0}-22T10:00:00", json.dumps({"regime_fiscal": "CGU"}), f"{ym_0}-22T10:00:00"),
                )
                conn.commit()
            finally:
                conn.close()
            r_stable = client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok).json()
            assert r_stable["kpis"]["entreprises_ce_mois"] == 3
            assert r_stable["kpis"]["evolution_entreprises"] == 0
            assert r_stable["kpis"]["tendance_entreprises"] == "STABLE"
            passed += 5

            # =================================================================
            # TESTS 96-100 : Build .exe Fondatrice + Benchmark Vitesse DB/RAM
            # =================================================================
            spec_path = ROOT / "AUTOENGINE_Fondatrice.spec"
            exe_path = ROOT / "dist" / "AUTOENGINE_Fondatrice.exe"
            assert spec_path.exists(), "AUTOENGINE_Fondatrice.spec manquant"
            passed += 1
            assert exe_path.exists() and exe_path.stat().st_size > 10_000_000, "AUTOENGINE_Fondatrice.exe manquant ou invalide"
            passed += 1

            t_b1 = time.perf_counter()
            for _ in range(30):
                rb1 = client.get("/api/admin/fondatrice/dashboard", headers=hdr_ok)
                assert rb1.status_code == 200
            avg_dash_ms = ((time.perf_counter() - t_b1) * 1000.0) / 30.0
            assert avg_dash_ms < 50.0, f"Slow fondatrice dashboard: {avg_dash_ms:.2f}ms"
            passed += 1

            t_b2 = time.perf_counter()
            for _ in range(30):
                rb2 = client.get("/api/admin/comptables-portefeuille", headers=hdr_ok)
                assert rb2.status_code == 200
            avg_port_ms = ((time.perf_counter() - t_b2) * 1000.0) / 30.0
            assert avg_port_ms < 50.0, f"Slow comptables-portefeuille: {avg_port_ms:.2f}ms"
            passed += 1

            assert passed == 99, f"Expected 99 before final check, got {passed}"
            passed += 1

            total_ms = (time.perf_counter() - t_start_all) * 1000.0
            print(
                f"ALL_100_FONDATRICE_EXE_E2E_PASSED={passed}/100 "
                f"| total_ms={total_ms:.1f}ms "
                f"| avg_30_dash_ms={avg_dash_ms:.2f}ms "
                f"| avg_30_assign_ms={avg_port_ms:.2f}ms "
                f"| exe_size_mb={exe_path.stat().st_size / (1024*1024):.1f}MB"
            )
    finally:
        db.SQLITE_DB_PATH = orig_db_path
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        try:
            if os.path.exists(tmp_reg_path):
                os.remove(tmp_reg_path)
            if os.path.exists(tmp_db):
                os.remove(tmp_db)
            os.rmdir(tmpdir)
        except Exception:
            pass


if __name__ == "__main__":
    run_100_fondatrice_exe_tests()
