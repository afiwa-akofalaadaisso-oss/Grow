"""Tests d'isolation Phase D — Étape 1 : /api/archive-legale/export et /api/agence/export-xml."""
import os
import sys
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseD1_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseD1_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhaseD1_Min32Chars_03!")

from fastapi.testclient import TestClient
from chat_grow import main as m


class TestPhaseD1ExportsSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770008801"
        cls.phone_b = "221770008802"
        cls.ent_a = {
            "id": "aaaa1111-1111-4111-8111-111111111101",
            "telephone_whatsapp": cls.phone_a,
            "nom_entreprise": "SYNTH_D1_A",
        }
        cls.ent_b = {
            "id": "bbbb2222-2222-4222-8222-222222222202",
            "telephone_whatsapp": cls.phone_b,
            "nom_entreprise": "SYNTH_D1_B",
        }

    def _patches(self):
        fake_sp = MagicMock()
        fake_sp.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []

        def _res_ent(p):
            np = m._normalize_pme_phone_digits(p)
            if np == m._normalize_pme_phone_digits(self.phone_a):
                return self.ent_a["id"]
            if np == m._normalize_pme_phone_digits(self.phone_b):
                return self.ent_b["id"]
            return None

        return (
            patch.object(m, "get_all_entreprises_resilient", return_value=[self.ent_a, self.ent_b]),
            patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=_res_ent),
            patch.object(m, "_get_pme_pin_epoch", return_value="epochD1"),
            patch.object(m, "get_supabase", return_value=fake_sp),
            patch.object(m, "creer_archive_annuelle_zip", side_effect=lambda eid: (f"ZIP:{eid}".encode(), f"archive_{eid}.zip")),
            patch.object(m, "generer_xml_syscohada_cabinet", side_effect=lambda ent, txs, annee=2026: f"<xml id='{ent.get('id')}'/>"),
            patch("chat_grow.database.charger_registre_comptables", return_value={
                "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
            }),
        )

    def test_both_routes_matrix(self):
        p1, p2, p3, p4, p5, p6, p7 = self._patches()
        with p1, p2, p3, p4, p5, p6, p7:
            tok_a = m._sign_pme_session_token(self.phone_a)
            cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])
            eid_a, eid_b = self.ent_a["id"], self.ent_b["id"]

            for route in ("/api/archive-legale/export", "/api/agence/export-xml"):
                # 1. Anonyme -> 401
                r_anon = self.client.get(f"{route}?entreprise_id={eid_a}")
                self.assertEqual(r_anon.status_code, 401, route)

                # 2. PME A ses propres données (sans param / avec phone A / avec ent_a) -> 200
                for qs in ("", f"?phone={self.phone_a}", f"?entreprise_id={eid_a}"):
                    r_a = self.client.get(f"{route}{qs}", headers={"X-Growth-Token": tok_a})
                    self.assertEqual(r_a.status_code, 200, f"{route}{qs}")
                    self.assertIn(eid_a, r_a.text)
                    self.assertIn("no-store", r_a.headers.get("cache-control", ""))
                    self.assertEqual(r_a.headers.get("x-content-type-options"), "nosniff")

                # 3. PME A demandant données de PME B -> 403
                self.assertEqual(self.client.get(f"{route}?phone={self.phone_b}", headers={"X-Growth-Token": tok_a}).status_code, 403)
                self.assertEqual(self.client.get(f"{route}?entreprise_id={eid_b}", headers={"X-Growth-Token": tok_a}).status_code, 403)

                # 4. Cabinet autorisé pour PME A -> 200
                r_cab_ok = self.client.get(f"{route}?entreprise_id={eid_a}", headers={"X-Growth-Cabinet-Token": cab_a})
                self.assertEqual(r_cab_ok.status_code, 200, route)
                self.assertIn(eid_a, r_cab_ok.text)

                # 5. Cabinet non autorisé pour PME B -> 403
                self.assertEqual(self.client.get(f"{route}?entreprise_id={eid_b}", headers={"X-Growth-Cabinet-Token": cab_a}).status_code, 403)
                self.assertEqual(self.client.get(f"{route}?phone={self.phone_b}", headers={"X-Growth-Cabinet-Token": cab_a}).status_code, 403)

                # 6. Administrateur autorisé -> 200
                r_adm = self.client.get(f"{route}?entreprise_id={eid_b}", headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY})
                self.assertEqual(r_adm.status_code, 200, route)
                self.assertIn(eid_b, r_adm.text)

                # 7. Identifiant inexistant ou incohérent -> refus (403 PME/Cab, 404 Admin)
                self.assertEqual(self.client.get(f"{route}?entreprise_id=inexistant-id", headers={"X-Growth-Token": tok_a}).status_code, 403)
                self.assertEqual(self.client.get(f"{route}?entreprise_id=inexistant-id", headers={"X-Growth-Cabinet-Token": cab_a}).status_code, 403)
                self.assertEqual(self.client.get(f"{route}?entreprise_id={eid_a}&phone={self.phone_b}", headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY}).status_code, 404)

                # 8. Absence de paramètre d'entreprise pour Cabinet / Admin -> 400 (jamais all_ents[0])
                self.assertEqual(self.client.get(route, headers={"X-Growth-Cabinet-Token": cab_a}).status_code, 400)
                self.assertEqual(self.client.get(route, headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY}).status_code, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
