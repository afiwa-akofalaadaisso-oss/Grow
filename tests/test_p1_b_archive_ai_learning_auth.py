"""Tests isolés Lot P1-B : Authentification Créateur et validation des 4 routes Archive légale / AI Learning."""
import base64
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P1B_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P1B_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P1B_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import archive_legale as al
from chat_grow import database as db
from chat_grow import main as m


def run_p1_b_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p1b_")
    tmp_db = os.path.join(tmpdir, "test_p1b.db")
    tmp_backups = os.path.join(tmpdir, "backups")
    tmp_onb = os.path.join(tmpdir, "onboarding_states_p1b.json")
    os.makedirs(tmp_backups, exist_ok=True)

    orig_db = db.SQLITE_DB_PATH
    orig_al_db = al.SQLITE_DB_PATH
    orig_backups = al.BACKUPS_DIR
    orig_onb = m.ONBOARDING_FILE
    orig_onb_states = m.ONBOARDING_STATES_FILE
    db_alt = sys.modules.get("database")
    orig_alt_db = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None
    al_alt = sys.modules.get("archive_legale")
    orig_alt_al_db = getattr(al_alt, "SQLITE_DB_PATH", None) if al_alt else None
    orig_alt_backups = getattr(al_alt, "BACKUPS_DIR", None) if al_alt else None

    try:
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

        al.SQLITE_DB_PATH = tmp_db
        al.BACKUPS_DIR = tmp_backups
        if al_alt is not None and al_alt is not al:
            al_alt.SQLITE_DB_PATH = tmp_db
            al_alt.BACKUPS_DIR = tmp_backups
        m.ONBOARDING_FILE = tmp_onb
        m.ONBOARDING_STATES_FILE = tmp_onb

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM ai_feedback")
            conn.execute("DELETE FROM ai_learning_backlog")
            conn.execute("DELETE FROM entreprises")
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, date_inscription, updated_at)
                   VALUES ('ent-p1b-a', '221770001111', 'Alpha P1B', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO ai_feedback (phone, message_id, rating, created_at)
                   VALUES ('221770001111', 'msg-p1b-1', 'LIKE', '2026-12-30')"""
            )
            conn.execute(
                """INSERT INTO ai_learning_backlog (id, phone, question_utilisateur, reponse_growth, score_confiance, motif, statut, created_at)
                   VALUES (1, '221770001111', 'TVA ou CGU ?', 'Réponse initiale', 0.4, 'DOUTE', 'A_AMELIORER', '2026-12-30')"""
            )
            conn.commit()
        finally:
            conn.close()

        fake_cab_reg = {
            "cab1@cab.sn": {"email": "cab1@cab.sn", "statut_validation": "valide", "pme_phones": ["221770001111"]},
        }

        with ExitStack() as stack:
            stack.enter_context(patch.object(m, "get_supabase", return_value=None))
            stack.enter_context(patch.object(m, "get_supabase_client", return_value=None))
            stack.enter_context(patch.object(db, "get_supabase_client", return_value=None))
            stack.enter_context(patch.object(db, "_wake_sync_worker", return_value=None))
            stack.enter_context(patch.object(db, "charger_registre_comptables", return_value=fake_cab_reg))
            if db_alt is not None and db_alt is not db:
                stack.enter_context(patch.object(db_alt, "get_supabase_client", return_value=None))
                stack.enter_context(patch.object(db_alt, "_wake_sync_worker", return_value=None))
                stack.enter_context(patch.object(db_alt, "charger_registre_comptables", return_value=fake_cab_reg))

            client = TestClient(m.app)
            hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_b = {"X-Growth-Token": m._sign_pme_session_token("221770002222")}
            hdr_cab_ok = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab1@cab.sn", ["221770001111"])}
            hdr_cab_out = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab2@cab.sn", ["221770002222"])}
            hdr_creator_bad = {"X-Creator-Key": "wrong-forged-creator-key"}
            hdr_creator_ok = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # A. Accès refusés (403) pour anonyme, token Créateur forgé/expiré, PME A/B, Cabinet
            forbidden_headers = [
                None,
                hdr_creator_bad,
                {"Cookie": "growth_creator_auth=expired-or-invalid-key"},
                hdr_a,
                hdr_b,
                hdr_cab_ok,
                hdr_cab_out,
            ]
            for h in forbidden_headers:
                r_bk = client.post("/api/archive-legale/declencher-backup", headers=h)
                assert r_bk.status_code == 403, f"backup {h} -> {r_bk.status_code}"

                r_fb = client.get("/api/feedback-stats", headers=h)
                assert r_fb.status_code == 403, f"feedback-stats {h} -> {r_fb.status_code}"

                r_bl = client.get("/api/ai-learning-backlog", headers=h)
                assert r_bl.status_code == 403 and "221770001111" not in r_bl.text

                r_tc = client.post("/api/ai-learning-teach", headers=h, json={"cas_id": 1, "reponse_parfaite": "Hijack"})
                assert r_tc.status_code == 403

            # B. Effets de bord : aucun backup créé, journal_backups.json inexistant, backlog intact
            assert os.listdir(tmp_backups) == []
            c_chk = sqlite3.connect(tmp_db)
            row_bl = c_chk.execute("SELECT statut, reponse_amelioree FROM ai_learning_backlog WHERE id=1").fetchone()
            c_chk.close()
            assert row_bl == ("A_AMELIORER", None)

            # C. Validations d'entrée sur /api/ai-learning-backlog (Créateur valide)
            assert client.get("/api/ai-learning-backlog", headers=hdr_creator_ok).status_code == 200
            assert client.get("/api/ai-learning-backlog?limit=1", headers=hdr_creator_ok).status_code == 200
            assert client.get("/api/ai-learning-backlog?limit=200", headers=hdr_creator_ok).status_code == 200
            for bad_qs in ("?limit=201", "?limit=0", "?limit=-5", "?limit=abc", "?limit="):
                r_bad_lim = client.get(f"/api/ai-learning-backlog{bad_qs}", headers=hdr_creator_ok)
                assert r_bad_lim.status_code == 400, f"{bad_qs} -> {r_bad_lim.status_code}"

            # C. Validations d'entrée sur /api/ai-learning-teach (Créateur valide) + aucun effet de bord
            invalid_teach = [
                {"reponse_parfaite": "OK"},
                {"cas_id": "abc", "reponse_parfaite": "OK"},
                {"cas_id": 0, "reponse_parfaite": "OK"},
                {"cas_id": -1, "reponse_parfaite": "OK"},
                {"cas_id": True, "reponse_parfaite": "OK"},
                {"cas_id": 1, "reponse_parfaite": ""},
                {"cas_id": 1, "reponse_parfaite": "   "},
                {"cas_id": 1, "reponse_parfaite": 12345},
                {"cas_id": 1, "reponse_parfaite": "x" * 5001},
            ]
            for bad_body in invalid_teach:
                r_bt = client.post("/api/ai-learning-teach", headers=hdr_creator_ok, json=bad_body)
                assert r_bt.status_code == 400, f"{bad_body} -> {r_bt.status_code}"
            c_chk = sqlite3.connect(tmp_db)
            assert c_chk.execute("SELECT statut, reponse_amelioree FROM ai_learning_backlog WHERE id=1").fetchone() == ("A_AMELIORER", None)
            c_chk.close()

            # A & D. Créateur valide (header X-Creator-Key + cookie growth_creator_auth comme cockpit_createur.html)
            r_fb_ok = client.get("/api/feedback-stats", headers=hdr_creator_ok)
            assert r_fb_ok.status_code == 200 and r_fb_ok.json().get("likes") == 1

            r_tc_ok = client.post(
                "/api/ai-learning-teach",
                headers={
                    "Cookie": f"growth_creator_auth={os.environ['CREATOR_SECURITY_KEY']}",
                    "Origin": "http://testserver",
                },
                json={"cas_id": 1, "reponse_parfaite": "Utiliser le régime CGU sous 50M FCFA."},
            )
            assert r_tc_ok.status_code == 200 and r_tc_ok.json().get("status") == "success"
            c_chk = sqlite3.connect(tmp_db)
            assert c_chk.execute("SELECT statut, reponse_amelioree FROM ai_learning_backlog WHERE id=1").fetchone() == (
                "PERFECTIONNE",
                "Utiliser le régime CGU sous 50M FCFA.",
            )
            c_chk.close()

            # Backup Créateur valide (en tmp_backups isolé) + cron direct sans session HTTP
            r_bk_ok = client.post("/api/archive-legale/declencher-backup", headers=hdr_creator_ok)
            assert r_bk_ok.status_code == 200 and r_bk_ok.json().get("status") == "success"
            assert os.path.exists(os.path.join(tmp_backups, "journal_backups.json"))

            cron_res = m.sauvegarder_base_locale_quotidienne()
            assert cron_res.get("status") == "success"

            # Appels Python internes sans session HTTP
            assert db.obtenir_stats_feedback().get("likes") == 1
            assert isinstance(db.obtenir_stats_globales_createur(), dict)
            r_dash = client.get("/api/dashboard-data", headers=hdr_a)
            assert r_dash.status_code == 200

        print("ALL_P1_B_ARCHIVE_AI_LEARNING_AUTH_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        al.SQLITE_DB_PATH = orig_al_db
        al.BACKUPS_DIR = orig_backups
        m.ONBOARDING_FILE = orig_onb
        m.ONBOARDING_STATES_FILE = orig_onb_states
        if db_alt is not None and orig_alt_db is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_db
        if al_alt is not None and orig_alt_al_db is not None:
            al_alt.SQLITE_DB_PATH = orig_alt_al_db
        if al_alt is not None and orig_alt_backups is not None:
            al_alt.BACKUPS_DIR = orig_alt_backups
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p1_b_tests()
