"""Tests isolés Lot P0-A : Isolation /api/dashboard-data, /api/voice-quota et politique fail-closed GROWTH_STRICT_TOKEN_AUTH."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0A_Strict_32ch!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0A_Strict_32ch!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0A_Strict_32ch!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


def run_p0_a_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0a_")
    tmp_db = os.path.join(tmpdir, "test_p0a.db")
    tmp_onb = os.path.join(tmpdir, "onboarding_p0a.json")
    orig_db = db.SQLITE_DB_PATH
    orig_onb = m.ONBOARDING_FILE
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    m.ONBOARDING_FILE = tmp_onb

    ents = [
        {"id": "ent-a", "nom_entreprise": "PME Alpha Test", "telephone_whatsapp": "221770001111", "donnees_onboarding": {}},
        {"id": "ent-b", "nom_entreprise": "PME Beta Test", "telephone_whatsapp": "221770002222", "donnees_onboarding": {}},
    ]

    try:
        with patch.object(m, "get_all_entreprises_resilient", return_value=ents), \
             patch.object(m, "get_transactions_resilient", return_value=[]), \
             patch.object(m, "calculer_bankability_score_detaille", return_value={
                 "score": 82, "grade": "A", "capacite_emprunt_fcfa": 1000000,
                 "mensualite_max_fcfa": 100000, "details_points": {},
             }), \
             patch.object(m, "get_onboarding_state", return_value={}), \
             patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None):

            client = TestClient(m.app)
            tok_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            tok_b = {"X-Growth-Token": m._sign_pme_session_token("221770002222")}
            tok_bad = {"X-Growth-Token": "forged.invalid.token"}
            hdr_creator = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # -----------------------------------------------------------------
            # 1. /api/dashboard-data : isolation stricte PME A / PME B / Fondatrice
            # -----------------------------------------------------------------
            m._DASHBOARD_DATA_CACHE.clear()
            assert client.get("/api/dashboard-data?phone=221770002222").status_code == 401
            assert client.get("/api/dashboard-data?entreprise_id=ent-b").status_code == 401
            assert client.get("/api/dashboard-data?phone=221770001111", headers=tok_bad).status_code == 403

            r_a = client.get("/api/dashboard-data?phone=221770001111", headers=tok_a)
            assert r_a.status_code == 200
            d_a = r_a.json()
            assert d_a["entreprise"]["id"] == "ent-a"
            assert [e["id"] for e in d_a["entreprises"]] == ["ent-a"]

            r_b = client.get("/api/dashboard-data?phone=221770002222", headers=tok_b)
            assert r_b.status_code == 200
            d_b = r_b.json()
            assert d_b["entreprise"]["id"] == "ent-b"
            assert [e["id"] for e in d_b["entreprises"]] == ["ent-b"]

            # Cross-tenant
            assert client.get("/api/dashboard-data?entreprise_id=ent-b", headers=tok_a).status_code == 403
            assert client.get("/api/dashboard-data?phone=221770002222", headers=tok_a).status_code == 403
            assert client.get("/api/dashboard-data?entreprise_id=ent-a", headers=tok_b).status_code == 403

            # Fondatrice : voit all_ents, sans polluer le cache de PME A !
            r_cr = client.get("/api/dashboard-data?entreprise_id=ent-a", headers=hdr_creator)
            assert r_cr.status_code == 200
            assert [e["id"] for e in r_cr.json()["entreprises"]] == ["ent-a", "ent-b"]

            r_a_after = client.get("/api/dashboard-data?entreprise_id=ent-a", headers=tok_a)
            assert r_a_after.status_code == 200
            assert [e["id"] for e in r_a_after.json()["entreprises"]] == ["ent-a"]

            # -----------------------------------------------------------------
            # 2. /api/voice-quota : auth obligatoire + isolation + device_id
            # -----------------------------------------------------------------
            assert client.get("/api/voice-quota?phone=221770002222").status_code == 401
            assert client.get("/api/voice-quota?phone=221770002222", headers=tok_bad).status_code == 403
            assert client.get("/api/voice-quota?phone=221770002222", headers=tok_a).status_code == 403

            # Vérifier qu'aucune ligne n'a été créée pour PME B suite aux tentatives rejetées
            conn = sqlite3.connect(tmp_db)
            cnt_b_before = conn.execute(
                "SELECT COUNT(*) FROM voice_monthly_quotas WHERE telephone='221770002222'"
            ).fetchone()[0]
            conn.close()
            assert cnt_b_before == 0

            # PME A interroge son propre quota (même avec un device_id arbitraire) -> 200 sur PME A uniquement
            r_vq_a = client.get("/api/voice-quota?phone=221770001111&device_id=dev_b_spoof", headers=tok_a)
            assert r_vq_a.status_code == 200 and r_vq_a.json()["status"] == "ok"

            conn = sqlite3.connect(tmp_db)
            cnt_b_after = conn.execute("SELECT COUNT(*) FROM voice_monthly_quotas WHERE telephone='221770002222'").fetchone()[0]
            conn.close()
            assert cnt_b_after == 0
            st_all = m.load_onboarding_states()
            assert "221770002222" not in st_all

            # -----------------------------------------------------------------
            # 3. Politique fail-closed GROWTH_STRICT_TOKEN_AUTH
            # -----------------------------------------------------------------
            # GROWTH_ENV=production sans GROWTH_STRICT_TOKEN_AUTH -> strict actif (401)
            with patch.dict(os.environ, {"GROWTH_ENV": "production", "ENVIRONMENT": "", "RENDER": ""}, clear=False):
                os.environ.pop("GROWTH_STRICT_TOKEN_AUTH", None)
                m._DASHBOARD_DATA_CACHE.clear()
                assert m._is_strict_token_auth_enabled() is True
                assert client.get("/api/dashboard-data?phone=221770002222").status_code == 401
                assert client.get("/api/voice-quota?phone=221770002222").status_code == 401

            # GROWTH_ENV=production avec GROWTH_STRICT_TOKEN_AUTH=0 -> toujours strict (401)
            with patch.dict(os.environ, {"GROWTH_ENV": "production", "GROWTH_STRICT_TOKEN_AUTH": "0"}):
                m._DASHBOARD_DATA_CACHE.clear()
                assert m._is_strict_token_auth_enabled() is True
                assert client.get("/api/dashboard-data?phone=221770002222").status_code == 401

            # RENDER=true sans variable stricte (ou à 0) -> strict actif (401)
            with patch.dict(os.environ, {"GROWTH_ENV": "", "ENVIRONMENT": "", "RENDER": "true", "GROWTH_STRICT_TOKEN_AUTH": "0"}):
                m._DASHBOARD_DATA_CACHE.clear()
                assert m._is_strict_token_auth_enabled() is True
                assert client.get("/api/dashboard-data?phone=221770002222").status_code == 401
                assert client.get("/api/voice-quota?phone=221770002222").status_code == 401

            # GROWTH_ENV=development avec GROWTH_STRICT_TOKEN_AUTH=0 -> mode permissif dev préservé
            with patch.dict(os.environ, {"GROWTH_ENV": "development", "ENVIRONMENT": "", "RENDER": "", "GROWTH_STRICT_TOKEN_AUTH": "0"}):
                m._DASHBOARD_DATA_CACHE.clear()
                assert m._is_strict_token_auth_enabled() is False
                r_dev = client.get("/api/dashboard-data?phone=221770002222")
                assert r_dev.status_code == 200
                assert r_dev.json()["entreprise"]["id"] == "ent-b"
                assert [e["id"] for e in r_dev.json()["entreprises"]] == ["ent-b"]

            os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"

        print("ALL_P0_A_ISOLATION_STRICT_AUTH_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        m.ONBOARDING_FILE = orig_onb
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
    run_p0_a_tests()
