"""Tests isolés MISSION 7-SEPTIES : Fencing complet worker_token, idempotence durable (>50 refs) & désynchronisation Supabase."""
import hashlib
import hmac
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_M7S_32chars_Long!!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_M7S_32chars_Long!!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_M7S_32chars_Long!!"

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


class _FakeSupabaseTable:
    def __init__(self, store: dict, fail_flag: dict):
        self.store = store
        self.fail_flag = fail_flag
        self._op = "select"
        self._payload = None

    def select(self, *_a, **_kw):
        self._op = "select"
        return self

    def ilike(self, *_a, **_kw):
        return self

    def eq(self, *_a, **_kw):
        return self

    def limit(self, *_a, **_kw):
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def execute(self):
        if self.fail_flag.get("down"):
            raise RuntimeError("Simulated Supabase outage")
        if self._op == "update" and isinstance(self._payload, dict):
            row = self.store.get("row")
            if row is not None and "donnees_onboarding" in self._payload:
                row["donnees_onboarding"] = dict(self._payload["donnees_onboarding"])
        row = self.store.get("row")
        return type("Resp", (), {"data": [dict(row)] if row else []})()


class _FakeSupabase:
    def __init__(self, store: dict, fail_flag: dict):
        self.store = store
        self.fail_flag = fail_flag

    def table(self, name: str):
        if name != "entreprises":
            return _FakeSupabaseTable({"row": None}, self.fail_flag)
        return _FakeSupabaseTable(self.store, self.fail_flag)


