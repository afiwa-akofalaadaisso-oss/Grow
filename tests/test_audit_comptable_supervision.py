"""Tests isolés Supervision Comptable (AUTH, Proxy .exe, Multi-lignes D/C, Pièces privées, Workflow Correction, Charge >1 000 op/min)."""
import base64
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_AuditSupervision_32!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_AuditSupervision_32!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_AuditSupervision_32!")
os.environ["AUDIT_COMPTABLE_KEY"] = "TestAuditComptableKey_Supervision_2026!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from desktop_fiscal import autoengine_comptable_app as ac_app


class TestAuditComptableSupervision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.tmpdir = tempfile.mkdtemp(prefix="growth_audit_test_")
        cls.tmp_db = os.path.join(cls.tmpdir, "test_audit_supervision.db")
        cls.orig_db_path = db.SQLITE_DB_PATH
        db.SQLITE_DB_PATH = cls.tmp_db
        db._WAL_INITIALIZED = False
        db.init_local_sqlite()

    @classmethod
    def tearDownClass(cls):
        db.SQLITE_DB_PATH = cls.orig_db_path
        try:
            if os.path.exists(cls.tmp_db):
                os.remove(cls.tmp_db)
            os.rmdir(cls.tmpdir)
        except Exception:
            pass

    def setUp(self):
        m._AUDIT_FLUX_CACHE["ts"] = 0.0
        m._AUDIT_FLUX_CACHE["data"] = None

    def _seed_isolated_portfolio(self, extra_ops: int = 0):
        now_iso = datetime.now().isoformat()
        conn = sqlite3.connect(self.tmp_db, timeout=15.0)
        try:
            cur = conn.cursor()
            try:
                cur.execute("ALTER TABLE transactions ADD COLUMN justificatif_url TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass
            cur.execute("DELETE FROM transactions")
            cur.execute("DELETE FROM entreprises")
            try:
                cur.execute("DELETE FROM audit_journal_immuable")
            except sqlite3.OperationalError:
                pass
            enterprises = [
                ("ent-alpha-1", "221770001101", "PME Alpha Test SARL", "CGU"),
                ("ent-beta-2", "221770001102", "PME Beta Tech SA", "REEL"),
            ]
            for eid, phone, nom, reg in enterprises:
                cur.execute(
                    """
                    INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, secteur_activite, donnees_onboarding, updated_at)
                    VALUES (?, ?, ?, 'Commerce', ?, ?)
                    """,
                    (eid, phone, nom, json.dumps({"regime_fiscal": reg}), now_iso),
                )
            piece_b64 = base64.b64encode(b"Facture test 001 - 150000 FCFA").decode("ascii")
            rows = [
                ("tx-sup-001", "ent-alpha-1", now_iso[:10], "Achat fournitures bureau", "601 - Achats", "DEPENSE", 150000.0, "BANQUE", f"data:text/plain;base64,{piece_b64}", now_iso, now_iso),
                ("tx-sup-002", "ent-alpha-1", now_iso[:10], "Vente client comptoir", "701 - Ventes", "RECETTE", 250000.0, "CAISSE", "", now_iso, now_iso),
                ("tx-sup-003", "ent-beta-2", now_iso[:10], "Facture fournisseur doublon", "605 - Autres achats", "DEPENSE", 600000.0, "BANQUE", "", now_iso, now_iso),
                ("tx-sup-004", "ent-beta-2", now_iso[:10], "Facture fournisseur doublon", "605 - Autres achats", "DEPENSE", 600000.0, "BANQUE", "", now_iso, now_iso),
            ]
            for idx in range(extra_ops):
                eid = "ent-alpha-1" if idx % 2 == 0 else "ent-beta-2"
                typ = "RECETTE" if idx % 3 == 0 else "DEPENSE"
                rows.append((
                    f"tx-load-{idx:05d}",
                    eid,
                    now_iso[:10],
                    f"Operation synthetique {idx}",
                    "701 - Ventes" if typ == "RECETTE" else "601 - Achats",
                    typ,
                    float(1000 + (idx % 50) * 500),
                    "WAVE" if idx % 2 == 0 else "BANQUE",
                    f"data:text/plain;base64,{piece_b64}" if idx % 4 != 0 else "",
                    now_iso,
                    now_iso,
                ))
            cur.executemany(
                """
                INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, justificatif_url, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()
        finally:
            conn.close()

    def test_01_auth_permissions_and_login_cookie(self):
        audit_key = os.environ["AUDIT_COMPTABLE_KEY"]
        for meth, url, kw in [
            ("GET", "/api/audit-comptable/flux", {}),
            ("POST", "/api/audit-comptable/review", {"json": {"tx_id": "tx-sup-001", "phone": "221770001101", "statut": "VALIDE"}}),
            ("GET", "/api/audit-comptable/piece?phone=221770001101&tx_id=tx-sup-001", {}),
        ]:
            self.assertEqual(self.client.request(meth, url, **kw).status_code, 403)
            self.assertEqual(
                self.client.request(meth, url, headers={"X-Audit-Key": "wrong-key"}, **kw).status_code,
                403,
            )

        r_bad = self.client.post("/api/audit-comptable/login", json={"key": "bad-key"})
        self.assertEqual(r_bad.status_code, 403)

        r_ok = self.client.post("/api/audit-comptable/login", json={"key": audit_key})
        self.assertEqual(r_ok.status_code, 200)
        self.assertIn("growth_audit_auth", r_ok.cookies)

    def test_02_exe_proxy_strict_allowlist_and_dpapi(self):
        self.assertTrue(ac_app._is_allowed_proxy_path("/api/audit-comptable/flux?page=1&limit=50"))
        self.assertTrue(ac_app._is_allowed_proxy_path("/api/audit-comptable/review"))
        self.assertTrue(ac_app._is_allowed_proxy_path("/api/audit-comptable/piece?phone=221770001101&tx_id=tx-1"))

        for blocked in (
            "/api/admin/dossier-fiscal",
            "/api/admin/fiscal-dossiers",
            "/api/pme/courriers",
            "/api/audit-comptable/../../admin/dossier-fiscal",
            "/api/audit-comptable/%2e%2e/admin",
            "//evil.example/api/audit-comptable/flux",
            "/api/audit-comptable/flux@evil.example",
        ):
            self.assertFalse(ac_app._is_allowed_proxy_path(blocked), f"Doit bloquer {blocked}")

        secret = "AuditSecretKey_DPAPI_Check_2026"
        enc = ac_app._dpapi_encrypt_str(secret)
        self.assertTrue(enc)
        self.assertEqual(ac_app._dpapi_decrypt_str(enc), secret)

    def test_03_flux_multiline_debit_credit_alerts_piece_and_review_audit(self):
        self._seed_isolated_portfolio(extra_ops=0)
        hdrs = {"X-Audit-Key": os.environ["AUDIT_COMPTABLE_KEY"]}

        fake_ents = [
            {"id": "ent-alpha-1", "telephone_whatsapp": "221770001101", "nom_entreprise": "PME Alpha Test SARL", "regime_fiscal": "CGU", "ninea": "111222333"},
            {"id": "ent-beta-2", "telephone_whatsapp": "221770001102", "nom_entreprise": "PME Beta Tech SA", "regime_fiscal": "REEL", "ninea": "444555666"},
        ]
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None), \
             patch.object(m, "get_all_entreprises_resilient", return_value=fake_ents):
            r = self.client.get("/api/audit-comptable/flux?page=1&limit=50", headers=hdrs)
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["total"], 4)
            self.assertEqual(data["stats"]["total_ops"], 4)
            self.assertGreaterEqual(len(data["portefeuille"]), 2, msg=f"portefeuille={data['portefeuille']}")
            self.assertGreater(len(data["alertes_prioritaires"]), 0)

            by_id = {it["id"]: it for it in data["items"]}
            tx1 = by_id["tx-sup-001"]
            self.assertTrue(tx1["equilibre_ok"])
            self.assertTrue(bool(tx1["piece_url"]))
            self.assertEqual(sum(l["montant"] for l in tx1["lignes_debit"]), 150000.0)
            self.assertEqual(sum(l["montant"] for l in tx1["lignes_credit"]), 150000.0)

            tx3 = by_id["tx-sup-003"]
            tx4 = by_id["tx-sup-004"]
            alertes_3_4 = {tx3["alerte"], tx4["alerte"]}
            self.assertIn("Montant élevé sans pièce", alertes_3_4)
            self.assertIn("Doublon possible", alertes_3_4)

            # Pièce privée sécurisée
            r_piece = self.client.get("/api/audit-comptable/piece?phone=221770001101&tx_id=tx-sup-001", headers=hdrs)
            self.assertEqual(r_piece.status_code, 200)
            self.assertIn("no-store", (r_piece.headers.get("cache-control") or "").lower())
            self.assertIn(b"Facture test 001", r_piece.content)

            r_no_piece = self.client.get("/api/audit-comptable/piece?phone=221770001101&tx_id=tx-sup-002", headers=hdrs)
            self.assertEqual(r_no_piece.status_code, 404)

            # Validation humaine + Demande de correction + Journal d'audit immuable
            r_val = self.client.post(
                "/api/audit-comptable/review",
                headers=hdrs,
                json={"tx_id": "tx-sup-001", "phone": "221770001101", "statut": "VALIDE", "observation": "Conforme piece OK"},
            )
            self.assertEqual(r_val.status_code, 200)
            self.assertEqual(r_val.json()["statut"], "VALIDE")

            r_cor = self.client.post(
                "/api/audit-comptable/review",
                headers=hdrs,
                json={
                    "tx_id": "tx-sup-003",
                    "phone": "221770001102",
                    "statut": "CORRECTION_DEMANDEE",
                    "compte_suggere": "604 - Achats stockes",
                    "observation": "Joindre facture fournisseur",
                },
            )
            self.assertEqual(r_cor.status_code, 200)
            self.assertEqual(r_cor.json()["statut"], "CORRECTION_DEMANDEE")

            # Cache invalidé -> le flux reflète les nouveaux statuts
            r2 = self.client.get("/api/audit-comptable/flux?page=1&limit=50", headers=hdrs)
            by_id2 = {it["id"]: it for it in r2.json()["items"]}
            self.assertEqual(by_id2["tx-sup-001"]["review_statut"], "VALIDE")
            self.assertEqual(by_id2["tx-sup-003"]["review_statut"], "CORRECTION_DEMANDEE")

            # Simulation redémarrage (table audit_supervision_reviews vidée) -> statut_validation sur transactions persiste
            conn_rst = sqlite3.connect(self.tmp_db)
            conn_rst.execute("DELETE FROM audit_supervision_reviews")
            conn_rst.commit()
            conn_rst.close()
            m._AUDIT_FLUX_CACHE["ts"] = 0.0
            r3 = self.client.get("/api/audit-comptable/flux?page=1&limit=50", headers=hdrs)
            by_id3 = {it["id"]: it for it in r3.json()["items"]}
            self.assertEqual(by_id3["tx-sup-001"]["review_statut"], "VALIDE")
            self.assertEqual(by_id3["tx-sup-001"]["alerte"], "")
            self.assertEqual(by_id3["tx-sup-003"]["review_statut"], "CORRECTION_DEMANDEE")

        conn = sqlite3.connect(self.tmp_db)
        aud_cnt = conn.execute("SELECT COUNT(*) FROM audit_journal_immuable WHERE action LIKE 'AUDIT_REVUE_%'").fetchone()[0]
        conn.close()
        self.assertEqual(aud_cnt, 2)

    def test_04_synthetic_load_benchmark_over_1000_op_per_min(self):
        self._seed_isolated_portfolio(extra_ops=1250)
        hdrs = {"X-Audit-Key": os.environ["AUDIT_COMPTABLE_KEY"]}
        fake_ents = [
            {"id": "ent-alpha-1", "telephone_whatsapp": "221770001101", "nom_entreprise": "PME Alpha Test SARL", "regime_fiscal": "CGU", "ninea": "111222333"},
            {"id": "ent-beta-2", "telephone_whatsapp": "221770001102", "nom_entreprise": "PME Beta Tech SA", "regime_fiscal": "REEL", "ninea": "444555666"},
        ]
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None), \
             patch.object(m, "get_all_entreprises_resilient", return_value=fake_ents):
            t0 = time.perf_counter()
            r_cold = self.client.get("/api/audit-comptable/flux?page=1&limit=50", headers=hdrs)
            cold_ms = (time.perf_counter() - t0) * 1000.0
            self.assertEqual(r_cold.status_code, 200)
            d_cold = r_cold.json()
            self.assertEqual(d_cold["total"], 1000)
            self.assertEqual(len(d_cold["items"]), 50)
            self.assertGreaterEqual(d_cold["stats"]["ops_per_min"], 1000)

            t1 = time.perf_counter()
            r_warm = self.client.get("/api/audit-comptable/flux?page=2&limit=50", headers=hdrs)
            warm_ms = (time.perf_counter() - t1) * 1000.0
            self.assertEqual(r_warm.status_code, 200)
            self.assertEqual(len(r_warm.json()["items"]), 50)
            self.assertLess(cold_ms, 2000.0)
            print(f"[BENCHMARK_1000_OPS] cold_ms={cold_ms:.2f} warm_ms={warm_ms:.2f} ops_per_min={d_cold['stats']['ops_per_min']}")

    def test_05_ui_palette_and_no_auto_validation(self):
        tpl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chat_grow", "templates", "audit_comptable.html")
        with open(tpl, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn("#0f0f10", html)
        self.assertIn("#eab308", html)
        self.assertIn("#faf8f5", html)
        self.assertIn("Supervision Comptable", html)
        self.assertIn("1 s", html)
        self.assertIn("/api/audit-comptable/flux", html)
        self.assertIn("/api/audit-comptable/review", html)
        self.assertNotIn("Voir ds journal", html)
        self.assertIn("Voir dans le lecteur", html)
        self.assertIn("btnEtDebit", html)
        self.assertIn("btnEtCredit", html)

    def test_06_security_pentest_xss_auth_and_pme_isolation(self):
        # 1. Aucune interpolation JS directe dans onclick="${escHtml(...)}" sur audit_comptable.html
        tpl = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chat_grow", "templates", "audit_comptable.html")
        with open(tpl, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn("replace(/'/g, '&#39;')", html)
        self.assertNotIn("onclick=\"ouvrirEditTxModal('${escHtml", html)
        self.assertNotIn("onclick=\"supprimerTxAudit('${escHtml", html)
        self.assertNotIn("onclick=\"ouvrirQuestionPmeModal('${escHtml", html)

        # 2. Toutes les nouvelles routes comptables exigent X-Audit-Key (403 anonyme)
        anon_client = TestClient(m.app)
        for meth, url, kw in [
            ("POST", "/api/audit-comptable/question-pme", {"json": {"phone": "221770001101", "question": "Test?"}}),
            ("GET", "/api/audit-comptable/questions", {}),
            ("POST", "/api/audit-comptable/tx/update", {"json": {"tx_id": "tx-1"}}),
            ("POST", "/api/audit-comptable/tx/delete", {"json": {"tx_id": "tx-1"}}),
            ("POST", "/api/audit-comptable/undo", {}),
            ("GET", "/api/audit-comptable/notifications", {}),
            ("POST", "/api/audit-comptable/notifications/mark-read", {}),
        ]:
            self.assertEqual(anon_client.request(meth, url, **kw).status_code, 403, f"403 attendu sur {meth} {url}")

        # 3. Routes PME strictement isolées (401/403 sans session PIN PME valide)
        r_pme_q = anon_client.get("/api/pme/validation-questions?phone=221770001101")
        self.assertIn(r_pme_q.status_code, (401, 403))
        r_pme_rep = anon_client.post("/api/pme/validation-questions/repondre", json={"phone": "221770001101", "question_id": "aq_1", "reponse": "OUI"})
        self.assertIn(r_pme_rep.status_code, (401, 403))

        # 4. CSRF sur cookie growth_audit_auth + rate-limit login (429)
        m._AUDIT_LOGIN_ATTEMPTS.clear()
        csrf_client = TestClient(m.app)
        r_login = csrf_client.post("/api/audit-comptable/login", json={"key": os.environ["AUDIT_COMPTABLE_KEY"]})
        self.assertEqual(r_login.status_code, 200)
        r_csrf_bad = csrf_client.post(
            "/api/audit-comptable/review",
            json={"tx_id": "tx-sup-001", "statut": "VALIDE"},
            headers={"Origin": "https://evil.attacker.example"},
        )
        self.assertEqual(r_csrf_bad.status_code, 403)

        rl_client = TestClient(m.app)
        for _ in range(10):
            r_bad = rl_client.post("/api/audit-comptable/login", json={"key": "WRONG_KEY"})
            self.assertEqual(r_bad.status_code, 403)
        r_429 = rl_client.post("/api/audit-comptable/login", json={"key": os.environ["AUDIT_COMPTABLE_KEY"]})
        self.assertEqual(r_429.status_code, 429)
        m._AUDIT_LOGIN_ATTEMPTS.clear()

        # 5. IDOR upload-piece : question_id d'une autre PME -> 404 avant toute écriture fichier
        self._seed_isolated_portfolio(extra_ops=0)
        conn = sqlite3.connect(self.tmp_db)
        m._ensure_audit_pme_questions_table(conn)
        conn.execute(
            "INSERT OR REPLACE INTO audit_pme_questions (id, phone, tx_id, libelle, montant_fcfa, question, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("aq_beta_only", "221770001102", "tx-sup-002", "Facture Beta", 50000, "Piece ?", "2026-12-28T00:00:00"),
        )
        conn.commit()
        conn.close()
        alpha_tok = m._sign_pme_session_token("221770001101")
        pme_client = TestClient(m.app)
        pme_client.cookies.set("growth_pme_auth", alpha_tok)
        with patch.object(m, "_save_courrier_upload") as mock_save:
            r_idor = pme_client.post(
                "/api/pme/validation-questions/upload-piece",
                data={"phone": "221770001101", "question_id": "aq_beta_only"},
                files={"file": ("facture.pdf", b"%PDF-1.4 test content" * 10, "application/pdf")},
                headers={"Origin": "http://testserver"},
            )
            self.assertEqual(r_idor.status_code, 404)
            mock_save.assert_not_called()

        # 6. Anti-XSS pièce justificative (HTML/SVG forcé en attachment + nosniff) & isolation tx_id
        conn = sqlite3.connect(self.tmp_db)
        conn.execute(
            "INSERT OR REPLACE INTO audit_pme_questions (id, phone, tx_id, libelle, montant_fcfa, question, piece_url, answered_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("aq_xss_1", "221770001101", "tx-xss-001", "Test XSS", 1000, "Piece ?", "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==", "2026-12-28T01:00:00", "2026-12-28T00:00:00"),
        )
        conn.commit()
        conn.close()
        hdrs_audit = {"X-Audit-Key": os.environ["AUDIT_COMPTABLE_KEY"]}
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None):
            r_xss = anon_client.get("/api/audit-comptable/piece?phone=221770001101&tx_id=aq_xss_1_not_found", headers=hdrs_audit)
            self.assertEqual(r_xss.status_code, 404)
            r_html_piece = anon_client.get("/api/audit-comptable/piece?phone=221770001101&tx_id=tx-xss-001", headers=hdrs_audit)
            self.assertEqual(r_html_piece.status_code, 200)
            self.assertEqual(r_html_piece.headers.get("content-type"), "application/octet-stream")
            self.assertIn("attachment;", r_html_piece.headers.get("content-disposition", ""))
            self.assertEqual(r_html_piece.headers.get("x-content-type-options"), "nosniff")
            # Isolation cross-tenant : phone Alpha ne peut pas lire tx_id de Beta (tx-sup-003)
            r_cross_piece = anon_client.get("/api/audit-comptable/piece?phone=221770001101&tx_id=tx-sup-003", headers=hdrs_audit)
            self.assertEqual(r_cross_piece.status_code, 404)

        # 7. Portail Fiscal : CSRF sur cookie growth_creator_auth + rate-limit /fiscal-interne (429)
        m._FISCAL_LOGIN_ATTEMPTS.clear()
        f_client = TestClient(m.app)
        f_client.cookies.set("growth_creator_auth", m.CREATOR_SECURITY_KEY)
        r_f_csrf = f_client.post(
            "/api/admin/dossier-fiscal/meta",
            json={"phone": "221770001101"},
            headers={"Origin": "https://evil.attacker.example"},
        )
        self.assertEqual(r_f_csrf.status_code, 403)
        f_rl_client = TestClient(m.app)
        for _ in range(10):
            r_f_bad = f_rl_client.post("/fiscal-interne", data={"key": "WRONG_CREATOR_KEY"})
            self.assertEqual(r_f_bad.status_code, 403)
        r_f_429 = f_rl_client.post("/fiscal-interne", data={"key": m.CREATOR_SECURITY_KEY})
        self.assertEqual(r_f_429.status_code, 429)
        m._FISCAL_LOGIN_ATTEMPTS.clear()

        # 8. Validation montant non-numérique (400), motif obligatoire (400) & garde-fou cross-tenant sur tx/update et tx/delete (403)
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None):
            r_no_motif = anon_client.post(
                "/api/audit-comptable/tx/update",
                json={"tx_id": "tx-sup-001", "phone": "221770001101", "libelle": "Test sans motif", "motif": ""},
                headers=hdrs_audit,
            )
            self.assertEqual(r_no_motif.status_code, 400)
            r_bad_mnt = anon_client.post(
                "/api/audit-comptable/tx/update",
                json={"tx_id": "tx-sup-001", "phone": "221770001101", "montant_fcfa": "not-a-number", "motif": "Correction test"},
                headers=hdrs_audit,
            )
            self.assertEqual(r_bad_mnt.status_code, 400)
            r_cross_upd = anon_client.post(
                "/api/audit-comptable/tx/update",
                json={"tx_id": "tx-sup-003", "phone": "221770001101", "libelle": "Hijack", "motif": "Correction test"},
                headers=hdrs_audit,
            )
            self.assertEqual(r_cross_upd.status_code, 403)
            r_cross_del = anon_client.post(
                "/api/audit-comptable/tx/delete",
                json={"tx_id": "tx-sup-003", "phone": "221770001101"},
                headers=hdrs_audit,
            )
            self.assertEqual(r_cross_del.status_code, 403)

        # 9. Anti-SSRF WebPush & Anti-CSV Formula Injection (Round 2 Claude)
        r_ssrf = pme_client.post(
            "/api/pme/push/subscribe",
            json={"phone": "221770001101", "subscription": {"endpoint": "http://169.254.169.254/latest/meta-data/"}},
            headers={"Origin": "http://testserver"},
        )
        self.assertEqual(r_ssrf.status_code, 400)
        from chat_grow.audit_temporaire import generer_fec_csv
        csv_out = generer_fec_csv(
            {"nom_entreprise": "PME Test"},
            [{"id": "1", "date_operation": "2026-12-28", "type_flux": "ENTREE", "montant_fcfa": 1000, "libelle": "=HYPERLINK(\"https://evil.test\",\"Click\")"}],
            {},
        )
        self.assertIn("'=HYPERLINK(", csv_out)

        # 10. Aucun appel actif à get_public_url( sur le bucket preuves
        wf_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chat_grow", "whatsapp_features.py")
        with open(wf_path, "r", encoding="utf-8") as f:
            self.assertNotIn("get_public_url(", f.read())

    def test_07_normes_et_confiance_cdp_cgu_export_suppression(self):
        anon = TestClient(m.app)
        for path in ("/confidentialite", "/cgu", "/mentions-legales"):
            r = anon.get(path)
            self.assertEqual(r.status_code, 200, f"{path} doit répondre 200")
            self.assertIn("2008-12", r.text)

        # Routes CDP protégées contre accès anonyme
        self.assertIn(anon.get("/api/pme/mes-donnees?phone=221770001101").status_code, (401, 403))
        self.assertIn(anon.post("/api/pme/consentement-cdp", json={"phone": "221770001101", "accepte": True}).status_code, (401, 403))
        self.assertIn(anon.post("/api/pme/demande-suppression", json={"phone": "221770001101"}).status_code, (401, 403))

        # Avec session PME valide
        self._seed_isolated_portfolio(extra_ops=0)
        pme_cli = TestClient(m.app)
        pme_cli.cookies.set("growth_pme_auth", m._sign_pme_session_token("221770001101"))
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None):
            r_exp = pme_cli.get("/api/pme/mes-donnees?phone=221770001101")
            self.assertEqual(r_exp.status_code, 200)
            self.assertIn("attachment;", r_exp.headers.get("content-disposition", ""))
            self.assertEqual(r_exp.headers.get("x-content-type-options"), "nosniff")
            self.assertEqual(r_exp.json()["phone"], "221770001101")

            r_cons = pme_cli.post(
                "/api/pme/consentement-cdp",
                json={"phone": "221770001101", "accepte": True},
                headers={"Origin": "http://testserver"},
            )
            self.assertEqual(r_cons.status_code, 200)
            self.assertTrue(r_cons.json()["consentement_cdp"]["accepte"])

            r_del = pme_cli.post(
                "/api/pme/demande-suppression",
                json={"phone": "221770001101", "motif": "Test CDP"},
                headers={"Origin": "http://testserver"},
            )
            self.assertEqual(r_del.status_code, 200)
            self.assertEqual(r_del.json()["demande"]["statut"], "EN_COURS")

    def test_08_admin_comptables_isolation_analyse_lot_journal_scelle_liasse_365(self):
        self._seed_isolated_portfolio(extra_ops=0)
        fake_ents = [
            {"id": "ent-alpha-1", "telephone_whatsapp": "221770001101", "nom_entreprise": "PME Alpha Test SARL", "regime_fiscal": "CGU", "ninea": "111222333"},
            {"id": "ent-beta-2", "telephone_whatsapp": "221770001102", "nom_entreprise": "PME Beta Tech SA", "regime_fiscal": "REEL", "ninea": "444555666"},
        ]
        adm_hdrs = {"X-Creator-Key": m.CREATOR_SECURITY_KEY}
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None), \
             patch.object(m, "get_all_entreprises_resilient", return_value=fake_ents):
            # 1. Admin crée Amadou & Fatou et affecte Alpha -> Amadou, Beta -> Fatou
            r_c1 = self.client.post("/api/admin/comptables/creer", json={"nom": "Amadou Ibrahim", "code_secret": "1122"}, headers=adm_hdrs)
            self.assertEqual(r_c1.status_code, 200)
            cid1 = r_c1.json()["comptable"]["id"]
            r_c2 = self.client.post("/api/admin/comptables/creer", json={"nom": "Fatou Diop", "code_secret": "3344"}, headers=adm_hdrs)
            self.assertEqual(r_c2.status_code, 200)
            cid2 = r_c2.json()["comptable"]["id"]

            self.assertEqual(self.client.post("/api/admin/comptables/affecter", json={"comptable_id": cid1, "phones": ["221770001101"]}, headers=adm_hdrs).status_code, 200)
            self.assertEqual(self.client.post("/api/admin/comptables/affecter", json={"comptable_id": cid2, "phones": ["221770001102"]}, headers=adm_hdrs).status_code, 200)

            # 2. Amadou se connecte -> ne voit QUE Alpha (jamais Beta)
            amadou_cli = TestClient(m.app)
            r_log = amadou_cli.post("/api/audit-comptable/login", json={"comptable_id": cid1, "key": "1122"})
            self.assertEqual(r_log.status_code, 200)
            r_flux = amadou_cli.get("/api/audit-comptable/flux?page=1&limit=50")
            self.assertEqual(r_flux.status_code, 200)
            items_a = r_flux.json()["items"]
            self.assertTrue(len(items_a) >= 1)
            self.assertTrue(all(it["phone"] == "221770001101" for it in items_a))

            # Amadou bloqué sur Liasse de Beta (403)
            self.assertEqual(amadou_cli.get("/api/audit-comptable/liasse-365?phone=221770001102&annee=2026").status_code, 403)

            # 3. Analyse par lot (récap piliers + code rouge par ligne)
            r_ana = amadou_cli.post("/api/audit-comptable/analyser-lot", json={"items": items_a}, headers={"Origin": "http://testserver"})
            self.assertEqual(r_ana.status_code, 200)
            self.assertTrue(len(r_ana.json()["recap_phrases"]) >= 1)

            # 4. Valider le lot -> Journal -> Sceller (immuable -> page vierge)
            r_vlot = amadou_cli.post("/api/audit-comptable/valider-lot", json={"items": items_a}, headers={"Origin": "http://testserver"})
            self.assertEqual(r_vlot.status_code, 200)
            r_j1 = amadou_cli.get("/api/audit-comptable/journal-jour")
            self.assertEqual(r_j1.status_code, 200)
            self.assertTrue(len(r_j1.json()["courant"]) >= 1)
            r_sc = amadou_cli.post(
                "/api/audit-comptable/journal-jour/sceller",
                json={"declaration_texte": "Moi, Amadou Ibrahim, valide le journal de ces entreprises à cette date."},
                headers={"Origin": "http://testserver"},
            )
            self.assertEqual(r_sc.status_code, 200)
            self.assertTrue(r_sc.json()["archive"]["immuable"])
            r_j2 = amadou_cli.get("/api/audit-comptable/journal-jour")
            self.assertEqual(len(r_j2.json()["courant"]), 0)

            # 5. Auditer SMT, Liasse 365 jours, Approuver -> Terminer -> Envoyer
            self.assertEqual(amadou_cli.get("/api/audit-comptable/auditer-smt").status_code, 200)
            r_l365 = amadou_cli.get("/api/audit-comptable/liasse-365?phone=221770001101&annee=2026")
            self.assertEqual(r_l365.status_code, 200)
            self.assertEqual(len(r_l365.json()["jours_365"]), 365)
            r_app = amadou_cli.post(
                "/api/audit-comptable/dossiers/approuver",
                json={"phone": "221770001101", "nom_entreprise": "PME Alpha Test SARL", "regime_fiscal": "CGU", "annee": 2026, "totaux": r_l365.json()["totaux"]},
                headers={"Origin": "http://testserver"},
            )
            self.assertEqual(r_app.status_code, 200)
            did = r_app.json()["dossier"]["id"]
            self.assertEqual(amadou_cli.post("/api/audit-comptable/dossiers/terminer", json={"dossier_id": did}, headers={"Origin": "http://testserver"}).status_code, 200)
            r_env = amadou_cli.post("/api/audit-comptable/dossiers/envoyer", json={"dossier_id": did}, headers={"Origin": "http://testserver"})
            self.assertEqual(r_env.status_code, 200)
            self.assertEqual(r_env.json()["dossier"]["statut"], "ENVOYE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
