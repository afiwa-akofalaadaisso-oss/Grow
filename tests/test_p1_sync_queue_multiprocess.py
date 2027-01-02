"""Tests isolés P1 : Sécurité multi-processus par bail SQLite de sync_queue."""
import json
import multiprocessing
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from chat_grow import database as db


class _FakeResult:
    def __init__(self, data):
        self.data = data


class _ProcessRecordingTable:
    def __init__(self, table_name, log_dir, fail_mode=False, crash_after_first=False, fail_on_id=None, slow_sec=0.0, remote_rows=None):
        self.table_name = table_name
        self.log_dir = log_dir
        self.fail_mode = fail_mode
        self.crash_after_first = crash_after_first
        self.fail_on_id = fail_on_id
        self.slow_sec = slow_sec
        self.remote_rows = remote_rows if remote_rows is not None else {}
        self._op = "upsert"
        self._payload = None
        self._filters = []

    def select(self, *args, **kwargs):
        self._op = "select"
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def limit(self, n):
        return self

    def upsert(self, payload):
        self._op = "upsert"
        self._payload = dict(payload)
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def execute(self):
        if self._op == "select":
            matched = [
                dict(r) for r in self.remote_rows.values()
                if all(str(r.get(c)) == str(v) for c, v in self._filters)
            ]
            return _FakeResult(matched)
        if self.fail_mode:
            raise RuntimeError("Simulated Supabase transient error")
        rec_id = str((self._payload or {}).get("id") or "")
        if not rec_id:
            for c, v in self._filters:
                if c == "id":
                    rec_id = str(v)
                    break
        if self.fail_on_id and rec_id == self.fail_on_id:
            raise RuntimeError(f"Simulated mid-batch error on {rec_id}")
        if self.slow_sec > 0:
            time.sleep(self.slow_sec)
        else:
            time.sleep(0.02)
        if self._op == "upsert" and rec_id:
            self.remote_rows[rec_id] = dict(self._payload)
        elif self._op == "update" and rec_id in self.remote_rows:
            self.remote_rows[rec_id].update(self._payload)
        fname = os.path.join(self.log_dir, f"{os.getpid()}_{time.time_ns()}_{rec_id}.json")
        with open(fname, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "id": rec_id}, f)
        if self.crash_after_first:
            os._exit(1)
        return _FakeResult([self._payload])


class _ProcessFakeSupabase:
    def __init__(self, log_dir, fail_mode=False, crash_after_first=False, fail_on_id=None, slow_sec=0.0, remote_rows=None):
        self.log_dir = log_dir
        self.fail_mode = fail_mode
        self.crash_after_first = crash_after_first
        self.fail_on_id = fail_on_id
        self.slow_sec = slow_sec
        self.remote_rows = remote_rows if remote_rows is not None else {}

    def table(self, name):
        return _ProcessRecordingTable(
            name,
            self.log_dir,
            fail_mode=self.fail_mode,
            crash_after_first=self.crash_after_first,
            fail_on_id=self.fail_on_id,
            slow_sec=self.slow_sec,
            remote_rows=self.remote_rows,
        )


def _worker_flush_proc(db_path: str, log_dir: str, start_evt, lease_seconds: float = 30.0, crash_after_first: bool = False, slow_sec: float = 0.0):
    db.stop_sync_worker(wait_seconds=0.1)
    db.SQLITE_DB_PATH = db_path
    fake_sp = _ProcessFakeSupabase(log_dir, crash_after_first=crash_after_first, slow_sec=slow_sec)
    start_evt.wait(timeout=10.0)
    with patch.object(db, "get_supabase_client", return_value=fake_sp):
        db.flush_sync_queue(lease_seconds=lease_seconds)


