"""Tests isolés Lot P0-C.3 : Authentification et isolation multi-tenant des 3 endpoints sensibles."""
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
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0C3_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0C3_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0C3_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import archive_legale as al
from chat_grow import database as db
from chat_grow import main as m
from chat_grow import smart_classifier as sc


def _expired_pme_token(phone: str) -> str:
    clean_p = m._normalize_pme_phone_digits(phone)
    exp = int(time.time()) - 120
    epoch = m._get_pme_pin_epoch(clean_p)
    msg = f"{clean_p}:{exp}:{epoch}".encode("utf-8")
    sig = hmac.new(m._get_pme_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{clean_p}:{exp}:{epoch}:{sig}".encode("utf-8")).decode("ascii")


def run_p0_c3_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0c3_")
    tmp_db = os.path.join(tmpdir, "test_p0c3.db")
    tmp_mem = os.path.join(tmpdir, "memoire_p0c3.json")
    tmp_onb = os.path.join(tmpdir, "onb_p0c3.json")

    orig_db = db.SQLITE_DB_PATH
    orig_onb = m.ONBOARDING_FILE
    orig_mem = sc.MEMOIRE_FILE

    db_alt = sys.modules.get("database")
    orig_alt_db = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None
    sc_alt = sys.modules.get("smart_classifier")
    orig_alt_mem = getattr(sc_alt, "MEMOIRE_FILE", None) if sc_alt else None
    al_alt = sys.modules.get("archive_legale")

    try:
        db.SQLITE_DB_PATH = tmp_db
        db._WAL_INITIALIZED = False
        db.init_local_sqlite()
        if db_alt is not None and db_alt is not db:
            db_alt.SQLITE_DB_PATH = tmp_db
            db_alt._WAL_INITIALIZED = False
            db_alt.init_local_sqlite()

        m.ONBOARDING_FILE = tmp_onb
        sc.MEMOIRE_FILE = tmp_mem
        if sc_alt is not None and sc_alt is not sc:
            sc_alt.MEMOIRE_FILE = tmp_mem

        with open(tmp_mem, "w", encoding="utf-8") as f:
            json.dump({
                "ent-c3-a": {"fournisseur_alpha": {"compte_syscohada": "601", "intitule": "Alpha Supply"}},
                "ent-c3-b": {"fournisseur_beta_secret": {"compte_syscohada": "601", "intitule": "Beta Secret Supply"}},
                "c3144ff0-013e-498f-9fdb-a2127c95f68f": {"fournisseur_legacy": {"compte_syscohada": "601", "intitule": "Legacy Default"}},
            }, f)

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM entreprises")
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, ninea, date_inscription, updated_at)
                   VALUES ('ent-c3-a', '221770001111', 'Entreprise Alpha C3', 'NINEA-ALPHA-1', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, ninea, date_inscription, updated_at)
                   VALUES ('ent-c3-b', '221770002222', 'Entreprise Beta Secret C3', 'NINEA-BETA-999', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-c3-a', 'ent-c3-a', '2026-12-29', 'Vente Alpha C3', '701', 'ENTREE', 120000, 'WAVE', '2026-12-29', '2026-12-29')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-c3-b', 'ent-c3-b', '2026-12-29', 'Vente Beta C3', '701', 'ENTREE', 980000, 'WAVE', '2026-12-29', '2026-12-29')"""
            )
            conn.commit()
        finally:
            conn.close()

        def _assert_no_b_leak(resp):
            txt = json.dumps(resp.json(), ensure_ascii=False)
            for marker in ("ent-c3-b", "Entreprise Beta Secret C3", "NINEA-BETA-999", "980000", "fournisseur_beta_secret", "Beta Secret Supply", "fournisseur_legacy", "Legacy Default"):
                assert marker not in txt, f"Fuite détectée ({marker}) dans {txt}"

        with ExitStack() as stack:
            stack.enter_context(patch.object(m, "get_supabase", return_value=None))
            stack.enter_context(patch.object(m, "get_supabase_client", return_value=None))
            stack.enter_context(patch.object(db, "get_supabase_client", return_value=None))
            if db_alt is not None and db_alt is not db:
                stack.enter_context(patch.object(db_alt, "get_supabase_client", return_value=None))

            client = TestClient(m.app)
            hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_b = {"X-Growth-Token": m._sign_pme_session_token("221770002222")}
            hdr_bad = {"X-Growth-Token": "forged.invalid.token"}
            hdr_exp = {"X-Growth-Token": _expired_pme_token("221770001111")}
            hdr_ghost = {"X-Growth-Token": m._sign_pme_session_token("221779999999")}

            endpoints = (
                "/api/bankability-score",
                "/api/archive-legale/statut",
                "/api/memoire-fournisseurs",
            )

            # 1, 6, 7 : Anonyme (401), Token forgé (403), Session expirée (403)
            for ep in endpoints:
                for qs in ("", "?entreprise_id=ent-c3-b", "?phone=221770002222"):
                    r_anon = client.get(f"{ep}{qs}")
                    assert r_anon.status_code == 401, f"{ep}{qs} anon -> {r_anon.status_code}"
                    _assert_no_b_leak(r_anon)

                    r_bad = client.get(f"{ep}{qs}", headers=hdr_bad)
                    assert r_bad.status_code == 403, f"{ep}{qs} bad -> {r_bad.status_code}"
                    _assert_no_b_leak(r_bad)

                    r_exp = client.get(f"{ep}{qs}", headers=hdr_exp)
                    assert r_exp.status_code == 403, f"{ep}{qs} exp -> {r_exp.status_code}"
                    _assert_no_b_leak(r_exp)

            # 3, 4, 5 : PME A ciblant PME B (entreprise_id B, phone B, sous-chaîne phone B) -> 403
            for ep in endpoints:
                for qs in ("?entreprise_id=ent-c3-b", "?phone=221770002222", "?phone=2222", "?entreprise_id=ent-inexistant"):
                    r_cross = client.get(f"{ep}{qs}", headers=hdr_a)
                    assert r_cross.status_code == 403, f"{ep}{qs} pmeA -> {r_cross.status_code}"
                    _assert_no_b_leak(r_cross)

            # 8 & 9 : Entreprise inexistante pour un numéro authentifié sans entreprise en base (et Supabase indisponible) -> 404 fail-closed
            for ep in endpoints:
                r_ghost = client.get(ep, headers=hdr_ghost)
                assert r_ghost.status_code == 404, f"{ep} ghost -> {r_ghost.status_code}"
                _assert_no_b_leak(r_ghost)

            # 2, 10, 11 : PME A sur ses propres données (avec et sans paramètres) -> 200 strictement scopé à A
            for qs in ("", "?entreprise_id=ent-c3-a", "?phone=221770001111"):
                r_bk = client.get(f"/api/bankability-score{qs}", headers=hdr_a)
                assert r_bk.status_code == 200
                assert r_bk.json().get("total_recettes_fcfa") == 120000
                _assert_no_b_leak(r_bk)

                r_ar = client.get(f"/api/archive-legale/statut{qs}", headers=hdr_a)
                assert r_ar.status_code == 200
                assert r_ar.json().get("entreprise") == "Entreprise Alpha C3"
                assert r_ar.json().get("ninea") == "NINEA-ALPHA-1"
                _assert_no_b_leak(r_ar)

                r_mf = client.get(f"/api/memoire-fournisseurs{qs}", headers=hdr_a)
                assert r_mf.status_code == 200
                assert r_mf.json().get("entreprise_id") == "ent-c3-a"
                assert "fournisseur_alpha" in (r_mf.json().get("fournisseurs") or {})
                _assert_no_b_leak(r_mf)

            # Vérification symétrique PME B sur ses propres données
            r_mf_b = client.get("/api/memoire-fournisseurs", headers=hdr_b)
            assert r_mf_b.status_code == 200
            assert r_mf_b.json().get("entreprise_id") == "ent-c3-b"
            assert "fournisseur_beta_secret" in (r_mf_b.json().get("fournisseurs") or {})
            assert "fournisseur_alpha" not in (r_mf_b.json().get("fournisseurs") or {})

            # 12 : Appels internes légitimes à obtenir_statut_coffre_fort + suppression du fallback all_ents[0]
            st_a = al.obtenir_statut_coffre_fort("ent-c3-a")
            assert st_a.get("entreprise") == "Entreprise Alpha C3" and st_a.get("total_pieces") == 1
            st_none = al.obtenir_statut_coffre_fort(None)
            assert st_none.get("entreprise") is None and st_none.get("conformite_10ans") is False
            if al_alt is not None and al_alt is not al:
                assert al_alt.obtenir_statut_coffre_fort("")["conformite_10ans"] is False

            # 13 : Usage interne du classificateur et du dashboard sur PME A
            assert sc.get_memoire_fournisseurs("ent-c3-a").get("fournisseur_alpha", {}).get("compte_syscohada") == "601"
            r_dash = client.get("/api/dashboard-data", headers=hdr_a)
            assert r_dash.status_code == 200
            assert r_dash.json().get("entreprise", {}).get("id") == "ent-c3-a"

        print("ALL_P0_C3_SENSITIVE_DATA_AUTH_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        m.ONBOARDING_FILE = orig_onb
        sc.MEMOIRE_FILE = orig_mem
        if db_alt is not None and orig_alt_db is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_db
        if sc_alt is not None and orig_alt_mem is not None:
            sc_alt.MEMOIRE_FILE = orig_alt_mem
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p0_c3_tests()
