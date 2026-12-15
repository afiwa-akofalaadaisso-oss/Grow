"""Tests de non-régression verrouillant le flux rapide Encaissements / Ventes Live."""

import inspect
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def test_imports_and_locked_prompt():
    import chat_grow.live_pipecat_agent as lpa
    import chat_grow.main as main_mod

    prompt = lpa._build_locked_system_prompt("Test PME")
    assert "Carine Akofa ADAISSO" in prompt
    assert "RÉPONSE INSTANTANÉE À L'APPEL" in prompt
    assert callable(main_mod.get_onboarding_state)
    assert callable(main_mod.finaliser_operation_locale)


def test_live_fast_sales_and_nonblocking_lock():
    import chat_grow.live_pipecat_agent as lpa
    import chat_grow.main as main_mod

    src_lpa = inspect.getsource(lpa.run_gemini_native_live_session)
    assert "enregistrer_vente_direct" in src_lpa
    assert "Behavior.NON_BLOCKING" in src_lpa
    assert "_persist_sale_bg" in src_lpa
    assert "from chat_grow.database import get_onboarding_state" not in src_lpa

    src_fin = inspect.getsource(main_mod.finaliser_operation_locale)
    assert "_need_treso_f" in src_fin
    assert "threading.Thread" in src_fin


def test_stock_guardrail_blocks_insufficient():
    from chat_grow.stock_catalogue import KEY_ARTICLES, verifier_garde_fou_stock_vente

    ob_fake = {
        KEY_ARTICLES: [
            {"produit": "Riz parfumé", "quantite": 1, "unite": "sac", "prix_vente_unitaire": 25000}
        ]
    }
    res_bad = verifier_garde_fou_stock_vente(
        ob_fake,
        articles_vendus=[{"produit": "Riz parfumé", "quantite": 5, "unite": "sac"}],
    )
    assert res_bad.get("status") == "STOCK_INSUFFISANT"

    res_ok = verifier_garde_fou_stock_vente(
        ob_fake,
        articles_vendus=[{"produit": "Riz parfumé", "quantite": 1, "unite": "sac"}],
    )
    assert res_ok.get("status") != "STOCK_INSUFFISANT"


if __name__ == "__main__":
    test_imports_and_locked_prompt()
    test_live_fast_sales_and_nonblocking_lock()
    test_stock_guardrail_blocks_insufficient()
    print("ALL_LIVE_SALES_LOCK_TESTS_PASSED")
