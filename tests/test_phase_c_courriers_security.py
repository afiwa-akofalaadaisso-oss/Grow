"""Tests de sécurité Phase C : stockage privé des courriers, validation binaire, anti-IDOR et blocage /static."""
import os
import shutil
import sys
import hashlib
import tempfile
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseC_Min32Chars_Alpha01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseC_Min32Chars_Beta02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhaseC_Min32Chars_03!")

from fastapi.testclient import TestClient
from chat_grow import database as db
from chat_grow import main as m


class _FakeBucket:
    def __init__(self, store: dict, fail_upload: bool = False):
        self.store = store
        self.fail_upload = fail_upload

    def upload(self, path: str, file: bytes, file_options=None):
        if self.fail_upload:
            raise RuntimeError("Simulated Supabase Storage outage")
        self.store[path] = bytes(file)
        return {"path": path}

    def download(self, path: str, options=None, query_params=None):
        if path not in self.store:
            raise FileNotFoundError(path)
        return self.store[path]

    def get_public_url(self, *args, **kwargs):
        raise AssertionError("get_public_url() ne doit JAMAIS être appelé pour courriers-prives")


class _FakeTableQuery:
    def __init__(self, rows: list):
        self._rows = rows
        self._filters = {}

    def select(self, *args, **kwargs):
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def order(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def upsert(self, data):
        items = data if isinstance(data, list) else [data]
        for item in items:
            self._rows[:] = [r for r in self._rows if r.get("id") != item.get("id")]
            self._rows.append(dict(item))
        return self

    def execute(self):
        out = [
            r for r in self._rows
            if all(r.get(k) == v for k, v in self._filters.items())
        ]
        res = MagicMock()
        res.data = out
        res.count = len(out)
        return res


class _FakeSupabase:
    def __init__(self, fail_upload: bool = False):
        self.bucket_store = {}
        self.tables = {"courriers_fiscaux_pme": []}
        self._bucket = _FakeBucket(self.bucket_store, fail_upload=fail_upload)

        class _Storage:
            def __init__(self, b):
                self._b = b
            def from_(self, name):
                assert name == "courriers-prives"
                return self._b

        self.storage = _Storage(self._bucket)

    def table(self, name: str):
        return _FakeTableQuery(self.tables.setdefault(name, []))


class TestPhaseCCourriersSecurity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.mkdtemp(prefix="growth_phase_c_")
        cls.tmp_db = os.path.join(cls.tmpdir, "test_phase_c.db")
        cls.tmp_onb = os.path.join(cls.tmpdir, "onboarding_states_phase_c.json")
        cls.tmp_priv_courriers = os.path.join(cls.tmpdir, "private_storage", "courriers")
        cls.tmp_priv_previews = os.path.join(cls.tmpdir, "private_storage", "previews")
        cls.tmp_legacy_courriers = os.path.join(cls.tmpdir, "static", "documents", "courriers")

        cls._orig_db_path = db.SQLITE_DB_PATH
        cls._db_alt = sys.modules.get("database")
        cls._orig_alt_db_path = getattr(cls._db_alt, "SQLITE_DB_PATH", None) if cls._db_alt else None
        cls._orig_onb_file = m.ONBOARDING_FILE
        cls._orig_onb_states = m.ONBOARDING_STATES_FILE
        cls._orig_priv_courriers = m._COURRIER_PRIVATE_DIR
        cls._orig_priv_previews = m._COURRIER_PREVIEW_DIR
        cls._orig_base_dir = m.BASE_DIR
        cls._wake_patchers = []

        try:
            os.makedirs(cls.tmp_priv_courriers, exist_ok=True)
            os.makedirs(cls.tmp_priv_previews, exist_ok=True)
            os.makedirs(cls.tmp_legacy_courriers, exist_ok=True)
            for idx in (1, 2):
                with open(os.path.join(cls.tmp_legacy_courriers, f"legacy_courrier_{idx}.pdf"), "wb") as f_leg:
                    f_leg.write(f"%PDF-1.4\n% Legacy {idx}\n%%EOF\n".encode("ascii"))

            db.stop_sync_worker(wait_seconds=0.2)
            if cls._db_alt is not None and cls._db_alt is not db:
                cls._db_alt.stop_sync_worker(wait_seconds=0.2)

            p_wake = patch.object(db, "_wake_sync_worker", return_value=None)
            p_wake.start()
            cls._wake_patchers.append(p_wake)
            if cls._db_alt is not None and cls._db_alt is not db:
                p_wake_alt = patch.object(cls._db_alt, "_wake_sync_worker", return_value=None)
                p_wake_alt.start()
                cls._wake_patchers.append(p_wake_alt)

            db.SQLITE_DB_PATH = cls.tmp_db
            db._WAL_INITIALIZED = False
            db.init_local_sqlite()
            if cls._db_alt is not None and cls._db_alt is not db:
                cls._db_alt.SQLITE_DB_PATH = cls.tmp_db
                cls._db_alt._WAL_INITIALIZED = False
                cls._db_alt.init_local_sqlite()

            m.ONBOARDING_FILE = cls.tmp_onb
            m.ONBOARDING_STATES_FILE = cls.tmp_onb
            m._COURRIER_PRIVATE_DIR = cls.tmp_priv_courriers
            m._COURRIER_PREVIEW_DIR = cls.tmp_priv_previews
            m.BASE_DIR = cls.tmpdir

            cls.client = TestClient(m.app)
            cls.phone_a = "221770001101"
            cls.phone_b = "221770002202"
            cls.ent_a = "11111111-1111-4111-8111-111111111101"
            cls.ent_b = "22222222-2222-4222-8222-222222222202"
        except Exception:
            cls._restore_and_cleanup()
            raise

    @classmethod
    def _restore_and_cleanup(cls):
        for p in reversed(getattr(cls, "_wake_patchers", [])):
            try:
                p.stop()
            except Exception:
                pass
        cls._wake_patchers = []
        db.stop_sync_worker(wait_seconds=0.2)
        if getattr(cls, "_db_alt", None) is not None and cls._db_alt is not db:
            cls._db_alt.stop_sync_worker(wait_seconds=0.2)
        db.SQLITE_DB_PATH = cls._orig_db_path
        if getattr(cls, "_db_alt", None) is not None and cls._orig_alt_db_path is not None:
            cls._db_alt.SQLITE_DB_PATH = cls._orig_alt_db_path
        m.ONBOARDING_FILE = cls._orig_onb_file
        m.ONBOARDING_STATES_FILE = cls._orig_onb_states
        m._COURRIER_PRIVATE_DIR = cls._orig_priv_courriers
        m._COURRIER_PREVIEW_DIR = cls._orig_priv_previews
        m.BASE_DIR = cls._orig_base_dir
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._restore_and_cleanup()

    def _cleanup_sqlite_ids(self, ids):
        if not ids:
            return
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        try:
            for cid in ids:
                conn.execute("DELETE FROM courriers_fiscaux_pme WHERE id = ?", (cid,))
            conn.commit()
        finally:
            conn.close()

    def _ent_resolver(self, clean_p: str):
        if m._normalize_pme_phone_digits(clean_p) == m._normalize_pme_phone_digits(self.phone_a):
            return self.ent_a
        if m._normalize_pme_phone_digits(clean_p) == m._normalize_pme_phone_digits(self.phone_b):
            return self.ent_b
        return None

    def test_01_valid_pdf_upload_and_isolation_and_cabinet_and_admin(self):
        fake_sp = _FakeSupabase()
        created_ids = []
        pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
        try:
            with patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._ent_resolver), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochA"):
                tok_a = m._sign_pme_session_token(self.phone_a)
                tok_b = m._sign_pme_session_token(self.phone_b)

                # 1. Upload PDF valide par PME A
                r_up = self.client.post(
                    "/api/pme/courriers/envoyer",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "titre": "Quittance CGU", "message": "Test"},
                    files={"file": ("quittance.pdf", pdf_bytes, "application/pdf")},
                )
                self.assertEqual(r_up.status_code, 200, r_up.text)
                body = r_up.json()
                self.assertTrue(body["cloud_synced"])
                cid = body["id"]
                created_ids.append(cid)
                self.assertEqual(body["file_url"], f"/api/pme/courriers/{cid}/telecharger")
                self.assertEqual(len(fake_sp.bucket_store), 1)
                stored_path = next(iter(fake_sp.bucket_store.keys()))
                self.assertTrue(stored_path.startswith(f"{self.ent_a}/{cid}/"))

                # 2. Accès anonyme refusé
                r_anon = self.client.get(f"/api/pme/courriers/{cid}/telecharger")
                self.assertEqual(r_anon.status_code, 401)
                r_anon_adm = self.client.get(f"/api/admin/courriers/{cid}/telecharger")
                self.assertEqual(r_anon_adm.status_code, 403)

                # 3. PME A autorisée
                r_a = self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_a.status_code, 200)
                self.assertEqual(r_a.content, pdf_bytes)
                self.assertIn("no-store", r_a.headers.get("cache-control", ""))

                # 4. PME B bloquée (anti-IDOR)
                r_b = self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_b})
                self.assertEqual(r_b.status_code, 403)

                # 5. Cabinet autorisé uniquement dans son périmètre
                with patch("chat_grow.database.charger_registre_comptables", return_value={
                    "cab@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
                    "cab_other@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_b]},
                }):
                    cab_ok = m._sign_cabinet_session_token("cab@test.sn", [self.phone_a])
                    cab_out = m._sign_cabinet_session_token("cab_other@test.sn", [self.phone_b])

                    r_cab_ok = self.client.get(
                        f"/api/pme/courriers/{cid}/telecharger",
                        cookies={"growth_partner_auth": cab_ok},
                    )
                    self.assertEqual(r_cab_ok.status_code, 200)
                    self.assertEqual(r_cab_ok.content, pdf_bytes)

                    r_cab_out = self.client.get(
                        f"/api/pme/courriers/{cid}/telecharger",
                        cookies={"growth_partner_auth": cab_out},
                    )
                    self.assertEqual(r_cab_out.status_code, 403)

                # 6. Administrateur autorisé avec X-Creator-Key valide, refusé si invalide
                r_adm_ok = self.client.get(
                    f"/api/admin/courriers/{cid}/telecharger",
                    headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY},
                )
                self.assertEqual(r_adm_ok.status_code, 200)
                self.assertEqual(r_adm_ok.content, pdf_bytes)

                r_adm_bad = self.client.get(
                    f"/api/admin/courriers/{cid}/telecharger",
                    headers={"X-Creator-Key": "wrong_key"},
                )
                self.assertEqual(r_adm_bad.status_code, 403)

                # 7. Absence de route DELETE PME
                r_del = self.client.delete(f"/api/pme/courriers/{cid}", headers={"X-Growth-Token": tok_a})
                self.assertIn(r_del.status_code, (404, 405))
        finally:
            self._cleanup_sqlite_ids(created_ids)

    def test_02_reject_malicious_fake_pdf_and_oversized_file(self):
        fake_sp = _FakeSupabase()
        with patch.object(m, "get_supabase", return_value=fake_sp), \
             patch.object(m, "_get_pme_pin_epoch", return_value="epochA"):
            tok_a = m._sign_pme_session_token(self.phone_a)

            # Script renommé en .pdf
            r_fake = self.client.post(
                "/api/pme/courriers/envoyer",
                headers={"X-Growth-Token": tok_a},
                data={"phone": self.phone_a, "titre": "Faux PDF"},
                files={"file": ("malware.pdf", b"#!/bin/bash\nrm -rf /\n", "application/pdf")},
            )
            self.assertEqual(r_fake.status_code, 400)

            # Fichier > 10 Mo
            big = b"%PDF-1.4\n" + (b"A" * (10 * 1024 * 1024 + 10))
            r_big = self.client.post(
                "/api/pme/courriers/envoyer",
                headers={"X-Growth-Token": tok_a},
                data={"phone": self.phone_a, "titre": "Trop gros"},
                files={"file": ("huge.pdf", big, "application/pdf")},
            )
            self.assertEqual(r_big.status_code, 400)

    def test_03_static_courriers_blocked_and_legacy_preserved(self):
        legacy_dir = os.path.join(m.BASE_DIR, "static", "documents", "courriers")
        files = [f for f in os.listdir(legacy_dir) if f.endswith(".pdf")]
        self.assertGreaterEqual(len(files), 2, "Les deux anciens PDF doivent être conservés.")
        sample_file = files[0]

        # Accès direct bloqué via middleware (y compris variantes de normalisation, casse, encodage URL, séparateurs)
        for bypass_path in (
            f"/static/documents/courriers/{sample_file}",
            f"/static/documents/./courriers/{sample_file}",
            f"/static/documents//courriers/{sample_file}",
            f"/static/documents/Courriers/{sample_file}",
            f"/static/documents/%63ourriers/{sample_file}",
            f"/static/documents/courriers%2F{sample_file}",
            f"/static/documents/other/../courriers/{sample_file}",
            f"/static/documents/courriers%5C{sample_file}",
        ):
            r_static = self.client.get(bypass_path)
            self.assertEqual(r_static.status_code, 403, f"Chemin non bloqué: {bypass_path} -> {r_static.status_code}")

        # Les autres ressources statiques restent accessibles (pas de faux positif)
        r_ok_static = self.client.get("/static/grow_logo.png")
        self.assertEqual(r_ok_static.status_code, 200)

        # Compatibilité contrôlée pour un ancien enregistrement en base
        fake_sp = _FakeSupabase()
        fake_sp.tables["courriers_fiscaux_pme"].append({
            "id": "cr_legacy_test",
            "entreprise_id": self.ent_a,
            "phone": self.phone_a,
            "direction": "TO_PME",
            "titre": "Ancien PDF",
            "file_url": f"/static/documents/courriers/{sample_file}",
            "file_name": sample_file,
            "storage_bucket": "",
            "storage_path": "",
        })
        with patch.object(m, "get_supabase", return_value=fake_sp), \
             patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._ent_resolver), \
             patch.object(m, "_get_pme_pin_epoch", return_value="epochA"):
            tok_a = m._sign_pme_session_token(self.phone_a)
            tok_b = m._sign_pme_session_token(self.phone_b)
            r_ok = self.client.get("/api/pme/courriers/cr_legacy_test/telecharger", headers={"X-Growth-Token": tok_a})
            self.assertEqual(r_ok.status_code, 200)
            self.assertTrue(r_ok.content.startswith(b"%PDF-"))
            r_denied = self.client.get("/api/pme/courriers/cr_legacy_test/telecharger", headers={"X-Growth-Token": tok_b})
            self.assertEqual(r_denied.status_code, 403)

    def test_04_supabase_outage_falls_back_to_private_storage_outside_static(self):
        fake_sp = _FakeSupabase(fail_upload=True)
        created_ids = []
        pdf_bytes = b"%PDF-1.4\nFallback\n%%EOF\n"
        try:
            with patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._ent_resolver), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochA"):
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_up = self.client.post(
                    "/api/pme/courriers/envoyer",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "titre": "Fallback privé"},
                    files={"file": ("fb.pdf", pdf_bytes, "application/pdf")},
                )
                self.assertEqual(r_up.status_code, 200)
                body = r_up.json()
                self.assertFalse(body["cloud_synced"])
                self.assertEqual(body["status"], "partial_local_only")
                cid = body["id"]
                created_ids.append(cid)

                r_dl = self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl.status_code, 200)
                self.assertEqual(r_dl.content, pdf_bytes)
        finally:
            self._cleanup_sqlite_ids(created_ids)
            priv_dir = os.path.join(m._COURRIER_PRIVATE_DIR, self.ent_a)
            if os.path.isdir(priv_dir):
                import shutil
                shutil.rmtree(priv_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
