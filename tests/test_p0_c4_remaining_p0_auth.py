"""Tests isolés Lot P0-C.4 : Authentification et isolation multi-tenant des 5 groupes P0."""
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
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P0C4_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P0C4_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P0C4_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m
from chat_grow import visa_manager as vm


class _FakeSpResult:
    def __init__(self, data):
        self.data = data


class _FakeSpTable:
    def __init__(self, name, state):
        self.name = name
        self.state = state
        self._op = None
        self._payload = None
        self._filters = {}

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def execute(self):
        if self.name == "entreprises" and self._op == "update":
            eid = str(self._filters.get("id") or "")
            self.state["ent_updates"].append((eid, dict(self._payload)))
            if eid in self.state["entreprises"]:
                self.state["entreprises"][eid].update(self._payload)
                return _FakeSpResult([self.state["entreprises"][eid]])
        return _FakeSpResult([])


class _FakeSupabase:
    def __init__(self, state):
        self.state = state

    def table(self, name):
        return _FakeSpTable(name, self.state)


def _expired_pme_token(phone: str) -> str:
    clean_p = m._normalize_pme_phone_digits(phone)
    exp = int(time.time()) - 120
    epoch = m._get_pme_pin_epoch(clean_p)
    msg = f"{clean_p}:{exp}:{epoch}".encode("utf-8")
    sig = hmac.new(m._get_pme_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{clean_p}:{exp}:{epoch}:{sig}".encode("utf-8")).decode("ascii")


def _expired_cabinet_token(email: str, phones: list) -> str:
    exp = int(time.time()) - 120
    scope = ",".join(phones)
    msg = f"cab:{email}:{exp}:{scope}".encode("utf-8")
    sig = hmac.new(m._get_cabinet_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"cab:{email}:{exp}:{scope}:{sig}".encode("utf-8")).decode("ascii")


def run_p0_c4_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p0c4_")
    tmp_db = os.path.join(tmpdir, "test_p0c4.db")
    tmp_onb = os.path.join(tmpdir, "onb_p0c4.json")
    tmp_visa = os.path.join(tmpdir, "visa_p0c4.json")

    orig_db = db.SQLITE_DB_PATH
    orig_onb = m.ONBOARDING_FILE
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

        m.ONBOARDING_FILE = tmp_onb
        vm.DEMANDES_VISA_FILE = tmp_visa
        if vm_alt is not None and vm_alt is not vm:
            vm_alt.DEMANDES_VISA_FILE = tmp_visa

        with open(tmp_onb, "w", encoding="utf-8") as f:
            json.dump({
                "221770001111": {"app_relais_actif": True, "app_relais_last_ping": "2026-12-30T10:00:00Z", "app_version": "1.2.0", "app_device_model": "Pixel-A"},
                "221770002222": {"app_relais_actif": True, "app_relais_last_ping": "2026-12-30T11:00:00Z", "app_version": "9.9.9", "app_device_model": "Secret-B"},
            }, f)

        with open(tmp_visa, "w", encoding="utf-8") as f:
            json.dump([
                {"id": "visa-a", "entreprise_id": "ent-c4-a", "telephone": "221770001111", "nom_entreprise": "Alpha SARL", "honoraires_fcfa": 25000, "statut": "EN_ATTENTE_PAIEMENT"},
                {"id": "visa-b", "entreprise_id": "ent-c4-b", "telephone": "221770002222", "nom_entreprise": "Beta Secret SARL", "honoraires_fcfa": 95000, "statut": "EN_ATTENTE_PAIEMENT"},
                {"id": "visa-no-phone", "entreprise_id": "ent-c4-a", "telephone": "", "nom_entreprise": "Sans Tel SARL", "honoraires_fcfa": 15000, "statut": "EN_ATTENTE_PAIEMENT"},
            ], f)

        conn = sqlite3.connect(tmp_db, timeout=15.0)
        try:
            conn.execute("DELETE FROM depenses_createur_growth")
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM entreprises")
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, date_inscription, updated_at)
                   VALUES ('ent-c4-a', '221770001111', 'Alpha C4', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO entreprises (id, telephone_whatsapp, nom_entreprise, date_inscription, updated_at)
                   VALUES ('ent-c4-b', '221770002222', 'Beta Secret C4', '2026-12-01', '2026-12-01')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-c4-a', 'ent-c4-a', '2026-12-29', 'Vente Alpha', '701', 'ENTREE', 50000, 'WAVE', '2026-12-29', '2026-12-29')"""
            )
            conn.execute(
                """INSERT INTO transactions (id, entreprise_id, date_operation, libelle, compte_syscohada, type_flux, montant_fcfa, source_paiement, created_at, updated_at)
                   VALUES ('tx-c4-b', 'ent-c4-b', '2026-12-29', 'Vente Beta', '701', 'ENTREE', 777000, 'WAVE', '2026-12-29', '2026-12-29')"""
            )
            conn.commit()
        finally:
            conn.close()

        sp_state = {
            "entreprises": {
                "ent-c4-a": {"id": "ent-c4-a", "heure_rappel_quotidien": "20:00:00"},
                "ent-c4-b": {"id": "ent-c4-b", "heure_rappel_quotidien": "20:00:00"},
            },
            "ent_updates": [],
        }
        fake_sp = _FakeSupabase(sp_state)

        fake_cab_reg = {
            "cab1@cab.sn": {"email": "cab1@cab.sn", "statut_validation": "valide", "pme_phones": ["221770001111"]},
        }

        with ExitStack() as stack:
            stack.enter_context(patch.object(m, "get_supabase", return_value=fake_sp))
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
            hdr_bad = {"X-Growth-Token": "forged.token.c4"}
            hdr_exp = {"X-Growth-Token": _expired_pme_token("221770001111")}
            hdr_creator = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # --- P0-1 : /api/createur/depenses & /api/createur/enregistrer-depense ---
            assert client.get("/api/createur/depenses").status_code == 403
            assert client.get("/api/createur/depenses", headers=hdr_a).status_code == 403
            assert client.post("/api/createur/enregistrer-depense", json={"motif": "Hack", "montant_fcfa": 5000}).status_code == 403
            assert client.post("/api/createur/enregistrer-depense", headers=hdr_a, json={"motif": "Hack PME", "montant_fcfa": 5000}).status_code == 403
            # Aucune écriture après refus
            c_chk = sqlite3.connect(tmp_db)
            assert c_chk.execute("SELECT COUNT(*) FROM depenses_createur_growth").fetchone()[0] == 0
            c_chk.close()
            # Créateur autorisé
            r_cr_post = client.post("/api/createur/enregistrer-depense", headers=hdr_creator, json={"motif": "Serveur Render", "montant_fcfa": 15000})
            assert r_cr_post.status_code == 200 and r_cr_post.json().get("status") == "success"
            r_cr_get = client.get("/api/createur/depenses", headers=hdr_creator)
            assert r_cr_get.status_code == 200 and "Serveur Render" in json.dumps(r_cr_get.json())

            # --- P0-2 : POST /api/declencher-rituel-soir ---
            assert client.post("/api/declencher-rituel-soir", json={}).status_code == 401
            assert client.post("/api/declencher-rituel-soir", headers=hdr_bad, json={}).status_code == 403
            assert client.post("/api/declencher-rituel-soir", headers=hdr_exp, json={}).status_code == 403
            assert client.post("/api/declencher-rituel-soir", headers=hdr_a, json={"phone": "221770002222"}).status_code == 403
            assert client.post("/api/declencher-rituel-soir", headers=hdr_a, json={"entreprise_id": "ent-c4-b"}).status_code == 403
            r_rit_a = client.post("/api/declencher-rituel-soir", headers=hdr_a, json={})
            assert r_rit_a.status_code == 200
            assert r_rit_a.json().get("entreprise") == "Alpha C4"
            assert "777000" not in json.dumps(r_rit_a.json())

            # --- P0-3 : POST /api/update-heure-rappel ---
            assert client.post("/api/update-heure-rappel", json={"entreprise_id": "ent-c4-b", "heure": "21:30"}).status_code == 401
            assert client.post("/api/update-heure-rappel", headers=hdr_bad, json={"entreprise_id": "ent-c4-b", "heure": "21:30"}).status_code == 403
            assert client.post("/api/update-heure-rappel", headers=hdr_a, json={"entreprise_id": "ent-c4-b", "heure": "21:30"}).status_code == 403
            assert client.post("/api/update-heure-rappel", headers=hdr_a, json={"phone": "221770002222", "heure": "21:30"}).status_code == 403
            assert sp_state["entreprises"]["ent-c4-b"]["heure_rappel_quotidien"] == "20:00:00"
            r_hr_a = client.post("/api/update-heure-rappel", headers=hdr_a, json={"heure": "21:15"})
            assert r_hr_a.status_code == 200 and r_hr_a.json().get("success") is True
            assert sp_state["entreprises"]["ent-c4-a"]["heure_rappel_quotidien"] == "21:15:00"
            assert sp_state["entreprises"]["ent-c4-b"]["heure_rappel_quotidien"] == "20:00:00"

            # Validation stricte HH:MM (valides vs invalides) + zéro écriture sur rejet
            updates_before_val = len(sp_state["ent_updates"])
            for valid_h in ("00:00", "08:30", "12:45", "23:59"):
                r_vh = client.post("/api/update-heure-rappel", headers=hdr_a, json={"heure": valid_h})
                assert r_vh.status_code == 200 and r_vh.json().get("success") is True and r_vh.json().get("heure") == valid_h
                assert sp_state["entreprises"]["ent-c4-a"]["heure_rappel_quotidien"] == f"{valid_h}:00"
            assert len(sp_state["ent_updates"]) == updates_before_val + 4

            updates_before_inv = len(sp_state["ent_updates"])
            invalid_payloads = [
                {"heure": "24:00"}, {"heure": "25:30"}, {"heure": "12:60"}, {"heure": "99:99"},
                {"heure": "8:30"}, {"heure": "08:3"}, {"heure": "08:30:00"}, {"heure": "abc"},
                {"heure": ""}, {}, {"heure": " 08:30"}, {"heure": "08:30 "}, {"heure": "08:30\n"},
            ]
            for inv_p in invalid_payloads:
                r_ih = client.post("/api/update-heure-rappel", headers=hdr_a, json=inv_p)
                assert r_ih.status_code in (400, 422), f"Attendu 400/422 pour {inv_p}, obtenu {r_ih.status_code}"
            assert len(sp_state["ent_updates"]) == updates_before_inv
            assert sp_state["entreprises"]["ent-c4-a"]["heure_rappel_quotidien"] == "23:59:00"

            # Mode get_supabase=None (session PME valide, aucune écriture, pas de succès mensonger)
            with patch.object(m, "get_supabase", return_value=None):
                r_nosp = client.post("/api/update-heure-rappel", headers=hdr_a, json={"heure": "09:00"})
                assert r_nosp.status_code == 200 and r_nosp.json().get("success") is False
                assert "Supabase" in str(r_nosp.json().get("error") or "")
            assert len(sp_state["ent_updates"]) == updates_before_inv

            # --- P0-4 : GET /api/demande-visa/{demande_id} ---
            assert client.get("/api/demande-visa/visa-b").status_code == 401
            assert client.get("/api/demande-visa/visa-b", headers=hdr_bad).status_code == 403
            assert client.get("/api/demande-visa/visa-b", headers=hdr_exp).status_code == 403
            assert client.get("/api/demande-visa/visa-b", headers=hdr_a).status_code == 403
            assert client.get("/api/demande-visa/visa-inexistant", headers=hdr_a).status_code == 404
            r_visa_a = client.get("/api/demande-visa/visa-a", headers=hdr_a)
            assert r_visa_a.status_code == 200 and r_visa_a.json().get("demande", {}).get("nom_entreprise") == "Alpha SARL"
            r_visa_cr = client.get("/api/demande-visa/visa-b", headers=hdr_creator)
            assert r_visa_cr.status_code == 200 and r_visa_cr.json().get("demande", {}).get("nom_entreprise") == "Beta Secret SARL"

            # Profil Cabinet sur /api/demande-visa/{demande_id} (A..F)
            hdr_cab_ok = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab1@cab.sn", ["221770001111"])}
            hdr_cab_bad = {"X-Growth-Cabinet-Token": "cab:forged.token"}
            hdr_cab_exp = {"X-Growth-Cabinet-Token": _expired_cabinet_token("cab1@cab.sn", ["221770001111"])}
            # A. Cabinet autorisé -> 200
            r_cab_a = client.get("/api/demande-visa/visa-a", headers=hdr_cab_ok)
            assert r_cab_a.status_code == 200 and r_cab_a.json().get("demande", {}).get("nom_entreprise") == "Alpha SARL"
            # B & F. Cabinet hors périmètre -> 403
            r_cab_b = client.get("/api/demande-visa/visa-b", headers=hdr_cab_ok)
            assert r_cab_b.status_code == 403 and "Beta Secret SARL" not in r_cab_b.text
            # C. Demande sans téléphone -> 403
            r_cab_np = client.get("/api/demande-visa/visa-no-phone", headers=hdr_cab_ok)
            assert r_cab_np.status_code == 403 and "Sans Tel SARL" not in r_cab_np.text
            # D & E. Cabinet non authentifié / forgé / expiré -> refus 401 sans fuite
            for cab_h in (None, hdr_cab_bad, hdr_cab_exp):
                r_cab_ref = client.get("/api/demande-visa/visa-a", headers=cab_h)
                assert r_cab_ref.status_code in (401, 403) and "Alpha SARL" not in r_cab_ref.text

            # --- P0-5 : GET /api/app/status ---
            assert client.get("/api/app/status?phone=221770002222").status_code == 401
            assert client.get("/api/app/status?phone=221770002222", headers=hdr_bad).status_code == 403
            assert client.get("/api/app/status?phone=221770002222", headers=hdr_exp).status_code == 403
            assert client.get("/api/app/status?phone=221770002222", headers=hdr_a).status_code == 403
            r_app_a = client.get("/api/app/status", headers=hdr_a)
            assert r_app_a.status_code == 200
            assert r_app_a.json().get("phone") == "221770001111"
            assert r_app_a.json().get("device_model") == "Pixel-A"
            assert "Secret-B" not in json.dumps(r_app_a.json())

        print("ALL_P0_C4_REMAINING_P0_AUTH_TESTS_PASSED=100%")
    finally:
        db.SQLITE_DB_PATH = orig_db
        m.ONBOARDING_FILE = orig_onb
        vm.DEMANDES_VISA_FILE = orig_visa
        if db_alt is not None and orig_alt_db is not None:
            db_alt.SQLITE_DB_PATH = orig_alt_db
        if vm_alt is not None and orig_alt_visa is not None:
            vm_alt.DEMANDES_VISA_FILE = orig_alt_visa
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p0_c4_tests()
