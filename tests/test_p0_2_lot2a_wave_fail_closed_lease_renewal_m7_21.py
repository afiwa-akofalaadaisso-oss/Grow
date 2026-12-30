"""Tests isolés MISSION 7-SEIZE OCTODECIES-NONIES : Fail-closed Production (PGRST202), renouvellement des baux et prod/production.
Note : Utilise des simulateurs/mocks locaux (aucun accès distant réel).
"""
import os
import sys
import tempfile
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow import database as db


class _FakeTableM721:
    def __init__(self, name: str, state: dict, lock: threading.Lock, flags: dict):
        self.name = name
        self.state = state
        self.lock = lock
        self.flags = flags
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

    def order(self, *_a, **_kw):
        return self

    def range(self, *_a, **_kw):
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
        if self.flags.get("slow_work") and self.name == "abonnements_growth_remote":
            time.sleep(float(self.flags["slow_work"]))
        with self.lock:
            if self.flags.get("perm_err") and self.name == "abonnements_growth_remote":
                raise db.WaveRefMismatchError("Simulated permanent conflict_mismatch 409")
            if self.flags.get("trans_err") and self.name == "abonnements_growth_remote":
                raise RuntimeError("Simulated transient DB error")
            tbl = self.state.setdefault(self.name, [])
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

            if self._op == "upsert" and isinstance(self._payload, dict):
                pk_val = self._payload.get("tx_ref")
                existing = next((r for r in tbl if r.get("tx_ref") == pk_val), None)
                if existing:
                    existing.update(self._payload)
                else:
                    tbl.append(dict(self._payload))
                return type("R", (), {"data": [dict(self._payload)]})()

            matched = [dict(r) for r in tbl if all(r.get(k) == v for k, v in self._eqs.items())] if self._eqs else [dict(r) for r in tbl]
            return type("R", (), {"data": matched})()


class _FakePgM721:
    def __init__(self, state: dict, flags: dict):
        self.state = state
        self.flags = flags
        self.lock = threading.Lock()

    def table(self, name: str):
        return _FakeTableM721(name, self.state, self.lock, self.flags)

    def rpc(self, fn_name: str, params: dict):
        def _exec():
            if self.flags.get("claim_pgrst202") and fn_name == "claim_wave_abo_reconciliation_tasks":
                raise RuntimeError("PGRST202: Could not find the function public.claim_wave_abo_reconciliation_tasks")
            if self.flags.get("claim_42501") and fn_name == "claim_wave_abo_reconciliation_tasks":
                raise RuntimeError("42501: permission denied for function claim_wave_abo_reconciliation_tasks")
            if self.flags.get("claim_net_err") and fn_name == "claim_wave_abo_reconciliation_tasks":
                raise ConnectionError("Simulated network error during claim")
            if self.flags.get("claim_timeout") and fn_name == "claim_wave_abo_reconciliation_tasks":
                raise TimeoutError("Simulated timeout during claim")
            if self.flags.get("renew_net_err") and fn_name == "renew_wave_abo_reconciliation_lease":
                raise ConnectionError("Simulated network error during renew")

            with self.lock:
                now = db._utc_now()
                tbl = self.state.setdefault("wave_abo_reconciliation_queue", [])
                if fn_name == "claim_wave_abo_reconciliation_tasks":
                    w_id = str(params.get("p_worker_id") or "").strip()
                    lim = max(1, int(params.get("p_limit") or 25))
                    l_sec = max(1, int(params.get("p_lock_seconds") or 120))
                    claimed = []
                    for row in sorted(tbl, key=lambda r: r.get("id", 0)):
                        if len(claimed) >= lim:
                            break
                        if row.get("status") != "PENDING":
                            continue
                        nr = db._parse_utc_dt(row.get("next_retry_at"))
                        if nr is not None and nr > now:
                            continue
                        lu = db._parse_utc_dt(row.get("locked_until"))
                        if lu is not None and lu >= now:
                            continue
                        row["locked_by"] = w_id
                        row["locked_until"] = (now + timedelta(seconds=l_sec)).isoformat()
                        row["lock_token"] = uuid.uuid4().hex
                        row["attempts"] = int(row.get("attempts") or 0) + 1
                        claimed.append(dict(row))
                    return type("R", (), {"data": claimed})()

                if fn_name == "renew_wave_abo_reconciliation_lease":
                    self.flags["renew_calls"] = int(self.flags.get("renew_calls", 0)) + 1
                    tx_ref = params.get("p_tx_ref")
                    w_id = params.get("p_worker_id")
                    tok = params.get("p_lock_token")
                    l_sec = max(1, int(params.get("p_lock_seconds") or 120))
                    for row in tbl:
                        if row.get("tx_ref") == tx_ref and row.get("status") == "PENDING":
                            lu = db._parse_utc_dt(row.get("locked_until"))
                            if row.get("locked_by") == w_id and row.get("lock_token") == tok and lu is not None and lu >= now:
                                new_until = (now + timedelta(seconds=l_sec)).isoformat()
                                row["locked_until"] = new_until
                                return type("R", (), {"data": {"status": "renewed", "locked_until": new_until}})()
                    return type("R", (), {"data": {"status": "lease_lost"}})()

                if fn_name == "complete_wave_abo_reconciliation_task":
                    self.flags["complete_calls"] = int(self.flags.get("complete_calls", 0)) + 1
                    tx_ref = params.get("p_tx_ref")
                    w_id = params.get("p_worker_id")
                    tok = params.get("p_lock_token")
                    new_st = str(params.get("p_new_status") or "").upper()
                    for row in tbl:
                        if row.get("tx_ref") == tx_ref and row.get("status") == "PENDING":
                            lu = db._parse_utc_dt(row.get("locked_until"))
                            if row.get("locked_by") == w_id and row.get("lock_token") == tok and lu is not None and lu >= now:
                                row["status"] = new_st
                                row["last_error"] = None if new_st == "DONE" else params.get("p_last_error")
                                row["next_retry_at"] = params.get("p_next_retry_at") or now.isoformat()
                                row["locked_by"] = None
                                row["locked_until"] = None
                                row["lock_token"] = None
                                return type("R", (), {"data": {"status": "updated", "new_status": new_st}})()
                    return type("R", (), {"data": {"status": "lease_lost"}})()

                return type("R", (), {"data": {"status": "rpc_not_deployed"}})()

        return type("RpcCall", (), {"execute": lambda _self: _exec()})()


