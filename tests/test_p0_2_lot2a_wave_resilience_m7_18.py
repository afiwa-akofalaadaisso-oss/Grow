"""Tests isolés MISSION 7-SEIZE OCTODECIES : Résilience Wave Abonnement (SQLite indispo post-RPC, perte disque éphémère, backoff & FAILED)."""
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_M718_32chars_Long!!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_M718_32chars_Long!!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_M718_32chars_Long!!"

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
        self._order_col = None
        self._order_desc = False
        self._range = None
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

    def order(self, col, desc=False):
        self._order_col = col
        self._order_desc = bool(desc)
        return self

    def range(self, start: int, end: int):
        self._range = (int(start), int(end))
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
        if self.fail_flag.get("perm_err") and self.name == "abonnements_growth_remote":
            raise db.WaveRefMismatchError("Simulated conflict_mismatch 409")
        if self.fail_flag.get("close_err") and self.name == "wave_abo_reconciliation_queue" and self._op == "upsert":
            if isinstance(self._payload, dict) and self._payload.get("status") in ("DONE", "FAILED"):
                raise RuntimeError("Simulated remote closure network error")
        tbl = self.db_state.setdefault(self.name, [])
        if self.name == "entreprises":
            if self._op == "update" and isinstance(self._payload, dict):
                self.fail_flag["ent_updates"] = int(self.fail_flag.get("ent_updates", 0)) + 1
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
            if self.name == "abonnements_growth_remote":
                self.fail_flag["fin_upserts"] = int(self.fail_flag.get("fin_upserts", 0)) + 1
            pk_val = self._payload.get(pk_col)
            existing = next((r for r in tbl if r.get(pk_col) == pk_val), None)
            if existing:
                existing.update(self._payload)
            else:
                tbl.append(dict(self._payload))
            return type("R", (), {"data": [dict(self._payload)]})()

        matched = [dict(r) for r in tbl if all(r.get(k) == v for k, v in self._eqs.items())] if self._eqs else [dict(r) for r in tbl]
        if self._order_col:
            matched.sort(key=lambda r: r.get(self._order_col, 0), reverse=self._order_desc)
        if self._range is not None:
            s_idx, e_idx = self._range
            matched = matched[s_idx:e_idx + 1]
        return type("R", (), {"data": matched})()


class _FakeRemoteSupabase:
    def __init__(self, db_state: dict, fail_flag: dict, rpc_handler=None):
        self.db_state = db_state
        self.fail_flag = fail_flag
        self.rpc_handler = rpc_handler

    def table(self, name: str):
        return _FakeRemoteTable(name, self.db_state, self.fail_flag)

    def rpc(self, fn_name: str, params: dict):
        if self.rpc_handler:
            res_data = self.rpc_handler(fn_name, params)
            return type("RpcCall", (), {"execute": lambda _self: type("R", (), {"data": res_data})()})()
        return type("RpcCall", (), {"execute": lambda _self: type("R", (), {"data": {"status": "rpc_not_deployed"}})()})()


