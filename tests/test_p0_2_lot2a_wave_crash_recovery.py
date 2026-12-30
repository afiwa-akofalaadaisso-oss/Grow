"""Tests isolés MISSION 7-QUINQUIES : Fiabilisation Wave (crash réel subprocess, reprise, idempotence, cohérence financière)."""
import hashlib
import hmac
import json
import logging
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_M7Q_32chars_Long!!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_M7Q_32chars_Long!!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_M7Q_32chars_Long!!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


def _sign_wave(secret: str, raw_body: bytes, ts: int = None) -> str:
    t_val = int(time.time()) if ts is None else int(ts)
    signed = f"{t_val}.".encode("utf-8") + raw_body
    v1 = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return f"t={t_val},v1={v1}"


def _make_wave_payload(tx_ref: str, phone: str, amount: int = 3500) -> bytes:
    ev = {
        "type": "checkout.session.completed",
        "data": {
            "id": tx_ref,
            "amount": amount,
            "currency": "XOF",
            "payment_status": "succeeded",
            "client_reference": phone,
        },
    }
    return json.dumps(ev).encode("utf-8")


def _run_subprocess_worker(code: str, env_extra: dict) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(env_extra)
    return subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _wait_for_file(path: str, timeout: float = 20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.05)
    raise TimeoutError(f"Marker file not created in {timeout}s: {path}")