def run_sync_queue_multiprocess_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p1_sync_mp_")
    tmp_db = os.path.join(tmpdir, "test_sync_mp.db")
    log_dir = os.path.join(tmpdir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    orig_db_path = db.SQLITE_DB_PATH

    try:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = tmp_db
        db._WAL_INITIALIZED = False
        db.init_local_sqlite()

        # 1. Concurrence réelle entre 2 processus OS : aucune double revendication
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM sync_queue")
            for i in range(16):
                payload = json.dumps({"id": f"tx-mp-{i}", "entreprise_id": "ent-mp-1", "montant_fcfa": 1000 + i})
                conn.execute(
                    "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', ?, ?, '2026-12-31T01:00:00')",
                    (f"tx-mp-{i}", payload),
                )
            conn.commit()
        finally:
            conn.close()

        ctx = multiprocessing.get_context("spawn")
        evt = ctx.Event()
        p1 = ctx.Process(target=_worker_flush_proc, args=(tmp_db, log_dir, evt, 30.0, False))
        p2 = ctx.Process(target=_worker_flush_proc, args=(tmp_db, log_dir, evt, 30.0, False))
        p1.start()
        p2.start()
        time.sleep(0.3)
        evt.set()
        p1.join(timeout=20.0)
        p2.join(timeout=20.0)
        assert p1.exitcode == 0 and p2.exitcode == 0, f"Worker exit codes: {p1.exitcode}, {p2.exitcode}"

        recorded = []
        for fn in os.listdir(log_dir):
            with open(os.path.join(log_dir, fn), "r", encoding="utf-8") as f:
                recorded.append(json.load(f))
        rec_ids = [r["id"] for r in recorded]
        assert len(rec_ids) == 16, f"Expected 16 executions, got {len(rec_ids)}"
        assert len(set(rec_ids)) == 16, f"Duplicate claim detected! {rec_ids}"

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        assert conn.execute("SELECT COUNT(*) FROM sync_queue").fetchone()[0] == 0
        conn.close()

        # 2. Reprise après interruption brutale (os._exit) d'un processus détenteur du bail
        log_dir_crash = os.path.join(tmpdir, "logs_crash")
        os.makedirs(log_dir_crash, exist_ok=True)
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            for i in range(2):
                payload = json.dumps({"id": f"tx-crash-{i}", "entreprise_id": "ent-mp-1", "montant_fcfa": 500})
                conn.execute(
                    "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', ?, ?, '2026-12-31T01:05:00')",
                    (f"tx-crash-{i}", payload),
                )
            conn.commit()
        finally:
            conn.close()

        evt_crash = ctx.Event()
        p_crash = ctx.Process(target=_worker_flush_proc, args=(tmp_db, log_dir_crash, evt_crash, 0.4, True))
        p_crash.start()
        evt_crash.set()
        p_crash.join(timeout=15.0)
        assert p_crash.exitcode == 1

        # Avant expiration du bail : un second worker ne doit rien voler
        fake_rec = _ProcessFakeSupabase(log_dir_crash, fail_mode=False)
        with patch.object(db, "get_supabase_client", return_value=fake_rec):
            assert db.flush_sync_queue(lease_seconds=30.0) == 0
            # Après expiration du bail (0.4s) : reprise complète des 2 entrées abandonnées
            time.sleep(0.5)
            flushed_after = db.flush_sync_queue(lease_seconds=30.0)
            assert flushed_after == 2, f"Expected 2 reclaimed items, got {flushed_after}"

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        assert conn.execute("SELECT COUNT(*) FROM sync_queue").fetchone()[0] == 0
        conn.close()

        # 3. Conservation des entrées en cas d'erreurs Supabase répétées (> 5 tentatives)
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            payload = json.dumps({"id": "tx-err-1", "entreprise_id": "ent-mp-1", "montant_fcfa": 999})
            conn.execute(
                "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', 'tx-err-1', ?, '2026-12-31T01:10:00')",
                (payload,),
            )
            conn.commit()
        finally:
            conn.close()

        fake_err = _ProcessFakeSupabase(log_dir_crash, fail_mode=True)
        with patch.object(db, "get_supabase_client", return_value=fake_err):
            for _ in range(7):
                assert db.flush_sync_queue(lease_seconds=30.0) == 0

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        row_err = conn.execute("SELECT attempts, status, claimed_by FROM sync_queue WHERE record_id = 'tx-err-1'").fetchone()
        conn.close()
        assert row_err is not None, "Entry was prematurely deleted on Supabase errors!"
        assert row_err[0] == 7 and row_err[1] == "FAILED" and row_err[2] is None, f"Unexpected row state: {row_err}"

        with patch.object(db, "get_supabase_client", return_value=fake_rec):
            assert db.flush_sync_queue(lease_seconds=30.0) == 1

        # 4. Mise à niveau transparente d'une table sync_queue sans colonnes de bail
        legacy_db = os.path.join(tmpdir, "legacy_sync.db")
        c_leg = sqlite3.connect(legacy_db)
        c_leg.execute("CREATE TABLE transactions (id TEXT PRIMARY KEY, sync_status TEXT)")
        c_leg.execute("INSERT INTO transactions (id, sync_status) VALUES ('tx-leg-1', 'PENDING')")
        c_leg.execute(
            "CREATE TABLE sync_queue (id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT, table_name TEXT, record_id TEXT, payload TEXT, created_at TEXT, attempts INTEGER DEFAULT 0, last_error TEXT)"
        )
        c_leg.execute(
            "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', 'tx-leg-1', ?, '2026-12-31T01:12:00')",
            (json.dumps({"id": "tx-leg-1", "entreprise_id": "ent-mp-1", "montant_fcfa": 250}),),
        )
        c_leg.commit()
        c_leg.close()

        db.SQLITE_DB_PATH = legacy_db
        with patch.object(db, "get_supabase_client", return_value=fake_rec):
            assert db.flush_sync_queue(lease_seconds=30.0) == 1

        # 5. REV-01 : Exception au milieu d'un lot -> libération immédiate des entrées restantes
        db.SQLITE_DB_PATH = tmp_db
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM sync_queue")
            for i in range(4):
                conn.execute(
                    "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', ?, ?, '2026-12-31T01:20:00')",
                    (f"tx-mid-{i}", json.dumps({"id": f"tx-mid-{i}", "entreprise_id": "ent-mp-1", "montant_fcfa": 100})),
                )
            conn.commit()
        finally:
            conn.close()

        fake_mid = _ProcessFakeSupabase(log_dir_crash, fail_on_id="tx-mid-1")
        with patch.object(db, "get_supabase_client", return_value=fake_mid):
            assert db.flush_sync_queue(lease_seconds=60.0) == 1

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        rem_rows = conn.execute("SELECT record_id, status, claimed_by, lease_expires_at FROM sync_queue ORDER BY id ASC").fetchall()
        conn.close()
        assert len(rem_rows) == 3
        assert rem_rows[0][0] == "tx-mid-1" and rem_rows[0][1] == "FAILED" and rem_rows[0][2] is None
        assert rem_rows[1][0] == "tx-mid-2" and rem_rows[1][1] == "PENDING" and rem_rows[1][2] is None and rem_rows[1][3] == 0
        assert rem_rows[2][0] == "tx-mid-3" and rem_rows[2][1] == "PENDING" and rem_rows[2][2] is None and rem_rows[2][3] == 0

        # 6. REV-02 : Traitement dépassant le bail avec 2 processus (renouvellement auto) + test plafond > 60s
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM sync_queue")
            conn.execute(
                "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', 'tx-slow-1', ?, '2026-12-31T01:25:00')",
                (json.dumps({"id": "tx-slow-1", "entreprise_id": "ent-mp-1", "montant_fcfa": 777}),),
            )
            conn.commit()
        finally:
            conn.close()

        log_dir_slow = os.path.join(tmpdir, "logs_slow")
        os.makedirs(log_dir_slow, exist_ok=True)
        evt_slow = ctx.Event()
        p_slow1 = ctx.Process(target=_worker_flush_proc, args=(tmp_db, log_dir_slow, evt_slow, 0.35, False, 1.0))
        p_slow2 = ctx.Process(target=_worker_flush_proc, args=(tmp_db, log_dir_slow, evt_slow, 0.35, False, 0.0))
        p_slow1.start()
        evt_slow.set()
        time.sleep(0.55)  # Dépasse le bail initial (0.35s) mais le heartbeat doit l'avoir renouvelé
        p_slow2.start()
        p_slow1.join(timeout=15.0)
        p_slow2.join(timeout=15.0)
        assert p_slow1.exitcode == 0 and p_slow2.exitcode == 0
        slow_logs = os.listdir(log_dir_slow)
        assert len(slow_logs) == 1, f"Expected 1 execution despite >lease duration, got {slow_logs}"

        # Test unitaire renew_sync_queue_lease (ancien worker bloqué + plafond 300s sur bail 60s)
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        conn.execute(
            "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at, claimed_by, lease_expires_at, status) VALUES ('UPSERT', 'transactions', 'tx-lease-1', '{}', '2026-12-31T01:26:00', 'new-worker', ?, 'IN_FLIGHT')",
            (time.time() + 60.0,),
        )
        lid = conn.execute("SELECT id FROM sync_queue WHERE record_id = 'tx-lease-1'").fetchone()[0]
        conn.commit()
        conn.close()
        assert db.renew_sync_queue_lease(lid, "old-worker", lease_seconds=60.0) is False
        assert db.renew_sync_queue_lease(lid, "new-worker", lease_seconds=60.0, max_total_lease_seconds=300.0, claimed_at_epoch=time.time() - 10.0) is True
        assert db.renew_sync_queue_lease(lid, "new-worker", lease_seconds=60.0, max_total_lease_seconds=300.0, claimed_at_epoch=time.time() - 280.0) is False

        # 7. REV-03 : Protection contre écrasement d'une donnée plus récente lors d'un rejeu
        remote_rows = {
            "tx-rev3-1": {
                "id": "tx-rev3-1",
                "entreprise_id": "ent-mp-1",
                "montant_fcfa": 9999,
                "updated_at": "2026-12-31T02:00:00",
            }
        }
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM sync_queue")
            conn.execute("DELETE FROM transactions")
            conn.execute(
                "INSERT INTO transactions (id, entreprise_id, montant_fcfa, updated_at, sync_status) VALUES ('tx-rev3-1', 'ent-mp-1', 9999, '2026-12-31T02:00:00', 'SYNCED')"
            )
            stale_payload = json.dumps({
                "id": "tx-rev3-1",
                "entreprise_id": "ent-mp-1",
                "montant_fcfa": 1111,
                "updated_at": "2026-12-31T01:00:00",
            })
            conn.execute(
                "INSERT INTO sync_queue (action, table_name, record_id, payload, created_at) VALUES ('UPSERT', 'transactions', 'tx-rev3-1', ?, '2026-12-31T01:00:00')",
                (stale_payload,),
            )
            conn.commit()
        finally:
            conn.close()

        fake_rev3 = _ProcessFakeSupabase(log_dir_slow, remote_rows=remote_rows)
        with patch.object(db, "get_supabase_client", return_value=fake_rev3):
            assert db.flush_sync_queue(lease_seconds=30.0) == 0
        assert remote_rows["tx-rev3-1"]["montant_fcfa"] == 9999, "Stale replay overwrote newer remote data!"
        conn = sqlite3.connect(tmp_db, timeout=15.0)
        assert conn.execute("SELECT COUNT(*) FROM sync_queue WHERE record_id = 'tx-rev3-1'").fetchone()[0] == 0
        conn.close()

        print("ALL_P1_SYNC_QUEUE_MULTIPROCESS_TESTS_PASSED=100%")
    finally:
        db.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = orig_db_path
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_sync_queue_multiprocess_tests()
