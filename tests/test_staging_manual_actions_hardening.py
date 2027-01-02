import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="manual_hardening_test_")
from chat_grow import database as db  # noqa: E402

db.SQLITE_DB_PATH = os.path.join(_TMPDIR, "test_manual_hardening.db")
db._SUPABASE_CLIENT = None
db._SUPABASE_INIT_ATTEMPTED = False

os.environ.setdefault("GROWTH_SESSION_SECRET", "TestSessionSecret_ManualHardening_32Chars!")
os.environ.setdefault("GROWTH_CABINET_SECRET", "TestCabinetSecret_ManualHardening_32Chars!")
os.environ.setdefault("CREATOR_SECURITY_KEY", "TestCreatorKey_ManualHardening_32Chars!")

from chat_grow import main as m  # noqa: E402
from chat_grow import whatsapp_features as wf  # noqa: E402
from chat_grow import notifications_push as npush  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class TestStagingManualActionsHardening(unittest.TestCase):
    ENV_KEYS = (
        "GROWTH_ENV",
        "ENVIRONMENT",
        "GROWTH_STRICT_TOKEN_AUTH",
        "GROWTH_BLOCK_EXTERNAL_OUTBOUND",
        "WHATSAPP_TOKEN",
        "PHONE_NUMBER_ID",
        "PAYTECH_API_KEY",
        "PAYTECH_API_SECRET",
        "WAVE_API_KEY",
        "GROWTH_WHATSAPP_OTP_ONLY",
    )

    PHONE_A = "221779990101"
    PHONE_B = "221779990102"

    def setUp(self):
        self._saved_env = {k: os.environ.get(k) for k in self.ENV_KEYS}
        os.environ["GROWTH_ENV"] = "staging"
        os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
        os.environ.pop("ENVIRONMENT", None)
        os.environ.pop("GROWTH_BLOCK_EXTERNAL_OUTBOUND", None)
        self.client = TestClient(m.app)

    def tearDown(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _tok(self, phone: str) -> str:
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            return m._sign_pme_session_token(phone)

    def test_01_external_whatsapp_and_push_blocked_in_staging_even_with_creds(self):
        os.environ["WHATSAPP_TOKEN"] = "fake_meta_token_0000"
        os.environ["PHONE_NUMBER_ID"] = "1234567890"
        self.assertTrue(db.is_external_outbound_blocked())
        self.assertEqual(m._get_wa_creds(), (None, None))
        self.assertEqual(wf.get_whatsapp_credentials(), (None, ""))

        # Creator relance in staging must NOT hit Meta HTTP session
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "_get_meta_http_session") as mock_meta:
            r = self.client.post(
                "/api/createur/relancer-utilisateur",
                json={"telephone": self.PHONE_A, "nom_entreprise": "Test A", "message": "Hello"},
            )
            self.assertEqual(r.status_code, 200)
            mock_meta.assert_not_called()

        # Web push blocked in staging even with fake subscription
        import asyncio
        fake_ob = {"pme_push_enabled": True, "push_subscriptions": [{"endpoint": "https://push.example/sub", "keys": {"p256dh": "x", "auth": "y"}}]}
        with patch.object(npush.httpx, "AsyncClient") as mock_httpx:
            res_push = asyncio.run(
                npush.envoyer_web_push_entreprise(self.PHONE_A, {"title": "t"}, lambda p: fake_ob, lambda *a: None)
            )
            self.assertTrue(res_push.get("blocked_staging"))
            self.assertEqual(res_push.get("sent"), 0)
            mock_httpx.assert_not_called()

    def test_02_wave_checkout_blocked_in_staging_and_auth_enforced(self):
        os.environ["PAYTECH_API_KEY"] = "fake_pt_key"
        os.environ["PAYTECH_API_SECRET"] = "fake_pt_sec"
        os.environ["WAVE_API_KEY"] = "fake_wave_key"

        # Unauthenticated rejected
        r_unauth = self.client.post("/api/pme/abonnement/wave-checkout", json={"phone": self.PHONE_A, "pack_id": "250min"})
        self.assertIn(r_unauth.status_code, (401, 403))

        # Cross-tenant rejected
        tok_a = self._tok(self.PHONE_A)
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            r_cross = self.client.post(
                "/api/pme/abonnement/wave-checkout",
                headers={"X-Growth-Token": tok_a},
                json={"phone": self.PHONE_B, "pack_id": "250min"},
            )
        self.assertEqual(r_cross.status_code, 403)

        # Authenticated PME A in staging -> simulated, zero external HTTP call
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"), \
             patch.object(m.httpx, "AsyncClient") as mock_httpx:
            r_ok = self.client.post(
                "/api/pme/abonnement/wave-checkout",
                headers={"X-Growth-Token": tok_a},
                json={"phone": self.PHONE_A, "pack_id": "250min"},
            )
            self.assertEqual(r_ok.status_code, 200)
            body = r_ok.json()
            self.assertEqual(body.get("status"), "simulated_staging")
            self.assertTrue(body.get("external_call_blocked"))
            mock_httpx.assert_not_called()

    def test_03_notifications_auth_and_cross_tenant_isolation(self):
        tok_a = self._tok(self.PHONE_A)
        endpoints_post = [
            ("/api/pme/push/test", {"phone": self.PHONE_A, "category": "STOCK"}),
            ("/api/pme/notifications/log-client", {"phone": self.PHONE_A, "title": "T"}),
            ("/api/pme/notifications/mark-read", {"phone": self.PHONE_A, "all": True}),
        ]

        # Unauthenticated -> 401
        self.assertEqual(self.client.get(f"/api/pme/notifications?phone={self.PHONE_A}").status_code, 401)
        for ep, payload in endpoints_post:
            r = self.client.post(ep, json=payload)
            self.assertEqual(r.status_code, 401, f"Expected 401 for {ep}")

        # Cross-tenant PME A -> PME B -> 403
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            self.assertEqual(
                self.client.get(f"/api/pme/notifications?phone={self.PHONE_B}", headers={"X-Growth-Token": tok_a}).status_code,
                403,
            )
            for ep, payload in endpoints_post:
                p_b = {**payload, "phone": self.PHONE_B}
                r = self.client.post(ep, headers={"X-Growth-Token": tok_a}, json=p_b)
                self.assertEqual(r.status_code, 403, f"Expected 403 cross-tenant for {ep}")

        # Authenticated PME A -> 200
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"), \
             patch.object(m, "get_onboarding_state", return_value={}), \
             patch.object(m, "update_onboarding_state", return_value=True):
            r_get = self.client.get(f"/api/pme/notifications?phone={self.PHONE_A}", headers={"X-Growth-Token": tok_a})
            self.assertEqual(r_get.status_code, 200)
            r_push = self.client.post(
                "/api/pme/push/test",
                headers={"X-Growth-Token": tok_a},
                json={"phone": self.PHONE_A, "category": "STOCK"},
            )
            self.assertEqual(r_push.status_code, 200)
            self.assertTrue(r_push.json().get("blocked_staging"))

    def test_04_test_webhook_and_reset_blocked_and_auth(self):
        # /api/test-webhook without creator -> 403
        r_no_auth = self.client.post("/api/test-webhook", json={"phone": self.PHONE_A, "amount": 1000})
        self.assertEqual(r_no_auth.status_code, 403)

        # /api/test-webhook in production or unknown env -> 403 even for creator
        for bad_env in ("production", "unknown_env_99"):
            os.environ["GROWTH_ENV"] = bad_env
            with patch.object(m, "check_creator_access", return_value=True):
                r_bad = self.client.post("/api/test-webhook", json={"phone": self.PHONE_A, "amount": 1000})
                self.assertEqual(r_bad.status_code, 403)

        # /api/test-webhook in staging with creator -> simulated, no external call
        os.environ["GROWTH_ENV"] = "staging"
        with patch.object(m, "check_creator_access", return_value=True), \
             patch.object(m, "executer_simulation_test_webhook") as mock_sim:
            r_st = self.client.post("/api/test-webhook", json={"phone": self.PHONE_A, "amount": 1000})
            self.assertEqual(r_st.status_code, 200)
            self.assertEqual(r_st.json().get("status"), "simulated_staging")
            mock_sim.assert_not_called()

        # /api/createur/reinitialiser-donnees-test blocked in staging, production, unknown
        for env_val in ("staging", "production", "unknown_env_99"):
            os.environ["GROWTH_ENV"] = env_val
            with patch.object(m, "check_creator_access", return_value=True), \
                 patch("chat_grow.database.reinitialiser_donnees_plateforme_a_zero") as mock_reset:
                r_rst = self.client.post("/api/createur/reinitialiser-donnees-test")
                self.assertEqual(r_rst.status_code, 403)
                mock_reset.assert_not_called()

    def test_05_production_behavior_preserved(self):
        os.environ["GROWTH_ENV"] = "production"
        os.environ["WHATSAPP_TOKEN"] = "prod_wa_token_test"
        os.environ["PHONE_NUMBER_ID"] = "987654321"
        self.assertFalse(db.is_external_outbound_blocked())
        self.assertEqual(m._get_wa_creds(), ("prod_wa_token_test", "987654321"))
        self.assertEqual(wf.get_whatsapp_credentials(), ("prod_wa_token_test", "987654321"))

    def test_06_push_toggle_subscribe_unsubscribe_auth_csrf_and_isolation(self):
        tok_a = self._tok(self.PHONE_A)
        sub_ok = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc123", "keys": {"p256dh": "k", "auth": "a"}}
        routes = [
            ("/api/pme/push/toggle", {"phone": self.PHONE_A, "enabled": False}),
            ("/api/pme/push/subscribe", {"phone": self.PHONE_A, "subscription": sub_ok}),
            ("/api/pme/push/unsubscribe", {"phone": self.PHONE_A, "endpoint": sub_ok["endpoint"]}),
        ]

        # Unauthenticated -> 401
        for ep, payload in routes:
            r = self.client.post(ep, json=payload)
            self.assertEqual(r.status_code, 401, f"Expected 401 on {ep}")

        # Cross-tenant PME A -> PME B -> 403
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            for ep, payload in routes:
                r = self.client.post(ep, headers={"X-Growth-Token": tok_a}, json={**payload, "phone": self.PHONE_B})
                self.assertEqual(r.status_code, 403, f"Expected 403 cross-tenant on {ep}")

        # Cookie without Origin (CSRF) -> 403
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"):
            self.client.cookies.set("growth_pme_auth", tok_a)
            try:
                for ep, payload in routes:
                    r = self.client.post(ep, json=payload)
                    self.assertEqual(r.status_code, 403, f"Expected 403 CSRF on {ep}")
            finally:
                self.client.cookies.clear()

        # Authenticated PME A -> 200
        with patch.object(m, "_get_pme_pin_epoch", return_value="ep1"), \
             patch.object(m, "update_onboarding_state", return_value=True), \
             patch.object(m, "enregistrer_abonnement_push", return_value=1), \
             patch.object(m, "supprimer_abonnement_push", return_value=0):
            for ep, payload in routes:
                r = self.client.post(ep, headers={"X-Growth-Token": tok_a}, json=payload)
                self.assertEqual(r.status_code, 200, f"Expected 200 for {ep}: {r.text}")


if __name__ == "__main__":
    unittest.main()