def run_resilience_m7_18_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m718_")
    tmp_db = os.path.join(tmpdir, "test_m718.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_m718.json")
    wh_sec = "WaveSecret_M718_Resilience!"

    orig_db_path = db.SQLITE_DB_PATH
    orig_onb_file = m.ONBOARDING_FILE
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    m.ONBOARDING_FILE = tmp_onb

    try:
        db_state = {
            "entreprises": [
                {"id": "ent-1", "telephone_whatsapp": "221771110001", "donnees_onboarding": {}},
            ],
            "wave_abo_applied_refs": [],
            "abonnements_growth_remote": [],
            "wave_abo_reconciliation_queue": [],
        }
        fail_flag = {"down": False, "perm_err": False}

        # TEST 1 — SQLite indisponible après validation PostgreSQL (activated / already_processed / ACTIF) -> HTTP 200
        def _rpc_handler(_fn, params):
            if _fn != "process_wave_abonnement_tx":
                return {"status": "rpc_not_deployed"}
            tx = params["p_tx_ref"]
            if tx == "wv_m718_act":
                return {"status": "activated", "tx_ref": tx}
            if tx == "wv_m718_dup":
                return {"status": "already_processed", "tx_ref": tx}
            return {"status": "rpc_not_deployed"}

        fake_sp = _FakeRemoteSupabase(db_state, fail_flag, rpc_handler=_rpc_handler)
        client = TestClient(m.app)

        with patch.object(m, "get_supabase", return_value=fake_sp), \
             patch.object(db, "get_supabase_client", return_value=fake_sp), \
             patch.object(db, "marquer_wave_abo_applied_ref", side_effect=OSError("SQLite disk unavailable")), \
             patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec, "GROWTH_ENV": "production"}):

            # 1a. RPC activated avec SQLite down -> 200 activated (pas 500)
            raw_act = _make_wave_payload("wv_m718_act", "221771110001", 3500)
            r_act = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_act)}, content=raw_act)
            assert r_act.status_code == 200 and r_act.json()["status"] == "activated", f"{r_act.status_code}: {r_act.text}"

            # 1b. RPC already_processed avec SQLite down -> 200 already_processed
            raw_dup = _make_wave_payload("wv_m718_dup", "221771110001", 3500)
            r_dup = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_dup)}, content=raw_dup)
            assert r_dup.status_code == 200 and r_dup.json()["status"] == "already_processed", f"{r_dup.status_code}: {r_dup.text}"

            # 1c. verifier_wave_abo_applied_ref_remote == ACTIF avec SQLite down -> 200 already_processed
            db_state["wave_abo_applied_refs"].append({"tx_ref": "wv_m718_rem", "phone": "221771110001", "montant_fcfa": 3500, "status": "ACTIF"})
            raw_rem = _make_wave_payload("wv_m718_rem", "221771110001", 3500)
            r_rem = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_rem)}, content=raw_rem)
            assert r_rem.status_code == 200 and r_rem.json()["status"] == "already_processed", f"{r_rem.status_code}: {r_rem.text}"

        # TEST 2 — Persistance distante et reprise après perte disque éphémère (SQLite vide/indisponible)
        with patch.object(db, "_wake_sync_worker", return_value=None):
            # 2a. SQLite down au enqueue, mais Supabase OK -> ne lève pas et écrit dans remote
            with patch.object(db, "get_sqlite_conn", side_effect=OSError("Ephemeral disk error")):
                db.enregistrer_wave_reconciliation_pending(
                    "wv_m718_ephem", "221771110001", 3500, "Starter",
                    {"abonnement_valide": True}, error_msg="disk err", sp=fake_sp,
                )
            assert any(r["tx_ref"] == "wv_m718_ephem" and r["status"] == "PENDING" for r in db_state["wave_abo_reconciliation_queue"])

            # 2b. SQLite vide (nouveau conteneur Render) -> reconcilier_wave_abo_queue récupère la tâche distante et la passe DONE
            rec_ephem = db.reconcilier_wave_abo_queue(fake_sp)
            assert rec_ephem["done"] == 1 and rec_ephem["failed"] == 0, rec_ephem
            rem_row = next(r for r in db_state["wave_abo_reconciliation_queue"] if r["tx_ref"] == "wv_m718_ephem")
            assert rem_row["status"] == "DONE"
            assert any(r["tx_ref"] == "wv_m718_ephem" and r["status"] == "ACTIF" for r in db_state["wave_abo_applied_refs"])

            # 2c. Les deux indisponibles -> lève RuntimeError explicite
            fail_flag["down"] = True
            raised = False
            try:
                with patch.object(db, "get_sqlite_conn", side_effect=OSError("Disk down")):
                    db.enregistrer_wave_reconciliation_pending(
                        "wv_m718_both_down", "221771110001", 3500, "Starter", {}, sp=fake_sp,
                    )
            except RuntimeError:
                raised = True
            assert raised, "Doit lever RuntimeError si SQLite et Supabase sont tous deux indisponibles"
            fail_flag["down"] = False

            # TEST 3 — Backoff exponentiel et transition FAILED sur erreur permanente / max_attempts
            # 3a. Erreur transitoire -> backoff empêche le retry immédiat quand respect_backoff=True
            db.enregistrer_wave_reconciliation_pending(
                "wv_m718_backoff", "221771110001", 3500, "Starter", {}, sp=fake_sp,
            )
            fail_flag["down"] = True
            with patch.dict(os.environ, {"WAVE_RECON_BACKOFF_BASE_SECONDS": "60", "WAVE_RECON_MAX_ATTEMPTS": "3"}):
                r_b1 = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
                assert r_b1["failed"] == 1 and r_b1["done"] == 0

                fail_flag["down"] = False
                # Retry immédiat avec respect_backoff=True -> ignoré car next_retry_at est à +60s
                r_b2 = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
                assert r_b2["skipped_backoff"] == 1 and r_b2["done"] == 0, r_b2

                # Quand next_retry_at est expiré -> reprise réussie (DONE)
                past_iso = (datetime.utcnow() - timedelta(seconds=5)).isoformat()
                conn = sqlite3.connect(tmp_db)
                conn.execute("UPDATE wave_abo_reconciliation_queue SET next_retry_at = ? WHERE tx_ref = ?", (past_iso, "wv_m718_backoff"))
                conn.commit()
                conn.close()
                r_b3 = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
                assert r_b3["done"] == 1 and r_b3["failed"] == 0, r_b3

            # 3b. Erreur permanente -> passe immédiatement en FAILED sans attendre max_attempts
            db.enregistrer_wave_reconciliation_pending(
                "wv_m718_perm", "221771110001", 3500, "Starter", {}, sp=fake_sp,
            )
            fail_flag["perm_err"] = True
            r_perm = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
            assert r_perm["failed"] == 1
            fail_flag["perm_err"] = False
            conn = sqlite3.connect(tmp_db)
            st_perm = conn.execute("SELECT status, attempts FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_m718_perm'").fetchone()
            conn.close()
            assert st_perm == ("FAILED", 1), st_perm
            # Un appel ultérieur ne doit plus retenter la ligne FAILED
            r_perm2 = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
            assert r_perm2["done"] == 0 and r_perm2["failed"] == 0

            # 3c. Max attempts (2) sur erreur transitoire -> passe en FAILED
            db.enregistrer_wave_reconciliation_pending(
                "wv_m718_max", "221771110001", 3500, "Starter", {}, sp=fake_sp,
            )
            fail_flag["down"] = True
            with patch.dict(os.environ, {"WAVE_RECON_MAX_ATTEMPTS": "2"}):
                db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=False)
                db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=False)
            fail_flag["down"] = False
            conn = sqlite3.connect(tmp_db)
            st_max = conn.execute("SELECT status, attempts, next_retry_at FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_m718_max'").fetchone()
            conn.close()
            assert st_max[0] == "FAILED" and st_max[1] == 2 and st_max[2] is not None, st_max

            # Synchroniser la clôture distante FAILED de wv_m718_max avant Test 4
            db._retry_pending_remote_closures(fake_sp)
            db_state["wave_abo_reconciliation_queue"] = [
                r for r in db_state["wave_abo_reconciliation_queue"] if r.get("tx_ref") != "wv_m718_max"
            ]

            # TEST 4 — Clôture distante DONE/FAILED: next_retry_at jamais NULL + reprise clôture seule sans réexécuter le métier
            for rem_r in db_state["wave_abo_reconciliation_queue"]:
                if rem_r.get("status") in ("DONE", "FAILED"):
                    nr_val = rem_r.get("next_retry_at")
                    assert nr_val is not None, f"next_retry_at NULL interdit sur {rem_r['tx_ref']}"
                    parsed_nr = db._parse_utc_dt(nr_val)
                    assert parsed_nr is not None and parsed_nr.tzinfo is not None

            fail_flag["fin_upserts"] = 0
            db.enregistrer_wave_reconciliation_pending(
                "wv_m718_close_retry", "221771110001", 3500, "Starter", {}, sp=fake_sp,
            )
            fail_flag["close_err"] = True
            r_cr1 = db.reconcilier_wave_abo_queue(fake_sp)
            assert r_cr1["done"] == 1 and fail_flag["fin_upserts"] == 1
            fail_flag["close_err"] = False

            conn = sqlite3.connect(tmp_db)
            rcp = conn.execute("SELECT status, remote_close_pending FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_m718_close_retry'").fetchone()
            conn.close()
            assert rcp == ("DONE", 1), rcp

            # Relance après rétablissement: clôture distante réussie SANS nouveau upsert financier
            r_cr2 = db.reconcilier_wave_abo_queue(fake_sp)
            assert r_cr2["done"] == 0 and fail_flag["fin_upserts"] == 1
            conn = sqlite3.connect(tmp_db)
            rcp2 = conn.execute("SELECT status, remote_close_pending FROM wave_abo_reconciliation_queue WHERE tx_ref = 'wv_m718_close_retry'").fetchone()
            conn.close()
            assert rcp2 == ("DONE", 0), rcp2
            rem_cr = next(r for r in db_state["wave_abo_reconciliation_queue"] if r["tx_ref"] == "wv_m718_close_retry")
            assert rem_cr["status"] == "DONE" and rem_cr["next_retry_at"] is not None

            # TEST 5 — Prévention du rejeu destructeur sur donnees_onboarding après un renouvellement plus récent
            db_state["entreprises"][0]["donnees_onboarding"] = {
                "abonnement_valide": True,
                "last_wave_tx_ref": "wv_m718_newer",
                "wave_tx_refs_applied": ["wv_m718_older", "wv_m718_newer"],
                "voice_seconds_remaining": 18000,
                "date_expiration_abonnement": "2027-03-01 00:00:00",
                "supabase_sync_pending": False,
            }
            fail_flag["ent_updates"] = 0
            db.enregistrer_wave_reconciliation_pending(
                "wv_m718_older", "221771110001", 3500, "Starter",
                {"last_wave_tx_ref": "wv_m718_older", "voice_seconds_remaining": 6000, "date_expiration_abonnement": "2027-01-01 00:00:00"},
                sp=fake_sp,
            )
            r_old = db.reconcilier_wave_abo_queue(fake_sp)
            assert r_old["done"] == 1
            ent_don = db_state["entreprises"][0]["donnees_onboarding"]
            assert ent_don["voice_seconds_remaining"] == 18000
            assert ent_don["date_expiration_abonnement"] == "2027-03-01 00:00:00"
            assert ent_don["last_wave_tx_ref"] == "wv_m718_newer"
            assert fail_flag["ent_updates"] == 0

            # TEST 6 — Pagination déterministe > 1000 tâches PENDING distantes + horodatages UTC (format Z)
            pag_state = {
                "wave_abo_reconciliation_queue": [
                    {"id": i, "tx_ref": f"wv_pag_{i:04d}", "phone": "221771110001", "montant_fcfa": 3500, "status": "PENDING", "next_retry_at": "2099-01-01T00:00:00Z"}
                    for i in range(1, 1206)
                ]
            }
            pag_sp = _FakeRemoteSupabase(pag_state, {"down": False})
            fetched = db._fetch_remote_pending_wave_tasks(pag_sp)
            assert len(fetched) == 1205
            assert fetched[0]["tx_ref"] == "wv_pag_0001" and fetched[-1]["tx_ref"] == "wv_pag_1205"

            # TEST 7 — Comparaison UTC après redémarrage worker avec format Z PostgreSQL
            future_z = (db._utc_now() + timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
            db_state["wave_abo_reconciliation_queue"].append({
                "id": 9999, "tx_ref": "wv_m718_utc_z", "phone": "221771110001", "montant_fcfa": 3500,
                "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 1, "next_retry_at": future_z,
            })
            r_utcz = db.reconcilier_wave_abo_queue(fake_sp, respect_backoff=True)
            assert r_utcz["skipped_backoff"] >= 1
            assert any(r["tx_ref"] == "wv_m718_utc_z" and r["status"] == "PENDING" for r in db_state["wave_abo_reconciliation_queue"])

        print("ALL_M7_18_WAVE_RESILIENCE_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db_path
        m.ONBOARDING_FILE = orig_onb_file


if __name__ == "__main__":
    run_resilience_m7_18_tests()
