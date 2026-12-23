"""Tests Phase G2 : migration des flux média/KYC/onboarding vers pieces-privees (zéro upload preuves public)."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseG2Media_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseG2Media_Min32Chars_02!")

from fastapi.testclient import TestClient
from chat_grow import main as m
from chat_grow import whatsapp_features as wf
import chat_grow.database as cg_db
import database as plain_db


class TestPhaseG2PrivateMedia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770009601"
        cls.phone_b = "221770009602"
        cls.png_ok = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
            b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
        )

    def test_01_archive_media_private_url_uses_private_bucket_never_preuves(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g2_media_")
        tmp_db = os.path.join(tmp_dir, "g2.db")
        tmp_priv = os.path.join(tmp_dir, "private_pieces")
        try:
            def _tmp_conn():
                c = sqlite3.connect(tmp_db)
                c.row_factory = sqlite3.Row
                return c

            c = _tmp_conn()
            c.execute("CREATE TABLE IF NOT EXISTS entreprises (id TEXT PRIMARY KEY, telephone_whatsapp TEXT)")
            c.execute("INSERT INTO entreprises (id, telephone_whatsapp) VALUES (?, ?)", ("ent-g2-a", self.phone_a))
            c.commit()
            c.close()

            priv_bucket = MagicMock()
            priv_bucket.upload.return_value = {"path": "ok"}
            pub_bucket = MagicMock()

            fake_sp = MagicMock()
            def _from(name):
                if name == m._PIECES_BUCKET_NAME:
                    return priv_bucket
                if name == "preuves":
                    return pub_bucket
                raise AssertionError(f"Unexpected bucket {name}")
            fake_sp.storage.from_.side_effect = _from
            fake_sp.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(data=[])
            fake_sp.table.return_value.insert.return_value.execute.return_value = MagicMock(data=[{"id": "1"}])

            with patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", return_value=""):

                # Sans entreprise_id (flux onboarding précoce) : doit stocker en privé et être téléchargeable par PME A uniquement
                url_kyc = m._archive_media_private_url(
                    raw_bytes=self.png_ok,
                    filename="kyc_recto_test.png",
                    mime_type="image/png",
                    categorie="kyc",
                    telephone_whatsapp=self.phone_a,
                    type_piece="KYC_RECTO",
                    type_preuve="PHOTO_KYC",
                )
                self.assertTrue(url_kyc.startswith("/api/pieces/"), f"URL inattendue: {url_kyc}")
                self.assertTrue(url_kyc.endswith("/telecharger"))
                pub_bucket.upload.assert_not_called()
                pub_bucket.get_public_url.assert_not_called()
                priv_bucket.upload.assert_called_once()

                # Téléchargement protégé : PME A -> 200 (fallback local ou cloud), PME B -> 403, anonyme -> 401
                priv_bucket.download.return_value = self.png_ok
                self.assertEqual(self.client.get(url_kyc).status_code, 401)
                tok_b = m._sign_pme_session_token(self.phone_b)
                self.assertEqual(self.client.get(url_kyc, headers={"X-Growth-Token": tok_b}).status_code, 403)
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_ok = self.client.get(url_kyc, headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(r_ok.content, self.png_ok)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_02_whatsapp_url_resolver_preserves_private_piece_urls_and_no_preuves_uploads(self):
        fake_sp = MagicMock()
        u_priv = "/api/pieces/pc_abc12345/telecharger"
        self.assertEqual(wf._normaliser_url_piece(u_priv, sp=fake_sp), u_priv)
        fake_sp.storage.from_.assert_not_called()

        main_src = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "chat_grow", "main.py"), encoding="utf-8").read()
        self.assertNotIn('from_("preuves").upload', main_src)
        self.assertNotIn('from_("preuves").get_public_url', main_src)

    def test_03_supabase_outage_fallback_and_phone_to_entreprise_transition(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_g2c_")
        tmp_db = os.path.join(tmp_dir, "g2c.db")
        tmp_priv = os.path.join(tmp_dir, "private_pieces")
        try:
            def _tmp_conn():
                c = sqlite3.connect(tmp_db)
                c.row_factory = sqlite3.Row
                return c

            c = _tmp_conn()
            c.execute("CREATE TABLE IF NOT EXISTS entreprises (id TEXT PRIMARY KEY, telephone_whatsapp TEXT)")
            c.commit()
            c.close()

            broken_sp = MagicMock()
            broken_sp.storage.from_.side_effect = RuntimeError("Supabase down")
            broken_sp.table.side_effect = RuntimeError("Supabase DB down")

            with patch.object(m, "get_supabase", return_value=broken_sp), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", return_value=""):

                url_priv = m._archive_media_private_url(
                    raw_bytes=self.png_ok,
                    filename="kyc_outage.png",
                    mime_type="image/png",
                    categorie="kyc",
                    telephone_whatsapp=self.phone_a,
                    type_piece="KYC_SELFIE",
                    type_preuve="PHOTO_KYC",
                )
                self.assertTrue(url_priv.startswith("/api/pieces/"))

            # Simuler ensuite que la PME A obtient son UUID définitif `ent-perm-a`
            with patch.object(m, "get_supabase", return_value=None), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=lambda p: "ent-perm-a" if p == self.phone_a else "ent-perm-b"):

                tok_a = m._sign_pme_session_token(self.phone_a)
                tok_b = m._sign_pme_session_token(self.phone_b)
                self.assertEqual(self.client.get(url_priv, headers={"X-Growth-Token": tok_a}).status_code, 200)
                self.assertEqual(self.client.get(url_priv, headers={"X-Growth-Token": tok_b}).status_code, 403)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
