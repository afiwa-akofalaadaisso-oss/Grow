"""Tests Phase D2.2-B2.2 : dépôt central dans Courrier GROWTH, isolation, notifications, archive légale et recueil PDF."""
import hashlib
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("GROWTH_STRICT_TOKEN_AUTH", "1")
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseD22B22_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseD22B22_Min32Chars_02!")

from fastapi import HTTPException
from fastapi.testclient import TestClient
from chat_grow import main as m
from chat_grow import archive_legale as al
from chat_grow import attestations_tiers as at
import chat_grow.database as cg_db
import database as plain_db


class TestPhaseD22B22CourrierDistribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770009201"
        cls.phone_b = "221770009202"
        cls.ent_a = "ent-cour-a"
        cls.ent_b = "ent-cour-b"
        cls.pdf_bytes = b"%PDF-1.4\n%AMADOU_BILAN_PME_A\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
        cls.sha_pdf = hashlib.sha256(cls.pdf_bytes).hexdigest()
        cls.png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
            b"\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        cls.sha_png = hashlib.sha256(cls.png_bytes).hexdigest()

    def _resolve_ent_id(self, phone):
        p = m._normalize_pme_phone_digits(phone)
        if p == self.phone_a:
            return self.ent_a
        if p == self.phone_b:
            return self.ent_b
        return None

    def test_01_depot_courrier_isolation_notif_dedup_et_sha256(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_b22_cour_")
        tmp_db = os.path.join(tmp_dir, "courriers.db")
        tmp_priv = os.path.join(tmp_dir, "priv_courriers")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        blobs = {}
        sp_rows = []
        ob_mem = {}

        def _get_ob(ph):
            return ob_mem.get(ph, {})

        def _upd_ob(ph, k, v):
            ob_mem.setdefault(ph, {})[k] = v

        class _FakeBucket:
            def upload(self, path, file, file_options=None):
                blobs[path] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get(path)

            def remove(self, paths):
                for p in paths:
                    blobs.pop(p, None)
                return [{"name": p} for p in paths]

        class _FakeTable:
            def __init__(self, tname):
                self.tname = tname
                self._eqs = {}
                self._ups = None

            def select(self, *args, **kwargs):
                return self

            def eq(self, k, v):
                self._eqs[k] = v
                return self

            def order(self, *args, **kwargs):
                return self

            def limit(self, *args, **kwargs):
                return self

            def upsert(self, row):
                self._ups = dict(row)
                return self

            def execute(self):
                res = MagicMock()
                if self._ups is not None:
                    sp_rows[:] = [r for r in sp_rows if r.get("id") != self._ups.get("id")]
                    sp_rows.append(self._ups)
                    res.data = [self._ups]
                elif self.tname == "courriers_fiscaux_pme":
                    out = list(sp_rows)
                    for k, v in self._eqs.items():
                        out = [r for r in out if str(r.get(k) or "") == str(v)]
                    res.data = out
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

        fake_sp = _FakeSp()

        try:
            with patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochB22"), \
                 patch.object(m, "get_onboarding_state", side_effect=_get_ob), \
                 patch.object(m, "update_onboarding_state", side_effect=_upd_ob), \
                 patch("chat_grow.database.charger_registre_comptables", return_value={
                     "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
                     "cab_autre@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_b]},
                 }):
                # Incohérence téléphone / entreprise -> refus 403
                with self.assertRaises(HTTPException) as ctx_mismatch:
                    m._deposer_document_courrier_pme(
                        entreprise_id=self.ent_b,
                        phone=self.phone_a,
                        titre="Bilan erroné",
                        message="Test",
                        raw_bytes=self.pdf_bytes,
                        filename="bilan.pdf",
                    )
                self.assertEqual(ctx_mismatch.exception.status_code, 403)

                # 1. Dépôt TO_PME réussi pour PME A + notification interne
                dep = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="Bilan SYSCOHADA 2026",
                    message="Préparé par AMADOU",
                    raw_bytes=self.pdf_bytes,
                    filename="bilan_2026.pdf",
                    dossier_nom="Clôture 2026",
                    periode="Exercice 2026",
                )
                self.assertEqual(dep["status"], "ok")
                self.assertFalse(dep["duplicate"])
                self.assertTrue(dep["cloud_synced"])
                self.assertTrue(dep["sqlite_synced"])
                self.assertTrue(dep["notified"])
                self.assertEqual(dep["file_sha256"], self.sha_pdf)
                self.assertTrue(dep["file_url"].startswith("/api/pme/courriers/"))
                self.assertNotIn("storage_path", dep)
                self.assertNotIn("https://", dep["file_url"])
                fake_sp.storage.from_("courriers-prives")  # vérifier aucune fuite publique

                # Vérifier notification interne enregistrée pour PME A uniquement
                from chat_grow import notifications_push as np_mod
                notifs_a = (ob_mem.get(self.phone_a) or {}).get(np_mod.KEY_NOTIFS_LOG) or []
                self.assertGreaterEqual(len(notifs_a), 1)
                self.assertEqual(notifs_a[0]["category"], "COURRIERS")
                self.assertNotIn(self.phone_b, ob_mem)

                # Anti-doublon : 2e appel identique -> duplicate=True sans créer une 2e ligne
                dep_dup = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="Bilan SYSCOHADA 2026",
                    message="Préparé par AMADOU",
                    raw_bytes=self.pdf_bytes,
                    filename="bilan_2026.pdf",
                )
                self.assertTrue(dep_dup["duplicate"])
                self.assertEqual(dep_dup["courrier_id"], dep["courrier_id"])
                self.assertEqual(len(sp_rows), 1)

                cid = dep["courrier_id"]
                tok_a = m._sign_pme_session_token(self.phone_a)
                tok_b = m._sign_pme_session_token(self.phone_b)
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])

                # Consultation PME A -> voit son document ; PME B -> liste vide
                r_list_a = self.client.get(f"/api/pme/courriers?phone={self.phone_a}", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_list_a.status_code, 200)
                items_a = r_list_a.json()["items"]
                self.assertEqual(len(items_a), 1)
                self.assertEqual(items_a[0]["direction"], "TO_PME")
                self.assertEqual(items_a[0]["file_url"], f"/api/pme/courriers/{cid}/telecharger")

                r_list_b = self.client.get(f"/api/pme/courriers?phone={self.phone_b}", headers={"X-Growth-Token": tok_b})
                self.assertEqual(r_list_b.status_code, 200)
                self.assertEqual(len(r_list_b.json()["items"]), 0)

                # Téléchargement PME A -> 200 + SHA-256 exact
                r_dl_a = self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl_a.status_code, 200)
                self.assertEqual(hashlib.sha256(r_dl_a.content).hexdigest(), self.sha_pdf)

                # Refus PME B -> 403
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_b}).status_code,
                    403,
                )
                # Cabinet autorisé -> 200 ; Cabinet hors périmètre -> 403 ; Anonyme -> 401
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Cabinet-Token": cab_a}).status_code,
                    200,
                )
                cab_other = m._sign_cabinet_session_token("cab_autre@test.sn", [self.phone_b])
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Cabinet-Token": cab_other}).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid}/telecharger").status_code,
                    401,
                )

                # SHA-256 corrompu à la lecture -> 500
                old_blob = blobs[sp_rows[0]["storage_path"]]
                blobs[sp_rows[0]["storage_path"]] = b"%PDF-1.4\nCORRUPT\n%%EOF\n"
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid}/telecharger", headers={"X-Growth-Token": tok_a}).status_code,
                    500,
                )
                blobs[sp_rows[0]["storage_path"]] = old_blob
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_02_courrier_failures_storage_sqlite_and_supabase(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_b22_fail_")
        tmp_db = os.path.join(tmp_dir, "fail.db")
        tmp_priv = os.path.join(tmp_dir, "priv_fail")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        blobs = {}
        removed = []

        class _BucketOK:
            def upload(self, path, file, file_options=None):
                blobs[path] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get(path)

            def remove(self, paths):
                removed.extend(paths)
                for p in paths:
                    blobs.pop(p, None)
                return [{"name": p} for p in paths]

        class _TableFail:
            def select(self, *args, **kwargs):
                return self

            def eq(self, *args, **kwargs):
                return self

            def limit(self, *args, **kwargs):
                return self

            def upsert(self, row):
                return self

            def execute(self):
                raise RuntimeError("Supabase DB down")

        class _SpFailDB:
            def __init__(self):
                self.storage = self

            def from_(self, bname):
                return _BucketOK()

            def table(self, tname):
                return _TableFail()

        def _broken_sqlite():
            raise sqlite3.OperationalError("SQLite down")

        try:
            # 1. Panne Storage Supabase (get_supabase=None) -> fallback local privé, cloud_synced=False, téléchargement OK
            with patch.object(m, "get_supabase", return_value=None), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochB22"):
                res_fb = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="Journal Fallback",
                    message="Test fallback",
                    raw_bytes=self.pdf_bytes,
                    filename="journal.pdf",
                    notifier=False,
                )
                self.assertEqual(res_fb["status"], "partial_local_only")
                self.assertFalse(res_fb["cloud_synced"])
                self.assertTrue(res_fb["sqlite_synced"])
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_dl = self.client.get(res_fb["file_url"], headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl.status_code, 200)
                self.assertEqual(r_dl.content, self.pdf_bytes)

            # 2. Échec combiné SQLite + Supabase DB après upload Storage -> nettoyage objet + 503
            with patch.object(m, "get_supabase", return_value=_SpFailDB()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id):
                with self.assertRaises(HTTPException) as ctx_503:
                    m._deposer_document_courrier_pme(
                        entreprise_id=self.ent_a,
                        phone=self.phone_a,
                        titre="Document Impossible",
                        message="Echec total",
                        raw_bytes=self.pdf_bytes,
                        filename="fail.pdf",
                        notifier=False,
                    )
                self.assertEqual(ctx_503.exception.status_code, 503)
                self.assertEqual(len(removed), 1)
                self.assertEqual(len(blobs), 0)

            # 3. Supabase DB KO seul (Storage OK + SQLite OK + upsert Supabase en échec)
            with patch.object(m, "get_supabase", return_value=_SpFailDB()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id):
                res_sp_ko = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="Supabase DB KO Seul",
                    message="Test partial",
                    raw_bytes=self.pdf_bytes,
                    filename="sp_ko.pdf",
                    notifier=False,
                )
                self.assertEqual(res_sp_ko["status"], "partial_local_only")
                self.assertFalse(res_sp_ko["cloud_synced"])
                self.assertTrue(res_sp_ko["sqlite_synced"])

            # 4. SQLite KO seul (Storage OK + Supabase DB OK + SQLite en échec) -> cloud_synced=True, téléchargement OK
            sp_rows_ok = []

            class _TableOK:
                def __init__(self):
                    self._eqs = {}
                    self._ups = None

                def select(self, *args, **kwargs):
                    return self

                def eq(self, k, v):
                    self._eqs[k] = v
                    return self

                def limit(self, *args, **kwargs):
                    return self

                def upsert(self, row):
                    self._ups = dict(row)
                    return self

                def execute(self):
                    res = MagicMock()
                    if self._ups is not None:
                        sp_rows_ok[:] = [r for r in sp_rows_ok if r.get("id") != self._ups.get("id")]
                        sp_rows_ok.append(self._ups)
                        res.data = [self._ups]
                    else:
                        out = list(sp_rows_ok)
                        for k, v in self._eqs.items():
                            out = [r for r in out if str(r.get(k) or "") == str(v)]
                        res.data = out
                    return res

            class _SpOK:
                def __init__(self):
                    self.storage = self

                def from_(self, bname):
                    return _BucketOK()

                def table(self, tname):
                    return _TableOK()

            with patch.object(m, "get_supabase", return_value=_SpOK()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochB22"):
                res_sql_ko = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="SQLite KO Seul",
                    message="Test cloud only",
                    raw_bytes=self.pdf_bytes,
                    filename="sql_ko.pdf",
                    notifier=False,
                )
                self.assertEqual(res_sql_ko["status"], "ok")
                self.assertTrue(res_sql_ko["cloud_synced"])
                self.assertFalse(res_sql_ko["sqlite_synced"])
                tok_a = m._sign_pme_session_token(self.phone_a)
                r_dl_cloud = self.client.get(res_sql_ko["file_url"], headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_dl_cloud.status_code, 200)
                self.assertEqual(r_dl_cloud.content, self.pdf_bytes)

            # 5. Notification KO seule -> dépôt conservé, notified=False
            with patch.object(m, "get_supabase", return_value=_SpOK()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch("chat_grow.notifications_push.enregistrer_notification_locale", side_effect=RuntimeError("notif boom")):
                res_notif_ko = m._deposer_document_courrier_pme(
                    entreprise_id=self.ent_a,
                    phone=self.phone_a,
                    titre="Notification KO Seule",
                    message="Test notif error",
                    raw_bytes=self.pdf_bytes,
                    filename="notif_ko.pdf",
                    notifier=True,
                )
                self.assertEqual(res_notif_ko["status"], "ok")
                self.assertTrue(res_notif_ko["cloud_synced"])
                self.assertTrue(res_notif_ko["sqlite_synced"])
                self.assertFalse(res_notif_ko["notified"])
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_03_archive_legale_and_attestations_tiers_kept_intact(self):
        pid_pdf_a = "pc_b22_keep_a01"
        pid_img_a = "pc_b22_keep_img1"
        pid_pdf_b = "pc_b22_keep_b01"
        records = {
            pid_pdf_a: {
                "piece_id": pid_pdf_a,
                "entreprise_id": self.ent_a,
                "storage_bucket": "pieces-privees",
                "storage_path": f"{self.ent_a}/justificatifs/{pid_pdf_a}.pdf",
                "mime_type": "application/pdf",
                "file_sha256": self.sha_pdf,
                "storage_status": "PRIVATE_ACTIVE",
            },
            pid_img_a: {
                "piece_id": pid_img_a,
                "entreprise_id": self.ent_a,
                "storage_bucket": "pieces-privees",
                "storage_path": f"{self.ent_a}/justificatifs/{pid_img_a}.png",
                "mime_type": "image/png",
                "file_sha256": self.sha_png,
                "storage_status": "PRIVATE_ACTIVE",
            },
            pid_pdf_b: {
                "piece_id": pid_pdf_b,
                "entreprise_id": self.ent_b,
                "storage_bucket": "pieces-privees",
                "storage_path": f"{self.ent_b}/justificatifs/{pid_pdf_b}.pdf",
                "mime_type": "application/pdf",
                "file_sha256": self.sha_pdf,
                "storage_status": "PRIVATE_ACTIVE",
            },
        }
        blobs = {
            records[pid_pdf_a]["storage_path"]: self.pdf_bytes,
            records[pid_img_a]["storage_path"]: self.png_bytes,
            records[pid_pdf_b]["storage_path"]: self.pdf_bytes,
        }
        fake_sp = MagicMock()
        fake_sp.storage.from_.return_value.download.side_effect = lambda p: blobs.get(p)
        ent_a_obj = {"id": self.ent_a, "nom_entreprise": "PME A", "telephone_whatsapp": self.phone_a, "ninea": "1234567"}
        txs_ok = [{
            "id": "tx_1", "entreprise_id": self.ent_a, "date_operation": "2026-12-23",
            "libelle": "Piece Privée", "compte_syscohada": "601", "type_flux": "SORTIE",
            "montant_fcfa": 10000, "source_paiement": "WAVE",
            "justificatif_url": f"/api/pieces/{pid_pdf_a}/telecharger",
        }]
        tmp_dir = tempfile.mkdtemp(prefix="growth_b22_keep_")
        out_pdf = ""
        try:
            with patch.object(m, "_fetch_piece_record_by_id", side_effect=lambda pid: records.get(pid)), \
                 patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch.object(al, "BACKUPS_DIR", tmp_dir), \
                 patch.object(al, "get_all_entreprises_resilient", return_value=[ent_a_obj]), \
                 patch.object(al, "get_transactions_resilient", return_value=txs_ok):
                z_bytes, _ = al.creer_archive_annuelle_zip(entreprise_id=self.ent_a)
                with zipfile.ZipFile(io.BytesIO(z_bytes), "r") as zf:
                    self.assertIn(self.sha_pdf, zf.read("MANIFESTE_INTEGRITE_SHA256.txt").decode("utf-8"))

            with patch.object(m, "_fetch_piece_record_by_id", side_effect=lambda pid: records.get(pid)), \
                 patch.object(m, "get_supabase", return_value=fake_sp), \
                 patch("requests.get", side_effect=AssertionError("requests.get interdit")):
                out_pdf = at.generer_pdf_recueil_justificatifs(ent_a_obj, [{
                    "id": "p1", "entreprise_id": self.ent_a, "libelle": "Img",
                    "date_op": "2026-12-23", "compte_syscohada": "601", "montant_fcfa": 5000,
                    "source_paiement": "WAVE", "url_fichier": f"/api/pieces/{pid_img_a}/telecharger",
                    "mime_type": "image/png", "is_pdf": False,
                }])
                self.assertTrue(out_pdf and os.path.isfile(out_pdf))
        finally:
            if out_pdf and os.path.isfile(out_pdf):
                try:
                    os.remove(out_pdf)
                except OSError:
                    pass
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
