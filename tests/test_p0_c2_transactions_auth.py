"""Tests isolés Lot P0-C.2 : Authentification et isolation multi-tenant des 4 routes de transactions comptables."""
import base64
import hashlib
import hmac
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
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0C2_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0C2_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0C2_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


def _expired_pme_token(phone: str) -> str:
    clean_p = m._normalize_pme_phone_digits(phone)
    exp = int(time.time()) - 120
    epoch = m._get_pme_pin_epoch(clean_p)
    msg = f"{clean_p}:{exp}:{epoch}".encode("utf-8")
    sig = hmac.new(m._get_pme_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{clean_p}:{exp}:{epoch}:{sig}".encode("utf-8")).decode("ascii")


def run_p0_c2_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0c2_")
    tmp_db = os.path.join(tmpdir, "test_p0c2.db")
    tmp_onb = os.path.join(tmpdir, "onb_p0c2.json")
    orig_db = db.SQLITE_DB_PATH
    orig_onb = m.ONBOARDING_FILE
    db_alt = sys.modules.get("database")
    orig_alt_path = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None
    db.SQLITE_DB_PATH = tmp_db
    db._WAL_INITIALIZED = False
    db.init_local_sqlite()
    if db_alt is not None and db_alt is not db:
        db_alt.SQLITE_DB_PATH = tmp_db
        db_alt._WAL_INITIALIZED = False
        db_alt.init_local_sqlite()
    m.ONBOARDING_FILE = tmp_onb

    conn = sqlite3.connect(tmp_db, timeout=15.0)
    try:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM entreprises")
        conn.execute(
            """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, date_inscription, updated_at)
               VALUES ('ent-c2-a', '221770001111', 'PME Alpha C2', 'EI', 'EI', '2026-12-01T10:00:00', '2026-12-01T10:00:00')"""
        )
        conn.execute(
            """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, forme_juridique, statut_juridique, date_inscription, updated_at)
               VALUES ('ent-c2-b', '221770002222', 'PME Beta C2', 'SARL', 'SOCIETE', '2026-12-01T10:00:00', '2026-12-01T10:00:00')"""
        )
        conn.execute(
            """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
               VALUES ('tx-c2-a', 'ent-c2-a', '2026-12-29', 'Vente Alpha initiale', '701', 'ENTREE', 15000, 'ESPECES', '2026-12-29T10:00:00', '2026-12-29T10:00:00')"""
        )
        conn.execute(
            """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
               VALUES ('tx-c2-b', 'ent-c2-b', '2026-12-29', 'Vente Beta confidentielle', '701', 'ENTREE', 90000, 'WAVE', '2026-12-29T10:00:00', '2026-12-29T10:00:00')"""
        )
        conn.commit()
    finally:
        conn.close()

    def _assert_b_intact():
        c = sqlite3.connect(tmp_db)
        try:
            rows = c.execute("SELECT id, libelle, montant_fcfa FROM transactions WHERE entreprise_id='ent-c2-b'").fetchall()
            assert rows == [("tx-c2-b", "Vente Beta confidentielle", 90000.0)], f"PME B altérée: {rows}"
        finally:
            c.close()

    try:
        alt_ctx = patch.object(db_alt, "get_supabase_client", return_value=None) if (db_alt is not None and db_alt is not db) else patch.object(db, "get_supabase_client", return_value=None)
        with patch.object(m, "get_supabase", return_value=None), \
             patch.object(db, "get_supabase_client", return_value=None), \
             alt_ctx:
            client = TestClient(m.app)
            hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_bad = {"X-Growth-Token": "invalid.forged.token"}
            hdr_exp = {"X-Growth-Token": _expired_pme_token("221770001111")}

            # 1, 2, 3 : Anonyme (401), Token invalide (403), Session expirée (403)
            calls = [
                ("POST", "/api/enregistrer-transaction", {"entreprise_id": "ent-c2-b", "phone": "221770002222", "montant_fcfa": 5000}),
                ("POST", "/api/modifier-transaction", {"id": "tx-c2-b", "libelle": "Hijack", "montant_fcfa": 1}),
                ("POST", "/api/historique/analyser", {"phone": "221770002222", "contenu": "Wave 5000 FCFA"}),
                ("POST", "/api/historique/injecter", {"entreprise_id": "ent-c2-b", "operations": [{"montant": 5000, "libelle": "Inject"}]}),
            ]
            for method, path, body in calls:
                assert client.request(method, path, json=body).status_code == 401
                assert client.request(method, path, headers=hdr_bad, json=body).status_code == 403
                assert client.request(method, path, headers=hdr_exp, json=body).status_code == 403
                _assert_b_intact()

            # 5, 6, 7, 8, 9 : PME A ciblant PME B (phone ou entreprise_id falsifié) -> 403
            for method, path, body in calls:
                assert client.request(method, path, headers=hdr_a, json=body).status_code == 403
                _assert_b_intact()

            # Falsification phone sans entreprise_id -> 403
            assert client.post("/api/enregistrer-transaction", headers=hdr_a, json={"phone": "221770002222", "montant_fcfa": 2000}).status_code == 403
            assert client.post("/api/historique/injecter", headers=hdr_a, json={"phone": "221770002222", "operations": [{"montant": 1000}]}).status_code == 403
            # Falsification entreprise_id inconnu -> 403
            assert client.post("/api/enregistrer-transaction", headers=hdr_a, json={"entreprise_id": "ent-inexistant", "montant_fcfa": 2000}).status_code == 403
            _assert_b_intact()

            # Multipart /api/historique/analyser : anonyme -> 401, PME A ciblant PME B -> 403
            boundary = "----BoundaryP0C2"
            mp_b = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="phone"\r\n\r\n221770002222\r\n'
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="texte_brut"\r\n\r\nWave 5000 FCFA recu\r\n'
                f"--{boundary}--\r\n"
            ).encode("utf-8")
            assert client.post("/api/historique/analyser", headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, content=mp_b).status_code == 401
            assert client.post("/api/historique/analyser", headers={**hdr_a, "Content-Type": f"multipart/form-data; boundary={boundary}"}, content=mp_b).status_code == 403

            # 4 & 11 : PME A sur ses propres transactions -> 200
            r_enr_a = client.post(
                "/api/enregistrer-transaction",
                headers=hdr_a,
                json={"entreprise_id": "ent-c2-a", "montant_fcfa": 8000, "libelle": "Vente Alpha 2"},
            )
            assert r_enr_a.status_code == 200 and r_enr_a.json().get("status") == "success"

            r_mod_a = client.post(
                "/api/modifier-transaction",
                headers=hdr_a,
                json={"id": "tx-c2-a", "libelle": "Vente Alpha modifiée", "montant_fcfa": 18000},
            )
            assert r_mod_a.status_code == 200 and r_mod_a.json().get("status") == "success"

            r_ana_a = client.post(
                "/api/historique/analyser",
                headers=hdr_a,
                json={"phone": "221770001111", "contenu": "Wave 5000 FCFA client"},
            )
            assert r_ana_a.status_code == 200

            r_inj_a = client.post(
                "/api/historique/injecter",
                headers=hdr_a,
                json={"entreprise_id": "ent-c2-a", "operations": [{"montant": 3000, "libelle": "Historique A"}]},
            )
            assert r_inj_a.status_code == 200 and r_inj_a.json().get("status") == "success"

            # 10 : Transaction absente de SQLite avec Supabase indisponible -> fail-closed 503 (PME B intacte)
            r_missing = client.post(
                "/api/modifier-transaction",
                headers=hdr_a,
                json={"id": "tx-inexistant-999", "libelle": "Rien"},
            )
            assert r_missing.status_code == 503
            _assert_b_intact()

        print("ALL_P0_C2_TRANSACTIONS_AUTH_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        m.ONBOARDING_FILE = orig_onb
        if db_alt is not None and orig_alt_path is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_path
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
    run_p0_c2_tests()
