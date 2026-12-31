"""Tests isolés Lot P1-C.2-B : Authentification Créateur et validation de POST /api/autoengine/lead/statut."""
import json
import os
import shutil
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P1C2B_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P1C2B_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P1C2B_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


def run_p1_c2_b_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p1c2b_")
    tmp_leads = os.path.join(tmpdir, "autoengine_leads.json")
    tmp_onb = os.path.join(tmpdir, "onboarding_states.json")
    tmp_cabs = os.path.join(tmpdir, "comptables_registry.json")

    orig_leads = m.AUTOENGINE_LEADS_FILE
    orig_onb_s = m.ONBOARDING_STATES_FILE
    orig_cabs = m.COMPTABLES_REGISTRY_FILE

    try:
        init_leads = [{"id": "LEAD-001", "nom": "Client Test", "statut": "Nouveau"}]
        init_onb = {"221770001111": {"nom_entreprise": "Alpha", "statut_cockpit": "Nouveau"}}
        init_cabs = {"cab1@cab.sn": {"id": "CAB-0001", "nom_cabinet": "Cab 1", "statut": "Actif"}}

        with open(tmp_leads, "w", encoding="utf-8") as f:
            json.dump(init_leads, f)
        with open(tmp_onb, "w", encoding="utf-8") as f:
            json.dump(init_onb, f)
        with open(tmp_cabs, "w", encoding="utf-8") as f:
            json.dump(init_cabs, f)

        m.AUTOENGINE_LEADS_FILE = tmp_leads
        m.ONBOARDING_STATES_FILE = tmp_onb
        m.COMPTABLES_REGISTRY_FILE = tmp_cabs

        fake_cab_reg = {"cab1@cab.sn": {"email": "cab1@cab.sn", "statut_validation": "valide", "pme_phones": ["221770001111"]}}
        db_alt = sys.modules.get("database")
        with ExitStack() as stack:
            stack.enter_context(patch.object(db, "charger_registre_comptables", return_value=fake_cab_reg))
            if db_alt is not None and db_alt is not db:
                stack.enter_context(patch.object(db_alt, "charger_registre_comptables", return_value=fake_cab_reg))

            client = TestClient(m.app)
            hdr_pme = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_cab = {"X-Growth-Cabinet-Token": m._sign_cabinet_session_token("cab1@cab.sn", ["221770001111"])}
            hdr_bad_cr = {"X-Creator-Key": "forged-creator-key"}
            hdr_cr = {"X-Creator-Key": os.environ["CREATOR_SECURITY_KEY"]}

            # 1. Refus 403 : anonyme, PME, Cabinet, clé Créateur forgée, cookie invalide, cookie CSRF cross-origin
            forbidden_headers = [
                None,
                hdr_pme,
                hdr_cab,
                hdr_bad_cr,
                {"Cookie": "growth_creator_auth=invalid-cookie"},
                {"Cookie": f"growth_creator_auth={os.environ['CREATOR_SECURITY_KEY']}", "Origin": "https://evil.example"},
            ]
            for h in forbidden_headers:
                for lid in ("LEAD-001", "PME-001111", "CAB-0001"):
                    r = client.post("/api/autoengine/lead/statut", headers=h, json={"lead_id": lid, "statut": "Pirate"})
                    assert r.status_code == 403, f"Attendu 403 pour {lid} / {h}, obtenu {r.status_code}"

            # 2. Entrées invalides (Créateur valide) -> 400 sans modification
            bad_payloads = [
                {},
                {"lead_id": "", "statut": "Qualifié"},
                {"lead_id": "LEAD-001", "statut": ""},
                {"lead_id": 123, "statut": "Qualifié"},
                {"lead_id": "LEAD-001", "statut": "x" * 41},
                {"lead_id": "PME-11", "statut": "Qualifié"},
                {"lead_id": "PME-abcdef", "statut": "Qualifié"},
            ]
            for bp in bad_payloads:
                r_bad = client.post("/api/autoengine/lead/statut", headers=hdr_cr, json=bp)
                assert r_bad.status_code == 400, f"Attendu 400 pour {bp}, obtenu {r_bad.status_code}"

            # Vérifier zéro modification sur les 3 fichiers JSON après tous les refus
            assert json.load(open(tmp_leads, "r", encoding="utf-8")) == init_leads
            assert json.load(open(tmp_onb, "r", encoding="utf-8")) == init_onb
            assert json.load(open(tmp_cabs, "r", encoding="utf-8")) == init_cabs

            # 3. Créateur valide (X-Creator-Key et cookie + Origin comme cockpit_createur.html) -> 200
            r1 = client.post("/api/autoengine/lead/statut", headers=hdr_cr, json={"lead_id": "LEAD-001", "statut": "Qualifié"})
            assert r1.status_code == 200 and r1.json().get("status") == "ok"
            assert json.load(open(tmp_leads, "r", encoding="utf-8"))[0]["statut"] == "Qualifié"

            r2 = client.post(
                "/api/autoengine/lead/statut",
                headers={"Cookie": f"growth_creator_auth={os.environ['CREATOR_SECURITY_KEY']}", "Origin": "http://testserver"},
                json={"lead_id": "PME-001111", "statut": "Actif"},
            )
            assert r2.status_code == 200 and r2.json().get("status") == "ok"
            assert json.load(open(tmp_onb, "r", encoding="utf-8"))["221770001111"]["statut_cockpit"] == "Actif"

            r3 = client.post("/api/autoengine/lead/statut", headers=hdr_cr, json={"lead_id": "CAB-0001", "statut": "Suspendu"})
            assert r3.status_code == 200 and r3.json().get("status") == "ok"
            assert json.load(open(tmp_cabs, "r", encoding="utf-8"))["cab1@cab.sn"]["statut"] == "Suspendu"

        print("ALL_P1_C2_B_AUTOENGINE_LEAD_STATUT_AUTH_TESTS_PASSED=100%")
    finally:
        m.AUTOENGINE_LEADS_FILE = orig_leads
        m.ONBOARDING_STATES_FILE = orig_onb_s
        m.COMPTABLES_REGISTRY_FILE = orig_cabs
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p1_c2_b_tests()
