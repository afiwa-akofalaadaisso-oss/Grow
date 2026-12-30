"""Tests ciblés Lot P0-C.2-F : Fail-closed et intégrité propriétaire de modifier-transaction & sync_queue."""
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0C2F_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0C2F_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0C2F_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _FakeTableQuery:
    def __init__(self, table_name, state, raise_on_exec=False):
        self.table_name = table_name
        self.state = state
        self.raise_on_exec = raise_on_exec
        self._op = None
        self._filters = {}
        self._payload = None

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = dict(payload)
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def limit(self, _n):
        return self

    def execute(self):
        if self.raise_on_exec:
            raise RuntimeError("Supabase simulated network failure")
        if self.table_name == "preuves_numeriques" and self._op == "insert":
            self.state["preuves"].append(self._payload)
            return _FakeResult([self._payload])
        if self.table_name == "transactions":
            txs = self.state["transactions"]
            if self._op == "select":
                tid = str(self._filters.get("id") or "")
                row = txs.get(tid)
                return _FakeResult([dict(row)] if row else [])
            if self._op == "update":
                self.state["update_calls"].append({"filters": dict(self._filters), "payload": dict(self._payload)})
                tid = str(self._filters.get("id") or "")
                row = txs.get(tid)
                if not row:
                    return _FakeResult([])
                if "entreprise_id" in self._filters and str(row.get("entreprise_id") or "") != str(self._filters["entreprise_id"]):
                    return _FakeResult([])
                row.update(self._payload)
                return _FakeResult([dict(row)])
        return _FakeResult([])


class _FakeSupabase:
    def __init__(self, state, raise_on_tx=False):
        self.state = state
        self.raise_on_tx = raise_on_tx

    def table(self, name):
        return _FakeTableQuery(name, self.state, raise_on_exec=(self.raise_on_tx and name == "transactions"))