def run_wave_crash_recovery_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m7q_")
    tmp_db = os.path.join(tmpdir, "test_m7q.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_m7q.json")
    wh_sec = "WaveSecret_M7Quinquies_2026!"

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
        alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=None) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=None)
        with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), alt_ctx, patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec, "WAVE_ABO_LEASE_SECONDS": "5"}):
            client = TestClient(m.app)

            # 1-4. Paiement Wave valide (3500 FCFA -> forfait 100 min = 6000s) -> activation + enregistrement financier + statut ACTIF
            raw1 = _make_wave_payload("wv_m7q_ok1", "221771110001", 3500)
            r1 = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw1)}, content=raw1)
            assert r1.status_code == 200 and r1.json()["status"] == "activated"
            conn = sqlite3.connect(tmp_db)
            row_ref1 = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_ok1'").fetchone()
            cnt_fin1 = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_ok1' AND statut='PAYE'").fetchone()[0]
            conn.close()
            assert row_ref1 == ("ACTIF", 1, 1) and cnt_fin1 == 1
            st1 = m.get_onboarding_state("221771110001")
            assert st1.get("abonnement_valide") is True and int(st1.get("voice_seconds_remaining") or 0) == 6000

            # 5-8. Idempotence: 2x, 10x, et 2 webhooks concurrents
            for _ in range(10):
                rr = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw1)}, content=raw1)
                assert rr.status_code == 200 and rr.json()["status"] == "already_processed"
            st1_after = m.get_onboarding_state("221771110001")
            assert int(st1_after.get("voice_seconds_remaining") or 0) == 6000

            raw_conc = _make_wave_payload("wv_m7q_conc", "221771110002", 3500)
            hdr_conc = _sign_wave(wh_sec, raw_conc)
            with ThreadPoolExecutor(max_workers=2) as pool:
                res_conc = list(pool.map(lambda _: client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_conc}, content=raw_conc).json()["status"], [1, 2]))
            assert "activated" in res_conc and len(set(res_conc)) == 2
            conn = sqlite3.connect(tmp_db)
            cnt_conc = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_conc'").fetchone()[0]
            conn.close()
            assert cnt_conc == 1 and int(m.get_onboarding_state("221771110002").get("voice_seconds_remaining") or 0) == 6000

            # 12-13 & 17. Échec d'enregistrement financier -> ECHEC_TRANSITOIRE (500), jamais ACTIF, puis reprise sans double crédit
            raw_fin_fail = _make_wave_payload("wv_m7q_fin_fail", "221771110003", 3500)
            hdr_fin_fail = _sign_wave(wh_sec, raw_fin_fail)
            with patch.object(db, "enregistrer_paiement_abonnement", side_effect=RuntimeError("Disk I/O financial failure")):
                r_ff = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_fin_fail}, content=raw_fin_fail)
                assert r_ff.status_code == 500
            conn = sqlite3.connect(tmp_db)
            row_ff = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_fin_fail'").fetchone()
            cnt_ff = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_fin_fail'").fetchone()[0]
            conn.close()
            assert row_ff == ("ECHEC_TRANSITOIRE", 1, 0) and cnt_ff == 0
            assert int(m.get_onboarding_state("221771110003").get("voice_seconds_remaining") or 0) == 6000

            # Reprise après rétablissement DB financière -> finit l'écriture financière, passe ACTIF, SANS double crédit de minutes !
            r_ff_ok = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_fin_fail}, content=raw_fin_fail)
            assert r_ff_ok.status_code == 200 and r_ff_ok.json()["status"] == "activated"
            conn = sqlite3.connect(tmp_db)
            row_ff_ok = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_fin_fail'").fetchone()
            cnt_ff_ok = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_fin_fail'").fetchone()[0]
            conn.close()
            assert row_ff_ok == ("ACTIF", 1, 1) and cnt_ff_ok == 1
            assert int(m.get_onboarding_state("221771110003").get("voice_seconds_remaining") or 0) == 6000

            # 14-15. Référence EN_COURS périmée + 2 travailleurs concurrents tentant la reprise -> 1 seul gagne, 0 double crédit
            past_dt = datetime.utcnow() - timedelta(seconds=30)
            conn = sqlite3.connect(tmp_db)
            conn.execute(
                "INSERT INTO wave_abo_refs_used (tx_ref, phone, montant, statut, created_at, updated_at, lease_expires_at, activation_done, financial_done, worker_token) "
                "VALUES ('wv_m7q_stale_race', '221771110004', 3500, 'EN_COURS', ?, ?, ?, 0, 0, 'dead_worker')",
                (past_dt.isoformat(), past_dt.isoformat(), past_dt.isoformat()),
            )
            conn.commit()
            conn.close()
            raw_sr = _make_wave_payload("wv_m7q_stale_race", "221771110004", 3500)
            hdr_sr = _sign_wave(wh_sec, raw_sr)
            with ThreadPoolExecutor(max_workers=2) as pool:
                res_sr = list(pool.map(lambda _: client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_sr}, content=raw_sr).json()["status"], [1, 2]))
            assert "activated" in res_sr and len(set(res_sr)) == 2
            conn = sqlite3.connect(tmp_db)
            cnt_sr = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_stale_race'").fetchone()[0]
            conn.close()
            assert cnt_sr == 1 and int(m.get_onboarding_state("221771110004").get("voice_seconds_remaining") or 0) == 6000

        # =====================================================================
        # 9-10. VÉRITABLE ARRÊT BRUTAL SUBPROCESS (SIGKILL/kill) APRÈS EN_COURS
        # =====================================================================
        marker_a = os.path.join(tmpdir, "marker_crash_before_act.txt")
        sub_env = {
            "GROWTH_STRICT_TOKEN_AUTH": "1",
            "WAVE_WEBHOOK_SECRET": wh_sec,
            "WAVE_ABO_LEASE_SECONDS": "5",
            "TEST_TMP_DB": tmp_db,
            "TEST_TMP_ONB": tmp_onb,
            "TEST_MARKER": marker_a,
        }
        code_crash_before_act = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7q_kill_1","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221771110005"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
def _hang(*a, **kw):
    with open(os.environ["TEST_MARKER"], "w") as f: f.write("locked")
    time.sleep(20)
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), patch.object(m, "activer_ou_renouveler_abonnement", side_effect=_hang):
    TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
