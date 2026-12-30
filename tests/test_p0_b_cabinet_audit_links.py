"""Tests isolés Lot P0-B : Authentification Cabinet, isolation et masquage des secrets sur /api/cabinet/audit-links*."""
import io
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0B_Strict_32ch!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0B_Strict_32ch!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0B_Strict_32ch!"

from fastapi.testclient import TestClient
from chat_grow import audit_temporaire as at
from chat_grow import database as db
from chat_grow import main as m
from chat_grow import messagerie_cabinet as mc


def run_p0_b_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0b_")
    tmp_db = os.path.join(tmpdir, "test_p0b.db")
    tmp_audit = os.path.join(tmpdir, "audit_links_p0b.json")
    tmp_msg = os.path.join(tmpdir, "cabinet_messages_p0b.json")
    orig_db = db.SQLITE_DB_PATH
    orig_audit = at.LOCAL_AUDIT_FILE
    orig_msg = mc.MSG_STORE_FILE
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    at.LOCAL_AUDIT_FILE = tmp_audit
    mc.MSG_STORE_FILE = tmp_msg

    fake_cab_reg = {
        "cab1@cab.sn": {
            "email": "cab1@cab.sn",
            "nom_cabinet": "Cabinet Alpha",
            "statut_validation": "valide",
            "pme_phones": ["221770001111"],
        },
        "cab2@cab.sn": {
            "email": "cab2@cab.sn",
            "nom_cabinet": "Cabinet Beta",
            "statut_validation": "valide",
            "pme_phones": ["221770002222"],
        },
        "cab_shared@cab.sn": {
            "email": "cab_shared@cab.sn",
            "nom_cabinet": "Cabinet Partage",
            "statut_validation": "valide",
            "pme_phones": ["221770001111"],
        },
    }

    async def _fake_wa(*_a, **_kw):
        return True

    try:
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None), \
             patch.object(db, "charger_registre_comptables", return_value=fake_cab_reg), \
             patch.object(m, "send_whatsapp_message", side_effect=_fake_wa):

            client = TestClient(m.app)
            hdr_pme_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_cab_1 = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab1@cab.sn", ["221770001111"])}
            hdr_cab_2 = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab2@cab.sn", ["221770002222"])}
            hdr_cab_shared = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab_shared@cab.sn", ["221770001111"])}
            hdr_cab_bad = {"X-Growth-Cabinet-Token": "cab:invalid.token"}

            # 1. Anonyme -> 401 sur toutes les routes
            assert client.get("/api/cabinet/audit-links").status_code == 401
            assert client.get("/api/cabinet/audit-links?phone=221770001111").status_code == 401
            assert client.post("/api/cabinet/audit-links/creer", json={"phone": "221770001111", "envoyer_whatsapp": False}).status_code == 401
            assert client.post("/api/cabinet/audit-links/revoquer", json={"link_id": "aud_fake"}).status_code == 401

            # Token cabinet invalide -> 401
            assert client.get("/api/cabinet/audit-links?phone=221770001111", headers=hdr_cab_bad).status_code == 401

            # 2. Session PME -> 403 (jamais acceptée comme Cabinet)
            assert client.get("/api/cabinet/audit-links?phone=221770001111", headers=hdr_pme_a).status_code == 403
            assert client.post("/api/cabinet/audit-links/creer", headers=hdr_pme_a, json={"phone": "221770001111", "envoyer_whatsapp": False}).status_code == 403
            assert client.post("/api/cabinet/audit-links/revoquer", headers=hdr_pme_a, json={"link_id": "aud_fake"}).status_code == 403

            # 3. Création autorisée par Cabinet 1 -> PIN + URL + link_id retournés au créateur, sans fuite dans les logs
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                r_cre = client.post(
                    "/api/cabinet/audit-links/creer",
                    headers=hdr_cab_1,
                    json={"phone": "221770001111", "pme_nom": "PME Alpha", "envoyer_whatsapp": False},
                )
            assert r_cre.status_code == 200 and r_cre.json()["ok"] is True
            lk_created = r_cre.json()["link"]
            created_pin = lk_created["pin"]
            created_tok = lk_created["token"]
            created_id = lk_created["link_id"]
            assert len(str(created_pin)) == 6 and created_tok and created_id.startswith("aud_")
            assert created_pin not in out_buf.getvalue() and created_tok not in out_buf.getvalue()
            assert created_pin not in err_buf.getvalue() and created_tok not in err_buf.getvalue()

            # 4. Liste autorisée par Cabinet 1 (avec et sans ?phone=) -> AUCUN pin, token ni url exposés
            for url in ("/api/cabinet/audit-links?phone=221770001111", "/api/cabinet/audit-links"):
                r_list = client.get(url, headers=hdr_cab_1)
                assert r_list.status_code == 200
                items = r_list.json()["links"]
                assert len(items) == 1
                item = items[0]
                assert item["link_id"] == created_id
                assert "pin" not in item
                assert "token" not in item
                assert "url" not in item

            # 5. Cabinet étranger (Cab 2) -> 403 sur création, liste et révocation
            assert client.get("/api/cabinet/audit-links?phone=221770001111", headers=hdr_cab_2).status_code == 403
            assert client.post("/api/cabinet/audit-links/creer", headers=hdr_cab_2, json={"phone": "221770001111", "envoyer_whatsapp": False}).status_code == 403
            assert client.post("/api/cabinet/audit-links/revoquer", headers=hdr_cab_2, json={"link_id": created_id}).status_code == 403

            # Cabinet distinct ayant la même PME (cab_shared) ne voit pas le lien de cab1 et ne peut pas le révoquer
            r_shared_list = client.get("/api/cabinet/audit-links?phone=221770001111", headers=hdr_cab_shared)
            assert r_shared_list.status_code == 200 and r_shared_list.json()["links"] == []
            assert client.post("/api/cabinet/audit-links/revoquer", headers=hdr_cab_shared, json={"link_id": created_id}).status_code == 403

            # 6. Identifiant inexistant -> 404 (après auth cabinet)
            assert client.post("/api/cabinet/audit-links/revoquer", headers=hdr_cab_1, json={"link_id": "aud_inexistant_000"}).status_code == 404

            # 7. Validation PIN, token invalide, token expiré, puis révocation concurrente
            assert at.verifier_pin_audit(None, "invalid_tok_xyz", created_pin)[0] is False
            assert at.verifier_pin_audit(None, created_tok, "000000")[0] is False
            assert at.verifier_pin_audit(None, created_tok, created_pin)[0] is True

            # Test expiration
            links_raw = at._load_local_links()
            links_exp = [dict(x) for x in links_raw]
            links_exp[0]["expires_at"] = (datetime.now() - timedelta(hours=1)).isoformat()
            at._save_local_links(links_exp)
            assert at.verifier_pin_audit(None, created_tok, created_pin)[0] is False
            at._save_local_links(links_raw)

            # Révocation concurrente (4 appels simultanés avec link_id)
            def _do_revoke(_):
                return client.post("/api/cabinet/audit-links/revoquer", headers=hdr_cab_1, json={"link_id": created_id})

            with ThreadPoolExecutor(max_workers=4) as pool:
                resps = list(pool.map(_do_revoke, range(4)))
            assert all(r.status_code == 200 and r.json()["ok"] is True for r in resps)
            for r in resps:
                assert "pin" not in r.json()["link"] and "token" not in r.json()["link"]
            assert at.verifier_pin_audit(None, created_tok, created_pin)[0] is False

        print("ALL_P0_B_CABINET_AUDIT_LINKS_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        at.LOCAL_AUDIT_FILE = orig_audit
        mc.MSG_STORE_FILE = orig_msg
        for fn in (tmp_db, tmp_audit, tmp_msg):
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
    run_p0_b_tests()
