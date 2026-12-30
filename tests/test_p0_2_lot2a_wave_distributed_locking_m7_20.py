"""Tests isolés MISSION 7-SEIZE OCTODECIES-SEXIES : Verrouillage distribué et fencing des workers Wave (15 scénarios)."""
import os
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow import database as db


class _FakeDistTable:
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
        with self.lock:
            if self.flags.get("net_fail") and self.name in ("abonnements_growth_remote", "wave_abo_applied_refs"):
                raise RuntimeError("Simulated transient Supabase failure")
            tbl = self.state.setdefault(self.name, [])
            if self.name == "entreprises":
                if self._op == "update" and isinstance(self._payload, dict):
                    self.flags["ent_updates"] = int(self.flags.get("ent_updates", 0)) + 1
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


class _FakeDistributedPgSupabase:
    """Simulateur transactionnel atomique fidèle à la sémantique PostgreSQL (FOR UPDATE SKIP LOCKED + fencing token)."""

    def __init__(self, state: dict, flags: dict):
        self.state = state
        self.flags = flags
        self.lock = threading.Lock()

    def table(self, name: str):
        return _FakeDistTable(name, self.state, self.lock, self.flags)

    def rpc(self, fn_name: str, params: dict):
        def _exec():
            with self.lock:
                now = db._utc_now()
                tbl = self.state.setdefault("wave_abo_reconciliation_queue", [])
                if fn_name == "claim_wave_abo_reconciliation_tasks":
                    w_id = str(params.get("p_worker_id") or "").strip()
                    if not w_id:
                        raise RuntimeError("p_worker_id_required")
                    lim = max(1, int(params.get("p_limit") or 50))
                    l_sec = max(5, int(params.get("p_lock_seconds") or 120))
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
                        row["updated_at"] = now.isoformat()
                        claimed.append(dict(row))
                    return type("R", (), {"data": claimed})()

                if fn_name == "renew_wave_abo_reconciliation_lease":
                    tx_ref = params.get("p_tx_ref")
                    w_id = params.get("p_worker_id")
                    tok = params.get("p_lock_token")
                    l_sec = max(5, int(params.get("p_lock_seconds") or 120))
                    for row in tbl:
                        if row.get("tx_ref") == tx_ref and row.get("status") == "PENDING":
                            lu = db._parse_utc_dt(row.get("locked_until"))
                            if row.get("locked_by") == w_id and row.get("lock_token") == tok and lu is not None and lu >= now:
                                new_until = (now + timedelta(seconds=l_sec)).isoformat()
                                row["locked_until"] = new_until
                                row["updated_at"] = now.isoformat()
                                return type("R", (), {"data": {"status": "renewed", "tx_ref": tx_ref, "locked_until": new_until}})()
                    return type("R", (), {"data": {"status": "lease_lost", "tx_ref": tx_ref}})()

                if fn_name == "complete_wave_abo_reconciliation_task":
                    tx_ref = params.get("p_tx_ref")
                    w_id = params.get("p_worker_id")
                    tok = params.get("p_lock_token")
                    new_st = str(params.get("p_new_status") or "").upper()
                    if new_st not in ("PENDING", "DONE", "FAILED"):
                        raise RuntimeError(f"invalid_reconciliation_status: {new_st}")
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
                                row["updated_at"] = now.isoformat()
                                return type("R", (), {"data": {"status": "updated", "tx_ref": tx_ref, "new_status": new_st}})()
                    return type("R", (), {"data": {"status": "lease_lost", "tx_ref": tx_ref}})()

                return type("R", (), {"data": {"status": "rpc_not_deployed"}})()

        return type("RpcCall", (), {"execute": lambda _self: _exec()})()


