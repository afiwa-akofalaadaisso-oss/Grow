import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="proxy_env_test_")
from chat_grow import database as db  # noqa: E402

db.SQLITE_DB_PATH = os.path.join(_TMPDIR, "test_proxy_env.db")
db._SUPABASE_CLIENT = None
db._SUPABASE_INIT_ATTEMPTED = False

from chat_grow import main as m  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class _FakeHttpResp:
    def __init__(self, status_code=200, content=b"%PDF-1.4\n%%EOF\n", content_type="application/pdf"):
        self.status_code = status_code
        self.content = content
        self.headers = {"content-type": content_type}


class TestStagingSupabaseProxyEnv(unittest.TestCase):
    ENV_KEYS = (
        "GROWTH_ENV",
        "ENVIRONMENT",
        "SUPABASE_STAGING_URL",
        "SUPABASE_STAGING_KEY",
        "SUPABASE_URL",
        "SUPABASE_KEY",
    )

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        self.client = TestClient(m.app)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _set_staging_env(self, with_prod_fallback_trap=True):
        os.environ["GROWTH_ENV"] = "staging"
        os.environ.pop("ENVIRONMENT", None)
        os.environ["SUPABASE_STAGING_URL"] = "https://yadwnvxkccgjtkicdfcn.supabase.co"
        os.environ["SUPABASE_STAGING_KEY"] = "test_staging_key_not_real_0000000000"
        if with_prod_fallback_trap:
            os.environ["SUPABASE_URL"] = "https://axfrvtkvzdtrucnvkqsf.supabase.co"
            os.environ["SUPABASE_KEY"] = "test_prod_key_trap_0000000000"
        else:
            os.environ.pop("SUPABASE_URL", None)
            os.environ.pop("SUPABASE_KEY", None)

    def _make_httpx_mock(self):
        mock_cli = MagicMock()
        mock_cli.get = AsyncMock(return_value=_FakeHttpResp())
        mock_cm = MagicMock()
        mock_cm.__aenter__ = AsyncMock(return_value=mock_cli)
        mock_cm.__aexit__ = AsyncMock(return_value=False)
        return mock_cli, mock_cm

    def test_helper_fail_closed_and_no_arbitrary_domains(self):
        self._set_staging_env(with_prod_fallback_trap=True)
        self.assertEqual(db.get_allowed_supabase_host(), "yadwnvxkccgjtkicdfcn.supabase.co")

        os.environ["SUPABASE_STAGING_URL"] = "https://arbitrary.supabase.co"
        self.assertEqual(db.get_allowed_supabase_host(), "")

        os.environ["SUPABASE_STAGING_URL"] = "https://yadwnvxkccgjtkicdfcn.supabase.co.evil.com"
        self.assertEqual(db.get_allowed_supabase_host(), "")

        os.environ["SUPABASE_STAGING_URL"] = "https://yadwnvxkccgjtkicdfcn.supabase.co"
        os.environ.pop("SUPABASE_STAGING_KEY", None)
        self.assertEqual(db.get_allowed_supabase_host(), "")

    def test_admin_dossier_piece_staging_and_rejections(self):
        self._set_staging_env(with_prod_fallback_trap=True)
        staging_url = "https://yadwnvxkccgjtkicdfcn.supabase.co/storage/v1/object/sign/pieces/a.pdf"
        prod_url = "https://axfrvtkvzdtrucnvkqsf.supabase.co/storage/v1/object/sign/pieces/a.pdf"
        bad_urls = [
            prod_url,
            "https://evil.example.com/a.pdf",
            "https://yadwnvxkccgjtkicdfcn.supabase.co.evil.com/a.pdf",
            "https:///nohost/a.pdf",
        ]

        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "get_onboarding_state", return_value={"ninea_url": staging_url}), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_ok = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(mock_cli.get.await_count, 1)

        for bad in bad_urls:
            mock_cli, mock_cm = self._make_httpx_mock()
            with patch.object(m, "check_creator_access", return_value=True), \
                 patch.object(m, "get_onboarding_state", return_value={"ninea_url": bad}), \
                 patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
                r_bad = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
                self.assertEqual(r_bad.status_code, 403, f"Expected 403 for {bad}")
                self.assertEqual(mock_cli.get.await_count, 0)

        # Unauthorized creator -> 403 and no external HTTP request
        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_creator_access", return_value=False), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_unauth = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
            self.assertEqual(r_unauth.status_code, 403)
            self.assertEqual(mock_cli.get.await_count, 0)

    def test_audit_comptable_piece_staging_and_rejections(self):
        self._set_staging_env(with_prod_fallback_trap=True)
        staging_url = "https://yadwnvxkccgjtkicdfcn.supabase.co/storage/v1/object/sign/pieces/b.pdf"
        bad_urls = [
            "https://axfrvtkvzdtrucnvkqsf.supabase.co/storage/v1/object/sign/pieces/b.pdf",
            "https://evil.example.com/b.pdf",
            "https://yadwnvxkccgjtkicdfcn.supabase.co.evil.com/b.pdf",
            "https:///nohost/b.pdf",
        ]

        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_audit_comptable_access", return_value=True), \
             patch("chat_grow.database.get_entreprise_by_phone_resilient", return_value={"id": "ent-1"}), \
             patch("chat_grow.database.get_transactions_resilient", return_value=[{"id": "tx-1", "libelle": "Test", "justificatif_url": staging_url}]), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_ok = self.client.get("/api/audit-comptable/piece?phone=221770000001&tx_id=tx-1")
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(mock_cli.get.await_count, 1)

        for bad in bad_urls:
            mock_cli, mock_cm = self._make_httpx_mock()
            with patch.object(m, "check_audit_comptable_access", return_value=True), \
                 patch("chat_grow.database.get_entreprise_by_phone_resilient", return_value={"id": "ent-1"}), \
                 patch("chat_grow.database.get_transactions_resilient", return_value=[{"id": "tx-1", "libelle": "Test", "justificatif_url": bad}]), \
                 patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
                r_bad = self.client.get("/api/audit-comptable/piece?phone=221770000001&tx_id=tx-1")
                self.assertEqual(r_bad.status_code, 403, f"Expected 403 for {bad}")
                self.assertEqual(mock_cli.get.await_count, 0)

        # Unauthorized audit comptable -> 403 and no external HTTP request
        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_audit_comptable_access", return_value=False), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_unauth = self.client.get("/api/audit-comptable/piece?phone=221770000001&tx_id=tx-1")
            self.assertEqual(r_unauth.status_code, 403)
            self.assertEqual(mock_cli.get.await_count, 0)

    def test_storage_bucket_path_and_production_non_regression(self):
        # 1. Private piece via /api/pieces/{id} -> storage_bucket + storage_path
        self._set_staging_env(with_prod_fallback_trap=True)
        rec = {"id": "piece_1", "storage_bucket": "pieces-privees", "storage_path": "ent-1/p.pdf"}
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "get_onboarding_state", return_value={"ninea_url": "/api/pieces/piece_1"}), \
             patch.object(m, "_fetch_piece_record_by_id", return_value=rec), \
             patch.object(m, "_read_piece_file_bytes", return_value=(b"%PDF-1.4\n%%EOF\n", "application/pdf")):
            r_p1 = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
            self.assertEqual(r_p1.status_code, 200)

        with patch.object(m, "check_audit_comptable_access", return_value=True), \
             patch("chat_grow.database.get_entreprise_by_phone_resilient", return_value={"id": "ent-1"}), \
             patch("chat_grow.database.get_transactions_resilient", return_value=[{"id": "tx-1", "libelle": "Test", "justificatif_url": "/api/pieces/piece_1"}]), \
             patch.object(m, "_fetch_piece_record_by_id", return_value=rec), \
             patch.object(m, "_read_piece_file_bytes", return_value=(b"%PDF-1.4\n%%EOF\n", "application/pdf")):
            r_p2 = self.client.get("/api/audit-comptable/piece?phone=221770000001&tx_id=tx-1")
            self.assertEqual(r_p2.status_code, 200)

        # 2. Production behavior unchanged when GROWTH_ENV=production
        os.environ["GROWTH_ENV"] = "production"
        os.environ["SUPABASE_URL"] = "https://axfrvtkvzdtrucnvkqsf.supabase.co"
        os.environ["SUPABASE_KEY"] = "test_prod_key_0000000000"
        self.assertEqual(db.get_allowed_supabase_host(), "axfrvtkvzdtrucnvkqsf.supabase.co")

        prod_url = "https://axfrvtkvzdtrucnvkqsf.supabase.co/storage/v1/object/sign/pieces/p.pdf"
        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "get_onboarding_state", return_value={"ninea_url": prod_url}), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_prod_ok = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
            self.assertEqual(r_prod_ok.status_code, 200)

        mock_cli, mock_cm = self._make_httpx_mock()
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "get_onboarding_state", return_value={"ninea_url": "https://yadwnvxkccgjtkicdfcn.supabase.co/a.pdf"}), \
             patch.object(m.httpx, "AsyncClient", return_value=mock_cm):
            r_prod_rej = self.client.get("/api/admin/dossier-fiscal/piece?phone=221770000001&ref=ob:ninea_url")
            self.assertEqual(r_prod_rej.status_code, 403)
            self.assertEqual(mock_cli.get.await_count, 0)


if __name__ == "__main__":
    unittest.main()