def run_wave_fencing_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_m7s_")
    tmp_db = os.path.join(tmpdir, "test_m7s.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_m7s.json")
    wh_sec = "WaveSecret_M7Septies_2026!"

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

            # =================================================================
            # SCÉNARIO 1 & 7 — ANCIEN WORKER A VS NOUVEAU WORKER B + RETOUR HTTP
            # =================================================================
            raw_s1 = _make_wave_payload("wv_m7s_fence_1", "221772220001", 3500)
            hdr_s1 = _sign_wave(wh_sec, raw_s1)
            a_entered = threading.Event()
            a_resume = threading.Event()
            orig_act = m.activer_ou_renouveler_abonnement
            call_count = {"n": 0}

            def _slow_worker_a(*args, **kwargs):
                call_count["n"] += 1
                if call_count["n"] == 1:
                    a_entered.set()
                    a_resume.wait(timeout=15.0)
                return orig_act(*args, **kwargs)

            res_a_holder = {}
            with patch.object(m, "activer_ou_renouveler_abonnement", side_effect=_slow_worker_a):
                def _run_a():
                    r_a = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_s1}, content=raw_s1)
                    res_a_holder["status_code"] = r_a.status_code
                    res_a_holder["json"] = r_a.json()

                t_a = threading.Thread(target=_run_a)
                t_a.start()
                assert a_entered.wait(timeout=10.0)

                # Expirer le bail de A puis lancer Worker B
                conn = sqlite3.connect(tmp_db)
                past_iso = (datetime.utcnow() - timedelta(seconds=10)).isoformat()
                conn.execute("UPDATE wave_abo_refs_used SET lease_expires_at = ? WHERE tx_ref = 'wv_m7s_fence_1'", (past_iso,))
                conn.commit()
                conn.close()

                r_b = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_s1}, content=raw_s1)
                assert r_b.status_code == 200 and r_b.json()["status"] == "activated"

                # Réveiller A -> A a perdu son bail, ne doit NI écrire NI renvoyer activated !
                a_resume.set()
                t_a.join(timeout=10.0)

            assert res_a_holder["status_code"] == 409
            assert res_a_holder["json"]["status"] == "lease_lost"
            st_s1 = m.get_onboarding_state("221772220001")
            assert int(st_s1.get("voice_seconds_remaining") or 0) == 6000
            exp_s1 = st_s1.get("date_expiration_abonnement")
            assert exp_s1
            conn = sqlite3.connect(tmp_db)
            row_s1 = conn.execute("SELECT statut FROM wave_abo_refs_used WHERE tx_ref='wv_m7s_fence_1'").fetchone()
            cnt_s1 = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7s_fence_1'").fetchone()[0]
            conn.close()
            assert row_s1[0] == "ACTIF" and cnt_s1 == 1

            # 1-BIS — Fencing sur nouvelle référence (blocage avant écriture financière)
            raw_s1b = _make_wave_payload("wv_m7s_fence_new_ref", "221772220009", 3500)
            hdr_s1b = _sign_wave(wh_sec, raw_s1b)
            a2_entered = threading.Event()
            a2_resume = threading.Event()
            orig_fin = db.enregistrer_paiement_abonnement
            fin_calls = {"n": 0}

            def _slow_fin_a(*args, **kwargs):
                fin_calls["n"] += 1
                if fin_calls["n"] == 1:
                    a2_entered.set()
                    a2_resume.wait(timeout=15.0)
                return orig_fin(*args, **kwargs)

            res_a2 = {}
            with patch.object(db, "enregistrer_paiement_abonnement", side_effect=_slow_fin_a):
                def _run_a2():
                    ra2 = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_s1b}, content=raw_s1b)
                    res_a2["code"] = ra2.status_code
                    res_a2["json"] = ra2.json()

                ta2 = threading.Thread(target=_run_a2)
                ta2.start()
                assert a2_entered.wait(timeout=10.0)

                conn = sqlite3.connect(tmp_db)
                past_iso_b = (datetime.utcnow() - timedelta(seconds=10)).isoformat()
                conn.execute("UPDATE wave_abo_refs_used SET lease_expires_at = ? WHERE tx_ref = 'wv_m7s_fence_new_ref'", (past_iso_b,))
                conn.commit()
                conn.close()

                rb2 = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_s1b}, content=raw_s1b)
                assert rb2.status_code == 200 and rb2.json()["status"] == "activated"
                exp_b2 = m.get_onboarding_state("221772220009").get("date_expiration_abonnement")

                a2_resume.set()
                ta2.join(timeout=10.0)

            assert res_a2["code"] == 409 and res_a2["json"]["status"] == "lease_lost"
            st_s1b = m.get_onboarding_state("221772220009")
            assert int(st_s1b.get("voice_seconds_remaining") or 0) == 6000
            assert st_s1b.get("date_expiration_abonnement") == exp_b2
            conn = sqlite3.connect(tmp_db)
            assert conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7s_fence_new_ref'").fetchone()[0] == 1
            conn.close()

            # =================================================================
            # SCÉNARIO 2 — DEUX WORKERS SIMULTANÉS SUR BAIL EXPIRÉ
            # =================================================================
            past_iso2 = (datetime.utcnow() - timedelta(seconds=10)).isoformat()
            conn = sqlite3.connect(tmp_db)
            conn.execute(
                "INSERT INTO wave_abo_refs_used (tx_ref, phone, montant, statut, created_at, updated_at, lease_expires_at, worker_token) "
                "VALUES ('wv_m7s_race_2', '221772220002', 3500, 'EN_COURS', ?, ?, ?, 'dead_w')",
                (past_iso2, past_iso2, past_iso2),
            )
            conn.commit()
            conn.close()
            raw_s2 = _make_wave_payload("wv_m7s_race_2", "221772220002", 3500)
            hdr_s2 = _sign_wave(wh_sec, raw_s2)
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses_s2 = list(pool.map(lambda _: client.post("/webhook/wave-abonnement", headers={"Wave-Signature": hdr_s2}, content=raw_s2).json()["status"], [1, 2]))
            assert "activated" in statuses_s2 and len(set(statuses_s2)) == 2
            assert int(m.get_onboarding_state("221772220002").get("voice_seconds_remaining") or 0) == 6000
            conn = sqlite3.connect(tmp_db)
            cnt_s2 = conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7s_race_2'").fetchone()[0]
            conn.close()
            assert cnt_s2 == 1

            # =================================================================
            # SCÉNARIO 5 & 6 — REJEU 2x/10x & >50 RENOUVELLEMENTS + ANCIENNE REF
            # =================================================================
            raw_old0 = _make_wave_payload("wv_m7s_old_00", "221772220005", 3500)
            r_o0 = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_old0)}, content=raw_old0)
            assert r_o0.status_code == 200 and r_o0.json()["status"] == "activated"
            exp_after_first = m.get_onboarding_state("221772220005").get("date_expiration_abonnement")
            assert exp_after_first

            for _ in range(10):
                rr = client.post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_old0)}, content=raw_old0)
                assert rr.status_code == 200 and rr.json()["status"] == "already_processed"
            st_o0 = m.get_onboarding_state("221772220005")
            assert int(st_o0.get("voice_seconds_remaining") or 0) == 6000
            assert st_o0.get("date_expiration_abonnement") == exp_after_first

            # Effectuer 55 renouvellements pour dépasser la fenêtre JSON de 50 références
            for i in range(1, 56):
                res_ren = m.activer_ou_renouveler_abonnement("221772220005", 3500.0, "WAVE", f"wv_m7s_old_{i:02d}", "Starter 100 min")
                assert res_ren.get("valide") is True

            sec_before_replay = int(m.get_onboarding_state("221772220005").get("voice_seconds_remaining") or 0)
            exp_before_replay = m.get_onboarding_state("221772220005").get("date_expiration_abonnement")
            assert sec_before_replay == 56 * 6000

            # Rejouer wv_m7s_old_00 même si elle a été évincée de wave_tx_refs_applied[-50:]
            assert "wv_m7s_old_00" not in (m.get_onboarding_state("221772220005").get("wave_tx_refs_applied") or [])
            res_old_direct = m.activer_ou_renouveler_abonnement("221772220005", 3500.0, "WAVE", "wv_m7s_old_00", "Starter 100 min")
            assert res_old_direct.get("already_activated") is True
            assert int(m.get_onboarding_state("221772220005").get("voice_seconds_remaining") or 0) == sec_before_replay
            assert m.get_onboarding_state("221772220005").get("date_expiration_abonnement") == exp_before_replay

        # =====================================================================
        # SCÉNARIO 3 — CRASH RÉEL SUBPROCESS APRÈS ACTIVATION (DATE EXPIRATION + SECONDES)
        # =====================================================================
        marker_c = os.path.join(tmpdir, "marker_m7s_crash.txt")
        sub_env = {
            "GROWTH_STRICT_TOKEN_AUTH": "1",
            "WAVE_WEBHOOK_SECRET": wh_sec,
            "WAVE_ABO_LEASE_SECONDS": "5",
            "TEST_TMP_DB": tmp_db,
            "TEST_TMP_ONB": tmp_onb,
            "TEST_MARKER": marker_c,
        }
        code_kill = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7s_kill_3","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221772220003"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