"""
        p1 = _run_subprocess_worker(code_crash_before_act, sub_env)
        _wait_for_file(marker_a, timeout=25.0)
        p1.kill()
        p1.wait(timeout=5)

        conn = sqlite3.connect(tmp_db)
        st_k1 = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_kill_1'").fetchone()
        cnt_k1 = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_kill_1'").fetchone()[0]
        conn.close()
        assert st_k1 == ("EN_COURS", 0, 0) and cnt_k1 == 0

        # Attendre expiration réelle du bail (5s) puis redémarrer un nouveau processus qui rejoue le webhook
        time.sleep(5.3)
        code_restart_1 = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7q_kill_1","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221771110005"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None):
    r = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
    assert r.status_code == 200 and r.json()["status"] == "activated", r.text
"""
        p2 = _run_subprocess_worker(code_restart_1, sub_env)
        out2, err2 = p2.communicate(timeout=25)
        assert p2.returncode == 0, f"Restart worker 1 failed: {out2}\n{err2}"
        conn = sqlite3.connect(tmp_db)
        st_k1_ok = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_kill_1'").fetchone()
        cnt_k1_ok = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_kill_1'").fetchone()[0]
        conn.close()
        assert st_k1_ok == ("ACTIF", 1, 1) and cnt_k1_ok == 1

        # =====================================================================
        # 11 & 19. ARRÊT BRUTAL SUBPROCESS APRÈS ACTIVATION MAIS AVANT CONFIRMATION FINALE
        # =====================================================================
        marker_b = os.path.join(tmpdir, "marker_crash_after_act.txt")
        sub_env["TEST_MARKER"] = marker_b
        code_crash_after_act = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7q_kill_2","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221771110006"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
def _hang_fin(*a, **kw):
    with open(os.environ["TEST_MARKER"], "w") as f: f.write("activated_not_fin")
    time.sleep(20)
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), patch.object(db, "enregistrer_paiement_abonnement", side_effect=_hang_fin):
    TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
"""
        p3 = _run_subprocess_worker(code_crash_after_act, sub_env)
        _wait_for_file(marker_b, timeout=25.0)
        p3.kill()
        p3.wait(timeout=5)

        conn = sqlite3.connect(tmp_db)
        st_k2 = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_kill_2'").fetchone()
        cnt_k2 = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_kill_2'").fetchone()[0]
        conn.close()
        assert st_k2 == ("EN_COURS", 1, 0) and cnt_k2 == 0
        with open(tmp_onb, "r", encoding="utf-8") as f:
            onb_mid = json.load(f)
        assert int(onb_mid["221771110006"]["voice_seconds_remaining"]) == 6000

        # Attendre expiration du bail (5s) puis redémarrer -> réconcilie financièrement SANS doubler les 15000s !
        time.sleep(5.3)
        code_restart_2 = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7q_kill_2","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221771110006"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None):
    r = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
    assert r.status_code == 200 and r.json()["status"] == "activated", r.text
"""
        p4 = _run_subprocess_worker(code_restart_2, sub_env)
        out4, err4 = p4.communicate(timeout=25)
        assert p4.returncode == 0, f"Restart worker 2 failed: {out4}\n{err4}"

        conn = sqlite3.connect(tmp_db)
        st_k2_ok = conn.execute("SELECT statut, activation_done, financial_done FROM wave_abo_refs_used WHERE tx_ref='wv_m7q_kill_2'").fetchone()
        cnt_k2_ok = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7q_kill_2'").fetchone()[0]
        conn.close()
        assert st_k2_ok == ("ACTIF", 1, 1) and cnt_k2_ok == 1
        with open(tmp_onb, "r", encoding="utf-8") as f:
            onb_final = json.load(f)
        assert int(onb_final["221771110006"]["voice_seconds_remaining"]) == 6000

        print("ALL_M7_QUINQUIES_WAVE_CRASH_RECOVERY_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db_path
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        m.ONBOARDING_FILE = orig_onb_file


if __name__ == "__main__":
    run_wave_crash_recovery_tests()