def run_m7_21_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m721_")
    orig_db = db.SQLITE_DB_PATH
    db.SQLITE_DB_PATH = os.path.join(tmpdir, "test_m721.db")
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()

    try:
        phone = "221775556677"
        now_iso = db._utc_now().isoformat()
        state = {
            "entreprises": [{"id": "ent-m721", "telephone_whatsapp": phone, "donnees_onboarding": {}}],
            "wave_abo_applied_refs": [],
            "abonnements_growth_remote": [],
            "wave_abo_reconciliation_queue": [],
        }
        flags = {"renew_calls": 0, "complete_calls": 0}
        sp = _FakePgM721(state, flags)

        # 15. Cohérence prod / production / staging / inconnu
        for env_val in ("production", "prod"):
            with patch.dict(os.environ, {"GROWTH_ENV": env_val, "ENVIRONMENT": "", "RENDER": "", "WAVE_ALLOW_SQLITE_FALLBACK": "1"}, clear=False):
                assert db._is_production_env() is True
                assert db.is_wave_sqlite_fallback_allowed() is False
        with patch.dict(os.environ, {"GROWTH_ENV": "", "ENVIRONMENT": "prod", "RENDER": ""}, clear=False):
            assert db._is_production_env() is True
            assert db.is_wave_sqlite_fallback_allowed() is False
        with patch.dict(os.environ, {"GROWTH_ENV": "staging", "ENVIRONMENT": "", "RENDER": ""}, clear=False):
            assert db._is_production_env() is False
        with patch.dict(os.environ, {"GROWTH_ENV": "unknown_env", "ENVIRONMENT": ""}, clear=False):
            raised_unk = False
            try:
                db.resolve_supabase_credentials()
            except RuntimeError:
                raised_unk = True
            assert raised_unk

        # 1, 7, 8. PGRST202 en Production -> fail-closed (aucune lecture sans verrou, aucun fallback financier)
        state["wave_abo_reconciliation_queue"].append({
            "id": 1, "tx_ref": "wv_m721_pgrst", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        })
        flags["claim_pgrst202"] = True
        for prod_env in ({"GROWTH_ENV": "production"}, {"GROWTH_ENV": "prod"}, {"ENVIRONMENT": "production"}, {"RENDER": "true", "GROWTH_ENV": "local"}):
            with patch.dict(os.environ, prod_env, clear=False):
                res_p = db.reconcilier_wave_abo_queue(sp)
                assert res_p.get("claim_error") is True and res_p["done"] == 0
                assert len(state["abonnements_growth_remote"]) == 0
                assert state["wave_abo_reconciliation_queue"][0]["status"] == "PENDING"

        # 2 & 3. PGRST202 en Staging / test -> repli mono-instance autorisé
        with patch.dict(os.environ, {"GROWTH_ENV": "staging", "ENVIRONMENT": "", "RENDER": ""}, clear=False):
            res_stg = db.reconcilier_wave_abo_queue(sp)
            assert res_stg["done"] == 1
        state["wave_abo_reconciliation_queue"][0]["status"] = "PENDING"
        with patch.dict(os.environ, {"GROWTH_ENV": "test", "ENVIRONMENT": "", "RENDER": ""}, clear=False):
            res_tst = db.reconcilier_wave_abo_queue(sp)
            assert res_tst["done"] == 1
        flags["claim_pgrst202"] = False

        # 4, 5, 6. Erreur permission 42501, erreur réseau, timeout pendant claim -> claim_error=True
        for flag_k in ("claim_42501", "claim_net_err", "claim_timeout"):
            flags[flag_k] = True
            with patch.dict(os.environ, {"GROWTH_ENV": "production"}, clear=False):
                r_err = db.reconcilier_wave_abo_queue(sp)
                assert r_err.get("claim_error") is True and r_err["done"] == 0
            flags[flag_k] = False

        # 9 & 13. Renouvellement avant traitement + clôture DONE
        state["wave_abo_reconciliation_queue"] = [{
            "id": 2, "tx_ref": "wv_m721_ok", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        }]
        flags["renew_calls"] = 0
        flags["complete_calls"] = 0
        with patch.dict(os.environ, {"GROWTH_ENV": "production"}, clear=False):
            r_ok = db.reconcilier_wave_abo_queue(sp, worker_id="w-prod-1")
            assert r_ok["done"] == 1 and flags["renew_calls"] >= 1 and flags["complete_calls"] == 1
            assert state["wave_abo_reconciliation_queue"][0]["status"] == "DONE"
            assert state["wave_abo_reconciliation_queue"][0]["locked_by"] is None

        # 10. Renouvellement périodique pendant traitement long (bail 1s, traitement 1.3s -> survit et clôture DONE)
        state["wave_abo_reconciliation_queue"] = [{
            "id": 3, "tx_ref": "wv_m721_long", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        }]
        flags["renew_calls"] = 0
        flags["slow_work"] = 1.3
        with patch.dict(os.environ, {"GROWTH_ENV": "production", "WAVE_RECON_LEASE_SECONDS": "1"}, clear=False):
            r_long = db.reconcilier_wave_abo_queue(sp, worker_id="w-long-1")
            assert r_long["done"] == 1 and flags["renew_calls"] >= 2, (r_long, flags["renew_calls"])
            assert state["wave_abo_reconciliation_queue"][0]["status"] == "DONE"
        flags["slow_work"] = 0

        # 11 & 12. Rejet ancien token + erreur réseau pendant renouvellement + reprise par 2e worker
        state["wave_abo_reconciliation_queue"] = [{
            "id": 4, "tx_ref": "wv_m721_renew_err", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        }]
        flags["renew_net_err"] = True
        with patch.dict(os.environ, {"GROWTH_ENV": "production"}, clear=False):
            r_rerr = db.reconcilier_wave_abo_queue(sp, worker_id="w-a")
            assert r_rerr["done"] == 0 and r_rerr["failed"] == 1
            assert state["wave_abo_reconciliation_queue"][0]["status"] == "PENDING"
        flags["renew_net_err"] = False
        old_tok = state["wave_abo_reconciliation_queue"][0]["lock_token"]
        state["wave_abo_reconciliation_queue"][0]["locked_until"] = (db._utc_now() - timedelta(seconds=5)).isoformat()
        assert db.renew_wave_abo_reconciliation_lease_remote(sp, "wv_m721_renew_err", "w-a", old_tok, 60) is False
        with patch.dict(os.environ, {"GROWTH_ENV": "production"}, clear=False):
            r_take = db.reconcilier_wave_abo_queue(sp, worker_id="w-b")
            assert r_take["done"] == 1
            assert db.complete_wave_abo_reconciliation_task_remote(sp, "wv_m721_renew_err", "w-a", old_tok, "DONE") == "lease_lost"

        # 13 & 14. Clôture FAILED (erreur permanente) et PENDING avec backoff (erreur transitoire)
        state["wave_abo_reconciliation_queue"] = [{
            "id": 5, "tx_ref": "wv_m721_perm", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        }]
        flags["perm_err"] = True
        with patch.dict(os.environ, {"GROWTH_ENV": "production"}, clear=False):
            db.reconcilier_wave_abo_queue(sp, worker_id="w-perm")
            assert state["wave_abo_reconciliation_queue"][0]["status"] == "FAILED"
            assert state["wave_abo_reconciliation_queue"][0]["locked_by"] is None
        flags["perm_err"] = False

        state["wave_abo_reconciliation_queue"] = [{
            "id": 6, "tx_ref": "wv_m721_trans", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso,
        }]
        flags["trans_err"] = True
        with patch.dict(os.environ, {"GROWTH_ENV": "production", "WAVE_RECON_BACKOFF_BASE_SECONDS": "60"}, clear=False):
            db.reconcilier_wave_abo_queue(sp, worker_id="w-trans")
            row_tr = state["wave_abo_reconciliation_queue"][0]
            assert row_tr["status"] == "PENDING" and row_tr["locked_by"] is None
            assert db._parse_utc_dt(row_tr["next_retry_at"]) > db._utc_now()
        flags["trans_err"] = False

        print("ALL_M7_21_FAIL_CLOSED_LEASE_RENEWAL_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db


if __name__ == "__main__":
    run_m7_21_tests()
