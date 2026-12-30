"""Tests isolés MISSION 7-NONIES : Idempotence distante illimitée (>50 refs + perte SQLite), conflits, RPC & file de réconciliation."""
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_M7N_32chars_Long!!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_M7N_32chars_Long!!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_M7N_32chars_Long!!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


def _sign_wave(secret: str, raw_body: bytes, ts: int = None) -> str:
    t_val = int(time.time()) if ts is None else int(ts)
    signed = f"{t_val}.".encode("utf-8") + raw_body
    v1 = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={t_val},v1={v1}"


def _make_wave_payload(tx_ref: str, phone: str, amount: int = 3500) -> bytes:
    return json.dumps({
        "type": "checkout.session.completed",
        "data": {
            "id": tx_ref,
            "amount": amount,
            "currency": "XOF",
            "payment_status": "succeeded",
            "client_reference": phone,
        },
    }).encode("utf-8")


class _FakeRemoteTable:
    def __init__(self, name: str, db_state: dict, fail_flag: dict):
        self.name = name
        self.db_state = db_state
        self.fail_flag = fail_flag
        self._op = "select"
        self._eqs = {}
        self._ilikes = {}
        self._payload = None

    def select(self, *_a, **_kw):
        self._op = "select"
        return self

    def eq(self, col, val):
        self._eqs[col] = val
        return self

    def ilike(self, col, val):
        self._ilikes[col] = val
        return self

    def limit(self, *_a, **_kw):
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def upsert(self, payload):
        self._op = "upsert"
        self._payload = payload
        return self

    def execute(self):
        if self.fail_flag.get("down"):
            raise RuntimeError("Simulated Supabase network failure")
        tbl = self.db_state.setdefault(self.name, [])
        if self.name == "entreprises":
            if self._op == "update" and isinstance(self._payload, dict):
                for row in tbl:
                    if row.get("id") == self._eqs.get("id") and "donnees_onboarding" in self._payload:
                        row["donnees_onboarding"] = dict(self._payload["donnees_onboarding"])
                return type("R", (), {"data": tbl[:1]})()
            if self._ilikes:
                val = str(next(iter(self._ilikes.values()))).replace("%", "")
                matched = [dict(r) for r in tbl if val in str(r.get("telephone_whatsapp") or "")]
                return type("R", (), {"data": matched[:1]})()
            return type("R", (), {"data": [dict(r) for r in tbl[:1]]})()

        pk_col = "tx_ref"
        if self._op == "upsert" and isinstance(self._payload, dict):
            pk_val = self._payload.get(pk_col)
            existing = next((r for r in tbl if r.get(pk_col) == pk_val), None)
            if existing:
                existing.update(self._payload)
            else:
                tbl.append(dict(self._payload))
            return type("R", (), {"data": [dict(self._payload)]})()

        if self._eqs:
            matched = [dict(r) for r in tbl if all(r.get(k) == v for k, v in self._eqs.items())]
            return type("R", (), {"data": matched[:1]})()
        return type("R", (), {"data": [dict(r) for r in tbl]})()


class _FakeRemoteSupabase:
    def __init__(self, db_state: dict, fail_flag: dict, rpc_handler=None):
        self.db_state = db_state
        self.fail_flag = fail_flag
        self.rpc_handler = rpc_handler

    def table(self, name: str):
        return _FakeRemoteTable(name, self.db_state, self.fail_flag)

    def rpc(self, fn_name: str, params: dict):
        if self.rpc_handler is None:
            raise RuntimeError("PGRST202: Could not find the function")
        res_data = self.rpc_handler(fn_name, params)
        return type("RpcCall", (), {"execute": lambda _self: type("R", (), {"data": res_data})()})()


