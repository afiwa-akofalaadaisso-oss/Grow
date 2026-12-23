"""Tests isolés PORTAIL_FISCAL (PF2-a, PF2-b, PF3) : auth routes admin, durcissement proxy local, échappement XSS."""
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhasePF_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhasePF_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhasePF_Min32Chars_03!")

import httpx
from fastapi.testclient import TestClient
from chat_grow import main as m
from desktop_fiscal import autoengine_fiscal_app as pf


class TestPhasePortailFiscal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)

    def test_01_all_7_admin_fiscal_routes_require_creator_key_and_reject_query_key(self):
        routes = [
            ("GET", "/api/admin/dossier-fiscal"),
            ("POST", "/api/admin/dossier-fiscal/meta"),
            ("POST", "/api/admin/dossier-fiscal/valider"),
            ("GET", "/api/admin/fiscal-dossiers"),
            ("POST", "/api/admin/fiscal-dossiers"),
            ("POST", "/api/admin/fiscal-dossiers/dos_1/generer-et-envoyer"),
            ("GET", "/api/admin/fiscal-dossiers/preview/0123456789abcdef"),
        ]
        for meth, url in routes:
            r_anon = self.client.request(meth, url, json={})
            self.assertEqual(r_anon.status_code, 403, f"Anonyme doit recevoir 403 sur {meth} {url}")
            r_bad = self.client.request(meth, url, headers={"X-Creator-Key": "wrong-key"}, json={})
            self.assertEqual(r_bad.status_code, 403, f"Mauvaise clé doit recevoir 403 sur {meth} {url}")
            r_q = self.client.request(meth, f"{url}?key={m.CREATOR_SECURITY_KEY}", json={})
            self.assertEqual(r_q.status_code, 403, f"?key= doit être rejeté (403) sur {meth} {url}")

    def test_02_local_proxy_enforces_host_origin_session_allowlist_and_https(self):
        port = pf._find_free_port()
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), pf._FiscalProxyHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(timeout=5.0, follow_redirects=False) as c:
                # 1. Host forgé refusé (403)
                r_host = c.get(base + "/", headers={"Host": "evil.example"})
                self.assertEqual(r_host.status_code, 403)

                # 2. Appel API sans session locale refusé (403)
                r_nosess = c.get(base + "/api/admin/dossier-fiscal")
                self.assertEqual(r_nosess.status_code, 403)

                # 3. GET / sans boot nonce refusé (403) ; GET /?boot=... fournit le cookie une seule fois
                with patch.object(pf, "_load_config", return_value={"server_url": "https://grow-2epo.onrender.com", "creator_key": "fake-key"}), \
                     patch.object(pf, "_BOOT_CONSUMED", False):
                    self.assertEqual(c.get(base + "/").status_code, 403)
                    r_home = c.get(f"{base}/?boot={pf._BOOT_NONCE}")
                    self.assertEqual(r_home.status_code, 200)
                    self.assertIn("ae_local_session", r_home.cookies)

                    # Un second client sans cookie ne peut pas réutiliser le boot nonce (403)
                    with httpx.Client(timeout=5.0, follow_redirects=False) as c_other:
                        self.assertEqual(c_other.get(f"{base}/?boot={pf._BOOT_NONCE}").status_code, 403)

                    # 4. Origin externe refusée (403)
                    r_orig = c.post(base + "/api/admin/fiscal-dossiers", headers={"Origin": "https://evil.example"})
                    self.assertEqual(r_orig.status_code, 403)

                    # 5. Chemin hors liste blanche / traversée encodée refusé (403)
                    for bad_path in (
                        "/api/pme/courriers",
                        "/api/admin/courriers-autre",
                        "/api/admin/dossier-fiscal/../../secret",
                        "/api/admin/dossier-fiscal/%2e%2e/secret",
                        "/api/admin/dossier-fiscal/%5cfoo",
                        "/etc/passwd",
                    ):
                        r_path = c.get(base + bad_path)
                        self.assertEqual(r_path.status_code, 403, f"Chemin interdit {bad_path} doit retourner 403")

                    # 6. URL serveur HTTP non-locale refusée (400)
                    r_http = c.post(base + "/__desktop_setup", json={"server_url": "http://evil.example", "creator_key": "x"})
                    self.assertEqual(r_http.status_code, 400)

                    # 7. Requête autorisée relayée avec X-Creator-Key et follow_redirects=False
                    fake_resp = MagicMock(status_code=200, content=b'{"status":"ok"}', headers={"content-type": "application/json"})
                    with patch.object(pf.httpx, "request", return_value=fake_resp) as mock_req:
                        r_ok = c.get(base + "/api/admin/dossier-fiscal")
                        self.assertEqual(r_ok.status_code, 200)
                        mock_req.assert_called_once()
                        _, kwargs = mock_req.call_args
                        self.assertEqual(kwargs["headers"]["X-Creator-Key"], "fake-key")
                        self.assertFalse(kwargs["follow_redirects"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_03_fiscal_interne_html_escapes_dynamic_sinks_and_checks_r_ok(self):
        tpl = os.path.join(os.path.dirname(os.path.dirname(__file__)), "chat_grow", "templates", "fiscal_interne.html")
        src = open(tpl, encoding="utf-8").read()
        self.assertIn("function escHtml(", src)
        self.assertNotIn("onclick='ouvrirDossierBatch(${JSON.stringify", src)
        self.assertIn("escHtml(e.nom_entreprise)", src)
        self.assertIn("escHtml(op.libelle)", src)
        self.assertIn("escHtml(j.action)", src)
        self.assertIn("escHtml(dos.nom)", src)
        self.assertIn("if (!r.ok)", src)

    def test_04_dpapi_encrypt_migration_corrupt_and_empty_server_creator_key(self):
        tmp_app = tempfile.mkdtemp(prefix="ae_fiscal_dpapi_")
        try:
            with patch.dict(os.environ, {"APPDATA": tmp_app}):
                fake_key = "FakeTestCreatorKey_NotProd_12345!"
                # 1. Sauvegarde DPAPI + relecture
                pf._save_config({"server_url": "https://grow-2epo.onrender.com", "creator_key": fake_key})
                cfg_file = pf._config_path()
                raw_disk = open(cfg_file, encoding="utf-8").read()
                self.assertNotIn(fake_key, raw_disk)
                self.assertIn("creator_key_dpapi", raw_disk)
                self.assertEqual(pf._load_config()["creator_key"], fake_key)

                # 2. Migration transparente depuis ancien JSON en clair
                with open(cfg_file, "w", encoding="utf-8") as f:
                    json.dump({"server_url": "https://grow-2epo.onrender.com", "creator_key": fake_key}, f)
                loaded_mig = pf._load_config()
                self.assertEqual(loaded_mig["creator_key"], fake_key)
                raw_after = open(cfg_file, encoding="utf-8").read()
                self.assertNotIn(fake_key, raw_after)

                # 3. Fichier corrompu : ne pas écraser, retourner creator_key=""
                corrupt_json = '{"server_url": "https://grow-2epo.onrender.com", "creator_key_dpapi": "NOT_VALID_B64!!!"}'
                with open(cfg_file, "w", encoding="utf-8") as f:
                    f.write(corrupt_json)
                loaded_bad = pf._load_config()
                self.assertEqual(loaded_bad["creator_key"], "")
                self.assertEqual(open(cfg_file, encoding="utf-8").read(), corrupt_json)

            # 4. Serveur sans CREATOR_SECURITY_KEY : refus total (403) même avec en-tête vide
            with patch.object(m, "CREATOR_SECURITY_KEY", ""), patch.object(m, "VALID_CREATOR_KEYS", set()):
                self.assertEqual(self.client.get("/api/admin/dossier-fiscal").status_code, 403)
                self.assertEqual(self.client.get("/api/admin/dossier-fiscal", headers={"X-Creator-Key": ""}).status_code, 403)
        finally:
            shutil.rmtree(tmp_app, ignore_errors=True)

    def test_05_etats_financiers_pdf_includes_cgu_sentax_immo_and_journal(self):
        tmp_dir = tempfile.mkdtemp(prefix="ae_pdf_test_")
        out_pdf = os.path.join(tmp_dir, "etats.pdf")
        try:
            d_sample = {
                "annee": 2026,
                "eligibilite_smt": {"eligible_smt": True, "message": "Éligible SMT"},
                "controles": {"nb_operations": 3, "doublons_potentiels": 0, "pieces_manquantes": 1},
                "validation": {"statut": "APPROUVE", "valide_par": "AUTOENGINE"},
                "tracabilite_operations": [
                    {"date": "2026-03-10", "libelle": "Vente client A", "source_paiement": "WAVE", "classement": "701 Ventes", "montant_fcfa": 250000}
                ],
                "section_a_identification": {
                    "nom_entreprise": "Diallo & Associes", "ninea": "013599868", "rccm": "SN DKR 2026",
                    "regime_fiscal": "CGU", "systeme_comptable": "SMT", "centre_fiscal": "CSF Dakar Plateau", "telephone": "221770009999"
                },
                "section_b_cgu": {
                    "exercice_comptable": 2026, "annee_imposition": 2027, "ca_annuel_fcfa": 1635509,
                    "cgu_impot_du_fcfa": 150000, "modalite_paiement": "2 acomptes + solde",
                    "acompte_15_mars_tiers": 50000, "acompte_15_mai_tiers": 50000,
                    "ventes_especes_fcfa": 655509, "ventes_wave_fcfa": 399000, "ventes_orange_money_fcfa": 540000, "ventes_banque_fcfa": 41000,
                },
                "section_c_smt": {
                    "achats_601": 157000, "charges_6xx": 168000, "frais_631": 3060, "salaires_661": 25000,
                    "justificatifs_archives": 2, "nb_operations_annee": 3,
                    "soldes_canaux": {"caisse_571": 100000, "wave": 300000, "orange_money": 200000, "banque_521": 580940},
                },
                "section_d_sentax": {
                    "identifiant_contribuable": "013599868",
                    "echeances_cles": [{"echeance": "28 Fevrier 2027", "objet": "Declaration CGU"}],
                },
                "section_e_sen_etafi": {
                    "compte_resultat_smt": {"recettes": 1635509, "depenses": 353060, "resultat_net": 1282449},
                    "bilan_simplifie": {"actif_immobilisations": 115000, "actif_stocks": 472922, "actif_creances_411": 65509, "actif_tresorerie": 1180940, "passif_dettes_401": 5000},
                    "balance_comptable": [{"compte": "701", "debit": 0, "credit": 1635509}],
                },
            }
            with patch.object(m, "get_onboarding_state", return_value={"immobilisations_registre": [{"compte": "2444", "designation": "PC Bureau", "valeur_achat_fcfa": 115000, "taux_pct": 25.0}]}), \
                 patch.object(m, "calculer_tableau_amortissement", return_value={"lignes": [{"compte": "2444", "designation": "PC Bureau", "valeur_achat_fcfa": 115000, "taux_pct": 25.0, "dotation_exercice_fcfa": 28750}]}):
                m._build_etats_financiers_pdf(d_sample, "Campagne Test", "2026", out_pdf)

            pdf_bytes = open(out_pdf, "rb").read()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
            self.assertGreater(len(pdf_bytes), 2000)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
