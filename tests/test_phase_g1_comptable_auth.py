"""Tests Phase G1 (P0) : sécurisation routes /api/comptable/*, auth cabinet, CSRF, check_creator_access et mode strict."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseG1Auth_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseG1Auth_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhaseG1Auth_Min32Chars_03!")

from fastapi.testclient import TestClient
from chat_grow import main as m
import chat_grow.database as cg_db
import database as plain_db


class TestPhaseG1ComptableAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770009501"
        cls.phone_b = "221770009502"
        cls.cab_email = "cab.g1@example.sn"
        cls.cab_nom = "Cabinet G1 Audit"

    def _build_registry(self):
        return {
            self.cab_email: {
                "id": "cbt_g1_001",
                "nom_complet": "Expert G1",
                "nom_cabinet": self.cab_nom,
                "numero_ordre": "ONECCA-G1",
                "email": self.cab_email,
                "telephone": "221770009500",
                "statut_validation": "valide",
                "pme_phones": [self.phone_a],
            }
        }

    def test_01_unauthenticated_and_pme_token_rejected_on_all_protected_comptable_routes(self):
        pme_tok = m._sign_pme_session_token(self.phone_a)
        pme_headers = {"X-Growth-Token": pme_tok}

        get_routes = [
            "/api/comptable/dernier-scelle",
            "/api/comptable/email-bienvenue-preview",
            "/api/comptable/pmes",
            f"/api/comptable/auditer-dossier?telephone={self.phone_a}",
            "/api/comptable/demandes-visa",
            "/api/comptable/messagerie",
        ]
        post_routes = [
            ("/api/comptable/ajouter-pme", {"nom_entreprise": "PME Test"}),
            ("/api/comptable/certifier-ecritures", {"nom_pme": "PME A", "telephone": self.phone_a}),
            ("/api/comptable/treso-arbitrage", {"telephone": self.phone_a, "action": "CLOTURER_585"}),
            ("/api/comptable/immo-arbitrage", {"telephone": self.phone_a, "action": "SET_SEUIL", "seuil_fcfa": 50000}),
            ("/api/comptable/certifier-exercices", {"telephone": self.phone_a, "annees": [2025]}),
            ("/api/comptable/arbitrer-identite", {"telephone": self.phone_a, "decision": "CERTIFIER"}),
            ("/api/comptable/messagerie/envoyer", {"pme_phone": self.phone_a, "corps": "Test"}),
            ("/api/comptable/messagerie/action", {"id": "msg_1", "lu": True}),
            ("/api/comptable/approuver-visa", {"demande_id": "dem_1"}),
        ]

        with patch.object(cg_db, "charger_registre_comptables", return_value=self._build_registry()), \
             patch.object(plain_db, "charger_registre_comptables", return_value=self._build_registry()):
            for url in get_routes:
                r_anon = self.client.get(url)
                self.assertEqual(r_anon.status_code, 401, f"GET anonyme doit retourner 401 sur {url}, reçu {r_anon.status_code}")
                r_pme = self.client.get(url, headers=pme_headers)
                self.assertEqual(r_pme.status_code, 401, f"GET PME doit retourner 401 sur {url}, reçu {r_pme.status_code}")

            for url, body in post_routes:
                r_anon = self.client.post(url, json=body)
                self.assertEqual(r_anon.status_code, 401, f"POST anonyme doit retourner 401 sur {url}, reçu {r_anon.status_code}")
                r_pme = self.client.post(url, json=body, headers=pme_headers)
                self.assertEqual(r_pme.status_code, 401, f"POST PME doit retourner 401 sur {url}, reçu {r_pme.status_code}")

            # Cookie non signé forgé sans growth_partner_auth doit aussi être refusé (401)
            r_forged = self.client.get("/api/comptable/pmes", cookies={"growth_cabinet_nom": self.cab_nom})
            self.assertEqual(r_forged.status_code, 401)

    def test_02_cross_cabinet_scope_and_csrf_enforced(self):
        cab_tok = m._sign_cabinet_session_token(self.cab_email, [self.phone_a])
        cab_cookies = {"growth_partner_auth": cab_tok}
        same_origin = {"Origin": "http://testserver"}
        evil_origin = {"Origin": "https://evil.example"}

        fake_msgs = [
            {"id": "msg_a", "pme_phone": self.phone_a, "dossier": "inbox", "lu": False, "objet": "A"},
            {"id": "msg_b", "pme_phone": self.phone_b, "dossier": "inbox", "lu": False, "objet": "B"},
        ]
        fake_demandes = [
            {"id": "dem_a", "telephone": self.phone_a, "cabinet_nom": self.cab_nom, "nom_entreprise": "PME A", "statut": "EN_ATTENTE"},
            {"id": "dem_b", "telephone": self.phone_b, "cabinet_nom": self.cab_nom, "nom_entreprise": "PME B", "statut": "EN_ATTENTE"},
        ]

        with patch.object(cg_db, "charger_registre_comptables", return_value=self._build_registry()), \
             patch.object(plain_db, "charger_registre_comptables", return_value=self._build_registry()), \
             patch("chat_grow.messagerie_cabinet.lister_messages_cabinet", return_value=fake_msgs), \
             patch("chat_grow.visa_manager.load_demandes_visa", return_value=fake_demandes), \
             patch("chat_grow.visa_manager.obtenir_demandes_en_attente", return_value=fake_demandes):

            # 1. CSRF refusé (403) sur TOUTES les routes POST avec cookie sans Origin valide
            for url, body in [
                ("/api/comptable/ajouter-pme", {"nom_entreprise": "PME CSRF"}),
                ("/api/comptable/certifier-ecritures", {"nom_pme": "PME A", "telephone": self.phone_a}),
                ("/api/comptable/treso-arbitrage", {"telephone": self.phone_a, "action": "CLOTURER_585"}),
                ("/api/comptable/immo-arbitrage", {"telephone": self.phone_a, "action": "SET_SEUIL", "seuil_fcfa": 50000}),
                ("/api/comptable/certifier-exercices", {"telephone": self.phone_a, "annees": [2025]}),
                ("/api/comptable/arbitrer-identite", {"telephone": self.phone_a, "decision": "CERTIFIER"}),
                ("/api/comptable/messagerie/envoyer", {"pme_phone": self.phone_a, "corps": "CSRF"}),
                ("/api/comptable/messagerie/action", {"id": "msg_a", "lu": True}),
                ("/api/comptable/approuver-visa", {"demande_id": "dem_a"}),
            ]:
                r_csrf = self.client.post(url, json=body, cookies=cab_cookies, headers=evil_origin)
                self.assertEqual(r_csrf.status_code, 403, f"CSRF doit retourner 403 sur {url}, reçu {r_csrf.status_code}")

            # 2. Hors périmètre PME B -> 403 sur GET et POST
            self.assertEqual(
                self.client.get(f"/api/comptable/auditer-dossier?telephone={self.phone_b}", cookies=cab_cookies).status_code,
                403,
            )
            for url, body in [
                ("/api/comptable/certifier-ecritures", {"nom_pme": "PME B", "telephone": self.phone_b}),
                ("/api/comptable/treso-arbitrage", {"telephone": self.phone_b, "action": "CLOTURER_585"}),
                ("/api/comptable/immo-arbitrage", {"telephone": self.phone_b, "action": "SET_SEUIL", "seuil_fcfa": 50000}),
                ("/api/comptable/certifier-exercices", {"telephone": self.phone_b, "annees": [2025]}),
                ("/api/comptable/arbitrer-identite", {"telephone": self.phone_b, "decision": "CERTIFIER"}),
                ("/api/comptable/messagerie/envoyer", {"pme_phone": self.phone_b, "corps": "Fuite"}),
                ("/api/comptable/messagerie/action", {"id": "msg_b", "lu": True}),
                ("/api/comptable/approuver-visa", {"demande_id": "dem_b"}),
            ]:
                r_oob = self.client.post(url, json=body, cookies=cab_cookies, headers=same_origin)
                self.assertEqual(r_oob.status_code, 403, f"Hors périmètre doit retourner 403 sur {url}, reçu {r_oob.status_code}")

            # 3. Filtrage strict messagerie et demandes-visa (PME B invisible)
            r_msg = self.client.get("/api/comptable/messagerie", cookies=cab_cookies)
            self.assertEqual(r_msg.status_code, 200)
            self.assertEqual([x["id"] for x in r_msg.json()["messages"]], ["msg_a"])

            r_vis = self.client.get("/api/comptable/demandes-visa", cookies=cab_cookies)
            self.assertEqual(r_vis.status_code, 200)
            self.assertEqual([x["id"] for x in r_vis.json()["demandes"]], ["dem_a"])

            # 4. Dans le périmètre PME A + Origin valide -> 200
            r_ok = self.client.post(
                "/api/comptable/certifier-ecritures",
                json={"nom_pme": "PME A", "telephone": self.phone_a},
                cookies=cab_cookies,
                headers=same_origin,
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json().get("signataire"), self.cab_nom)

    def test_03_inscription_no_overwrite_and_connexion_no_backdoor(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g1_db_")
        tmp_db = os.path.join(tmp_dir, "g1.db")
        try:
            def _tmp_conn():
                c = sqlite3.connect(tmp_db)
                c.row_factory = sqlite3.Row
                return c

            c = _tmp_conn()
            c.execute("""
                CREATE TABLE IF NOT EXISTS comptables_growth (
                    id TEXT PRIMARY KEY,
                    nom_complet TEXT,
                    nom_cabinet TEXT,
                    numero_ordre TEXT,
                    email TEXT UNIQUE,
                    telephone TEXT,
                    mot_de_passe_hash TEXT,
                    statut_validation TEXT,
                    date_inscription TEXT,
                    dernier_acces TEXT
                )
            """)
            c.commit()
            c.close()

            real_hash = cg_db.hasher_mot_de_passe("VraiSecretRobust#2026")
            from tests.test_phase_g4_comptables_persistence import _FakeSupabase
            fake_sp = _FakeSupabase()
            fake_sp.rows.append({
                "id": "cbt_diallo",
                "nom_complet": "Mamadou Diallo",
                "nom_cabinet": "Cabinet Diallo",
                "numero_ordre": "ONECCA-01",
                "email": "contact@cabinet-diallo.sn",
                "telephone": "221770000001",
                "telephone_normalise": "221770000001",
                "mot_de_passe_hash": real_hash,
                "statut_validation": "valide",
                "pme_phones": [],
            })

            with patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(cg_db, "get_supabase_client", return_value=fake_sp), \
                 patch.object(plain_db, "get_supabase_client", return_value=fake_sp):
                # 1. Inscription ne peut pas écraser un email déjà enregistré dans Supabase
                res_ins = cg_db.inscrire_comptable(
                    "Attacker", "Fake Cab", "000", "contact@cabinet-diallo.sn", "221770000999", "AttackerPwd#2026!"
                )
                self.assertEqual(res_ins.get("status"), "error")
                self.assertEqual(len(fake_sp.rows), 1)

                # 2. Connexion refuse les anciens mots de passe faibles ("1234", "password", etc.)
                for bad_pwd in ("1234", "password", "grow2026", "Grow@Dakar2026!"):
                    res_bad = cg_db.authentifier_comptable("contact@cabinet-diallo.sn", bad_pwd)
                    self.assertEqual(res_bad.get("status"), "error", f"Le mot de passe faible {bad_pwd!r} doit être refusé")

                # 3. Le vrai mot de passe est accepté
                res_ok = cg_db.authentifier_comptable("contact@cabinet-diallo.sn", "VraiSecretRobust#2026")
                self.assertEqual(res_ok.get("status"), "success")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_04_creator_access_rejects_query_key_and_strict_token_auth(self):
        # 1. ?key= dans URL refusé (403 sur /api/admin/courriers, 401 sur /api/comptable/email-bienvenue-preview), X-Creator-Key accepté (200)
        r_query = self.client.get(f"/api/admin/courriers?key={m.CREATOR_SECURITY_KEY}")
        self.assertEqual(r_query.status_code, 403)

        r_prev_q = self.client.get(f"/api/comptable/email-bienvenue-preview?key={m.CREATOR_SECURITY_KEY}")
        self.assertEqual(r_prev_q.status_code, 401)

        r_hdr = self.client.get("/api/comptable/email-bienvenue-preview", headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY})
        self.assertEqual(r_hdr.status_code, 200)

        # 2. GROWTH_STRICT_TOKEN_AUTH=1 refuse secrets courts ou identiques
        with patch.dict(os.environ, {
            "GROWTH_STRICT_TOKEN_AUTH": "1",
            "GROWTH_SESSION_SECRET": "short",
            "GROWTH_CABINET_SECRET": "TestCabinetSecret_PhaseG1Auth_Min32Chars_02!",
        }):
            with self.assertRaises(RuntimeError):
                m._validate_strict_session_secrets()

        same_sec = "IdenticalSecret_PhaseG1Auth_Min32Chars_99!"
        with patch.dict(os.environ, {
            "GROWTH_STRICT_TOKEN_AUTH": "1",
            "GROWTH_SESSION_SECRET": same_sec,
            "GROWTH_CABINET_SECRET": same_sec,
        }):
            with self.assertRaises(RuntimeError):
                m._validate_strict_session_secrets()


if __name__ == "__main__":
    unittest.main(verbosity=2)