def run_wave_durability_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m7n_")
    tmp_db = os.path.join(tmpdir, "test_m7n.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_m7n.json")
    wh_sec = "WaveSecret_M7Nonies_2026!"

    orig_db_path = db.SQLITE_DB_PATH
    db_alt = sys.modules.get("database")
    orig_alt_path = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None
    orig_onb_file = m.ONBOARDING_FILE

    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    if db_alt is not None and db_alt is not db:
        db_alt.SQLITE_DB_PATH = tmp_db
        db_alt._WAL_INITIALIZED = False
        db_alt.init_local_sqlite()
    m.ONBOARDING_FILE = tmp_onb

    try:
        db_state = {
            "entreprises": [
                {"id": 1, "telephone_whatsapp": "221773330001", "nom_entreprise": "PME Test 1", "etape_onboarding": "COMPLET", "donnees_onboarding": {"abonnement_valide": False, "voice_seconds_remaining": 0, "wave_tx_refs_applied": []}},
                {"id": 2, "telephone_whatsapp": "221773330002", "nom_entreprise": "PME Test 2", "etape_onboarding": "COMPLET", "donnees_onboarding": {"abonnement_valide": False, "voice_seconds_remaining": 0, "wave_tx_refs_applied": []}},
                {"id": 3, "telephone_whatsapp": "221773330003", "nom_entreprise": "PME Test 3", "etape_onboarding": "COMPLET", "donnees_onboarding": {"abonnement_valide": False, "voice_seconds_remaining": 0, "wave_tx_refs_applied": []}},
            ],
            "wave_abo_applied_refs": [],
            "abonnements_growth_remote": [],
            "wave_abo_reconciliation_queue": [],
        }
        fail_flag = {"down": False}
        fake_sp = _FakeRemoteSupabase(db_state, fail_flag)

        alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=fake_sp) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=fake_sp)
        with patch.object(m, "get_supabase", return_value=fake_sp), patch.object(db, "get_supabase_client", return_value=fake_sp), alt_ctx, patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            client = TestClient(m.app)

            # TEST 1 — Perte totale de SQLite après 1 paiement
            raw1 = _make_wave_payload("wv_m7n_t1", "221773330001", 3500)
            r1 = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw1)}, content=raw1)
            assert r1.status_code == 200 and r1.json()["status"] == "activated"
            assert int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"]) == 6000

            os.remove(tmp_db)
            db._WAL_INITIALIZED = False
            db.init_local_sqlite()
            if db_alt is not None and db_alt is not db:
                db_alt._WAL_INITIALIZED = False
                db_alt.init_local_sqlite()

            r1_rep = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw1)}, content=raw1)
            assert r1_rep.status_code == 200 and r1_rep.json()["status"] == "already_processed"
            assert int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"]) == 6000

            # TEST 2 — 55 renouvellements + perte totale de SQLite + rejeu wv_m7n_r00
            for i in range(55):
                raw_i = _make_wave_payload(f"wv_m7n_r{i:02d}", "221773330002", 3500)
                ri = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_i)}, content=raw_i)
                assert ri.status_code == 200 and ri.json()["status"] == "activated"

            don2 = db_state["entreprises"][1]["donnees_onboarding"]
            assert "wv_m7n_r00" not in don2["wave_tx_refs_applied"]
            assert int(don2["voice_seconds_remaining"]) == 55 * 6000
            exp_55 = don2["date_expiration_abonnement"]

            os.remove(tmp_db)
            db._WAL_INITIALIZED = False
            db.init_local_sqlite()
            if db_alt is not None and db_alt is not db:
                db_alt._WAL_INITIALIZED = False
                db_alt.init_local_sqlite()

            raw_r0 = _make_wave_payload("wv_m7n_r00", "221773330002", 3500)
            r0_rep = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_r0)}, content=raw_r0)
            assert r0_rep.status_code == 200 and r0_rep.json()["status"] == "already_processed"
            assert int(db_state["entreprises"][1]["donnees_onboarding"]["voice_seconds_remaining"]) == 55 * 6000
            assert db_state["entreprises"][1]["donnees_onboarding"]["date_expiration_abonnement"] == exp_55

            # TEST 3 — Anomalie téléphone ou montant différent sur référence existante -> 409 conflict_mismatch
            raw_bad_phone = _make_wave_payload("wv_m7n_r00", "221779999999", 3500)
            assert client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_bad_phone)}, content=raw_bad_phone).status_code == 409
            raw_bad_amt = _make_wave_payload("wv_m7n_r00", "221773330002", 10000)
            assert client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_bad_amt)}, content=raw_bad_amt).status_code == 409

            # TEST 4 — File durable de réconciliation (panne Supabase puis rétablissement)
            fail_flag["down"] = True
            raw_q = _make_wave_payload("wv_m7n_queue1", "221773330003", 3500)
            rq = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_q)}, content=raw_q)
            assert rq.status_code == 200 and rq.json()["status"] == "activated", f"{rq.status_code}: {rq.text}"

            conn = sqlite3.connect(tmp_db)
            q_row = conn.execute("SELECT status FROM wave_abo_reconciliation_queue WHERE tx_ref='wv_m7n_queue1'").fetchone()
            conn.close()
            assert q_row is not None and q_row[0] == "PENDING"

            fail_flag["down"] = False
            rec_res = db.reconcilier_wave_abo_queue(
                fake_sp,
                sync_onboarding_cb=lambda ph, pl: m.update_onboarding_state_batch(ph, pl),
            )
            assert rec_res["failed"] == 0
            # Si le worker daemon en arrière-plan a déjà pris le verrou, attendre brièvement qu'il termine
            if rec_res.get("skipped_concurrent"):
                time.sleep(0.5)
                rec_res = db.reconcilier_wave_abo_queue(
                    fake_sp,
                    sync_onboarding_cb=lambda ph, pl: m.update_onboarding_state_batch(ph, pl),
                )
                assert rec_res["failed"] == 0
            conn = sqlite3.connect(tmp_db)
            q_done = conn.execute("SELECT status FROM wave_abo_reconciliation_queue WHERE tx_ref='wv_m7n_queue1'").fetchone()
            conn.close()
            assert q_done is not None and q_done[0] == "DONE"
            assert any(r["tx_ref"] == "wv_m7n_queue1" and r["status"] == "ACTIF" for r in db_state["wave_abo_applied_refs"])
            assert any(r["tx_ref"] == "wv_m7n_queue1" and r["statut"] == "PAYE" for r in db_state["abonnements_growth_remote"])
            assert int(db_state["entreprises"][2]["donnees_onboarding"]["voice_seconds_remaining"]) == 6000

        # TEST 5 — Chemin RPC PostgreSQL atomique (simulé)
        rpc_calls = []

        def _fake_rpc(fn_name, params):
            rpc_calls.append((fn_name, params))
            return {"status": "activated", "tx_ref": params["p_tx_ref"], "phone": params["p_phone"]}

        fake_sp_rpc = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=_fake_rpc)
        alt_rpc = patch.object(db_alt, "get_supabase_client", return_value=fake_sp_rpc) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=fake_sp_rpc)
        with patch.object(m, "get_supabase", return_value=fake_sp_rpc), patch.object(db, "get_supabase_client", return_value=fake_sp_rpc), alt_rpc, patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            # Normalisation unifiée 77XXXXXXX / +221 77-XXX-XX-XX / 00221... -> 22177XXXXXXX
            assert db.normalize_sn_phone("773330001") == "221773330001"
            assert db.normalize_sn_phone("+221 77-333-00-01") == "221773330001"
            assert db.normalize_sn_phone("00221773330001") == "221773330001"
            raw_rpc = _make_wave_payload("wv_m7n_rpc1", "+221 77-333-00-01", 3500)
            rr = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_rpc)}, content=raw_rpc)
            assert rr.status_code == 200 and rr.json()["status"] == "activated"
            assert len(rpc_calls) == 1 and rpc_calls[0][0] == "process_wave_abonnement_tx"
            assert rpc_calls[0][1]["p_phone"] == "221773330001"
            # Cohérence cache local ONBOARDING_FILE + nom_entreprise dans miroir financier local après activation RPC
            assert int(m.get_onboarding_state("221773330001").get("voice_seconds_remaining") or 0) == 6000
            conn = sqlite3.connect(tmp_db)
            row_mir = conn.execute("SELECT nom_entreprise FROM abonnements_growth WHERE reference='wv_m7n_rpc1'").fetchone()
            conn.close()
            assert row_mir is not None and row_mir[0] == "PME Test 1"

        # TEST 8 — P1/P2 Sécurisation sélection Supabase STAGING & détection précise PGRST202 vs erreur SQL interne
        with patch.dict(os.environ, {"GROWTH_ENV": "staging", "SUPABASE_STAGING_URL": "https://yadwnvxkccgjtkicdfcn.supabase.co", "SUPABASE_STAGING_KEY": "stg_fake_key"}):
            u_ok, k_ok = db.resolve_supabase_credentials()
            assert "yadwnvxkccgjtkicdfcn.supabase.co" in u_ok and k_ok == "stg_fake_key"

        for bad_stg in (
            {"GROWTH_ENV": "staging", "SUPABASE_STAGING_URL": "", "SUPABASE_STAGING_KEY": "stg_fake_key"},
            {"GROWTH_ENV": "staging", "SUPABASE_STAGING_URL": "https://yadwnvxkccgjtkicdfcn.supabase.co", "SUPABASE_STAGING_KEY": ""},
            {"GROWTH_ENV": "staging", "SUPABASE_STAGING_URL": "https://axfrvtkvzdtrucnvkqsf.supabase.co", "SUPABASE_STAGING_KEY": "stg_fake_key"},
            {"GROWTH_ENV": "staging", "SUPABASE_STAGING_URL": "https://unknownproj12345678.supabase.co", "SUPABASE_STAGING_KEY": "stg_fake_key"},
            {"GROWTH_ENV": "preprod_unknown", "SUPABASE_URL": "https://axfrvtkvzdtrucnvkqsf.supabase.co", "SUPABASE_KEY": "k"},
        ):
            raised_bad = False
            with patch.dict(os.environ, bad_stg):
                try:
                    db.resolve_supabase_credentials()
                except RuntimeError:
                    raised_bad = True
            assert raised_bad is True, bad_stg

        with patch.dict(os.environ, {"GROWTH_ENV": "production", "SUPABASE_URL": "https://axfrvtkvzdtrucnvkqsf.supabase.co", "SUPABASE_KEY": "prod_fake_key"}):
            u_pr, k_pr = db.resolve_supabase_credentials()
            assert "axfrvtkvzdtrucnvkqsf.supabase.co" in u_pr and k_pr == "prod_fake_key"

        # Erreur SQL interne contenant "does not exist" ne doit PAS déclencher rpc_not_deployed ni repli SQLite -> 503
        fake_sp_sql_err = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=lambda _f, _p: (_ for _ in ()).throw(RuntimeError('relation "internal_tmp" does not exist')))
        with patch.object(m, "get_supabase", return_value=fake_sp_sql_err), patch.object(db, "get_supabase_client", return_value=fake_sp_sql_err), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_sqli = _make_wave_payload("wv_m7q_sqli_err", "221773330001", 3500)
            assert TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_sqli)}, content=raw_sqli).status_code == 503

        # TEST 6 — P0-A : Sécurisation du repli SQLite (timeout RPC, prod PGRST202, permission, erreur métier)
        # 6A: Timeout RPC après commit serveur -> vérifie remote ACTIF -> already_processed, 0 crédit local
        def _rpc_timeout_committed(_fn, params):
            db_state["wave_abo_applied_refs"].append({"tx_ref": params["p_tx_ref"], "phone": params["p_phone"], "montant_fcfa": params["p_montant"], "status": "ACTIF"})
            raise TimeoutError("ReadTimeout after commit")

        fake_sp_to1 = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=_rpc_timeout_committed)
        with patch.object(m, "get_supabase", return_value=fake_sp_to1), patch.object(db, "get_supabase_client", return_value=fake_sp_to1), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_to1 = _make_wave_payload("wv_m7o_to1", "221773330001", 3500)
            r_to1 = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_to1)}, content=raw_to1)
            assert r_to1.status_code == 200 and r_to1.json()["status"] == "already_processed"

        # 6B: Timeout RPC sans preuve distante -> 503 (aucun repli SQLite, aucun crédit ni écriture financière)
        sec_before_6b = int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"])
        exp_before_6b = db_state["entreprises"][0]["donnees_onboarding"].get("date_expiration_abonnement")
        def _rpc_timeout_unknown(_fn, _params):
            raise TimeoutError("ConnectTimeout")

        fake_sp_to2 = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=_rpc_timeout_unknown)
        with patch.object(m, "get_supabase", return_value=fake_sp_to2), patch.object(db, "get_supabase_client", return_value=fake_sp_to2), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_to2 = _make_wave_payload("wv_m7o_to2", "221773330001", 3500)
            r_to2 = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_to2)}, content=raw_to2)
            assert r_to2.status_code == 503
        assert int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"]) == sec_before_6b
        assert db_state["entreprises"][0]["donnees_onboarding"].get("date_expiration_abonnement") == exp_before_6b
        conn = sqlite3.connect(tmp_db)
        assert conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7o_to2'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM wave_abo_refs_used WHERE tx_ref='wv_m7o_to2'").fetchone()[0] == 0
        conn.close()

        # 6C: Production / Render + WAVE_ALLOW_SQLITE_FALLBACK=1 + PGRST202 -> 503 (verrouillage strict)
        for env_case in (
            {"GROWTH_ENV": "production", "WAVE_ALLOW_SQLITE_FALLBACK": "1"},
            {"RENDER": "true", "WAVE_ALLOW_SQLITE_FALLBACK": "1"},
            {"ENVIRONMENT": "production", "WAVE_ALLOW_SQLITE_FALLBACK": "1"},
            {"ENVIRONMENT": "development", "RENDER": "true", "WAVE_ALLOW_SQLITE_FALLBACK": "1"},
        ):
            with patch.dict(os.environ, env_case):
                assert db.is_wave_sqlite_fallback_allowed() is False
        with patch.dict(os.environ, {"GROWTH_ENV": "", "ENVIRONMENT": "", "RENDER": "", "WAVE_ALLOW_SQLITE_FALLBACK": ""}):
            assert db.is_wave_sqlite_fallback_allowed() is True

        fake_sp_prod = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=None)
        with patch.object(m, "get_supabase", return_value=fake_sp_prod), patch.object(db, "get_supabase_client", return_value=fake_sp_prod), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec, "GROWTH_ENV": "production", "WAVE_ALLOW_SQLITE_FALLBACK": "1"}):
            raw_p202 = _make_wave_payload("wv_m7o_prod202", "221773330001", 3500)
            r_p202 = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_p202)}, content=raw_p202)
            assert r_p202.status_code == 503
        assert int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"]) == sec_before_6b

        # 6D: Permission denied (42501) -> 503 ; entreprise_not_found -> 422 (sans crédit ni abonnement)
        fake_sp_perm = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=lambda _f, _p: (_ for _ in ()).throw(RuntimeError("42501 permission denied")))
        with patch.object(m, "get_supabase", return_value=fake_sp_perm), patch.object(db, "get_supabase_client", return_value=fake_sp_perm), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_perm = _make_wave_payload("wv_m7o_perm", "221773330001", 3500)
            assert TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_perm)}, content=raw_perm).status_code == 503
        assert int(db_state["entreprises"][0]["donnees_onboarding"]["voice_seconds_remaining"]) == sec_before_6b

        fake_sp_biz = _FakeRemoteSupabase(db_state, {"down": False}, rpc_handler=lambda _f, _p: (_ for _ in ()).throw(RuntimeError("entreprise_not_found:221770000000")))
        with patch.object(m, "get_supabase", return_value=fake_sp_biz), patch.object(db, "get_supabase_client", return_value=fake_sp_biz), patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_biz = _make_wave_payload("wv_m7o_biz", "221770000000", 3500)
            assert TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_biz)}, content=raw_biz).status_code == 422
        conn = sqlite3.connect(tmp_db)
        assert conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7o_biz'").fetchone()[0] == 0
        conn.close()

        # TEST 7 — Réveil automatique du worker au startup FastAPI + unicité du thread worker
        import threading
        db.stop_sync_worker(wait_seconds=0.2)
        conn = sqlite3.connect(tmp_db)
        conn.execute(
            "INSERT OR REPLACE INTO wave_abo_reconciliation_queue (tx_ref, phone, montant_fcfa, plan_label, payload_json, status, attempts, created_at, updated_at) "
            "VALUES ('wv_m7t_startup1', '221773330003', 3500.0, 'Starter 100 min', '{\"last_wave_tx_ref\": \"wv_m7t_startup1\"}', 'PENDING', 0, '2026-12-29T20:00:00', '2026-12-29T20:00:00')"
        )
        conn.commit()
        conn.close()

        fake_sp_start = _FakeRemoteSupabase(db_state, {"down": False})
        with patch.object(m, "get_supabase", return_value=fake_sp_start), patch.object(db, "get_supabase_client", return_value=fake_sp_start), patch.object(m.scheduler, "start", return_value=None):
            with TestClient(m.app):
                db._wake_sync_worker()
                db._wake_sync_worker()
                deadline_w = time.time() + 5.0
                done_startup = False
                while time.time() < deadline_w:
                    c_chk = sqlite3.connect(tmp_db)
                    r_st = c_chk.execute("SELECT status FROM wave_abo_reconciliation_queue WHERE tx_ref='wv_m7t_startup1'").fetchone()
                    c_chk.close()
                    if r_st and r_st[0] == "DONE":
                        done_startup = True
                        break
                    time.sleep(0.05)
                assert done_startup is True
                worker_threads = [t for t in threading.enumerate() if t.name == "grow_supabase_sync" and t.is_alive()]
                assert len(worker_threads) == 1

        print("ALL_M7_NONIES_WAVE_DURABILITY_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db_path
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        m.ONBOARDING_FILE = orig_onb_file


if __name__ == "__main__":
    run_wave_durability_tests()