def _hang_fin(*a, **kw):
    with open(os.environ["TEST_MARKER"], "w") as f: f.write("act_done")
    time.sleep(20)
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None), patch.object(db, "enregistrer_paiement_abonnement", side_effect=_hang_fin):
    TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
"""
        p1 = subprocess.Popen([sys.executable, "-c", code_kill], cwd=str(ROOT), env={**os.environ, **sub_env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 25.0
        while not os.path.exists(marker_c) and time.time() < deadline:
            time.sleep(0.05)
        assert os.path.exists(marker_c)
        p1.kill()
        p1.wait(timeout=5)

        with open(tmp_onb, "r", encoding="utf-8") as f:
            onb_before = json.load(f)["221772220003"]
        exp_before_kill = onb_before["date_expiration_abonnement"]
        assert int(onb_before["voice_seconds_remaining"]) == 6000

        time.sleep(5.3)
        code_resume = """
import json, os, time, hmac, hashlib
from unittest.mock import patch
from fastapi.testclient import TestClient
from chat_grow import database as db, main as m
db.SQLITE_DB_PATH = os.environ["TEST_TMP_DB"]
db._WAL_INITIALIZED = False
db.init_local_sqlite()
m.ONBOARDING_FILE = os.environ["TEST_TMP_ONB"]
raw = json.dumps({"type":"checkout.session.completed","data":{"id":"wv_m7s_kill_3","amount":3500,"currency":"XOF","payment_status":"succeeded","client_reference":"221772220003"}}).encode()
ts = int(time.time())
v1 = hmac.new(os.environ["WAVE_WEBHOOK_SECRET"].encode(), f"{ts}.".encode()+raw, hashlib.sha256).hexdigest()
with patch.object(m, "get_supabase", return_value=None), patch.object(db, "get_supabase_client", return_value=None):
    r = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": f"t={ts},v1={v1}"}, content=raw)
    assert r.status_code == 200 and r.json()["status"] == "activated", r.text
