import asyncio
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="sched_iso_test_")
from chat_grow import database as db  # noqa: E402

db.SQLITE_DB_PATH = os.path.join(_TMPDIR, "test_sched_iso.db")
db._SUPABASE_CLIENT = None
db._SUPABASE_INIT_ATTEMPTED = False

from chat_grow import main as m  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class TestStagingSchedulerIsolation(unittest.TestCase):
    ENV_KEYS = (
        "GROWTH_ENV",
        "ENVIRONMENT",
        "GROWTH_DISABLE_SCHEDULER",
        "GROWTH_STRICT_TOKEN_AUTH",
        "SUPABASE_STAGING_URL",
        "SUPABASE_STAGING_KEY",
        "SUPABASE_URL",
        "SUPABASE_KEY",
    )

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _run_startup(self):
        asyncio.run(m.start_scheduler())

    def _run_shutdown(self):
        asyncio.run(m.stop_background_sync())

    def test_a_production_scheduler_active(self):
        os.environ["GROWTH_ENV"] = "production"
        os.environ.pop("ENVIRONMENT", None)
        os.environ.pop("GROWTH_DISABLE_SCHEDULER", None)
        self.assertFalse(m._is_background_scheduler_disabled())

        fake_sched = MagicMock()
        fake_sched.running = False
        created_coros = []

        def _fake_create_task(coro):
            created_coros.append(coro)
            coro.close()
            return MagicMock()

        with patch.object(m, "scheduler", fake_sched), \
             patch.object(m, "flush_sync_queue") as mock_flush, \
             patch("chat_grow.database._wake_sync_worker") as mock_wake, \
             patch.object(m.asyncio, "create_task", side_effect=_fake_create_task):
            self._run_startup()

        self.assertEqual(fake_sched.add_job.call_count, 18)
        fake_sched.start.assert_called_once()
        self.assertEqual(len(created_coros), 1)
        mock_flush.assert_called_once()
        mock_wake.assert_called_once()

    def test_b_staging_scheduler_disabled_and_sync_preserved(self):
        for disable_flag in (None, "1"):
            if disable_flag is None:
                os.environ.pop("GROWTH_DISABLE_SCHEDULER", None)
            else:
                os.environ["GROWTH_DISABLE_SCHEDULER"] = disable_flag
            os.environ["GROWTH_ENV"] = "staging"
            os.environ.pop("ENVIRONMENT", None)
            self.assertTrue(m._is_background_scheduler_disabled())

            fake_sched = MagicMock()
            fake_sched.running = False
            with patch.object(m, "scheduler", fake_sched), \
                 patch.object(m, "flush_sync_queue") as mock_flush, \
                 patch("chat_grow.database._wake_sync_worker") as mock_wake, \
                 patch.object(m.asyncio, "create_task") as mock_task, \
                 patch.object(m, "send_whatsapp_text_and_audio") as mock_wa:
                self._run_startup()

            fake_sched.add_job.assert_not_called()
            fake_sched.start.assert_not_called()
            mock_task.assert_not_called()
            mock_wa.assert_not_called()
            mock_flush.assert_called_once()
            mock_wake.assert_called_once()

    def test_c_invalid_env_fail_closed_and_disable_flag(self):
        os.environ["GROWTH_ENV"] = "invalid_env_xyz"
        os.environ.pop("GROWTH_DISABLE_SCHEDULER", None)
        self.assertTrue(m._is_background_scheduler_disabled())
        with self.assertRaises(RuntimeError):
            db.resolve_supabase_credentials()

        fake_sched = MagicMock()
        fake_sched.running = False
        with patch.object(m, "scheduler", fake_sched), \
             patch.object(m, "flush_sync_queue"), \
             patch("chat_grow.database._wake_sync_worker"), \
             patch.object(m.asyncio, "create_task") as mock_task:
            self._run_startup()
        fake_sched.add_job.assert_not_called()
        fake_sched.start.assert_not_called()
        mock_task.assert_not_called()

        # GROWTH_DISABLE_SCHEDULER=1 even in production disables scheduler
        os.environ["GROWTH_ENV"] = "production"
        os.environ["GROWTH_DISABLE_SCHEDULER"] = "1"
        self.assertTrue(m._is_background_scheduler_disabled())

    def test_f_contradictory_environments_fail_closed(self):
        os.environ.pop("GROWTH_DISABLE_SCHEDULER", None)
        for g_val, e_val in (("production", "staging"), ("staging", "production")):
            os.environ["GROWTH_ENV"] = g_val
            os.environ["ENVIRONMENT"] = e_val
            self.assertTrue(m._is_background_scheduler_disabled())
            self.assertTrue(db.is_external_outbound_blocked())
            self.assertEqual(db.get_allowed_supabase_host(), "")
            with self.assertRaises(RuntimeError):
                db.resolve_supabase_credentials()

        # Coherent aliases (production + prod) remain allowed
        os.environ["GROWTH_ENV"] = "production"
        os.environ["ENVIRONMENT"] = "prod"
        self.assertFalse(m._is_background_scheduler_disabled())
        self.assertFalse(db.is_external_outbound_blocked())

    def test_d_shutdown_stops_running_scheduler_and_sync_worker(self):
        fake_sched = MagicMock()
        fake_sched.running = True
        with patch.object(m, "scheduler", fake_sched), \
             patch("chat_grow.database.stop_sync_worker") as mock_stop:
            self._run_shutdown()
        fake_sched.shutdown.assert_called_once_with(wait=False)
        mock_stop.assert_called_once()

        # When not running, shutdown is not called, stop_sync_worker still called
        fake_sched2 = MagicMock()
        fake_sched2.running = False
        with patch.object(m, "scheduler", fake_sched2), \
             patch("chat_grow.database.stop_sync_worker") as mock_stop2:
            self._run_shutdown()
        fake_sched2.shutdown.assert_not_called()
        mock_stop2.assert_called_once()

        # Exception in scheduler.shutdown does not block stop_sync_worker
        fake_sched3 = MagicMock()
        fake_sched3.running = True
        fake_sched3.shutdown.side_effect = RuntimeError("boom")
        with patch.object(m, "scheduler", fake_sched3), \
             patch("chat_grow.database.stop_sync_worker") as mock_stop3:
            self._run_shutdown()
        mock_stop3.assert_called_once()

    def test_e_local_dev_test_active_and_routes_non_regression(self):
        os.environ.pop("GROWTH_DISABLE_SCHEDULER", None)
        for env_name in ("", "local", "dev", "development", "test"):
            os.environ["GROWTH_ENV"] = env_name
            self.assertFalse(m._is_background_scheduler_disabled(), f"Expected active for {env_name!r}")

        os.environ["GROWTH_ENV"] = "staging"
        os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
        client = TestClient(m.app)
        r_unauth = client.get("/api/carnet-dettes")
        self.assertIn(r_unauth.status_code, (401, 403))
        r_cab = client.get("/api/audit-comptable/piece?phone=221770000001&tx_id=tx-1")
        self.assertEqual(r_cab.status_code, 403)


if __name__ == "__main__":
    unittest.main()