def run_p0_c2_fail_closed_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0c2f_")
    tmp_db = os.path.join(tmpdir, "test_p0c2f.db")
    tmp_onb = os.path.join(tmpdir, "onb_p0c2f.json")
    orig_db = db.SQLITE_DB_PATH
    orig_onb = m.ONBOARDING_FILE
    db_alt = sys.modules.get("database")
    orig_alt_path = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None

    db.stop_sync_worker(wait_seconds=0.2)
    if db_alt is not None and db_alt is not db:
        db_alt.stop_sync_worker(wait_seconds=0.2)

    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    if db_alt is not None and db_alt is not db:
        db_alt.SQLITE_DB_PATH = tmp_db
        db_alt._WAL_INITIALIZED = False
        db_alt.init_local_sqlite()
    m.ONBOARDING_FILE = tmp_onb

    def _seed_sqlite():
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM sync_queue")
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM entreprises")
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, date_inscription, updated_at)
                   VALUES ('ent-c2-a', '221770001111', 'PME Alpha', 'EI', 'EI', '2026-12-01T10:00:00', '2026-12-01T10:00:00')"""
            )
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, date_inscription, updated_at)
                   VALUES ('ent-c2-b', '221770002222', 'PME Beta', 'SARL', 'SOCIETE', '2026-12-01T10:00:00', '2026-12-01T10:00:00')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-local-a', 'ent-c2-a', '2026-12-29', 'Vente Alpha SQLite', '701', 'ENTREE', 10000, 'ESPECES', '2026-12-29T10:00:00', '2026-12-29T10:00:00')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-local-b', 'ent-c2-b', '2026-12-29', 'Vente Beta SQLite', '701', 'ENTREE', 50000, 'WAVE', '2026-12-29T10:00:00', '2026-12-29T10:00:00')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-mismatch', 'ent-c2-a', '2026-12-29', 'Vente Mismatch', '701', 'ENTREE', 25000, 'ESPECES', '2026-12-29T10:00:00', '2026-12-29T10:00:00')"""
            )
            conn.commit()
        finally:
            conn.close()

    def _get_sync_queue():
        c = sqlite3.connect(tmp_db)
        try:
            return c.execute("SELECT id, action, table_name, record_id, payload FROM sync_queue ORDER BY id ASC").fetchall()
        finally:
            c.close()

    def _assert_b_intact(fake_state):
        c = sqlite3.connect(tmp_db)
        try:
            row_b = c.execute("SELECT id, libelle, montant_fcfa FROM transactions WHERE id='tx-local-b'").fetchone()
            assert row_b == ("tx-local-b", "Vente Beta SQLite", 50000.0), f"SQLite B altérée: {row_b}"
        finally:
            c.close()
        assert fake_state["transactions"]["tx-remote-b"]["libelle"] == "Vente Beta Remote"
        assert fake_state["transactions"]["tx-remote-b"]["montant_fcfa"] == 75000

    def _with_sp(sp_obj):
        stack = ExitStack()
        stack.enter_context(patch.object(m, "get_supabase", return_value=sp_obj))
        stack.enter_context(patch.object(m, "get_supabase_client", return_value=sp_obj))
        stack.enter_context(patch.object(db, "get_supabase_client", return_value=sp_obj))
        stack.enter_context(patch.object(db, "_wake_sync_worker", return_value=None))
        if db_alt is not None and db_alt is not db:
            stack.enter_context(patch.object(db_alt, "get_supabase_client", return_value=sp_obj))
            stack.enter_context(patch.object(db_alt, "_wake_sync_worker", return_value=None))
        return stack

    try:
        _seed_sqlite()
        fake_state = {
            "transactions": {
                "tx-local-a": {"id": "tx-local-a", "entreprise_id": "ent-c2-a", "libelle": "Vente Alpha SQLite", "montant_fcfa": 10000},
                "tx-remote-a": {"id": "tx-remote-a", "entreprise_id": "ent-c2-a", "libelle": "Vente Alpha Remote", "montant_fcfa": 30000},
                "tx-remote-b": {"id": "tx-remote-b", "entreprise_id": "ent-c2-b", "libelle": "Vente Beta Remote", "montant_fcfa": 75000},
                "tx-mismatch": {"id": "tx-mismatch", "entreprise_id": "ent-c2-b", "libelle": "Vente Mismatch Remote", "montant_fcfa": 25000},
            },
            "preuves": [],
            "update_calls": [],
        }
        sp_ok = _FakeSupabase(fake_state)
        client = TestClient(m.app)
        hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}

        # 1. Transaction A existant dans SQLite -> 200, entreprise_id conservé dans sync_queue
        with _with_sp(sp_ok):
            r1 = client.post("/api/modifier-transaction", headers=hdr_a, json={"id": "tx-local-a", "libelle": "Vente Alpha MAJ", "montant_fcfa": 12000})
            assert r1.status_code == 200 and r1.json().get("status") == "success"
            sq = _get_sync_queue()
            assert len(sq) == 1 and sq[0][3] == "tx-local-a"
            assert json.loads(sq[0][4]).get("entreprise_id") == "ent-c2-a"
            # Flush sync_queue -> vérifie filtre entreprise_id
            flushed = db.flush_sync_queue()
            assert flushed == 1
            assert fake_state["transactions"]["tx-local-a"]["libelle"] == "Vente Alpha MAJ"
            assert fake_state["update_calls"][-1]["filters"] == {"id": "tx-local-a", "entreprise_id": "ent-c2-a"}
            assert "entreprise_id" not in fake_state["update_calls"][-1]["payload"]

        # 2, 4, 7, 8, 9, 10, 11, 12 : Tous les refus -> 403, zéro sync_queue, zéro preuve, B intacte
        with _with_sp(sp_ok):
            refusals = [
                # Scénario 2 : Transaction B dans SQLite
                {"id": "tx-local-b", "libelle": "Hack B", "justificatif_url": "https://evil/1.jpg"},
                # Scénario 4 : Absente SQLite, présente Supabase pour B
                {"id": "tx-remote-b", "libelle": "Hack Remote B", "justificatif_url": "https://evil/2.jpg"},
                # Scénario 7 : Incohérence SQLite (A) vs Supabase (B)
                {"id": "tx-mismatch", "libelle": "Mismatch", "justificatif_url": "https://evil/3.jpg"},
                # Scénario 8 : Falsification phone
                {"id": "tx-local-a", "phone": "221770002222", "libelle": "Spoof phone", "justificatif_url": "https://evil/4.jpg"},
                # Scénario 9 : Falsification entreprise_id
                {"id": "tx-local-a", "entreprise_id": "ent-c2-b", "libelle": "Spoof ent", "justificatif_url": "https://evil/5.jpg"},
            ]
            for body in refusals:
                resp = client.post("/api/modifier-transaction", headers=hdr_a, json=body)
                assert resp.status_code == 403, f"Attendu 403 pour {body}, obtenu {resp.status_code}: {resp.text}"
            assert len(_get_sync_queue()) == 0
            assert len(fake_state["preuves"]) == 0
            _assert_b_intact(fake_state)

        # 3. Absente de SQLite mais présente dans Supabase pour A -> 200, mise en file sécurisée + flush
        with _with_sp(sp_ok):
            r3 = client.post("/api/modifier-transaction", headers=hdr_a, json={"id": "tx-remote-a", "libelle": "Remote A MAJ", "montant_fcfa": 35000})
            assert r3.status_code == 200 and r3.json().get("status") == "success"
            sq3 = _get_sync_queue()
            assert len(sq3) == 1 and sq3[0][3] == "tx-remote-a"
            assert json.loads(sq3[0][4]).get("entreprise_id") == "ent-c2-a"
            assert db.flush_sync_queue() == 1
            assert fake_state["transactions"]["tx-remote-a"]["libelle"] == "Remote A MAJ"
            assert fake_state["transactions"]["tx-remote-a"]["montant_fcfa"] == 35000

        # 6. Transaction absente des deux sources (SQLite vide + Supabase joignable confirmant absence) -> 404
        with _with_sp(sp_ok):
            r6 = client.post("/api/modifier-transaction", headers=hdr_a, json={"id": "tx-totally-missing", "libelle": "X", "justificatif_url": "https://evil/6.jpg"})
            assert r6.status_code == 404
            assert len(_get_sync_queue()) == 0
            assert len(fake_state["preuves"]) == 0

        # 5. SQLite vide (pour cette tx) et Supabase indisponible (None puis exception réseau) -> 503
        for sp_down in (None, _FakeSupabase(fake_state, raise_on_tx=True)):
            with _with_sp(sp_down):
                r5 = client.post("/api/modifier-transaction", headers=hdr_a, json={"id": "tx-remote-b", "libelle": "Offline hijack", "justificatif_url": "https://evil/7.jpg"})
                assert r5.status_code == 503, f"Attendu 503, obtenu {r5.status_code}"
                assert len(_get_sync_queue()) == 0
                assert len(fake_state["preuves"]) == 0

        # 10b. Appel direct update_transaction_resilient avec mauvais entreprise_id ou tx absente -> refus, zéro sync_queue
        with _with_sp(sp_ok):
            res_bad = db.update_transaction_resilient("tx-local-b", {"libelle": "Direct hijack"}, entreprise_id="ent-c2-a")
            assert res_bad.get("status") == "error"
            res_miss = db.update_transaction_resilient("tx-never-existed", {"libelle": "Ghost"}, entreprise_id="ent-c2-a")
            assert res_miss.get("status") == "error"
            assert len(_get_sync_queue()) == 0
            _assert_b_intact(fake_state)

        # 13. Synchronisation différée avec désynchronisation de propriétaire -> flush_sync_queue bloque et purge
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute(
                "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPDATE', 'transactions', ?, ?, '2026-12-30T10:00:00')",
                ("tx-remote-b", json.dumps({"libelle": "Cross-tenant sync", "entreprise_id": "ent-c2-a"})),
            )
            conn.commit()
        finally:
            conn.close()
        with _with_sp(sp_ok):
            flushed_bad = db.flush_sync_queue()
            assert flushed_bad == 0
            assert len(_get_sync_queue()) == 0
            _assert_b_intact(fake_state)

        print("ALL_P0_C2_FAIL_CLOSED_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        m.ONBOARDING_FILE = orig_onb
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        for fn in (tmp_db, tmp_onb):
            if os.path.exists(fn):
                try:
                    os.remove(fn)
                except Exception:
                    pass
        try:
            os.rmdir(tmpdir)
        except Exception:
            pass


if __name__ == "__main__":
    run_p0_c2_fail_closed_tests()
