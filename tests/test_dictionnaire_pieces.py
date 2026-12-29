import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from chat_grow.dictionnaire_pieces import (
    DICTIONNAIRE_PIECES_JUSTIFICATIVES,
    generer_et_archiver_piece_vente_auto,
    lister_dictionnaire_pieces,
    resoudre_piece_dictionnaire,
)


class TestDictionnairePieces(unittest.TestCase):
    def test_dictionnaire_couverture_complete(self):
        cats = {e["categorie"] for e in DICTIONNAIRE_PIECES_JUSTIFICATIVES}
        for req in ("VENTES", "CHARGES", "TIERS", "PATRIMOINE", "STOCKS", "PAIE", "TRESORERIE_PERSO"):
            self.assertIn(req, cats)

    def test_filtrage_et_resolution(self):
        ventes = lister_dictionnaire_pieces(categorie="VENTES")
        self.assertGreaterEqual(len(ventes), 3)
        q_res = lister_dictionnaire_pieces(query="immobilisation")
        self.assertTrue(any(e["code"] == "IMMOBILISATION_2XX" for e in q_res))

        self.assertEqual(resoudre_piece_dictionnaire("701", "ENTREE", "ESPECES")["code"], "VENTE_ENCAISSEE_70X")
        self.assertEqual(resoudre_piece_dictionnaire("411", "ENTREE", "WAVE")["code"], "ENCAISSEMENT_CREANCE_411")
        self.assertEqual(resoudre_piece_dictionnaire("4191", "ENTREE", "ORANGE_MONEY")["code"], "AVANCE_CLIENT_4191")
        self.assertEqual(resoudre_piece_dictionnaire("601", "SORTIE", "ESPECES")["code"], "ACHAT_ESPECES_60X")
        self.assertEqual(resoudre_piece_dictionnaire("244", "SORTIE", "BANQUE")["code"], "IMMOBILISATION_2XX")
        self.assertEqual(resoudre_piece_dictionnaire("585", "SORTIE", "WAVE")["code"], "VIREMENT_INTERNE_585")
        self.assertEqual(resoudre_piece_dictionnaire("104", "SORTIE", "ESPECES")["code"], "PRELEVEMENT_EXPLOITANT_104")

    def test_auto_archive_vente_pdf(self):
        captured = {}

        def _fake_archive(**kwargs):
            captured.update(kwargs)
            return {
                "piece_id": "pc_test12345678",
                "url_fichier": "/api/pieces/pc_test12345678/telecharger",
                "file_sha256": kwargs.get("expected_sha256") or "abc",
            }

        res = generer_et_archiver_piece_vente_auto(
            clean_phone="221770000000",
            entreprise_id="ent_demo_01",
            ob_state={"nom_entreprise": "Boutique Teranga"},
            libelle="Vente 2 sacs de riz (Wave)",
            montant_fcfa=35000,
            source_paiement="WAVE",
            compte_syscohada="701",
            date_operation="2026-12-29",
            client_nom="Moussa Diop",
            transaction_id="tx_123",
            archive_fn=_fake_archive,
        )
        self.assertEqual(res["annee"], "2026")
        self.assertEqual(res["url_fichier"], "/api/pieces/pc_test12345678/telecharger")
        self.assertEqual(captured["categorie"], "ventes_factures")
        self.assertEqual(captured["annee"], "2026")
        self.assertEqual(captured["mime_type"], "application/pdf")
        self.assertTrue(captured["raw_bytes"].lstrip().startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
