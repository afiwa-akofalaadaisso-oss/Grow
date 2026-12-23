"""Tests de sécurité Phase D2.2-B1 : socle stockage privé `pieces-privees` et route de téléchargement."""
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseD22B1_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseD22B1_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_PhaseD22B1_Min32Chars_03!")

from fastapi import HTTPException
from fastapi.testclient import TestClient
from chat_grow import main as m
import chat_grow.database as cg_db
import database as plain_db


class TestPhaseD22B1PrivatePieces(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770008801"
        cls.phone_b = "221770008802"
        cls.ent_a = "ent-d22-a"
        cls.ent_b = "ent-d22-b"
        cls.pdf_a = b"%PDF-1.4\n%PME_A_PIECE\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
        cls.sha_a = hashlib.sha256(cls.pdf_a).hexdigest()

    def _resolve_ent(self, phone):
        p = m._normalize_pme_phone_digits(phone)
        if p == self.phone_a:
            return self.ent_a
        if p == self.phone_b:
            return self.ent_b
        return None

    def test_01_sqlite_migration_idempotent(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_d22b1_db_")
        tmp_db = os.path.join(tmp_dir, "test_init.db")
        try:
            with patch.object(cg_db, "SQLITE_DB_PATH", tmp_db), patch.object(plain_db, "SQLITE_DB_PATH", tmp_db):
                cg_db.init_local_sqlite()
                cg_db.init_local_sqlite()  # Idempotence : 2e exécution sans erreur

                conn = sqlite3.connect(tmp_db)
                cols = {r[1] for r in conn.execute("PRAGMA table_info(preuves_documents)").fetchall()}
                idxs = {r[1] for r in conn.execute("PRAGMA index_list(preuves_documents)").fetchall()}
                conn.close()

                for expected_col in (
                    "id", "entreprise_id", "telephone_whatsapp", "type_piece", "url_fichier",
                    "hash_sha256", "statut_verification", "metadata_ocr", "created_at",
                    "piece_id", "storage_bucket", "storage_path", "mime_type", "file_size",
                    "file_sha256", "storage_status", "legacy_url_backup",
                ):
                    self.assertIn(expected_col, cols)

                for expected_idx in (
                    "idx_pdocs_sha", "idx_pdocs_ent", "uq_pdocs_piece_id",
                    "idx_pdocs_storage_loc", "idx_pdocs_ent_status",
                ):
                    self.assertIn(expected_idx, idxs)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_02_store_private_sha256_and_supabase_outage_fallback(self):
        tmp_priv = tempfile.mkdtemp(prefix="growth_d22b1_priv_")
        try:
            bucket_store = {}

            def _fake_upload(path, file, file_options=None):
                bucket_store[path] = bytes(file)
                return {"path": path}

            def _fake_download(path):
                return bucket_store.get(path)

            fake_sp = MagicMock()
            fake_bucket = fake_sp.storage.from_.return_value
            fake_bucket.upload.side_effect = _fake_upload
            fake_bucket.download.side_effect = _fake_download

            with patch.object(m, "get_supabase", return_value=fake_sp), patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv):
                res = m._store_piece_private_bytes(
                    raw_bytes=self.pdf_a,
                    filename="facture.pdf",
                    mime_type="application/pdf",
                    entreprise_id=self.ent_a,
                    categorie="justificatifs",
                )
                self.assertEqual(res["storage_bucket"], "pieces-privees")
                self.assertEqual(res["storage_status"], "PRIVATE_ACTIVE")
                self.assertTrue(res["storage_cloud_ok"])
                self.assertEqual(res["file_sha256"], self.sha_a)
                self.assertEqual(res["file_size"], len(self.pdf_a))
                self.assertTrue(res["storage_path"].startswith(f"{self.ent_a}/justificatifs/{res['piece_id']}_"))
                self.assertTrue(res["url_fichier"].startswith("/api/pieces/"))

                # Hash incorrect fourni -> rejet 400
                with self.assertRaises(HTTPException) as ctx_sha:
                    m._store_piece_private_bytes(
                        raw_bytes=self.pdf_a,
                        filename="facture.pdf",
                        mime_type="application/pdf",
                        entreprise_id=self.ent_a,
                        categorie="justificatifs",
                        expected_sha256="0" * 64,
                    )
                self.assertEqual(ctx_sha.exception.status_code, 400)

                # Catégorie interdite / traversal entreprise_id -> rejet 400
                with self.assertRaises(HTTPException):
                    m._store_piece_private_bytes(self.pdf_a, "f.pdf", "application/pdf", self.ent_a, "mauvaise_cat")
                with self.assertRaises(HTTPException):
                    m._store_piece_private_bytes(self.pdf_a, "f.pdf", "application/pdf", "../autre", "kyc")

            # Panne Supabase (upload échoue) -> LOCAL_PRIVATE_FALLBACK hors /static, jamais PRIVATE_ACTIVE
            broken_sp = MagicMock()
            broken_sp.storage.from_.return_value.upload.side_effect = RuntimeError("Supabase down")
            with patch.object(m, "get_supabase", return_value=broken_sp), patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv):
                res_fb = m._store_piece_private_bytes(
                    raw_bytes=self.pdf_a,
                    filename="cni.pdf",
                    mime_type="application/pdf",
                    entreprise_id=self.ent_a,
                    categorie="kyc",
                )
                self.assertEqual(res_fb["storage_bucket"], "local_private")
                self.assertEqual(res_fb["storage_status"], "LOCAL_PRIVATE_FALLBACK")
                self.assertFalse(res_fb["storage_cloud_ok"])
                local_file = os.path.join(tmp_priv, *res_fb["storage_path"].split("/"))
                self.assertTrue(os.path.isfile(local_file))
                self.assertNotIn("static", os.path.abspath(local_file).lower().split(os.sep))

            # Vérification post-upload non confirmée (download retourne None) -> jamais PRIVATE_ACTIVE
            unverified_sp = MagicMock()
            unverified_sp.storage.from_.return_value.upload.return_value = {"path": "ok"}
            unverified_sp.storage.from_.return_value.download.return_value = None
            with patch.object(m, "get_supabase", return_value=unverified_sp), patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv):
                res_unv = m._store_piece_private_bytes(
                    raw_bytes=self.pdf_a,
                    filename="cni.pdf",
                    mime_type="application/pdf",
                    entreprise_id=self.ent_a,
                    categorie="kyc",
                )
                self.assertNotEqual(res_unv["storage_status"], "PRIVATE_ACTIVE")
                self.assertEqual(res_unv["storage_status"], "LOCAL_PRIVATE_FALLBACK")
        finally:
            shutil.rmtree(tmp_priv, ignore_errors=True)

    def test_03_download_route_authorization_and_integrity(self):
        tmp_priv = tempfile.mkdtemp(prefix="growth_d22b1_dl_")
        try:
            pid_a = "pc_d22b1_piece_a01"
            pid_b = "pc_d22b1_piece_b01"
            pid_bad_hash = "pc_d22b1_badhash01"
            pid_missing_blob = "pc_d22b1_missing01"
            pid_legacy = "pc_d22b1_legacy001"

            records = {
                pid_a: {
                    "piece_id": pid_a,
                    "entreprise_id": self.ent_a,
                    "telephone_whatsapp": self.phone_a,
                    "storage_bucket": "pieces-privees",
                    "storage_path": f"{self.ent_a}/justificatifs/{pid_a}_abc.pdf",
                    "mime_type": "application/pdf",
                    "file_size": len(self.pdf_a),
                    "file_sha256": self.sha_a,
                    "storage_status": "PRIVATE_ACTIVE",
                },
                pid_b: {
                    "piece_id": pid_b,
                    "entreprise_id": self.ent_b,
                    "telephone_whatsapp": self.phone_b,
                    "storage_bucket": "pieces-privees",
                    "storage_path": f"{self.ent_b}/kyc/{pid_b}_xyz.pdf",
                    "mime_type": "application/pdf",
                    "file_size": len(self.pdf_a),
                    "file_sha256": self.sha_a,
                    "storage_status": "PRIVATE_ACTIVE",
                },
                pid_bad_hash: {
                    "piece_id": pid_bad_hash,
                    "entreprise_id": self.ent_a,
                    "telephone_whatsapp": self.phone_a,
                    "storage_bucket": "pieces-privees",
                    "storage_path": f"{self.ent_a}/justificatifs/{pid_bad_hash}_bad.pdf",
                    "mime_type": "application/pdf",
                    "file_size": len(self.pdf_a),
                    "file_sha256": "f" * 64,
                    "storage_status": "PRIVATE_ACTIVE",
                },
                pid_missing_blob: {
                    "piece_id": pid_missing_blob,
                    "entreprise_id": self.ent_a,
                    "telephone_whatsapp": self.phone_a,
                    "storage_bucket": "pieces-privees",
                    "storage_path": f"{self.ent_a}/justificatifs/{pid_missing_blob}_none.pdf",
                    "mime_type": "application/pdf",
                    "file_size": len(self.pdf_a),
                    "file_sha256": self.sha_a,
                    "storage_status": "PRIVATE_ACTIVE",
                },
                pid_legacy: {
                    "piece_id": pid_legacy,
                    "entreprise_id": self.ent_a,
                    "telephone_whatsapp": self.phone_a,
                    "storage_bucket": "",
                    "storage_path": "",
                    "mime_type": "application/pdf",
                    "file_size": len(self.pdf_a),
                    "file_sha256": self.sha_a,
                    "storage_status": "LEGACY_PUBLIC",
                },
            }

            blobs = {
                records[pid_a]["storage_path"]: self.pdf_a,
                records[pid_b]["storage_path"]: self.pdf_a,
                records[pid_bad_hash]["storage_path"]: self.pdf_a,
            }

            def _fetch_fake(pid):
                r = records.get(pid)
                if not r or r.get("storage_status") not in ("PRIVATE_ACTIVE", "LOCAL_PRIVATE_FALLBACK"):
                    return None
                return r

            fake_sp = MagicMock()
            fake_sp.storage.from_.return_value.download.side_effect = lambda p: blobs.get(p)

            with patch.object(m, "_fetch_piece_record_by_id", side_effect=_fetch_fake), \
                 patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22"), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent), \
                 patch("chat_grow.database.charger_registre_comptables", return_value={
                     "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
                 }):
                tok_a = m._sign_pme_session_token(self.phone_a)
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])

                # 1. Anonyme -> 401
                r_anon = self.client.get(f"/api/pieces/{pid_a}/telecharger")
                self.assertEqual(r_anon.status_code, 401)

                # 2. PME A accède à sa propre pièce -> 200 + en-têtes sécurité + contenu exact
                r_ok = self.client.get(f"/api/pieces/{pid_a}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(r_ok.content, self.pdf_a)
                self.assertIn("no-store", r_ok.headers.get("cache-control", ""))
                self.assertIn("private", r_ok.headers.get("cache-control", ""))
                self.assertEqual(r_ok.headers.get("x-content-type-options"), "nosniff")

                # 3. PME A tente d'accéder à la pièce de PME B -> 403
                r_cross = self.client.get(f"/api/pieces/{pid_b}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_cross.status_code, 403)

                # 4. Cabinet autorisé -> 200 ; Cabinet hors périmètre -> 403
                r_cab_ok = self.client.get(f"/api/pieces/{pid_a}/telecharger", headers={"X-Growth-Cabinet-Token": cab_a})
                self.assertEqual(r_cab_ok.status_code, 200)
                r_cab_bad = self.client.get(f"/api/pieces/{pid_b}/telecharger", headers={"X-Growth-Cabinet-Token": cab_a})
                self.assertEqual(r_cab_bad.status_code, 403)

                # 5. Administrateur autorisé -> 200 ; Administrateur non autorisé -> 401
                r_adm = self.client.get(f"/api/pieces/{pid_b}/telecharger", headers={"X-Creator-Key": m.CREATOR_SECURITY_KEY})
                self.assertEqual(r_adm.status_code, 200)
                r_adm_bad = self.client.get(f"/api/pieces/{pid_b}/telecharger", headers={"X-Creator-Key": "mauvaise-cle-admin"})
                self.assertEqual(r_adm_bad.status_code, 401)
                self.assertNotIn(self.pdf_a, r_adm_bad.content)

                # 6. Pièce inexistante -> 404
                r_404 = self.client.get("/api/pieces/pc_inexistant_999/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_404.status_code, 404)

                # 7. Pièce LEGACY_PUBLIC refusée par la route privée -> 404
                r_leg = self.client.get(f"/api/pieces/{pid_legacy}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_leg.status_code, 404)

                # 8. Hash SHA-256 incorrect -> 500
                r_hash = self.client.get(f"/api/pieces/{pid_bad_hash}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_hash.status_code, 500)

                # 9. Fichier absent du stockage -> 404
                r_miss = self.client.get(f"/api/pieces/{pid_missing_blob}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_miss.status_code, 404)

                # 10. Manipulation / traversal de piece_id -> 404
                for bad_pid in ("..%2F..%2Fetc%2Fpasswd", "pc$bad!id", "a"):
                    r_bad = self.client.get(f"/api/pieces/{bad_pid}/telecharger", headers={"X-Growth-Token": tok_a})
                    self.assertEqual(r_bad.status_code, 404, bad_pid)
        finally:
            shutil.rmtree(tmp_priv, ignore_errors=True)

    def test_04_local_private_fallback_end_to_end(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_d22b1_e2e_")
        tmp_db = os.path.join(tmp_dir, "e2e_d22b1.db")
        tmp_priv = os.path.join(tmp_dir, "private_pieces")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        try:
            with patch.object(cg_db, "SQLITE_DB_PATH", tmp_db), patch.object(plain_db, "SQLITE_DB_PATH", tmp_db):
                cg_db.init_local_sqlite()

            with patch.object(m, "get_supabase", return_value=None), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22"), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent):
                stored = m._store_piece_private_bytes(
                    raw_bytes=self.pdf_a,
                    filename="local_fb.pdf",
                    mime_type="application/pdf",
                    entreprise_id=self.ent_a,
                    categorie="justificatifs",
                )
                self.assertEqual(stored["storage_bucket"], "local_private")
                self.assertEqual(stored["storage_status"], "LOCAL_PRIVATE_FALLBACK")
                pid = stored["piece_id"]

                conn = _tmp_conn()
                conn.execute(
                    """
                    INSERT INTO preuves_documents (
                        id, entreprise_id, telephone_whatsapp, type_piece, url_fichier, hash_sha256,
                        statut_verification, metadata_ocr, created_at, piece_id, storage_bucket,
                        storage_path, mime_type, file_size, file_sha256, storage_status, legacy_url_backup
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "row-d22b1-e2e-1", self.ent_a, self.phone_a, "JUSTIFICATIF",
                        stored["url_fichier"], stored["file_sha256"], "VALIDE", "{}",
                        "2026-12-23T15:00:00Z", pid, "local_private", stored["storage_path"],
                        "application/pdf", stored["file_size"], stored["file_sha256"],
                        "LOCAL_PRIVATE_FALLBACK", "",
                    ),
                )
                conn.commit()
                conn.close()

                tok_a = m._sign_pme_session_token(self.phone_a)

                # 1. PME A autorisée -> 200, octets identiques, aucun chemin local révélé
                r_ok = self.client.get(f"/api/pieces/{pid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_ok.status_code, 200)
                self.assertEqual(r_ok.content, self.pdf_a)
                hdrs_str = " ".join(f"{k}:{v}" for k, v in r_ok.headers.items())
                self.assertNotIn(tmp_dir, hdrs_str)
                self.assertNotIn("private_pieces", hdrs_str)

                # 2. Hash incorrect en base SQLite -> rejet 500 sans octets ni chemin local
                conn = _tmp_conn()
                conn.execute("UPDATE preuves_documents SET file_sha256 = ?, hash_sha256 = ? WHERE piece_id = ?", ("0" * 64, "0" * 64, pid))
                conn.commit()
                conn.close()
                r_bad_hash = self.client.get(f"/api/pieces/{pid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_bad_hash.status_code, 500)
                self.assertNotIn(self.pdf_a, r_bad_hash.content)
                self.assertNotIn(tmp_dir, r_bad_hash.text)

                # 3. Fichier absent du disque -> 404 sans chemin local
                conn = _tmp_conn()
                conn.execute("UPDATE preuves_documents SET file_sha256 = ?, hash_sha256 = ? WHERE piece_id = ?", (self.sha_a, self.sha_a, pid))
                conn.commit()
                conn.close()
                local_file = os.path.join(tmp_priv, *stored["storage_path"].split("/"))
                os.remove(local_file)
                r_missing = self.client.get(f"/api/pieces/{pid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_missing.status_code, 404)
                self.assertNotIn(tmp_dir, r_missing.text)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestPhaseD22B21Uploads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770008901"
        cls.phone_b = "221770008902"
        cls.ent_a = "ent-d22b21-a"
        cls.ent_b = "ent-d22b21-b"
        cls.pdf_ok = b"%PDF-1.4\n%D22B21_UPLOAD\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
        cls.sha_ok = hashlib.sha256(cls.pdf_ok).hexdigest()

    def _resolve_ent_obj(self, phone):
        p = m._normalize_pme_phone_digits(phone)
        if p == self.phone_a:
            return {"id": self.ent_a, "telephone_whatsapp": self.phone_a}
        if p == self.phone_b:
            return {"id": self.ent_b, "telephone_whatsapp": self.phone_b}
        return {}

    def _resolve_ent_id(self, phone):
        return self._resolve_ent_obj(phone).get("id")

    def test_05_upload_routes_private_bucket_metadata_and_no_static_preuves(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_d22b21_")
        tmp_db = os.path.join(tmp_dir, "b21.db")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)
        static_preuves_dir = os.path.join(m.STATIC_DIR, "uploads", "preuves")
        before_static = set(os.listdir(static_preuves_dir)) if os.path.isdir(static_preuves_dir) else set()

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        buckets_called = []
        blobs = {}
        sp_rows = []

        class _FakeTable:
            def __init__(self, tname):
                self.tname = tname
                self._eqs = {}
                self._upd = None

            def select(self, *args, **kwargs):
                return self

            def eq(self, k, v):
                self._eqs[k] = v
                return self

            def limit(self, *args, **kwargs):
                return self

            def insert(self, row):
                self._ins = dict(row)
                return self

            def update(self, vals):
                self._upd = dict(vals)
                return self

            def execute(self):
                res = MagicMock()
                if hasattr(self, "_ins"):
                    if self.tname == "preuves_numeriques":
                        sp_rows.append(self._ins)
                    res.data = [self._ins]
                elif self._upd is not None:
                    res.data = []
                elif self.tname == "preuves_numeriques" and "piece_id" in self._eqs:
                    pid_q = self._eqs["piece_id"]
                    res.data = [r for r in sp_rows if r.get("piece_id") == pid_q]
                elif self.tname == "entreprises" and "id" in self._eqs:
                    eid_q = self._eqs["id"]
                    if eid_q == TestPhaseD22B21Uploads.ent_a:
                        res.data = [{"telephone_whatsapp": TestPhaseD22B21Uploads.phone_a}]
                    else:
                        res.data = []
                else:
                    res.data = []
                return res

        class _FakeBucket:
            def __init__(self, bname):
                self.bname = bname

            def upload(self, path, file, file_options=None):
                blobs[(self.bname, path)] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get((self.bname, path))

        class _FakeSp:
            def __init__(self):
                self.storage = self

            def from_(self, bname):
                buckets_called.append(bname)
                return _FakeBucket(bname)

            def table(self, tname):
                return _FakeTable(tname)

        fake_sp = _FakeSp()

        try:
            with patch.object(cg_db, "SQLITE_DB_PATH", tmp_db), patch.object(plain_db, "SQLITE_DB_PATH", tmp_db):
                cg_db.init_local_sqlite()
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
                ("tx_a_1", self.ent_a, "Achat A", "", "EN_ATTENTE"),
            )
            conn.execute(
                "INSERT INTO transactions_locales (id, entreprise_id, libelle, justificatif_url, statut_validation) VALUES (?, ?, ?, ?, ?)",
                ("tx_b_1", self.ent_b, "Achat B", "", "EN_ATTENTE"),
            )
            conn.commit()
            conn.close()

            with patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(m, "get_supabase_client", return_value=fake_sp), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22B21"), \
                 patch.object(m, "get_entreprise_by_phone_resilient", side_effect=self._resolve_ent_obj), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "get_transactions_resilient", return_value=[]), \
                 patch.object(m, "update_onboarding_state", return_value=None), \
                 patch.object(m, "_analyser_justificatif_depense_vision", return_value={"ok": True, "alerts": ["DATE_LOINTAINE"]}), \
                 patch("chat_grow.database.charger_registre_comptables", return_value={
                     "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
                 }):
                tok_a = m._sign_pme_session_token(self.phone_a)
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])

                # 1. Refus anonyme & hors périmètre
                self.assertEqual(
                    self.client.post("/api/upload-justificatif", data={"phone": self.phone_a}, files={"file": ("j.pdf", self.pdf_ok, "application/pdf")}).status_code,
                    401,
                )
                self.assertEqual(
                    self.client.post("/api/upload-justificatif", headers={"X-Growth-Token": tok_a}, data={"phone": self.phone_b}, files={"file": ("j.pdf", self.pdf_ok, "application/pdf")}).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post("/api/depenses/justificatif", headers={"X-Growth-Cabinet-Token": cab_a}, data={"phone": self.phone_b}, files={"file": ("j.pdf", self.pdf_ok, "application/pdf")}).status_code,
                    403,
                )

                # 2. Upload PME autorisé sur /api/upload-justificatif
                r_up = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("facture.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_up.status_code, 200, r_up.text)
                j_up = r_up.json()
                self.assertEqual(j_up["status"], "success")
                self.assertEqual(j_up["storage_status"], "PRIVATE_ACTIVE")
                self.assertTrue(j_up["cloud_synced"])
                self.assertEqual(j_up["hash_sha256"], self.sha_ok)
                self.assertTrue(j_up["url"].startswith("/api/pieces/"))
                self.assertNotIn("storage_path", j_up)
                self.assertNotIn(tmp_priv, r_up.text)

                # Téléchargement protégé fonctionnel via l'URL retournée
                r_dl = self.client.get(j_up["url"], headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl.status_code, 200)
                self.assertEqual(r_dl.content, self.pdf_ok)

                # 3. Upload Cabinet autorisé sur /api/depenses/justificatif + isolation tx_b_1 + conservation OCR/Vision
                r_dep_attack = self.client.post(
                    "/api/depenses/justificatif",
                    headers={"X-Growth-Cabinet-Token": cab_a},
                    data={"phone": self.phone_a, "tx_id": "tx_b_1", "libelle": "Achat B"},
                    files={"file": ("dep.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_dep_attack.status_code, 200, r_dep_attack.text)
                j_dep = r_dep_attack.json()
                self.assertEqual(j_dep["status"], "warning")
                self.assertEqual(j_dep["statut_validation"], "A_VERIFIER_CABINET")
                self.assertEqual(j_dep["alerts"], ["DATE_LOINTAINE"])
                self.assertEqual(j_dep["storage_status"], "PRIVATE_ACTIVE")
                self.assertTrue(j_dep["cloud_synced"])
                self.assertNotIn("storage_path", j_dep)

                conn = _tmp_conn()
                row_b = conn.execute("SELECT justificatif_url, statut_validation FROM transactions_locales WHERE id = 'tx_b_1'").fetchone()
                self.assertEqual(row_b[0], "")
                self.assertEqual(row_b[1], "EN_ATTENTE")

                # Mise à jour tx_a_1 avec URL protégée
                r_dep_ok = self.client.post(
                    "/api/depenses/justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "tx_id": "tx_a_1", "libelle": "Achat A"},
                    files={"file": ("dep2.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_dep_ok.status_code, 200)
                row_a = conn.execute("SELECT justificatif_url, statut_validation FROM transactions_locales WHERE id = 'tx_a_1'").fetchone()
                self.assertEqual(row_a[0], r_dep_ok.json()["url"])
                self.assertEqual(row_a[1], "A_VERIFIER_CABINET")

                # Cohérence SQLite preuves_documents & Supabase preuves_numeriques
                pdocs = conn.execute("SELECT piece_id, entreprise_id, storage_bucket, storage_status, file_sha256 FROM preuves_documents").fetchall()
                conn.close()
                self.assertEqual(len(pdocs), 3)
                self.assertEqual(len(sp_rows), 3)
                for row_sql in pdocs:
                    self.assertEqual(row_sql[1], self.ent_a)
                    self.assertEqual(row_sql[2], "pieces-privees")
                    self.assertEqual(row_sql[3], "PRIVATE_ACTIVE")
                    self.assertEqual(row_sql[4], self.sha_ok)

                # Aucun appel au bucket public `preuves` et aucun nouveau fichier dans static/uploads/preuves/
                self.assertNotIn("preuves", buckets_called)
                after_static = set(os.listdir(static_preuves_dir)) if os.path.isdir(static_preuves_dir) else set()
                self.assertEqual(before_static, after_static)

                # 4. Échec complet (fichier invalide) -> rejet 400 et aucune métadonnée orpheline
                r_bad_file = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("bad.pdf", b"NOT_A_PDF", "application/pdf")},
                )
                self.assertEqual(r_bad_file.status_code, 400)
                conn = _tmp_conn()
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM preuves_documents").fetchone()[0], 3)
                conn.close()
                self.assertEqual(len(sp_rows), 3)

            # 5. Panne Supabase -> fallback local privé, cloud_synced: False, LOCAL_PRIVATE_FALLBACK
            with patch.object(m, "get_supabase", return_value=None), \
                 patch.object(m, "get_supabase_client", return_value=None), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22B21"), \
                 patch.object(m, "get_entreprise_by_phone_resilient", side_effect=self._resolve_ent_obj), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id):
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_fb = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("fb.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_fb.status_code, 200)
                j_fb = r_fb.json()
                self.assertEqual(j_fb["storage_status"], "LOCAL_PRIVATE_FALLBACK")
                self.assertFalse(j_fb["cloud_synced"])

                r_dl_fb = self.client.get(j_fb["url"], headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl_fb.status_code, 200)
                self.assertEqual(r_dl_fb.content, self.pdf_ok)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_06_upload_ok_pg_insert_failed_cleans_orphan_and_no_url(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_d22b21_testa_")
        tmp_db = os.path.join(tmp_dir, "testa.db")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        blobs = {}
        removed_paths = []
        fail_remove = {"flag": False}

        class _FakeBucket:
            def upload(self, path, file, file_options=None):
                blobs[path] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get(path)

            def remove(self, paths):
                removed_paths.extend(paths)
                if fail_remove["flag"]:
                    raise RuntimeError("cleanup failed")
                for p in paths:
                    blobs.pop(p, None)
                return [{"name": p} for p in paths]

        class _FakeTable:
            def __init__(self):
                self._op = None

            def select(self, *args, **kwargs):
                self._op = "select"
                return self

            def eq(self, *args, **kwargs):
                return self

            def limit(self, *args, **kwargs):
                return self

            def insert(self, row):
                self._op = "insert"
                return self

            def execute(self):
                if self._op == "insert":
                    raise RuntimeError("PG insert failed")
                res = MagicMock()
                res.data = []
                return res

        class _FakeSp:
            def __init__(self):
                self.storage = self

            def from_(self, bname):
                return _FakeBucket()

            def table(self, tname):
                return _FakeTable()

        try:
            with patch.object(cg_db, "SQLITE_DB_PATH", tmp_db), patch.object(plain_db, "SQLITE_DB_PATH", tmp_db):
                cg_db.init_local_sqlite()

            with patch.object(m, "get_supabase", return_value=_FakeSp()), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22B21"), \
                 patch.object(m, "get_entreprise_by_phone_resilient", side_effect=self._resolve_ent_obj), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id):
                tok_a = m._sign_pme_session_token(self.phone_a)

                # Cas 1 : upload OK, insert PG KO, remove() OK
                r1 = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("a.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r1.status_code, 503)
                self.assertNotIn("/api/pieces/", r1.text)
                self.assertEqual(len(removed_paths), 1)
                self.assertEqual(len(blobs), 0)
                conn = _tmp_conn()
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM preuves_documents").fetchone()[0], 0)
                conn.close()

                # Cas 2 : upload OK, insert PG KO, remove() échoue -> erreur initiale 503 conservée
                fail_remove["flag"] = True
                r2 = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("b.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r2.status_code, 503)
                self.assertNotIn("/api/pieces/", r2.text)
                self.assertEqual(len(removed_paths), 2)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_07_pg_ok_sqlite_failed_keeps_private_active_and_download_works(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_d22b21_testb_")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)
        blobs = {}
        sp_rows = []

        class _FakeBucket:
            def upload(self, path, file, file_options=None):
                blobs[path] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get(path)

        class _FakeTable:
            def __init__(self, tname):
                self.tname = tname
                self._eqs = {}
                self._ins = None

            def select(self, *args, **kwargs):
                return self

            def eq(self, k, v):
                self._eqs[k] = v
                return self

            def limit(self, *args, **kwargs):
                return self

            def insert(self, row):
                self._ins = dict(row)
                return self

            def execute(self):
                res = MagicMock()
                if self._ins is not None:
                    sp_rows.append(self._ins)
                    res.data = [self._ins]
                elif self.tname == "preuves_numeriques" and "piece_id" in self._eqs:
                    pid_q = self._eqs["piece_id"]
                    res.data = [r for r in sp_rows if r.get("piece_id") == pid_q]
                else:
                    res.data = []
                return res

        class _FakeSp:
            def __init__(self):
                self.storage = self

            def from_(self, bname):
                return _FakeBucket()

            def table(self, tname):
                return _FakeTable(tname)

        def _broken_sqlite():
            raise sqlite3.OperationalError("database is locked")

        try:
            with patch.object(m, "get_supabase", return_value=_FakeSp()), \
                 patch.object(m, "_PIECES_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochD22B21"), \
                 patch.object(m, "get_entreprise_by_phone_resilient", side_effect=self._resolve_ent_obj), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id):
                # 1. Vérifier le helper directement (sqlite_synced == False, cloud_synced == True, PRIVATE_ACTIVE)
                res_helper = m._archive_piece_private_and_record(
                    raw_bytes=self.pdf_ok,
                    filename="direct.pdf",
                    mime_type="application/pdf",
                    entreprise_id=self.ent_a,
                    categorie="justificatifs",
                    telephone_whatsapp=self.phone_a,
                )
                self.assertEqual(res_helper["storage_status"], "PRIVATE_ACTIVE")
                self.assertTrue(res_helper["cloud_synced"])
                self.assertFalse(res_helper["sqlite_synced"])

                # 2. Vérifier la route HTTP (pas de faux HTTP 500) + téléchargement B1 fonctionnel
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_up = self.client.post(
                    "/api/upload-justificatif",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a},
                    files={"file": ("ok.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_up.status_code, 200, r_up.text)
                j_up = r_up.json()
                self.assertEqual(j_up["storage_status"], "PRIVATE_ACTIVE")
                self.assertTrue(j_up["cloud_synced"])

                r_dl = self.client.get(j_up["url"], headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl.status_code, 200)
                self.assertEqual(r_dl.content, self.pdf_ok)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
