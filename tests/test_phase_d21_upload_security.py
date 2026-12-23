"""Tests de sécurité Phase D2.1 : /api/upload-justificatif et /api/depenses/justificatif."""
import base64
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseD21_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseD21_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhaseD21_Min32Chars_03!")

from fastapi.testclient import TestClient
from chat_grow import main as m


class TestPhaseD21UploadSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770007701"
        cls.phone_b = "221770007702"
        cls.pdf_ok = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
        cls.png_ok = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

    def _cleanup_created_urls(self, urls):
        for u in urls:
            if u and u.startswith("/static/uploads/preuves/"):
                fp = os.path.join(m.STATIC_DIR, "uploads", "preuves", os.path.basename(u))
                if os.path.isfile(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

    def _patches(self):
        fake_sp = MagicMock()
        fake_sp.storage.from_.return_value.upload.return_value = {"path": "ok"}
        return (
            patch.object(m, "get_supabase_client", return_value=fake_sp),
            patch.object(m, "get_supabase", return_value=fake_sp),
            patch.object(m, "_get_pme_pin_epoch", return_value="epochD21"),
            patch.object(m, "_analyser_justificatif_depense_vision", return_value={"alerts": []}),
            patch.object(m, "get_entreprise_by_phone_resilient", return_value={"id": "ent-d21-a"}),
            patch.object(m, "get_transactions_resilient", return_value=[]),
            patch.object(m, "update_onboarding_state", return_value=None),
            patch("chat_grow.database.charger_registre_comptables", return_value={
                "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
            }),
        )

    def test_upload_routes_auth_and_validation(self):
        created_urls = []
        p1, p2, p3, p4, p5, p6, p7, p8 = self._patches()
        try:
            with p1, p2, p3, p4, p5, p6, p7, p8:
                tok_a = m._sign_pme_session_token(self.phone_a)
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])

                for route in ("/api/upload-justificatif", "/api/depenses/justificatif"):
                    # 1. Anonyme -> 401
                    r_anon = self.client.post(route, data={"phone": self.phone_a}, files={"file": ("j.pdf", self.pdf_ok, "application/pdf")})
                    self.assertEqual(r_anon.status_code, 401, route)

                    # 2. PME A sur son propre justificatif -> 200
                    r_ok = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "libelle": "Achat"},
                        files={"file": ("justif.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_ok.status_code, 200, f"{route}: {r_ok.text}")
                    created_urls.append(r_ok.json().get("url"))

                    # 3. PME A avec téléphone de PME B -> 403
                    r_cross = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_b},
                        files={"file": ("justif.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_cross.status_code, 403, route)

                    # 4. Cabinet autorisé -> 200
                    r_cab_ok = self.client.post(
                        route,
                        headers={"X-Growth-Cabinet-Token": cab_a},
                        data={"phone": self.phone_a},
                        files={"file": ("img.png", self.png_ok, "image/png")},
                    )
                    self.assertEqual(r_cab_ok.status_code, 200, route)
                    created_urls.append(r_cab_ok.json().get("url"))

                    # 5. Cabinet hors périmètre -> 403
                    r_cab_bad = self.client.post(
                        route,
                        headers={"X-Growth-Cabinet-Token": cab_a},
                        data={"phone": self.phone_b},
                        files={"file": ("img.png", self.png_ok, "image/png")},
                    )
                    self.assertEqual(r_cab_bad.status_code, 403, route)

                    # 6. Administrateur autorisé -> 200
                    r_adm = self.client.post(
                        route,
                        headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY},
                        data={"phone": self.phone_a},
                        files={"file": ("adm.png", self.png_ok, "image/png")},
                    )
                    self.assertEqual(r_adm.status_code, 200, route)
                    created_urls.append(r_adm.json().get("url"))

                    # 7. Fichier > 10 Mo -> 400
                    big = b"%PDF-1.4\n" + (b"A" * (10 * 1024 * 1024 + 5))
                    r_big = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a},
                        files={"file": ("big.pdf", big, "application/pdf")},
                    )
                    self.assertEqual(r_big.status_code, 400, route)

                    # 8. Extension et MIME incohérents -> 400
                    r_mime = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a},
                        files={"file": ("j.pdf", self.pdf_ok, "image/png")},
                    )
                    self.assertEqual(r_mime.status_code, 400, route)

                    # 9. Faux PDF ou fausse image -> 400
                    r_fake_pdf = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a},
                        files={"file": ("fake.pdf", b"<script>alert(1)</script>", "application/pdf")},
                    )
                    self.assertEqual(r_fake_pdf.status_code, 400, route)

                    r_fake_png = self.client.post(
                        route,
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a},
                        files={"file": ("fake.png", b"NOT_A_PNG", "image/png")},
                    )
                    self.assertEqual(r_fake_png.status_code, 400, route)
        finally:
            self._cleanup_created_urls(created_urls)

    def test_json_base64_and_url_modes(self):
        created_urls = []
        p1, p2, p3, p4, p5, p6, p7, p8 = self._patches()
        try:
            with p1, p2, p3, p4, p5, p6, p7, p8:
                tok_a = m._sign_pme_session_token(self.phone_a)

                # 1. JSON base64 PDF valide -> 200
                b64_pdf = base64.b64encode(self.pdf_ok).decode("ascii")
                r_b64_ok = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    json={"phone": self.phone_a, "filename": "j.pdf", "base64": f"data:application/pdf;base64,{b64_pdf}", "mime_type": "application/pdf"},
                )
                self.assertEqual(r_b64_ok.status_code, 200, r_b64_ok.text)
                created_urls.append(r_b64_ok.json().get("url"))

                # 2. Base64 invalide -> 400
                r_b64_bad = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    json={"phone": self.phone_a, "filename": "j.pdf", "base64": "%%%NOT_BASE64%%%"},
                )
                self.assertEqual(r_b64_bad.status_code, 400)

                # 3. URL anonyme -> 401
                r_url_anon = self.client.post(
                    "/api/upload-justificatif",
                    json={"url": "https://example.com/ok.pdf", "filename": "ok.pdf"},
                )
                self.assertEqual(r_url_anon.status_code, 401)

                # 4. URL invalide avec session -> 400
                for bad_u in ("javascript:alert(1)", "file:///etc/passwd", "http://insecure.local/a.pdf"):
                    r_url_bad = self.client.post(
                        "/api/upload-justificatif",
                        headers={"X-Growth-Token": tok_a},
                        json={"phone": self.phone_a, "url": bad_u, "filename": "x.pdf"},
                    )
                    self.assertEqual(r_url_bad.status_code, 400, bad_u)
        finally:
            self._cleanup_created_urls(created_urls)

    def test_sqlite_tx_isolation_pme_a_cannot_modify_pme_b(self):
        import sqlite3
        tmp_dir = tempfile.mkdtemp(prefix="growth_d21_sqlite_")
        tmp_db = os.path.join(tmp_dir, "test_d21.db")
        created_urls = []

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        try:
            conn = _tmp_conn()
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transactions_locales (
                    id TEXT PRIMARY KEY,
                    entreprise_id TEXT,
                    libelle TEXT,
                    justificatif_url TEXT,
                    statut_validation TEXT
                )
                """
            )
            conn.execute(
                "INSERT INTO transactions_locales (id, entreprise_id, libelle, justificatif_url, statut_validation) VALUES (?, ?, ?, ?, ?)",
                ("tx_a_1", "ent-d21-a", "Achat A", "", "EN_ATTENTE"),
            )
            conn.execute(
                "INSERT INTO transactions_locales (id, entreprise_id, libelle, justificatif_url, statut_validation) VALUES (?, ?, ?, ?, ?)",
                ("tx_b_1", "ent-d21-b", "Achat B", "", "EN_ATTENTE"),
            )
            conn.commit()
            conn.close()

            import database as _db_plain
            p1, p2, p3, p4, p5, p6, p7, p8 = self._patches()
            with p1, p2, p3, p4, p5, p6, p7, p8, patch.object(_db_plain, "get_sqlite_conn", side_effect=_tmp_conn), patch("chat_grow.database.get_sqlite_conn", side_effect=_tmp_conn):
                tok_a = m._sign_pme_session_token(self.phone_a)

                # PME A cible tx_b_1 (appartenant à PME B) -> tx_b_1 ne doit PAS être modifiée
                r_attack = self.client.post(
                    "/api/depenses/justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "tx_id": "tx_b_1", "libelle": "Achat autre"},
                    files={"file": ("j.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_attack.status_code, 200)
                created_urls.append(r_attack.json().get("url"))

                conn_chk = _tmp_conn()
                row_b = conn_chk.execute(
                    "SELECT justificatif_url, statut_validation FROM transactions_locales WHERE id = 'tx_b_1'"
                ).fetchone()
                conn_chk.close()
                self.assertEqual(row_b[0], "")
                self.assertEqual(row_b[1], "EN_ATTENTE")

                # PME A cible tx_a_1 (sa propre transaction) -> mise à jour autorisée
                r_legit = self.client.post(
                    "/api/depenses/justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "tx_id": "tx_a_1", "libelle": "Achat A"},
                    files={"file": ("j2.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_legit.status_code, 200)
                url_a = r_legit.json().get("url")
                created_urls.append(url_a)

                conn_chk2 = _tmp_conn()
                row_a = conn_chk2.execute(
                    "SELECT justificatif_url, statut_validation FROM transactions_locales WHERE id = 'tx_a_1'"
                ).fetchone()
                conn_chk2.close()
                self.assertEqual(row_a[0], url_a)
                self.assertEqual(row_a[1], "VALIDE_PME")
        finally:
            self._cleanup_created_urls(created_urls)
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
