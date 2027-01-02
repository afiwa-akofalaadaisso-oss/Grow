import os
import ssl
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import httpx

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="sb_exc_test_")
from chat_grow import database as db  # noqa: E402

db.SQLITE_DB_PATH = os.path.join(_TMPDIR, "test_sb_exc.db")
db._SUPABASE_CLIENT = None
db._SUPABASE_INIT_ATTEMPTED = False

os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_SbExc_Min32Chars_01!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_SbExc_Min32Chars_02!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_SbExc_Min32Chars_03!")

from chat_grow import main as m  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class _FakeAPIError(Exception):
    def __init__(self, code: int, msg: str = "api err"):
        super().__init__(msg)
        self.code = code


class TestSupabaseExceptionClassification(unittest.TestCase):
    ENV_KEYS = ("GROWTH_ENV", "ENVIRONMENT", "SUPABASE_STAGING_URL", "SUPABASE_STAGING_KEY", "SUPABASE_URL", "SUPABASE_KEY", "GROWTH_STRICT_TOKEN_AUTH")
    SECRET_SENTINEL = "sb_secret_SENTINEL_DO_NOT_LEAK_999"
    PHONE_A = "880000000001"

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["GROWTH_ENV"] = "staging"
        os.environ.pop("ENVIRONMENT", None)
        os.environ["SUPABASE_STAGING_URL"] = "https://yadwnvxkccgjtkicdfcn.supabase.co"
        os.environ["SUPABASE_STAGING_KEY"] = self.SECRET_SENTINEL
        os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
        self.client = TestClient(m.app)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_01_credential_validation_rejects_malformed_url_and_key_without_leaking(self):
        # Valid non-JWT key accepted
        u, k = db.resolve_supabase_credentials()
        self.assertEqual(u, "https://yadwnvxkccgjtkicdfcn.supabase.co")
        self.assertEqual(k, self.SECRET_SENTINEL)

        for bad_key in (f'"{self.SECRET_SENTINEL}"', f" {self.SECRET_SENTINEL}", f"{self.SECRET_SENTINEL}\n", "clé_non_ascii_é"):
            os.environ["SUPABASE_STAGING_KEY"] = bad_key
            with self.assertRaises(RuntimeError) as ctx:
                db.resolve_supabase_credentials()
            self.assertNotIn(self.SECRET_SENTINEL, str(ctx.exception))

        os.environ["SUPABASE_STAGING_KEY"] = self.SECRET_SENTINEL
        for bad_url in ("http://yadwnvxkccgjtkicdfcn.supabase.co", "https://yadwnvxkccgjtkicdfcn.supabase.co ", '"https://yadwnvxkccgjtkicdfcn.supabase.co"'):
            os.environ["SUPABASE_STAGING_URL"] = bad_url
            with self.assertRaises(RuntimeError):
                db.resolve_supabase_credentials()

    def test_02_exception_classification_matrix_and_no_secret_in_logs(self):
        cases = [
            (httpx.LocalProtocolError("Illegal header"), "client_or_header", None),
            (httpx.InvalidURL("bad url"), "client_or_header", None),
            (UnicodeEncodeError("ascii", "é", 0, 1, "bad"), "client_or_header", None),
            (httpx.ConnectError("dns fail"), "dns_or_connect", None),
            (ssl.SSLError("tls handshake failed"), "tls", None),
            (httpx.ConnectTimeout("connect timeout"), "timeout", None),
            (httpx.ReadTimeout("read timeout"), "timeout", None),
            (_FakeAPIError(401), "http_response", 401),
            (_FakeAPIError(403), "http_response", 403),
            (_FakeAPIError(500), "http_response", 500),
            (RuntimeError("unexpected"), "unknown", None),
        ]
        for exc, exp_stage, exp_status in cases:
            with self.assertLogs("growth.supabase", level="WARNING") as cm:
                st, etype, hstat = db.log_supabase_error("test.op", "postgrest", exc)
            self.assertEqual(st, exp_stage)
            self.assertEqual(hstat, exp_status)
            joined = "\n".join(cm.output)
            self.assertNotIn(self.SECRET_SENTINEL, joined)
            self.assertNotIn(self.PHONE_A, joined)
            self.assertNotIn("Bearer", joined)

    def test_03_sync_record_and_identite_upsert_never_false_positive_or_leak(self):
        self.assertFalse(m._sync_supabase_record("courriers.upsert", lambda: (_ for _ in ()).throw(httpx.ConnectError("dns"))))
        self.assertTrue(m._sync_supabase_record("courriers.upsert", lambda: None))

        fake_sp = MagicMock()
        fake_sp.table.return_value.upsert.return_value.execute.side_effect = _FakeAPIError(401)
        with patch.object(m, "get_supabase", return_value=fake_sp), \
             self.assertLogs("growth.supabase", level="WARNING") as cm:
            m._upsert_pme_compte_identite(self.PHONE_A, {"nom_entreprise": "Test PME"})
        joined = "\n".join(cm.output)
        self.assertIn("stage=http_response", joined)
        self.assertIn("status=401", joined)
        self.assertNotIn(self.PHONE_A, joined)
        self.assertNotIn(self.SECRET_SENTINEL, joined)

    def test_04_carnet_dettes_503_on_supabase_failure_and_200_when_healthy(self):
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            tok_a = m._sign_pme_session_token(self.PHONE_A)

        fake_sp_err = MagicMock()
        fake_sp_err.table.return_value.select.return_value.eq.return_value.order.return_value.execute.side_effect = httpx.ConnectTimeout("timeout")
        with patch.object(m, "get_supabase", return_value=fake_sp_err), \
             patch.object(m, "get_or_create_entreprise", return_value={"id": "ent-a", "nom_entreprise": "Test A"}), \
             patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            r_503 = self.client.get("/api/carnet-dettes", headers={"X-Growth-Token": tok_a})
        self.assertEqual(r_503.status_code, 503)
        self.assertEqual(r_503.json().get("code"), "SUPABASE_UNAVAILABLE")
        self.assertEqual(r_503.json().get("stage"), "timeout")

        fake_sp_ok = MagicMock()
        fake_sp_ok.table.return_value.select.return_value.eq.return_value.order.return_value.execute.return_value.data = []
        with patch.object(m, "get_supabase", return_value=fake_sp_ok), \
             patch.object(m, "get_or_create_entreprise", return_value={"id": "ent-a", "nom_entreprise": "Test A"}), \
             patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            r_200 = self.client.get("/api/carnet-dettes", headers={"X-Growth-Token": tok_a})
        self.assertEqual(r_200.status_code, 200)
        self.assertEqual(r_200.json().get("items"), [])


if __name__ == "__main__":
    unittest.main()
