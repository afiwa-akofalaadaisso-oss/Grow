"""Tests isolés Lot P1-D-B : Sécurité, isolation, anti-rejeu et fail-closed de valider-paiement-visa."""
import base64
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P1DB_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P1DB_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P1DB_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from chat_grow import visa_manager as vm
from chat_grow import whatsapp_features as wf


def _expired_pme_token(phone: str) -> str:
    clean_p = m._normalize_pme_phone_digits(phone)
    exp = int(time.time()) - 120
    epoch = m._get_pme_pin_epoch(clean_p)
    msg = f"{clean_p}:{exp}:{epoch}".encode("utf-8")
    sig = hmac.new(m._get_pme_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{clean_p}:{exp}:{epoch}:{sig}".encode("utf-8")).decode("ascii")


def run_p1_d_b_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p1db_")
    tmp_db = os.path.join(tmpdir, "test_p1db.db")
    tmp_visa = os.path.join(tmpdir, "visa_p1db.json")

    orig_db = db.SQLITE_DB_PATH
    orig_visa = vm.DEMANDES_VISA_FILE
    db_alt = sys.modules.get("database")
    orig_alt_db = getattr(db_alt, "SQLITE_DB_PATH", None) if db_alt else None
    vm_alt = sys.modules.get("visa_manager")
    orig_alt_visa = getattr(vm_alt, "DEMANDES_VISA_FILE", None) if vm_alt else None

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

        vm.DEMANDES_VISA_FILE = tmp_visa
        if vm_alt is not None and vm_alt is not vm:
            vm_alt.DEMANDES_VISA_FILE = tmp_visa

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM entreprises")
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, date_inscription, updated_at)
                   VALUES ('ent-p1db-a', '221770001111', 'Alpha P1DB', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, date_inscription, updated_at)
                   VALUES ('ent-p1db-b', '221770002222', 'Beta Secret P1DB', '2026-12-01', '2026-12-01')"""
            )
            conn.commit()
        finally:
            conn.close()

        initial_visas = [
            {"id": "visa-a", "entreprise_id": "ent-p1db-a", "telephone": "221770001111", "nom_entreprise": "Alpha P1DB", "honoraires_fcfa": 25000, "statut": "EN_ATTENTE_PAIEMENT", "visa_reference": "VISA-A"},
            {"id": "visa-b", "entreprise_id": "ent-p1db-b", "telephone": "221770002222", "nom_entreprise": "Beta Secret P1DB", "honoraires_fcfa": 95000, "statut": "EN_ATTENTE_PAIEMENT", "visa_reference": "VISA-B"},
            {"id": "visa-a-approved", "entreprise_id": "ent-p1db-a", "telephone": "221770001111", "nom_entreprise": "Alpha P1DB", "honoraires_fcfa": 25000, "statut": "APPROUVE", "visa_reference": "VISA-A-OK", "date_paiement": "30/12/2026"},
            {"id": "visa-a-pending-cab", "entreprise_id": "ent-p1db-a", "telephone": "221770001111", "nom_entreprise": "Alpha P1DB", "honoraires_fcfa": 25000, "statut": "EN_ATTENTE", "visa_reference": None},
            {"id": "visa-orphan", "entreprise_id": "", "telephone": "", "nom_entreprise": "Orphan", "honoraires_fcfa": 25000, "statut": "EN_ATTENTE_PAIEMENT"},
        ]
        with open(tmp_visa, "w", encoding="utf-8") as f:
            json.dump(initial_visas, f, ensure_ascii=False, indent=2)

        fake_cab_reg = {
            "cab1@cab.sn": {"email": "cab1@cab.sn", "statut_validation": "valide", "pme_phones": ["221770001111"]},
        }
        mock_bilan = AsyncMock(return_value=True)
        mock_wa = AsyncMock(return_value=None)

        with ExitStack() as stack:
            stack.enter_context(patch.object(m, "get_supabase", return_value=None))
            stack.enter_context(patch.object(m, "get_supabase_client", return_value=None))
            stack.enter_context(patch.object(db, "get_supabase_client", return_value=None))
            stack.enter_context(patch.object(db, "_wake_sync_worker", return_value=None))
            stack.enter_context(patch.object(db, "charger_registre_comptables", return_value=fake_cab_reg))
            stack.enter_context(patch.object(wf, "generer_et_envoyer_bilan_pme", new=mock_bilan))
            stack.enter_context(patch.object(m, "send_whatsapp_message", new=mock_wa))
            if db_alt is not None and db_alt is not db:
                stack.enter_context(patch.object(db_alt, "get_supabase_client", return_value=None))
                stack.enter_context(patch.object(db_alt, "_wake_sync_worker", return_value=None))
                stack.enter_context(patch.object(db_alt, "charger_registre_comptables", return_value=fake_cab_reg))

            client = TestClient(m.app)
            hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_b = {"X-Growth-Token": m._sign_pme_session_token("221770002222")}
            hdr_bad = {"X-Growth-Token": "forged.token.p1db"}
            hdr_exp = {"X-Growth-Token": _expired_pme_token("221770001111")}
            hdr_cab = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab1@cab.sn", ["221770001111"])}
            hdr_cr = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # A. Authentification et propriété
            assert client.post("/api/pme/valider-paiement-visa", json={"demande_id": "visa-a"}).status_code == 401
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_bad, json={"demande_id": "visa-a"}).status_code == 403
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_exp, json={"demande_id": "visa-a"}).status_code == 403

            # PME A sur visa-b -> 403 sans fuite
            r_ab = client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-b"})
            assert r_ab.status_code == 403 and "Beta Secret P1DB" not in r_ab.text and "VISA-B" not in r_ab.text

            # PME A avec phone B falsifié -> 403
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-a", "phone": "221770002222"}).status_code == 403

            # Demande inexistante -> 404 ; demande sans propriétaire -> 403 ; demande_id vide -> 400
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-inexistant"}).status_code == 404
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-orphan"}).status_code == 403
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": ""}).status_code == 400

            # Cabinet hors périmètre -> 403
            r_cab_out = client.post("/api/pme/valider-paiement-visa", headers=hdr_cab, json={"demande_id": "visa-b"})
            assert r_cab_out.status_code == 403 and "Beta Secret P1DB" not in r_cab_out.text

            # B. Intégrité paiement fail-closed (sans preuve Wave serveur -> 503, jamais APPROUVE)
            for hdrs, did in (
                (hdr_a, "visa-a"),
                (hdr_b, "visa-b"),
                (hdr_cab, "visa-a"),
                (hdr_cr, "visa-a"),
            ):
                r_fc = client.post("/api/pme/valider-paiement-visa", headers=hdrs, json={"demande_id": did})
                assert r_fc.status_code == 503, f"Attendu 503 fail-closed pour {did}, obtenu {r_fc.status_code}"

            # C. Anti-rejeu & statuts métier incompatibles -> 409
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-a-approved"}).status_code == 409
            assert client.post("/api/pme/valider-paiement-visa", headers=hdr_a, json={"demande_id": "visa-a-pending-cab"}).status_code == 409

            # D. Zéro effet de bord et zéro appel WhatsApp / bilan
            assert mock_bilan.call_count == 0
            assert mock_wa.call_count == 0
            with open(tmp_visa, "r", encoding="utf-8") as f:
                after_visas = json.load(f)
            assert after_visas == initial_visas, "Le fichier des demandes visa ne doit pas être modifié!"

            # B2 & C2. Vérification directe de confirmer_paiement_visa : refus sans verified_payment=True et atomicité concurrente
            assert vm.confirmer_paiement_visa("visa-a") is None
            assert vm.confirmer_paiement_visa("visa-a", verified_payment=False) is None

            results = []
            lock_res = threading.Lock()
            barrier = threading.Barrier(4)

            def _worker():
                barrier.wait()
                out = vm.confirmer_paiement_visa("visa-a", verified_payment=True)
                with lock_res:
                    results.append(out is not None)

            threads = [threading.Thread(target=_worker) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            assert results.count(True) == 1 and results.count(False) == 3, f"Concurrence non atomique: {results}"

        print("ALL_P1_D_B_VISA_SECURITY_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        vm.DEMANDES_VISA_FILE = orig_visa
        if db_alt is not None and orig_alt_db is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_db
        if vm_alt is not None and orig_alt_visa is not None:
            vm_alt.DEMANDES_VISA_FILE = orig_alt_visa
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p1_d_b_tests()
