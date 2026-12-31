"""Tests isolés Lot P1-C.2-A : Authentification, isolation et validation de POST /api/live/sync-cache."""
import base64
import hashlib
import hmac
import os
import shutil
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["GROWTH_STRICT_TOKEN_AUTH"] = "1"
os.environ["GROWTH_SESSION_SECRET"] = "TestSessionSecret_P1C2A_Strict_32c!"
os.environ["GROWTH_CABINET_SECRET"] = "TestCabinetSecret_P1C2A_Strict_32c!"
os.environ["CREATOR_SECURITY_KEY"] = "TestCreatorKey_P1C2A_Strict_32c!"

from fastapi.testclient import TestClient
from chat_grow import live_pipecat_agent as lpa
from chat_grow import main as m
from chat_grow import notifications_push as np_mod


def _expired_pme_token(phone: str) -> str:
    clean_p = m._normalize_pme_phone_digits(phone)
    exp = int(time.time()) - 120
    epoch = m._get_pme_pin_epoch(clean_p)
    msg = f"{clean_p}:{exp}:{epoch}".encode("utf-8")
    sig = hmac.new(m._get_pme_token_secret(), msg, hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{clean_p}:{exp}:{epoch}:{sig}".encode("utf-8")).decode("ascii")


def run_p1_c2_a_tests():
    tmpdir = tempfile.mkdtemp(prefix="growth_p1c2a_")
    tmp_onb = os.path.join(tmpdir, "onb_p1c2a.json")
    orig_onb = m.ONBOARDING_FILE
    try:
        m.ONBOARDING_FILE = tmp_onb
        mock_inv = MagicMock()
        mock_dirty = MagicMock()
        mock_notif = AsyncMock(return_value=None)

        with ExitStack() as stack:
            stack.enter_context(patch.object(m, "invalidate_dashboard_cache", new=mock_inv))
            stack.enter_context(patch.object(lpa, "mark_live_stock_dirty", new=mock_dirty))
            stack.enter_context(patch.object(np_mod, "enregistrer_et_pousser_notification", new=mock_notif))

            client = TestClient(m.app)
            hdr_a = {"X-Growth-Token": m._sign_pme_session_token("221770001111")}
            hdr_bad = {"X-Growth-Token": "forged.token.p1c2a"}
            hdr_exp = {"X-Growth-Token": _expired_pme_token("221770001111")}

            # 1. Anonyme -> 401
            assert client.post("/api/live/sync-cache", json={"phone": "221770002222", "source": "stock"}).status_code == 401
            assert client.post("/api/live/sync-cache", json={}).status_code == 401

            # 2 & 3. Token forgé / expiré -> 403
            assert client.post("/api/live/sync-cache", headers=hdr_bad, json={"phone": "221770001111", "source": "stock"}).status_code == 403
            assert client.post("/api/live/sync-cache", headers=hdr_exp, json={"phone": "221770001111", "source": "stock"}).status_code == 403

            # 4 & 5. PME A ciblant PME B / téléphone falsifié -> 403
            assert client.post("/api/live/sync-cache", headers=hdr_a, json={"phone": "221770002222", "source": "stock"}).status_code == 403
            assert client.post("/api/live/sync-cache", headers=hdr_a, json={"telephone": "221770002222", "source": "carnets"}).status_code == 403

            # Cookie CSRF : cross-origin -> 403
            assert client.post(
                "/api/live/sync-cache",
                headers={"Cookie": f"growth_pme_auth={hdr_a['X-Growth-Token']}", "Origin": "https://evil.example"},
                json={"source": "stock"},
            ).status_code == 403

            # Source invalide -> 400 sans effet de bord
            assert client.post("/api/live/sync-cache", headers=hdr_a, json={"source": "invalid_src"}).status_code == 400

            # Vérifier zéro effet de bord après tous les refus
            assert mock_inv.call_count == 0
            assert mock_dirty.call_count == 0
            assert mock_notif.call_count == 0
            assert not os.path.exists(tmp_onb)

            # 6 & 7. PME A sur sa propre entreprise avec toutes les sources autorisées -> 200
            for src in ("", "stock", "carnets", "dettes", "credits", "journal"):
                r_ok = client.post("/api/live/sync-cache", headers=hdr_a, json={"phone": "221770001111", "source": src})
                assert r_ok.status_code == 200 and r_ok.json().get("status") == "ok"
                assert r_ok.json().get("phone") == "221770001111"

            # Vérifier que seul le téléphone authentifié 221770001111 a été ciblé
            assert mock_inv.call_count == 6
            assert all(c.kwargs.get("phone") == "221770001111" for c in mock_inv.call_args_list)
            assert mock_dirty.call_count == 6
            assert all(c.args[0] == "221770001111" for c in mock_dirty.call_args_list)
            assert mock_notif.call_count == 6
            assert all(c.args[0] == "221770001111" for c in mock_notif.call_args_list)

        print("ALL_P1_C2_A_LIVE_SYNC_CACHE_AUTH_TESTS_PASSED=100%")
    finally:
        m.ONBOARDING_FILE = orig_onb
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    run_p1_c2_a_tests()