"""
        p2 = subprocess.Popen([sys.executable, "-c", code_resume], cwd=str(ROOT), env={**os.environ, **sub_env}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        out2, err2 = p2.communicate(timeout=25)
        assert p2.returncode == 0, f"{out2}\n{err2}"

        with open(tmp_onb, "r", encoding="utf-8") as f:
            onb_after = json.load(f)["221772220003"]
        assert int(onb_after["voice_seconds_remaining"]) == 6000
        assert onb_after["date_expiration_abonnement"] == exp_before_kill
        conn = sqlite3.connect(tmp_db)
        assert conn.execute("SELECT statut FROM wave_abo_refs_used WHERE tx_ref='wv_m7s_kill_3'").fetchone()[0] == "ACTIF"
        assert conn.execute("SELECT COUNT(*) FROM abonnements_growth WHERE reference='wv_m7s_kill_3'").fetchone()[0] == 1
        conn.close()

        # =====================================================================
        # SCÉNARIO 4 — DÉSYNCHRONISATION SUPABASE (REMOTE->LOCAL & LOCAL->REMOTE)
        # =====================================================================
        # 4A: Preuve présente dans Supabase mais absente de ONBOARDING_FILE local
        phone_4a = "221772220004"
        states_seed = m.load_onboarding_states()
        states_seed[phone_4a] = {"nom_entreprise": "PME Sync A", "voice_seconds_remaining": 6000, "abonnement_valide": True, "wave_tx_refs_applied": []}
        m.save_onboarding_states(states_seed)

        remote_store_4a = {
            "row": {
                "id": 901,
                "telephone_whatsapp": phone_4a,
                "nom_entreprise": "PME Sync A",
                "etape_onboarding": "COMPLET",
                "donnees_onboarding": {
                    "abonnement_valide": True,
                    "voice_seconds_remaining": 6000,
                    "last_wave_tx_ref": "wv_m7s_remote_only",
                    "wave_tx_refs_applied": ["wv_m7s_remote_only"],
                },
            }
        }
        fake_sp_4a = _FakeSupabase(remote_store_4a, {"down": False})
        alt_4a = patch.object(db_alt, "get_supabase_client", return_value=fake_sp_4a) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=fake_sp_4a)
        with patch.object(m, "get_supabase", return_value=fake_sp_4a), patch.object(db, "get_supabase_client", return_value=fake_sp_4a), alt_4a, patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_4a = _make_wave_payload("wv_m7s_remote_only", phone_4a, 3500)
            r_4a = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_4a)}, content=raw_4a)
            assert r_4a.status_code == 200 and r_4a.json()["status"] == "activated"
            assert int(m.get_onboarding_state(phone_4a, force_db=True).get("voice_seconds_remaining") or 0) == 6000

        # 4B: Activation locale pendant panne Supabase -> supabase_sync_pending=True -> rétablissement Supabase -> réconciliation sans double crédit
        phone_4b = "221772220006"
        remote_store_4b = {
            "row": {
                "id": 902,
                "telephone_whatsapp": phone_4b,
                "nom_entreprise": "PME Sync B",
                "etape_onboarding": "COMPLET",
                "donnees_onboarding": {"abonnement_valide": False, "voice_seconds_remaining": 0, "wave_tx_refs_applied": []},
            }
        }
        fail_flag_4b = {"down": True}
        fake_sp_4b = _FakeSupabase(remote_store_4b, fail_flag_4b)
        alt_4b = patch.object(db_alt, "get_supabase_client", return_value=fake_sp_4b) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=fake_sp_4b)
        with patch.object(m, "get_supabase", return_value=fake_sp_4b), patch.object(db, "get_supabase_client", return_value=fake_sp_4b), alt_4b, patch.dict(os.environ, {"WAVE_WEBHOOK_SECRET": wh_sec}):
            raw_4b = _make_wave_payload("wv_m7s_supa_down", phone_4b, 3500)
            r_4b = TestClient(m.app).post("/webhook/wave-abonnement", headers={"Wave-Signature": _sign_wave(wh_sec, raw_4b)}, content=raw_4b)
            assert r_4b.status_code == 200 and r_4b.json()["status"] == "activated"
            assert m.load_onboarding_states()[phone_4b].get("supabase_sync_pending") is True

            # Rétablissement de Supabase -> get_onboarding_state(..., force_db=True) réconcilie sans écraser ni doubler !
            fail_flag_4b["down"] = False
            st_4b_rec = m.get_onboarding_state(phone_4b, force_db=True)
            assert int(st_4b_rec.get("voice_seconds_remaining") or 0) == 6000
            assert "wv_m7s_supa_down" in (remote_store_4b["row"]["donnees_onboarding"].get("wave_tx_refs_applied") or [])
            assert int(remote_store_4b["row"]["donnees_onboarding"].get("voice_seconds_remaining") or 0) == 6000

        print("ALL_M7_SEPTIES_WAVE_FENCING_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db_path
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
        m.ONBOARDING_FILE = orig_onb_file


if __name__ == "__main__":
    run_wave_fencing_tests()