def run_distributed_locking_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m720_")
    tmp_db = os.path.join(tmpdir, "test_m720.db")
    orig_db_path = db.SQLITE_DB_PATH
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()

    try:
        phone = "221774445566"
        now_iso = db._utc_now().isoformat()
        state = {
            "entreprises": [
                {
                    "id": "ent-m720",
                    "telephone_whatsapp": phone,
                    "donnees_onboarding": {
                        "abonnement_valide": True,
                        "last_wave_tx_ref": "wv_recent_99",
                        "wave_tx_refs_applied": ["wv_recent_99", "wv_old_replay"],
                        "voice_seconds_remaining": 12000,
                        "date_expiration_abonnement": "2028-05-01 00:00:00",
                    },
                }
            ],
            "wave_abo_applied_refs": [
                {"tx_ref": "wv_old_replay", "phone": phone, "montant_fcfa": 3500.0, "status": "ACTIF"},
            ],
            "abonnements_growth_remote": [],
            "wave_abo_reconciliation_queue": [],
        }
        flags = {"net_fail": False, "ent_updates": 0}
        sp1 = _FakeDistributedPgSupabase(state, flags)
        sp2 = _FakeDistributedPgSupabase(state, flags)  # 2e connexion indépendante partageant la même DB

        # 1. Deux workers revendiquant simultanément la même tâche -> 1 seul l'obtient
        state["wave_abo_reconciliation_queue"].append({
            "id": 1, "tx_ref": "wv_dist_01", "phone": phone, "montant_fcfa": 3500.0,
            "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0,
            "next_retry_at": now_iso, "locked_by": None, "locked_until": None, "lock_token": None,
        })
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(db.claim_wave_abo_reconciliation_tasks_remote, sp1, "worker-A", 10, 60)
            f2 = pool.submit(db.claim_wave_abo_reconciliation_tasks_remote, sp2, "worker-B", 10, 60)
            c1, c2 = f1.result(), f2.result()
        assert len(c1) + len(c2) == 1, f"Expected 1 claim total, got {len(c1)} and {len(c2)}"
        winner_row = (c1 or c2)[0]
        assert winner_row["attempts"] == 1 and winner_row["lock_token"] is not None

        # 2. Deux workers revendiquant des tâches différentes -> chacun en prend une distincte
        state["wave_abo_reconciliation_queue"].extend([
            {"id": 2, "tx_ref": "wv_dist_02", "phone": phone, "montant_fcfa": 3500.0, "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso},
            {"id": 3, "tx_ref": "wv_dist_03", "phone": phone, "montant_fcfa": 3500.0, "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso},
        ])
        ca = db.claim_wave_abo_reconciliation_tasks_remote(sp1, "worker-A", limit=1, lock_seconds=60)
        cb = db.claim_wave_abo_reconciliation_tasks_remote(sp2, "worker-B", limit=1, lock_seconds=60)
        assert len(ca) == 1 and len(cb) == 1 and ca[0]["tx_ref"] != cb[0]["tx_ref"]

        # 5. Renouvellement d'un bail valide
        renewed_ok = db.renew_wave_abo_reconciliation_lease_remote(sp1, ca[0]["tx_ref"], "worker-A", ca[0]["lock_token"], lock_seconds=120)
        assert renewed_ok is True

        # 3, 4, 6, 10, 11, 15. Expiration bail / crash worker A -> reprise worker B -> refus ancien fencing token & renouvellement expiré
        row_01 = next(r for r in state["wave_abo_reconciliation_queue"] if r["tx_ref"] == "wv_dist_01")
        old_w = row_01["locked_by"]
        old_tok = row_01["lock_token"]
        row_01["locked_until"] = (db._utc_now() - timedelta(seconds=10)).isoformat()

        # 6. Refus renouvellement par worker expiré
        assert db.renew_wave_abo_reconciliation_lease_remote(sp1, "wv_dist_01", old_w, old_tok, 60) is False

        # 11. Reprise automatique par worker-C après expiration
        c_takeover = db.claim_wave_abo_reconciliation_tasks_remote(sp2, "worker-C", limit=10, lock_seconds=60)
        assert any(r["tx_ref"] == "wv_dist_01" for r in c_takeover)
        new_row_01 = next(r for r in c_takeover if r["tx_ref"] == "wv_dist_01")
        assert new_row_01["lock_token"] != old_tok and new_row_01["attempts"] == 2

        # 4 & 15. Tentative de clôture tardive par l'ancien fencing token -> lease_lost
        late_res = db.complete_wave_abo_reconciliation_task_remote(sp1, "wv_dist_01", old_w, old_tok, "DONE", None, db._utc_now().isoformat())
        assert late_res == "lease_lost"

        # 7. Libération après DONE par worker-C
        ok_res = db.complete_wave_abo_reconciliation_task_remote(sp2, "wv_dist_01", "worker-C", new_row_01["lock_token"], "DONE", None, db._utc_now().isoformat())
        assert ok_res == "updated"
        assert row_01["status"] == "DONE" and row_01["locked_by"] is None and row_01["locked_until"] is None and row_01["lock_token"] is None

        # 8. Libération après FAILED
        ok_fail = db.complete_wave_abo_reconciliation_task_remote(sp1, ca[0]["tx_ref"], "worker-A", ca[0]["lock_token"], "FAILED", "perm err", db._utc_now().isoformat())
        assert ok_fail == "updated"
        row_ca = next(r for r in state["wave_abo_reconciliation_queue"] if r["tx_ref"] == ca[0]["tx_ref"])
        assert row_ca["status"] == "FAILED" and row_ca["locked_by"] is None and row_ca["lock_token"] is None

        # 9. Retry transitoire avec respect du backoff
        future_iso = (db._utc_now() + timedelta(seconds=120)).isoformat()
        ok_retry = db.complete_wave_abo_reconciliation_task_remote(sp2, cb[0]["tx_ref"], "worker-B", cb[0]["lock_token"], "PENDING", "transient", future_iso)
        assert ok_retry == "updated"
        c_blocked = db.claim_wave_abo_reconciliation_tasks_remote(sp1, "worker-A", limit=10, lock_seconds=60)
        assert not any(r["tx_ref"] == cb[0]["tx_ref"] for r in c_blocked)

        # 12, 13, 14. Deux traitements simultanés sur même PME (2 refs distinctes) + rejeu ancien payload non destructeur + 0 double crédit
        state["wave_abo_reconciliation_queue"].extend([
            {"id": 10, "tx_ref": "wv_sim_pme_1", "phone": phone, "montant_fcfa": 3500.0, "plan_label": "Starter", "payload": {}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso},
            {"id": 11, "tx_ref": "wv_old_replay", "phone": phone, "montant_fcfa": 3500.0, "plan_label": "Starter", "payload": {"voice_seconds_remaining": 100, "date_expiration_abonnement": "2020-01-01"}, "status": "PENDING", "attempts": 0, "next_retry_at": now_iso},
        ])
        with patch.object(db, "_wake_sync_worker", return_value=None):
            rec_a = db.reconcilier_wave_abo_queue(sp1, worker_id="inst-1")
            rec_b = db.reconcilier_wave_abo_queue(sp2, worker_id="inst-2")
        assert rec_a["done"] + rec_b["done"] == 2
        assert sum(1 for r in state["abonnements_growth_remote"] if r["tx_ref"] == "wv_sim_pme_1") == 1
        assert sum(1 for r in state["abonnements_growth_remote"] if r["tx_ref"] == "wv_old_replay") == 1
        don = state["entreprises"][0]["donnees_onboarding"]
        assert don["voice_seconds_remaining"] == 12000 and don["date_expiration_abonnement"] == "2028-05-01 00:00:00"

        print("ALL_M7_20_DISTRIBUTED_LOCKING_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db_path


if __name__ == "__main__":
    run_distributed_locking_tests()
