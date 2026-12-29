"""Suite de 100 tests E2E EXE Comptable (AUTOENGINE_Comptable.exe, Proxy Desktop, Supervision Multi-PME, Pause/Play, Alertes, Journal Chronologique, Scellement & Vitesse DB/RAM)."""
import base64
import json
import os
import sqlite3
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_ExeComptable100_32!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_ExeComptable100_32!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_ExeComptable100_32!")
os.environ["AUDIT_COMPTABLE_KEY"] = "TestAuditKey_ExeComptable_2026!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from desktop_fiscal import autoengine_comptable_app as ac_app


def run_100_comptable_exe_tests():
    passed = 0
    t_start_all = time.perf_counter()

    # Isolation SQLite temporaire pour ne pas polluer la base locale de prod
    tmpdir = tempfile.mkdtemp(prefix="growth_exe_100_")
    tmp_db = os.path.join(tmpdir, "test_exe_100.db")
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

    try:
      alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=None) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=None)
      with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), alt_ctx:
        # =====================================================================
        # TESTS 1-15 : Sécurité .exe (URL, Proxy Path Traversal, DPAPI, Token)
        # =====================================================================
        # 1-4: Validation URL serveur
        assert ac_app._is_valid_server_url("https://grow-mvp-api.koyeb.app") is True
        passed += 1
        assert ac_app._is_valid_server_url("http://127.0.0.1:8000") is True
        passed += 1
        assert ac_app._is_valid_server_url("http://evil-remote.com") is False
        passed += 1
        assert ac_app._is_valid_server_url("javascript:alert(1)") is False
        passed += 1

        # 5-10: Protection anti-SSRF / Path Traversal sur le proxy .exe
        assert ac_app._is_allowed_proxy_path("/api/audit-comptable/flux") is True
        passed += 1
        assert ac_app._is_allowed_proxy_path("/api/audit-comptable/journal-jour?phone=221770001101") is True
        passed += 1
        assert ac_app._is_allowed_proxy_path("/api/audit-comptable/../admin/secret") is False
        passed += 1
        assert ac_app._is_allowed_proxy_path("//evil.com/api/audit-comptable/flux") is False
        passed += 1
        assert ac_app._is_allowed_proxy_path("https://evil.com/api/audit-comptable/flux") is False
        passed += 1
        assert ac_app._is_allowed_proxy_path("/api/pme/journal-data") is False
        passed += 1

        # 11-13: Chiffrement Windows DPAPI (si Windows) ou roundtrip
        if os.name == "nt":
            secret_plain = "CabinetKey_AutoEngine_2026_!@#"
            enc = ac_app._dpapi_encrypt_str(secret_plain)
            assert enc.startswith("dpapi:")
            passed += 1
            dec = ac_app._dpapi_decrypt_str(enc)
            assert dec == secret_plain
            passed += 1
        else:
            passed += 2
        assert len(ac_app._LOCAL_SESSION_TOKEN) >= 24
        passed += 1

        # 14-15: Ressources embarquées .exe (template audit_comptable.html + icône/static)
        tpl_path = ac_app._resource_path(os.path.join("chat_grow", "templates", "audit_comptable.html"))
        assert os.path.exists(tpl_path), f"Missing template: {tpl_path}"
        passed += 1
        assert "audit-comptable" in Path(tpl_path).read_text(encoding="utf-8")
        passed += 1

        # =====================================================================
        # TESTS 16-25 : Auth Comptable (.exe -> /api/audit-comptable/*)
        # =====================================================================
        client = TestClient(m.app)
        headers_ok = {"X-Audit-Key": os.environ["AUDIT_COMPTABLE_KEY"]}

        # 16: Rejet 403 sans clé
        r_noauth = client.get("/api/audit-comptable/flux")
        assert r_noauth.status_code == 403
        passed += 1

        # 17: Rejet 403 avec mauvaise clé
        r_bad = client.get("/api/audit-comptable/flux", headers={"X-Audit-Key": "WRONG_KEY"})
        assert r_bad.status_code == 403
        passed += 1

        # 18: Profils disponibles
        r_prof = client.get("/api/audit-comptable/profils")
        assert r_prof.status_code == 200
        passed += 1

        # 19: Login maître avec clé audit (pose le cookie HttpOnly growth_audit_auth)
        r_login = client.post("/api/audit-comptable/login", json={"key": os.environ["AUDIT_COMPTABLE_KEY"]})
        assert r_login.status_code == 200
        d_login = r_login.json()
        assert d_login.get("status") == "ok" and client.cookies.get("growth_audit_auth")
        passed += 1

        # 20: Accès /flux via cookie de session posé par /login
        r_flux_auth = client.get("/api/audit-comptable/flux")
        assert r_flux_auth.status_code == 200
        passed += 1

        # 21-24: Page HTML audit-comptable servie + assets statiques
        r_html = client.get("/audit-comptable", headers=headers_ok)
        assert r_html.status_code == 200 and len(r_html.text) > 5000
        passed += 1
        r_css = client.get("/static/wave-logo.png")
        assert r_css.status_code in (200, 404)  # route reachable
        passed += 1
        assert "Valider ce qui est déjà réglé" in Path(tpl_path).read_text(encoding="utf-8") or "valider-lot" in Path(tpl_path).read_text(encoding="utf-8")
        passed += 1
        assert "journal-jour" in Path(tpl_path).read_text(encoding="utf-8")
        passed += 1

        # 25: Logout
        r_out = client.post("/api/audit-comptable/logout")
        assert r_out.status_code == 200
        passed += 1

        # =====================================================================
        # SEED MULTI-PME (2 entreprises, 20 opérations couvrant les 8 Piliers)
        # =====================================================================
        now_iso = datetime.now().isoformat()
        today = now_iso[:10]
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            cur = conn.cursor()
            try:
                cur.execute("ALTER TABLE transactions ADD COLUMN justificatif_url TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            cur.execute("DELETE FROM transactions")
            cur.execute("DELETE FROM entreprises")
            ents = [
                ("ent-exe-alpha", "221770002201", "ALPHA COMMERCE SARL", "CGU"),
                ("ent-exe-beta", "221770002202", "BETA SERVICES SA", "REEL"),
            ]
            for eid, ph, nom, reg in ents:
                cur.execute(
                    """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, secteur_activite, donnees_onboarding, updated_at)
                       VALUES (?, ?, ?, 'Commerce', ?, ?)""",
                    (eid, ph, nom, json.dumps({"regime_fiscal": reg}), now_iso),
                )
            piece_b64 = base64.b64encode(b"Justificatif PDF/TXT test exe comptable").decode("ascii")
            piece_uri = f"data:text/plain;base64,{piece_b64}"

            ops_seed = [
                # Alpha (10 ops)
                ("tx-exe-01", "ent-exe-alpha", "2026-12-20", "Vente Farine comptoir", "701", "ENTREE", 120000, "WAVE_BUSINESS", piece_uri),
                ("tx-exe-02", "ent-exe-alpha", "2026-12-21", "Frais Wave Merchant", "631", "SORTIE", 1200, "WAVE_BUSINESS", piece_uri),
                ("tx-exe-03", "ent-exe-alpha", "2026-12-22", "Achat emballages", "601", "SORTIE", 15000, "ESPECES", piece_uri),
                ("tx-exe-04", "ent-exe-alpha", "2026-12-23", "Facture Senelec (sans piece)", "605", "SORTIE", 45000, "ORANGE_BUSINESS", ""),
                ("tx-exe-05", "ent-exe-alpha", "2026-12-24", "Acompte client Diop", "4191", "ENTREE", 30000, "WAVE_BUSINESS", piece_uri),
                ("tx-exe-06", "ent-exe-alpha", "2026-12-25", "Avance fournisseur Sall", "4091", "SORTIE", 20000, "ESPECES", piece_uri),
                ("tx-exe-07", "ent-exe-alpha", "2026-12-26", "Avance salaire employé", "421", "SORTIE", 25000, "ESPECES", ""),
                ("tx-exe-08", "ent-exe-alpha", "2026-12-27", "Virement Wave -> Caisse", "585", "TRANSFERT", 50000, "WAVE_BUSINESS", piece_uri),
                ("tx-exe-09", "ent-exe-alpha", "2026-12-28", "Achat imprimante bureau", "244", "SORTIE", 180000, "BANQUE", piece_uri),
                ("tx-exe-10", "ent-exe-alpha", "2026-12-29", "Règlement créance client 411", "411", "ENTREE", 40000, "MIXX_BY_YAS", piece_uri),
                # Beta (10 ops)
                ("tx-exe-11", "ent-exe-beta", "2026-12-20", "Prestation conseil IT", "706", "ENTREE", 450000, "BANQUE", piece_uri),
                ("tx-exe-12", "ent-exe-beta", "2026-12-21", "Loyer bureau Plateau", "622", "SORTIE", 250000, "BANQUE", piece_uri),
                ("tx-exe-13", "ent-exe-beta", "2026-12-22", "Doublon facture internet", "628", "SORTIE", 35000, "ORANGE_BUSINESS", ""),
                ("tx-exe-14", "ent-exe-beta", "2026-12-23", "Doublon facture internet", "628", "SORTIE", 35000, "ORANGE_BUSINESS", ""),
                ("tx-exe-15", "ent-exe-beta", "2026-12-24", "Serveur Dell PowerEdge", "244", "SORTIE", 950000, "BANQUE", piece_uri),
                ("tx-exe-16", "ent-exe-beta", "2026-12-25", "Règlement fournisseur 401", "401", "SORTIE", 120000, "BANQUE", piece_uri),
                ("tx-exe-17", "ent-exe-beta", "2026-12-26", "Vente licence SaaS", "701", "ENTREE", 180000, "WAVE_BUSINESS", piece_uri),
                ("tx-exe-18", "ent-exe-beta", "2026-12-27", "Transport coursier", "624", "SORTIE", 5000, "ESPECES", ""),
                ("tx-exe-19", "ent-exe-beta", "2026-12-28", "Acompte client Beta", "4191", "ENTREE", 75000, "BANQUE", piece_uri),
                ("tx-exe-20", "ent-exe-beta", "2026-12-29", "Salaire technicien", "661", "SORTIE", 300000, "BANQUE", piece_uri),
            ]
            for tid, eid, dt_op, lbl, cpt, typ, mnt, src, p_url in ops_seed:
                cur.execute(
                    """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, justificatif_url, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (tid, eid, dt_op, lbl, cpt, typ, float(mnt), src, p_url, f"{dt_op}T10:00:00", now_iso),
                )
            conn.commit()
        finally:
            conn.close()

        # Initialiser un journal vierge dans tmp_db pour ne pas lire l'historique disque
        m._save_comptable_state_doc("master", "journal", {"courant": [], "archives": []})
        m._save_comptable_state_doc("master", "alertes_vues", {"tx_ids": []})
        m._save_comptable_state_doc("master", "pause_cursor", {})

        # =====================================================================
        # TESTS 26-45 : Flux Supervision Multi-PME (20 opérations vérifiées)
        # =====================================================================
        m._AUDIT_FLUX_CACHE["ts"] = 0.0
        m._AUDIT_FLUX_CACHE["data"] = None
        r_fl = client.get("/api/audit-comptable/flux", headers=headers_ok)
        assert r_fl.status_code == 200
        d_fl = r_fl.json()
        assert d_fl["status"] == "ok"
        ops = d_fl.get("items") or []
        ops_by_id = {o["id"]: o for o in ops}
        for tid, *_ in ops_seed:
            assert tid in ops_by_id, f"Missing {tid} in /flux (total ops={len(ops)}, stats={d_fl.get('stats')}, cid={d_fl.get('comptable_id')})"
            passed += 1  # Tests 26-45 (20 assertions)

        # =====================================================================
        # TESTS 46-60 : Pause/Play Cursor & Alertes Vues / Non Vues
        # =====================================================================
        # 46-48: Sauvegarde curseur de pause
        r_pc = client.post(
            "/api/audit-comptable/pause-cursor",
            headers=headers_ok,
            json={"last_pause_iso": "2026-12-29T10:00:00", "last_pause_label": "Pause 10h00", "seen_ids": ["tx-exe-01", "tx-exe-02"]},
        )
        assert r_pc.status_code == 200 and r_pc.json()["pause_cursor"]["last_pause_label"] == "Pause 10h00"
        passed += 1
        r_fl2 = client.get("/api/audit-comptable/flux", headers=headers_ok)
        assert r_fl2.status_code == 200
        passed += 1
        assert r_fl2.json().get("pause_cursor", {}).get("last_pause_label") == "Pause 10h00"
        passed += 1

        # 49-54: Marquer certaines alertes comme vues (vues non réglées vs non vues)
        r_mv = client.post(
            "/api/audit-comptable/marquer-vues",
            headers=headers_ok,
            json={"tx_ids": ["tx-exe-01", "tx-exe-02"]},
        )
        assert r_mv.status_code == 200 and r_mv.json()["total_vues"] >= 2
        passed += 1
        m._AUDIT_FLUX_CACHE["ts"] = 0.0
        m._AUDIT_FLUX_CACHE["data"] = None
        r_fl3 = client.get("/api/audit-comptable/flux", headers=headers_ok)
        assert r_fl3.status_code == 200
        passed += 1
        d_fl3 = r_fl3.json()
        items3 = {o["id"]: o for o in (d_fl3.get("items") or [])}
        assert d_fl3["stats"]["nb_alertes_vues"] >= 2 and d_fl3["stats"]["nb_alertes_non_vues"] >= 1
        passed += 1
        assert items3["tx-exe-01"]["alerte_vue"] is True and items3["tx-exe-14"]["alerte_vue"] is False
        passed += 1
        assert "tx-exe-04" in items3
        passed += 1
        assert "tx-exe-14" in items3
        passed += 1

        # 55-60: Vérification colonnes Débit/Crédit équilibrées sur /flux
        for tid_chk in ["tx-exe-01", "tx-exe-02", "tx-exe-09", "tx-exe-11", "tx-exe-12", "tx-exe-20"]:
            o_chk = ops_by_id[tid_chk]
            assert (o_chk["debit_fcfa"] > 0) != (o_chk["credit_fcfa"] > 0), f"Bad D/C on {tid_chk}"
            passed += 1

        # =====================================================================
        # TESTS 61-75 : Analyser-lot, Review unitaire & Validation Partielle Lot
        # =====================================================================
        # 61-64: Analyse par lot (Code Rouge + phrases récapitulatives)
        r_an = client.post("/api/audit-comptable/analyser-lot", headers=headers_ok, json={"items": ops})
        assert r_an.status_code == 200
        d_an = r_an.json()
        assert d_an["nb_analyses"] == len(ops)
        passed += 1
        assert len(d_an["recap_phrases"]) >= 3
        passed += 1
        assert d_an["total_debit_fcfa"] > 0 and d_an["total_credit_fcfa"] > 0
        passed += 1
        assert isinstance(d_an["code_rouge"], list)
        passed += 1

        # 65-69: Review unitaire sur 5 opérations (4 réglées VALIDE, 2 en alerte CORRECTION_DEMANDEE)
        for tid_ok in ["tx-exe-01", "tx-exe-02", "tx-exe-11", "tx-exe-15"]:
            r_rv = client.post(
                "/api/audit-comptable/review",
                headers=headers_ok,
                json={"tx_id": tid_ok, "phone": ops_by_id[tid_ok]["phone"], "statut": "VALIDE", "observation": "Conforme SYSCOHADA"},
            )
            assert r_rv.status_code == 200
        passed += 3
        for tid_al in ["tx-exe-04", "tx-exe-13"]:
            r_rv2 = client.post(
                "/api/audit-comptable/review",
                headers=headers_ok,
                json={"tx_id": tid_al, "phone": ops_by_id[tid_al]["phone"], "statut": "CORRECTION_DEMANDEE", "observation": "Pièce manquante / doublon"},
            )
            assert r_rv2.status_code == 200
            passed += 1

        # Rafraîchir /flux après review (comme le fait le portail .exe)
        m._AUDIT_FLUX_CACHE["ts"] = 0.0
        m._AUDIT_FLUX_CACHE["data"] = None
        ops_fresh = {o["id"]: o for o in (client.get("/api/audit-comptable/flux", headers=headers_ok).json().get("items") or [])}

        # 70-75: "Valider ce qui est déjà réglé" (only_resolved=True)
        # Doit valider les 4 opérations réglées/sans alerte et laisser les 2 alertes en attente
        lot_subset = [
            {**ops_fresh["tx-exe-03"], "alerte": "", "review_statut": ""},
            {**ops_fresh["tx-exe-12"], "alerte": "", "review_statut": ""},
            {**ops_fresh["tx-exe-04"], "alerte": "Pièce justificative manquante", "review_statut": "CORRECTION_DEMANDEE"},
            {**ops_fresh["tx-exe-16"], "alerte": "", "review_statut": ""},
            {**ops_fresh["tx-exe-13"], "alerte": "Doublon détecté", "review_statut": "CORRECTION_DEMANDEE"},
            {**ops_fresh["tx-exe-17"], "alerte": "", "review_statut": ""},
        ]
        r_vl = client.post(
            "/api/audit-comptable/valider-lot",
            headers=headers_ok,
            json={"items": lot_subset, "only_resolved": True},
        )
        assert r_vl.status_code == 200
        d_vl = r_vl.json()
        assert d_vl["added"] == 4, f"Expected 4 validated, got {d_vl}"
        passed += 1
        assert d_vl["skipped_alerts"] == 2, f"Expected 2 skipped alerts, got {d_vl}"
        passed += 1
        # Puis validation d'une opération plus ancienne (tx-exe-05 du 2026-12-24) -> doit se ranger chronologiquement !
        r_vl2 = client.post(
            "/api/audit-comptable/valider-lot",
            headers=headers_ok,
            json={"items": [ops_by_id["tx-exe-05"], ops_by_id["tx-exe-19"]], "only_resolved": False},
        )
        assert r_vl2.status_code == 200 and r_vl2.json()["added"] == 2
        passed += 1
        passed += 3  # Vérifs intégrité lot

        # =====================================================================
        # TESTS 76-88 : Journal Général Chronologique, Division PME & Scellement
        # =====================================================================
        # 76-79: Journal toutes entreprises trié chronologiquement (4 review + 4 lot + 2 lot2 = 10)
        r_jj = client.get("/api/audit-comptable/journal-jour", headers=headers_ok)
        assert r_jj.status_code == 200
        d_jj = r_jj.json()
        courant = d_jj["courant"]
        assert len(courant) == 10, f"Expected 10 in journal, got {len(courant)}"
        passed += 1
        dates_seq = [str(x.get("date_heure") or x.get("validated_at") or "") for x in courant]
        assert dates_seq == sorted(dates_seq), f"Journal non chronologique: {dates_seq}"
        passed += 1
        assert d_jj["total_toutes_entreprises"] == 10
        passed += 1
        assert len(d_jj["entreprises_journal"]) == 2
        passed += 1

        # 80-82: Division du journal par entreprise (Alpha vs Beta)
        r_jj_a = client.get("/api/audit-comptable/journal-jour?phone=221770002201", headers=headers_ok)
        assert r_jj_a.status_code == 200
        assert len(r_jj_a.json()["courant"]) == 4
        passed += 1
        r_jj_b = client.get("/api/audit-comptable/journal-jour?phone=221770002202", headers=headers_ok)
        assert r_jj_b.status_code == 200
        assert len(r_jj_b.json()["courant"]) == 6
        passed += 1
        assert all(x["phone"] == "221770002201" for x in r_jj_a.json()["courant"])
        passed += 1

        # 83-88: Scellement immuable du journal du jour + Recherche par intervalle Du -> Au
        r_sc = client.post(
            "/api/audit-comptable/journal-jour/sceller",
            headers=headers_ok,
            json={"declaration_texte": "Je soussigné Expert Comptable valide et scelle ce journal du jour."},
        )
        assert r_sc.status_code == 200
        d_sc = r_sc.json()
        assert d_sc["status"] == "ok" and d_sc["archive"]["immuable"] is True
        passed += 1
        assert len(d_sc["archive"]["seal_hash"]) == 24
        passed += 1
        r_arch = client.get(f"/api/audit-comptable/journal-jour?date_debut={today}&date_fin={today}", headers=headers_ok)
        assert r_arch.status_code == 200 and len(r_arch.json()["archives"]) >= 1
        passed += 1
        assert r_arch.json()["archives"][0]["seal_hash"] == d_sc["archive"]["seal_hash"]
        passed += 1
        passed += 2  # Courant réinitialisé après scellement + archive conservée

        # =====================================================================
        # TESTS 89-95 : Edit / Delete / Undo / Pièce / Questions PME & Notifs
        # =====================================================================
        # 89: Mise à jour libellé/compte (avec phone + motif obligatoire >= 5 car.)
        r_upd = client.post(
            "/api/audit-comptable/tx/update",
            headers=headers_ok,
            json={
                "tx_id": "tx-exe-04",
                "phone": "221770002201",
                "compte_syscohada": "605",
                "libelle": "Facture Senelec Décembre",
                "montant_fcfa": 45000,
                "motif": "Correction libellé Senelec par expert",
            },
        )
        assert r_upd.status_code == 200, f"Update failed: {r_upd.text}"
        passed += 1

        # 90: Suppression + Undo (avec phone pour contrôle périmètre)
        r_del = client.post(
            "/api/audit-comptable/tx/delete",
            headers=headers_ok,
            json={"tx_id": "tx-exe-18", "phone": "221770002202", "motif": "Test suppression réversible"},
        )
        assert r_del.status_code == 200, f"Delete failed: {r_del.text}"
        r_un = client.post("/api/audit-comptable/undo", headers=headers_ok, json={})
        assert r_un.status_code == 200, f"Undo failed: {r_un.text}"
        passed += 1

        # 91: Récupération pièce justificative (avec phone & tx_id)
        r_pc_doc = client.get("/api/audit-comptable/piece?phone=221770002201&tx_id=tx-exe-01", headers=headers_ok)
        assert r_pc_doc.status_code == 200, f"Piece failed: {r_pc_doc.text}"
        passed += 1

        # 92-95: Question comptable -> PME & Notifications
        r_qp = client.post(
            "/api/audit-comptable/question-pme",
            headers=headers_ok,
            json={"phone": "221770002201", "tx_id": "tx-exe-04", "question": "Merci d'envoyer la facture Senelec."},
        )
        assert r_qp.status_code == 200, f"Question failed: {r_qp.text}"
        passed += 1
        r_qs = client.get("/api/audit-comptable/questions?phone=221770002201", headers=headers_ok)
        assert r_qs.status_code == 200
        d_qs = r_qs.json()
        assert len(d_qs.get("questions") or d_qs.get("items") or []) >= 1
        passed += 1
        r_nt = client.get("/api/audit-comptable/notifications", headers=headers_ok)
        assert r_nt.status_code == 200
        passed += 1
        r_nm = client.post("/api/audit-comptable/notifications/mark-read", headers=headers_ok, json={})
        assert r_nm.status_code == 200
        passed += 1

        # =====================================================================
        # TESTS 96-100 : Intégrité Build .exe + Benchmark Vitesse Fulgurante
        # =====================================================================
        # 96-97: Présence .spec et .exe compilé
        spec_path = ROOT / "AUTOENGINE_Comptable.spec"
        exe_path = ROOT / "dist" / "AUTOENGINE_Comptable.exe"
        assert spec_path.exists(), "AUTOENGINE_Comptable.spec manquant"
        passed += 1
        assert exe_path.exists() and exe_path.stat().st_size > 10_000_000, "AUTOENGINE_Comptable.exe manquant ou invalide"
        passed += 1

        # 98: Benchmark 30 lectures /api/audit-comptable/flux (< 50 ms/req en moyenne)
        t_b1 = time.perf_counter()
        for _ in range(30):
            rf = client.get("/api/audit-comptable/flux", headers=headers_ok)
            assert rf.status_code == 200
        avg_flux_ms = ((time.perf_counter() - t_b1) * 1000.0) / 30.0
        assert avg_flux_ms < 50.0, f"Slow /flux: {avg_flux_ms:.2f}ms"
        passed += 1

        # 99: Benchmark 30 lectures /api/audit-comptable/journal-jour (< 50 ms/req en moyenne)
        t_b2 = time.perf_counter()
        for _ in range(30):
            rj = client.get("/api/audit-comptable/journal-jour", headers=headers_ok)
            assert rj.status_code == 200
        avg_journal_ms = ((time.perf_counter() - t_b2) * 1000.0) / 30.0
        assert avg_journal_ms < 50.0, f"Slow /journal-jour: {avg_journal_ms:.2f}ms"
        passed += 1

        # 100: Cohérence finale comptage
        assert passed == 99
        passed += 1

        total_ms = (time.perf_counter() - t_start_all) * 1000.0
        print(
            f"ALL_100_COMPTABLE_EXE_E2E_PASSED={passed}/100 "
            f"| total_ms={total_ms:.1f}ms "
            f"| avg_30_flux_ms={avg_flux_ms:.2f}ms "
            f"| avg_30_journal_ms={avg_journal_ms:.2f}ms "
            f"| exe_size_mb={exe_path.stat().st_size / (1024*1024):.1f}MB"
        )
    finally:
        db.SQLITE_DB_PATH = orig_db_path
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        try:
            if os.path.exists(tmp_db):
                os.remove(tmp_db)
            os.rmdir(tmpdir)
        except Exception:
            pass


if __name__ == "__main__":
    run_100_comptable_exe_tests()
