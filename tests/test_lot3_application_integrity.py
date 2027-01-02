import asyncio
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "chat_grow") not in sys.path:
    sys.path.insert(0, str(ROOT / "chat_grow"))

from fastapi.testclient import TestClient  # noqa: E402
import chat_grow.database as db  # noqa: E402
import chat_grow.main as main_app  # noqa: E402
import chat_grow.agent_tools as agent_tools  # noqa: E402


class _FakeResponse:
    def __init__(self, data):
        self.data = data


class _FakeTable:
    def __init__(self, tables, name):
        self.tables = tables
        self.name = name
        self._op = "select"
        self._filters = []
        self._limit = None
        self._payload = None

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self._filters.append(("neq", col, val))
        return self

    def limit(self, n):
        self._limit = n
        return self

    def order(self, *_args, **_kwargs):
        return self

    def _match(self, row):
        for op, col, val in self._filters:
            rv = row.get(col)
            if op == "eq" and str(rv) != str(val):
                return False
            if op == "neq" and str(rv) == str(val):
                return False
        return True

    def execute(self):
        rows = self.tables.setdefault(self.name, [])
        if self._op == "select":
            matched = [dict(r) for r in rows if self._match(r)]
            if self._limit is not None:
                matched = matched[: self._limit]
            return _FakeResponse(matched)
        if self._op == "insert":
            rec = dict(self._payload)
            rec.setdefault("id", f"id_{len(rows) + 1}")
            rows.append(rec)
            return _FakeResponse([dict(rec)])
        if self._op == "update":
            updated = []
            for r in rows:
                if self._match(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return _FakeResponse(updated)
        if self._op == "delete":
            kept, deleted = [], []
            for r in rows:
                if self._match(r):
                    deleted.append(dict(r))
                else:
                    kept.append(r)
            self.tables[self.name] = kept
            return _FakeResponse(deleted)
        return _FakeResponse([])


class _FakeSupabase:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return _FakeTable(self.tables, name)


class Lot3ApplicationIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempfile.mkdtemp(prefix="grow_lot3_app_")
        cls._orig_db_path = db.SQLITE_DB_PATH
        cls._orig_private_dir = main_app._PIECES_PRIVATE_DIR
        cls._orig_wake_worker = db._wake_sync_worker
        cls._test_db_path = os.path.join(cls._tmp_dir, "test_lot3.db")
        db.SQLITE_DB_PATH = cls._test_db_path
        if "database" in sys.modules:
            sys.modules["database"].SQLITE_DB_PATH = cls._test_db_path
        db._wake_sync_worker = lambda: None
        main_app._PIECES_PRIVATE_DIR = os.path.join(cls._tmp_dir, "private_pieces")
        os.makedirs(main_app._PIECES_PRIVATE_DIR, exist_ok=True)
        db.init_local_sqlite()
        cls.client = TestClient(main_app.app)

    @classmethod
    def tearDownClass(cls):
        db.SQLITE_DB_PATH = cls._orig_db_path
        if "database" in sys.modules:
            sys.modules["database"].SQLITE_DB_PATH = cls._orig_db_path
        db._wake_sync_worker = cls._orig_wake_worker
        main_app._PIECES_PRIVATE_DIR = cls._orig_private_dir
        shutil.rmtree(cls._tmp_dir, ignore_errors=True)

    def setUp(self):
        db._TX_RAM_CACHE.clear()
        db._ENT_PHONE_CACHE.clear()
        conn = db.get_sqlite_conn()
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM entreprises")
        conn.execute("DELETE FROM sync_queue")
        conn.execute("DELETE FROM preuves_documents")
        conn.commit()
        conn.close()

        self.ent_a = "11111111-1111-1111-1111-111111111111"
        self.ent_b = "22222222-2222-2222-2222-222222222222"
        self.phone_a = "221771110001"
        self.phone_b = "221772220002"

        conn = db.get_sqlite_conn()
        conn.execute(
            "INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise) VALUES (?, ?, ?)",
            (self.ent_a, self.phone_a, "PME A"),
        )
        conn.execute(
            "INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise) VALUES (?, ?, ?)",
            (self.ent_b, self.phone_b, "PME B"),
        )
        conn.commit()
        conn.close()

    def _make_piece_file(self, ent_seg, pid, content=b"PDF_TEST_BYTES"):
        rel_path = f"{ent_seg}/factures/{pid}.pdf"
        full_path = os.path.join(main_app._PIECES_PRIVATE_DIR, ent_seg, "factures", f"{pid}.pdf")
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as f:
            f.write(content)
        sha = hashlib.sha256(content).hexdigest()
        return rel_path, sha

    def test_01_02_03_04_05_piece_download_and_tenant_resolution(self):
        rel_a1, sha_a1 = self._make_piece_file(self.ent_a, "pc_aaaaaaaa1111", b"PIECE_A_DIRECT")
        rel_a2, sha_a2 = self._make_piece_file("patrimoine", "pc_aaaaaaaa2222", b"PIECE_A_PATRIMOINE")
        rel_x, sha_x = self._make_piece_file("conflict", "pc_cccccccc3333", b"PIECE_CONFLICT")

        tables = {
            "entreprises": [
                {"id": self.ent_a, "telephone_whatsapp": self.phone_a, "nom_entreprise": "PME A"},
                {"id": self.ent_b, "telephone_whatsapp": self.phone_b, "nom_entreprise": "PME B"},
            ],
            "transactions": [
                {"id": "tx_a_1", "entreprise_id": self.ent_a, "montant_fcfa": 50000, "type_flux": "ENTREE", "compte_syscohada": "701", "statut_validation": "VALIDE_PME"},
                {"id": "tx_b_1", "entreprise_id": self.ent_b, "montant_fcfa": 80000, "type_flux": "ENTREE", "compte_syscohada": "701", "statut_validation": "VALIDE_PME"},
            ],
            "preuves_numeriques": [
                {
                    "id": "pr_1",
                    "piece_id": "pc_aaaaaaaa1111",
                    "entreprise_id": self.ent_a,
                    "transaction_id": "tx_a_1",
                    "storage_status": "LOCAL_PRIVATE_FALLBACK",
                    "storage_bucket": "local_private",
                    "storage_path": rel_a1,
                    "mime_type": "application/pdf",
                    "file_sha256": sha_a1,
                },
                {
                    "id": "pr_2",
                    "piece_id": "pc_aaaaaaaa2222",
                    "entreprise_id": None,
                    "transaction_id": "tx_a_1",
                    "storage_status": "LOCAL_PRIVATE_FALLBACK",
                    "storage_bucket": "local_private",
                    "storage_path": rel_a2,
                    "mime_type": "application/pdf",
                    "file_sha256": sha_a2,
                },
                {
                    "id": "pr_3",
                    "piece_id": "pc_cccccccc3333",
                    "entreprise_id": self.ent_a,
                    "transaction_id": "tx_b_1",
                    "storage_status": "LOCAL_PRIVATE_FALLBACK",
                    "storage_bucket": "local_private",
                    "storage_path": rel_x,
                    "mime_type": "application/pdf",
                    "file_sha256": sha_x,
                },
            ],
        }
        fake_sp = _FakeSupabase(tables)
        tok_a = main_app._sign_pme_session_token(self.phone_a)
        tok_b = main_app._sign_pme_session_token(self.phone_b)

        with patch.object(main_app, "get_supabase", return_value=fake_sp), \
             patch.object(main_app, "get_supabase_client", return_value=fake_sp), \
             patch.object(main_app, "_resolve_entreprise_id_for_phone", side_effect=lambda p: self.ent_a if "771110001" in str(p) else self.ent_b):
            # 3. Anonyme refusé (401)
            r_anon = self.client.get("/api/pieces/pc_aaaaaaaa1111/telecharger")
            self.assertEqual(r_anon.status_code, 401)

            # 1. PME A télécharge preuve avec entreprise_id (200)
            r_ok_direct = self.client.get("/api/pieces/pc_aaaaaaaa1111/telecharger", headers={"X-Growth-Token": tok_a})
            self.assertEqual(r_ok_direct.status_code, 200)
            self.assertEqual(r_ok_direct.content, b"PIECE_A_DIRECT")

            # 2. PME A télécharge preuve patrimoniale (entreprise_id=NULL, transaction_id=tx_a_1) (200)
            r_ok_tx = self.client.get("/api/pieces/pc_aaaaaaaa2222/telecharger", headers={"X-Growth-Token": tok_a})
            self.assertEqual(r_ok_tx.status_code, 200)
            self.assertEqual(r_ok_tx.content, b"PIECE_A_PATRIMOINE")

            # 4. PME B refusée sur les deux preuves de PME A (403)
            r_cross_1 = self.client.get("/api/pieces/pc_aaaaaaaa1111/telecharger", headers={"X-Growth-Token": tok_b})
            r_cross_2 = self.client.get("/api/pieces/pc_aaaaaaaa2222/telecharger", headers={"X-Growth-Token": tok_b})
            self.assertEqual(r_cross_1.status_code, 403)
            self.assertEqual(r_cross_2.status_code, 403)

            # 5. Incohérence entreprise_id (A) vs transaction_id (B) -> refusée (403) même pour A
            r_conflict = self.client.get("/api/pieces/pc_cccccccc3333/telecharger", headers={"X-Growth-Token": tok_a})
            self.assertEqual(r_conflict.status_code, 403)

    def test_06_07_08_10_logical_cancellation_and_aggregates(self):
        tables = {
            "transactions": [],
            "preuves_numeriques": [{"id": "pr_keep", "entreprise_id": self.ent_a, "transaction_id": "tx_keep_1", "url_fichier": "/api/pieces/pc_keep123456/telecharger"}],
            "dettes_creances": [],
        }
        fake_sp = _FakeSupabase(tables)

        with patch.object(db, "get_supabase_client", return_value=None):
            db.save_transaction_resilient({
                "id": "tx_keep_1",
                "entreprise_id": self.ent_a,
                "date_operation": "2026-12-30",
                "libelle": "Vente Riz",
                "compte_syscohada": "701",
                "type_flux": "ENTREE",
                "montant_fcfa": 25000,
                "source_paiement": "ESPECES",
                "statut_validation": "VALIDE_PME",
            })
            db.save_transaction_resilient({
                "id": "tx_active_2",
                "entreprise_id": self.ent_a,
                "date_operation": "2026-12-30",
                "libelle": "Vente Sucre",
                "compte_syscohada": "701",
                "type_flux": "ENTREE",
                "montant_fcfa": 10000,
                "source_paiement": "ESPECES",
                "statut_validation": "VALIDE_PME",
            })

        def _make_fake_genai_client(tx_id_val, cible_val):
            state = {"step": 0}
            class _FakeFnCall:
                def __init__(self, name, args):
                    self.name = name
                    self.args = args
            class _FakePart:
                def __init__(self, fn_call=None, text=None):
                    self.function_call = fn_call
                    self.text = text
            class _FakeContent:
                def __init__(self, parts):
                    self.parts = parts
                    self.role = "model"
            class _FakeCandidate:
                def __init__(self, content):
                    self.content = content
            class _FakeResp:
                def __init__(self, candidates):
                    self.candidates = candidates
            class _FakeModels:
                def generate_content(self, **_kwargs):
                    state["step"] += 1
                    if state["step"] == 1:
                        return _FakeResp([_FakeCandidate(_FakeContent([_FakePart(fn_call=_FakeFnCall("corriger_ou_annuler_operation", {"type_correction": "ANNULER", "tx_id": tx_id_val, "cible_libelle": cible_val}))]))])
                    return _FakeResp([_FakeCandidate(_FakeContent([_FakePart(text="Opération traitée.")]))])
            class _FakeClient:
                def __init__(self):
                    self.models = _FakeModels()
            return _FakeClient()

        captured_tool_results = []
        async def _run_cancel():
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test_key"}), \
                 patch.object(agent_tools, "_get_cached_genai_client", return_value=_make_fake_genai_client("tx_keep_1", "Vente Riz")):
                return await agent_tools.executer_agent_growth(
                    sender_phone=self.phone_a,
                    user_text="annule la vente riz",
                    media_tuple=None,
                    history_50=[],
                    entreprise={"id": self.ent_a, "telephone_whatsapp": self.phone_a, "nom_entreprise": "PME A"},
                    onboarding_state={},
                    sp=fake_sp,
                    callbacks={
                        "get_onboarding_state": lambda *_a, **_kw: {},
                        "update_onboarding_state": lambda *_a, **_kw: None,
                        "get_transactions_resilient": db.get_transactions_resilient,
                        "update_transaction_resilient": db.update_transaction_resilient,
                        "delete_transaction_resilient": db.delete_transaction_resilient,
                    },
                )

        with patch.object(db, "get_supabase_client", return_value=None):
            res_agent = asyncio.run(_run_cancel())
        self.assertIsNotNone(res_agent)

        # 6. Transaction conservée avec statut_validation = ANNULE
        all_hist = db.get_transactions_resilient(self.ent_a, include_cancelled=True)
        cancelled_row = next((t for t in all_hist if t["id"] == "tx_keep_1"), None)
        self.assertIsNotNone(cancelled_row)
        self.assertEqual(cancelled_row["statut_validation"], "ANNULE")

        # 7. Preuves conservées
        self.assertEqual(len(tables["preuves_numeriques"]), 1)

        # 8. Agrégats actifs excluent tx_keep_1 (25000) et ne comptent que tx_active_2 (10000)
        active_txs = db.get_transactions_resilient(self.ent_a)
        self.assertEqual([t["id"] for t in active_txs], ["tx_active_2"])
        ag = main_app._collecter_agregats_stock_periode(self.ent_a)
        self.assertEqual(ag["ventes_701"], 10000)

        # Sync fake_sp transactions for get_tresorerie_stats_detail
        tables["transactions"] = all_hist
        treso = main_app.get_tresorerie_stats_detail(fake_sp, self.ent_a)
        self.assertEqual(treso["total_tresorerie"], 10000)

        # 10. Échec de mise à jour ne retourne jamais un succès apparent (pas de statut ANNULE ni de texte de succès)
        async def _run_cancel_fail():
            with patch.dict(os.environ, {"GEMINI_API_KEY": "test_key"}), \
                 patch.object(agent_tools, "_get_cached_genai_client", return_value=_make_fake_genai_client("tx_active_2", "Vente Sucre")):
                return await agent_tools.executer_agent_growth(
                    sender_phone=self.phone_a,
                    user_text="annule vente sucre",
                    media_tuple=None,
                    history_50=[],
                    entreprise={"id": self.ent_a, "telephone_whatsapp": self.phone_a, "nom_entreprise": "PME A"},
                    onboarding_state={},
                    sp=fake_sp,
                    callbacks={
                        "get_onboarding_state": lambda *_a, **_kw: {},
                        "update_onboarding_state": lambda *_a, **_kw: None,
                        "get_transactions_resilient": db.get_transactions_resilient,
                        "update_transaction_resilient": lambda *_a, **_kw: {"status": "error", "message": "Refus forcé"},
                        "delete_transaction_resilient": db.delete_transaction_resilient,
                    },
                )

        with patch.object(db, "get_supabase_client", return_value=None):
            res_fail = asyncio.run(_run_cancel_fail())
        self.assertNotIn("Transaction annulée", str(res_fail or ""))
        still_active = db.get_transactions_resilient(self.ent_a)
        self.assertEqual([t["id"] for t in still_active], ["tx_active_2"])

    def test_09_physical_delete_refused_and_sync_queue_hardened(self):
        with patch.object(db, "get_supabase_client", return_value=None):
            db.save_transaction_resilient({
                "id": "tx_del_1",
                "entreprise_id": self.ent_a,
                "date_operation": "2026-12-30",
                "libelle": "Opération protégée",
                "compte_syscohada": "601",
                "type_flux": "SORTIE",
                "montant_fcfa": 5000,
                "source_paiement": "ESPECES",
            })

        # Suppression physique métier ordinaire refusée
        res_block = db.delete_transaction_resilient("tx_del_1", entreprise_id=self.ent_a)
        self.assertEqual(res_block.get("status"), "error")

        # Même en mode maintenance, refusée si preuve numérique rattachée
        fake_sp_with_proof = _FakeSupabase({
            "transactions": [{"id": "tx_del_1", "entreprise_id": self.ent_a}],
            "preuves_numeriques": [{"id": "pr_del_1", "transaction_id": "tx_del_1"}],
        })
        with patch.object(db, "get_supabase_client", return_value=fake_sp_with_proof):
            res_maint_proof = db.delete_transaction_resilient("tx_del_1", entreprise_id=self.ent_a, allow_maintenance_delete=True)
        self.assertEqual(res_maint_proof.get("status"), "error")
        self.assertEqual(len(fake_sp_with_proof.tables["preuves_numeriques"]), 1)

        # flush_sync_queue DELETE avec preuve rattachée ne supprime ni la preuve ni la transaction
        conn = db.get_sqlite_conn()
        conn.execute(
            "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('DELETE', 'transactions', 'tx_del_1', ?, '2026-12-30T10:00:00')",
            ('{"entreprise_id": "' + self.ent_a + '"}',),
        )
        conn.commit()
        conn.close()
        with patch.object(db, "get_supabase_client", return_value=fake_sp_with_proof):
            db.flush_sync_queue()
        self.assertEqual(len(fake_sp_with_proof.tables["preuves_numeriques"]), 1)
        self.assertEqual(len(fake_sp_with_proof.tables["transactions"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
