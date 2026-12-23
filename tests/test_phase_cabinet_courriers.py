"""Tests Phase Messagerie Bidirectionnelle Cabinet <-> PME : routes /api/cabinet/courriers*."""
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
os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_PhaseCabCour_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_PhaseCabCour_Min32Chars_02!")

from fastapi.testclient import TestClient
from chat_grow import main as m
import chat_grow.database as cg_db
import database as plain_db


class TestPhaseCabinetCourriers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(m.app)
        cls.phone_a = "221770009301"
        cls.phone_b = "221770009302"
        cls.phone_ghost = "221770009399"
        cls.ent_a = "ent-cab-a"
        cls.ent_b = "ent-cab-b"
        cls.pdf_ok = b"%PDF-1.4\n%CABINET_COURRIER\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
        cls.sha_ok = hashlib.sha256(cls.pdf_ok).hexdigest()

    def _resolve_ent_id(self, phone):
        p = m._normalize_pme_phone_digits(phone)
        if p == self.phone_a:
            return self.ent_a
        if p == self.phone_b:
            return self.ent_b
        return None

    def test_01_cabinet_courriers_auth_scope_csrf_and_bidirectional_flow(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_cab_cour_")
        tmp_db = os.path.join(tmp_dir, "cab.db")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        blobs = {}
        sp_rows = []
        ob_mem = {}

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

        try:
            with patch.object(m, "get_supabase", return_value=_FakeSp()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "get_entreprise_by_phone_resilient", return_value={}), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochCab1"), \
                 patch.object(m, "get_onboarding_state", side_effect=lambda ph, *a, **kw: ob_mem.get(ph, {})), \
                 patch.object(m, "update_onboarding_state", side_effect=lambda ph, k, v: ob_mem.setdefault(ph, {}).__setitem__(k, v)), \
                 patch("chat_grow.database.charger_registre_comptables", return_value={
                     "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a, self.phone_ghost]},
                     "cab_b@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_b]},
                 }):
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a, self.phone_ghost])
                cab_b = m._sign_cabinet_session_token("cab_b@test.sn", [self.phone_b])
                tok_a = m._sign_pme_session_token(self.phone_a)
                tok_b = m._sign_pme_session_token(self.phone_b)

                # 1. Cabinet non authentifié -> 401
                self.assertEqual(self.client.get(f"/api/cabinet/courriers?phone={self.phone_a}").status_code, 401)
                self.assertEqual(
                    self.client.post("/api/cabinet/courriers/envoyer", data={"phone": self.phone_a, "titre": "Test"}).status_code,
                    401,
                )

                # 2. Téléphone invalide -> 400
                self.assertEqual(
                    self.client.get("/api/cabinet/courriers?phone=123", headers={"X-Growth-Cabinet-Token": cab_a}).status_code,
                    400,
                )
                self.assertEqual(
                    self.client.post("/api/cabinet/courriers/envoyer", headers={"X-Growth-Cabinet-Token": cab_a}, data={"phone": "abc", "titre": "T"}).status_code,
                    400,
                )

                # 3. PME hors périmètre -> 403
                self.assertEqual(
                    self.client.get(f"/api/cabinet/courriers?phone={self.phone_b}", headers={"X-Growth-Cabinet-Token": cab_a}).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.post("/api/cabinet/courriers/envoyer", headers={"X-Growth-Cabinet-Token": cab_a}, data={"phone": self.phone_b, "titre": "Vol"}).status_code,
                    403,
                )

                # 4. Entreprise inexistante (même dans le scope) -> 404
                self.assertEqual(
                    self.client.get(f"/api/cabinet/courriers?phone={self.phone_ghost}", headers={"X-Growth-Cabinet-Token": cab_a}).status_code,
                    404,
                )
                self.assertEqual(
                    self.client.post("/api/cabinet/courriers/envoyer", headers={"X-Growth-Cabinet-Token": cab_a}, data={"phone": self.phone_ghost, "titre": "Ghost"}).status_code,
                    404,
                )

                # 5. Protection CSRF sur cookie sans Origin -> 403
                c_csrf = TestClient(m.app)
                c_csrf.cookies.set("growth_partner_auth", cab_a)
                r_csrf = c_csrf.post(
                    "/api/cabinet/courriers/envoyer",
                    headers={"sec-fetch-site": "cross-site"},
                    data={"phone": self.phone_a, "titre": "CSRF"},
                )
                self.assertEqual(r_csrf.status_code, 403)

                # 6. Fichier invalide & trop volumineux -> 400
                r_bad_f = self.client.post(
                    "/api/cabinet/courriers/envoyer",
                    headers={"X-Growth-Cabinet-Token": cab_a},
                    data={"phone": self.phone_a, "titre": "Fake"},
                    files={"file": ("fake.pdf", b"<script>x</script>", "application/pdf")},
                )
                self.assertEqual(r_bad_f.status_code, 400)

                big_pdf = b"%PDF-1.4\n" + (b"A" * (10 * 1024 * 1024 + 10))
                r_big = self.client.post(
                    "/api/cabinet/courriers/envoyer",
                    headers={"X-Growth-Cabinet-Token": cab_a},
                    data={"phone": self.phone_a, "titre": "Big"},
                    files={"file": ("big.pdf", big_pdf, "application/pdf")},
                )
                self.assertEqual(r_big.status_code, 400)

                # 7. Envoi Cabinet autorisé avec pièce jointe -> 200, notif interne, visible côté PME & Cabinet
                r_send_file = self.client.post(
                    "/api/cabinet/courriers/envoyer",
                    headers={"X-Growth-Cabinet-Token": cab_a},
                    data={"phone": self.phone_a, "titre": "Etat Financier 2026", "message": "À vérifier", "periode": "2026"},
                    files={"file": ("etat.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_send_file.status_code, 200, r_send_file.text)
                j_file = r_send_file.json()
                self.assertEqual(j_file["status"], "ok")
                self.assertTrue(j_file["cloud_synced"])
                self.assertTrue(j_file["notified"])
                cid_file = j_file["courrier_id"]
                self.assertEqual(j_file["file_url"], f"/api/pme/courriers/{cid_file}/telecharger")

                # 8. Envoi Cabinet texte sans pièce jointe -> 200
                r_send_txt = self.client.post(
                    "/api/cabinet/courriers/envoyer",
                    headers={"X-Growth-Cabinet-Token": cab_a},
                    data={"phone": self.phone_a, "titre": "Rappel TVA", "message": "Merci d'envoyer les factures."},
                )
                self.assertEqual(r_send_txt.status_code, 200, r_send_txt.text)
                self.assertEqual(r_send_txt.json()["status"], "ok")
                self.assertTrue(r_send_txt.json()["notified"])

                # Notifications internes présentes pour PME A uniquement
                from chat_grow import notifications_push as np_mod
                self.assertGreaterEqual(len((ob_mem.get(self.phone_a) or {}).get(np_mod.KEY_NOTIFS_LOG) or []), 1)
                self.assertNotIn(self.phone_b, ob_mem)

                # 9. La PME A voit les 2 courriers et télécharge la pièce ; PME B et Cabinet B refusés (403)
                r_pme_list = self.client.get(f"/api/pme/courriers?phone={self.phone_a}", headers={"X-Growth-Token": tok_a})
                self.assertEqual(r_pme_list.status_code, 200)
                self.assertEqual(len(r_pme_list.json()["items"]), 2)
                self.assertEqual(
                    self.client.get(j_file["file_url"], headers={"X-Growth-Token": tok_a}).content,
                    self.pdf_ok,
                )
                self.assertEqual(
                    self.client.get(j_file["file_url"], headers={"X-Growth-Token": tok_b}).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(j_file["file_url"], headers={"X-Growth-Cabinet-Token": cab_b}).status_code,
                    403,
                )

                # 10. Réponse PME A -> visible côté Cabinet A via GET /api/cabinet/courriers et téléchargeable
                r_pme_reply = self.client.post(
                    "/api/pme/courriers/envoyer",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "titre": "Réponse PME A", "message": "Voici la quittance"},
                    files={"file": ("quittance.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_pme_reply.status_code, 200, r_pme_reply.text)
                cid_reply = r_pme_reply.json()["id"]

                r_cab_list = self.client.get(f"/api/cabinet/courriers?phone={self.phone_a}", headers={"X-Growth-Cabinet-Token": cab_a})
                self.assertEqual(r_cab_list.status_code, 200)
                cab_items = r_cab_list.json()["items"]
                self.assertEqual(len(cab_items), 3)
                self.assertTrue(any(it["id"] == cid_reply and it["direction"] == "FROM_PME" for it in cab_items))
                self.assertEqual(
                    self.client.get(f"/api/pme/courriers/{cid_reply}/telecharger", headers={"X-Growth-Cabinet-Token": cab_a}).status_code,
                    200,
                )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_02_cabinet_send_total_db_failure_returns_503(self):
        def _broken_sqlite():
            raise sqlite3.OperationalError("SQLite down")

        class _TableFail:
            def select(self, *a, **kw):
                return self

            def eq(self, *a, **kw):
                return self

            def limit(self, *a, **kw):
                return self

            def upsert(self, row):
                return self

            def execute(self):
                raise RuntimeError("Supabase down")

        class _SpFail:
            def __init__(self):
                self.storage = self

            def from_(self, b):
                return self

            def upload(self, **kw):
                return {"path": "ok"}

            def remove(self, paths):
                return []

            def table(self, t):
                return _TableFail()

        with patch.object(m, "get_supabase", return_value=_SpFail()), \
             patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
             patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
             patch.object(m, "_resolve_entreprise_id_for_phone", return_value=self.ent_a), \
             patch("chat_grow.database.charger_registre_comptables", return_value={
                 "cab_a@test.sn": {"statut_validation": "valide", "pme_phones": [self.phone_a]},
             }):
            cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])
            r_txt_fail = self.client.post(
                "/api/cabinet/courriers/envoyer",
                headers={"X-Growth-Cabinet-Token": cab_a},
                data={"phone": self.phone_a, "titre": "Echec texte"},
            )
            self.assertEqual(r_txt_fail.status_code, 503)

            r_file_fail = self.client.post(
                "/api/cabinet/courriers/envoyer",
                headers={"X-Growth-Cabinet-Token": cab_a},
                data={"phone": self.phone_a, "titre": "Echec fichier"},
                files={"file": ("doc.pdf", self.pdf_ok, "application/pdf")},
            )
            self.assertEqual(r_file_fail.status_code, 503)

    def test_03_pme_courriers_send_orphan_cleanup_and_partial_failures(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_pme_cour_clean_")
        tmp_db = os.path.join(tmp_dir, "pme.db")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        def _broken_sqlite():
            raise sqlite3.OperationalError("sqlite locked")

        blobs = {}
        removed_paths = []
        sp_rows = []
        state = {"fail_upload": False, "fail_db": False}

        class _FakeBucket:
            def upload(self, path, file, file_options=None):
                if state["fail_upload"]:
                    raise RuntimeError("Storage upload down")
                blobs[path] = bytes(file)
                return {"path": path}

            def download(self, path):
                return blobs.get(path)

            def remove(self, paths):
                for p in paths:
                    removed_paths.append(p)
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
                if self._ups is not None:
                    if state["fail_db"]:
                        raise RuntimeError("Supabase DB down")
                    sp_rows[:] = [r for r in sp_rows if r.get("id") != self._ups.get("id")]
                    sp_rows.append(self._ups)
                    res = MagicMock()
                    res.data = [self._ups]
                    return res
                res = MagicMock()
                out = list(sp_rows)
                for k, v in self._eqs.items():
                    out = [r for r in out if str(r.get(k) or "") == str(v)]
                res.data = out
                return res

        class _FakeSp:
            def __init__(self):
                self.storage = self

            def from_(self, bname):
                return _FakeBucket()

            def table(self, tname):
                return _FakeTable(tname)

        try:
            with patch.object(m, "get_supabase", return_value=_FakeSp()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochPme3"):
                tok_a = m._sign_pme_session_token(self.phone_a)

                # 1. Échec SQLite + Échec Supabase DB -> nettoyage de l'objet Storage orphelin + 503
                state["fail_upload"] = False
                state["fail_db"] = True
                with patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite):
                    r_both_fail = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Orphelin"},
                        files={"file": ("orp.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_both_fail.status_code, 503)
                    self.assertEqual(len(blobs), 0)
                    self.assertEqual(len(removed_paths), 1)
                    self.assertEqual(len(sp_rows), 0)

                # 2. Échec SQLite mais succès Supabase -> conservation du document + téléchargement fonctionnel
                removed_paths.clear()
                state["fail_db"] = False
                with patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite):
                    r_sp_only = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Cloud seul"},
                        files={"file": ("cloud.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_sp_only.status_code, 200)
                    b2 = r_sp_only.json()
                    self.assertEqual(b2["status"], "ok")
                    self.assertTrue(b2["cloud_synced"])
                    self.assertFalse(b2["sqlite_synced"])
                    self.assertEqual(len(removed_paths), 0)
                    self.assertEqual(len(blobs), 1)

                    r_dl2 = self.client.get(
                        f"/api/pme/courriers/{b2['id']}/telecharger",
                        headers={"X-Growth-Token": tok_a},
                    )
                    self.assertEqual(r_dl2.status_code, 200)
                    self.assertEqual(r_dl2.content, self.pdf_ok)

                # 3. Échec Supabase DB mais succès SQLite -> partial_local_only conservé
                state["fail_db"] = True
                with patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn):
                    r_sql_only = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "SQLite seul"},
                        files={"file": ("sql.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_sql_only.status_code, 200)
                    b3 = r_sql_only.json()
                    self.assertEqual(b3["status"], "partial_local_only")
                    self.assertFalse(b3["cloud_synced"])
                    self.assertTrue(b3["sqlite_synced"])
                    self.assertEqual(len(removed_paths), 0)

                    r_dl3 = self.client.get(
                        f"/api/pme/courriers/{b3['id']}/telecharger",
                        headers={"X-Growth-Token": tok_a},
                    )
                    self.assertEqual(r_dl3.status_code, 200)
                    self.assertEqual(r_dl3.content, self.pdf_ok)

                # 4. Échec Storage + Échec DB totale -> fallback local nettoyé, aucun enregistrement
                state["fail_upload"] = True
                state["fail_db"] = True
                with patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite):
                    r_st_fail = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Storage fail"},
                        files={"file": ("fail.pdf", self.pdf_ok, "application/pdf")},
                    )
                    self.assertEqual(r_st_fail.status_code, 503)
                    # Aucun fichier local résiduel dans tmp_priv
                    leftover = [fn for _, _, fns in os.walk(tmp_priv) for fn in fns]
                    self.assertEqual(leftover, [])

                # 5. Envoi texte seul (sans pièce jointe)
                state["fail_upload"] = False
                state["fail_db"] = False
                with patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn):
                    r_txt = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Texte seul PME", "message": "Bonjour Cabinet"},
                    )
                    self.assertEqual(r_txt.status_code, 200)
                    b5 = r_txt.json()
                    self.assertEqual(b5["status"], "ok")
                    self.assertEqual(b5["file_url"], "")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_04_pme_courrier_notifies_authorized_cabinet_only(self):
        tmp_dir = tempfile.mkdtemp(prefix="growth_pme_notif_")
        tmp_db = os.path.join(tmp_dir, "notif.db")
        tmp_priv = os.path.join(tmp_dir, "priv")
        os.makedirs(tmp_priv, exist_ok=True)

        def _tmp_conn():
            c = sqlite3.connect(tmp_db, timeout=10.0, check_same_thread=False)
            c.row_factory = sqlite3.Row
            return c

        def _broken_sqlite():
            raise sqlite3.OperationalError("sqlite down")

        blobs = {}
        sp_rows = []
        ob_mem = {}
        cab_a_phone = "221770008801"
        cab_b_phone = "221770008802"
        cab_c_phone = "221770008803"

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

        class _SpDbFail(_FakeSp):
            def table(self, tname):
                t = _FakeTable(tname)
                def _fail_exec():
                    raise RuntimeError("DB down")
                t.execute = _fail_exec
                return t

        def _fake_ent(phone):
            p = m._normalize_pme_phone_digits(phone)
            if p == self.phone_a:
                return {"id": self.ent_a, "nom": "Alpha SARL"}
            if p == self.phone_b:
                return {"id": self.ent_b, "nom": "Beta SUARL"}
            return {}

        reg_mock = {
            "cab_a@test.sn": {"statut_validation": "valide", "telephone": cab_a_phone, "pme_phones": [self.phone_a]},
            "cab_a_dup@test.sn": {"statut_validation": "valide", "telephone": cab_a_phone, "pme_phones": [self.phone_a]},
            "cab_b@test.sn": {"statut_validation": "valide", "telephone": cab_b_phone, "pme_phones": [self.phone_b]},
            "cab_c@test.sn": {"statut_validation": "valide", "telephone": cab_c_phone, "pme_phones": []},
        }

        try:
            with patch.object(m, "get_supabase", return_value=_FakeSp()), \
                 patch.object(m, "_COURRIER_PRIVATE_DIR", tmp_priv), \
                 patch.object(cg_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(plain_db, "get_sqlite_conn", side_effect=_tmp_conn), \
                 patch.object(m, "_resolve_entreprise_id_for_phone", side_effect=self._resolve_ent_id), \
                 patch.object(m, "get_entreprise_by_phone_resilient", side_effect=_fake_ent), \
                 patch.object(m, "_get_pme_pin_epoch", return_value="epochNotif4"), \
                 patch.object(m, "get_onboarding_state", side_effect=lambda ph, *a, **kw: ob_mem.get(ph, {})), \
                 patch.object(m, "update_onboarding_state", side_effect=lambda ph, k, v: ob_mem.setdefault(ph, {}).__setitem__(k, v)), \
                 patch("chat_grow.database.charger_registre_comptables", return_value=reg_mock):
                tok_a = m._sign_pme_session_token(self.phone_a)
                tok_b = m._sign_pme_session_token(self.phone_b)
                cab_a = m._sign_cabinet_session_token("cab_a@test.sn", [self.phone_a])
                cab_c = m._sign_cabinet_session_token("cab_c@test.sn", [])

                # 1. PME A envoie un courrier avec pièce jointe -> Cabinet A notifié (1 seule fois malgré cab_a_dup), B et C non
                r_a = self.client.post(
                    "/api/pme/courriers/envoyer",
                    headers={"X-Growth-Token": tok_a},
                    data={"phone": self.phone_a, "titre": "Quittance TVA A", "message": "Voici la quittance"},
                    files={"file": ("tva.pdf", self.pdf_ok, "application/pdf")},
                )
                self.assertEqual(r_a.status_code, 200)
                ba = r_a.json()
                self.assertTrue(ba["notified"])
                self.assertEqual(ba["notified_count"], 1)

                logs_a = ob_mem.get(cab_a_phone, {}).get("pme_notifications_log", [])
                self.assertEqual(len(logs_a), 1)
                self.assertEqual(logs_a[0]["category"], "COURRIERS")
                self.assertIn("Alpha SARL", logs_a[0]["title"])
                self.assertIn("Quittance TVA A", logs_a[0]["body"])
                self.assertEqual(logs_a[0]["meta"]["courrier_id"], ba["id"])
                self.assertEqual(ob_mem.get(cab_b_phone, {}).get("pme_notifications_log", []), [])
                self.assertEqual(ob_mem.get(cab_c_phone, {}).get("pme_notifications_log", []), [])

                # Cabinet A accède bien au courrier ; Cabinet C refusé (403)
                r_cab_a = self.client.get(f"/api/cabinet/courriers?phone={self.phone_a}", headers={"X-Growth-Cabinet-Token": cab_a})
                self.assertEqual(r_cab_a.status_code, 200)
                self.assertTrue(any(it["id"] == ba["id"] for it in r_cab_a.json()["items"]))
                self.assertEqual(
                    self.client.get(f"/api/cabinet/courriers?phone={self.phone_a}", headers={"X-Growth-Cabinet-Token": cab_c}).status_code,
                    403,
                )

                # 2. PME B envoie un courrier texte seul -> Cabinet B notifié, Cabinet C toujours vide
                r_b = self.client.post(
                    "/api/pme/courriers/envoyer",
                    headers={"X-Growth-Token": tok_b},
                    data={"phone": self.phone_b, "titre": "Question Bilan B", "message": "Texte seul"},
                )
                self.assertEqual(r_b.status_code, 200)
                bb = r_b.json()
                self.assertTrue(bb["notified"])
                logs_b = ob_mem.get(cab_b_phone, {}).get("pme_notifications_log", [])
                self.assertEqual(len(logs_b), 1)
                self.assertIn("Beta SUARL", logs_b[0]["title"])
                self.assertIn("Question Bilan B", logs_b[0]["body"])
                self.assertEqual(ob_mem.get(cab_c_phone, {}).get("pme_notifications_log", []), [])

                # 3. Absence de doublons lors d'un rappel du helper avec le même cid
                n_dup = m._notify_authorized_cabinets_for_pme_courrier(self.phone_a, self.ent_a, ba["id"], "Quittance TVA A", "2026-12-23T16:30:00")
                self.assertEqual(n_dup, 0)
                self.assertEqual(len(ob_mem.get(cab_a_phone, {}).get("pme_notifications_log", [])), 1)

                # 4. Échec du système de notification -> courrier enregistré quand même, notified=False
                with patch("chat_grow.notifications_push.enregistrer_notification_locale", side_effect=RuntimeError("notif down")):
                    r_nfail = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Sans notif OK"},
                    )
                    self.assertEqual(r_nfail.status_code, 200)
                    bnf = r_nfail.json()
                    self.assertFalse(bnf["notified"])
                    self.assertEqual(bnf["notified_count"], 0)
                    r_cab_a2 = self.client.get(f"/api/cabinet/courriers?phone={self.phone_a}", headers={"X-Growth-Cabinet-Token": cab_a})
                    self.assertTrue(any(it["id"] == bnf["id"] for it in r_cab_a2.json()["items"]))

                # 5. Échec d'enregistrement du courrier -> 503 et aucune notification créée
                count_before = len(ob_mem.get(cab_a_phone, {}).get("pme_notifications_log", []))
                with patch.object(m, "get_supabase", return_value=_SpDbFail()), \
                     patch.object(cg_db, "get_sqlite_conn", side_effect=_broken_sqlite), \
                     patch.object(plain_db, "get_sqlite_conn", side_effect=_broken_sqlite):
                    r_dbfail = self.client.post(
                        "/api/pme/courriers/envoyer",
                        headers={"X-Growth-Token": tok_a},
                        data={"phone": self.phone_a, "titre": "Ne doit pas notifier"},
                    )
                    self.assertEqual(r_dbfail.status_code, 503)
                self.assertEqual(len(ob_mem.get(cab_a_phone, {}).get("pme_notifications_log", [])), count_before)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
