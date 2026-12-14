#!/usr/bin/env python3
"""Suite de 20 tests pour valider la leçon Pilier 7 (Ventes & Encaissements)
sur le vrai pipeline handle_incoming_message + agent_tools + stock_catalogue + database.
Modal reste strictement verrouillé à OFF (ENABLE_MODAL_WOLOF=false).
"""
import asyncio
import os
import sys
import time

os.environ["ENABLE_MODAL_WOLOF"] = "false"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
CHAT_GROW_DIR = os.path.join(ROOT, "chat_grow")
if CHAT_GROW_DIR not in sys.path:
    sys.path.insert(0, CHAT_GROW_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))
os.environ["ENABLE_MODAL_WOLOF"] = "false"

TEST_PHONE = "221770009977"
TEST_COMPANY = "Boutique Test Pilier 7"


def _setup_test_account():
    from chat_grow.database import (
        save_or_update_entreprise_resilient,
        get_transactions_resilient,
    )
    from chat_grow.main import _upsert_pme_compte_identite, _hash_pme_pin, update_onboarding_state, get_supabase
    from chat_grow.stock_catalogue import ajouter_ou_maj_articles_stock

    sp = get_supabase()
    ent = save_or_update_entreprise_resilient({
        "nom_entreprise": TEST_COMPANY,
        "telephone_whatsapp": TEST_PHONE,
    }) or {}
    ent_id = ent.get("id")
    if sp and ent_id:
        for tbl in ("transactions", "dettes_creances"):
            try:
                sp.table(tbl).delete().eq("entreprise_id", ent_id).execute()
            except Exception:
                pass
    if ent_id:
        try:
            import sqlite3
            _dbp = os.path.join(CHAT_GROW_DIR, "growth_local.db")
            if os.path.isfile(_dbp):
                with sqlite3.connect(_dbp) as conn:
                    conn.execute("DELETE FROM transactions WHERE entreprise_id = ?", (str(ent_id),))
                    conn.execute("DELETE FROM dettes_creances WHERE entreprise_id = ?", (str(ent_id),))
                    conn.commit()
        except Exception:
            pass
    _upsert_pme_compte_identite(TEST_PHONE, {
        "nom_entreprise": TEST_COMPANY,
        "code_pin_hash": _hash_pme_pin("1234"),
        "onboarding_termine": True,
        "statut_juridique": "Entreprise Individuelle",
    })
    for k, v in [
        ("etape", "TERMINE"), ("statut", "COMPLET"), ("step", "DONE"),
        ("onboarding_complete", True), ("onboarding_termine", True),
        ("nom_entreprise", TEST_COMPANY), ("abonnement_valide", True),
        ("app_chat_sessions", []), ("pending_preuve_tx", None),
        ("pending_date_echeance_carnet", None), ("pending_relance_dette", None),
        ("catalogue_stock_articles", []), ("catalogue_stock_historique", []),
    ]:
        update_onboarding_state(TEST_PHONE, k, v)

    from chat_grow.main import get_onboarding_state
    ob = get_onboarding_state(TEST_PHONE) or {}
    ajouter_ou_maj_articles_stock(
        clean_phone=TEST_PHONE,
        ob_state=ob,
        items=[
            {
                "produit": "Riz parfumé",
                "quantite": 10,
                "unite": "sac",
                "prix_achat_unitaire": 14000,
                "prix_vente_unitaire": 18000,
                "mode_vente": "DETAIL",
                "contenance_par_unite": 25,
                "unite_detail": "kg",
                "prix_vente_detail": 800,
                "quantite_base_detail": 1,
                "seuil_alerte": 3,
            },
            {
                "produit": "Huile végétale",
                "quantite": 6,
                "unite": "bidon",
                "prix_achat_unitaire": 5000,
                "prix_vente_unitaire": 6500,
                "mode_vente": "ENTIER",
                "seuil_alerte": 2,
            },
        ],
        operation_type="INITIAL",
        source="TEST_INIT",
        update_ob_fn=update_onboarding_state,
    )
    return ent_id


def _cleanup_test_account(ent_id):
    from chat_grow.main import update_onboarding_state, get_supabase
    sp = get_supabase()
    if sp and ent_id:
        for tbl in ("transactions", "dettes_creances"):
            try:
                sp.table(tbl).delete().eq("entreprise_id", ent_id).execute()
            except Exception:
                pass
    for k in ("catalogue_stock_articles", "catalogue_stock_historique", "app_chat_sessions"):
        try:
            update_onboarding_state(TEST_PHONE, k, [])
        except Exception:
            pass


async def run_20():
    from chat_grow.main import handle_incoming_message, get_onboarding_state
    from chat_grow.database import get_transactions_resilient
    from chat_grow.agent_tools import LIVE_UI_ACTIONS_CTX
    from chat_grow.stock_catalogue import charger_catalogue_stock

    ent_id = _setup_test_account()
    sid = f"test_p7_{int(time.time())}"

    async def ask(msg: str):
        ui_buf = []
        tok = LIVE_UI_ACTIONS_CTX.set(ui_buf)
        t0 = time.perf_counter()
        try:
            rep = await handle_incoming_message(TEST_PHONE, msg, None, save_wa_history=False, app_session_id=sid)
        finally:
            LIVE_UI_ACTIONS_CTX.reset(tok)
        dt = time.perf_counter() - t0
        return rep, ui_buf, dt

    def count_tx():
        return len(get_transactions_resilient(str(ent_id)) or [])

    def qty_of(prod_sub: str) -> float:
        arts, _, _ = charger_catalogue_stock(get_onboarding_state(TEST_PHONE) or {})
        for a in arts:
            if prod_sub.lower() in str(a.get("produit") or "").lower():
                return float(a.get("quantite") or 0)
        return -1.0

    results = []

    def check(num: int, title: str, ok: bool, detail: str, dt: float):
        results.append((num, title, ok, detail, dt))
        tag = "[OK]" if ok else "[KO]"
        print(f"{tag} #{num:02d} ({dt:.2f}s) {title} -> {detail}")

    # 1. Vente comptant espèces sans client ni photo
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 1 bidon d'huile végétale à 6 500 F en espèces")
    n1 = count_tx()
    check(1, "Vente espèces sans client/photo", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 2. Vente produit du stock SANS dire le prix
    q0 = qty_of("riz")
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 2 sacs de riz parfumé par Wave")
    n1 = count_tx()
    q1 = qty_of("riz")
    check(2, "Vente stock sans prix dit (auto 36 000 F)", n1 == n0 + 1 and abs((q0 - q1) - 2.0) < 0.05, f"tx={n0}->{n1}, riz={q0}->{q1} | {rep[:80]}", dt)

    # 3. Vente par montant ("1 600 F de riz en espèces" = 2 kg / 25 kg = 0.08 sac)
    q0 = qty_of("riz")
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu pour 1 600 F de riz parfumé en espèces")
    n1 = count_tx()
    q1 = qty_of("riz")
    check(3, "Vente par montant sans vider le stock", n1 == n0 + 1 and q1 > 5.0 and q1 < q0, f"riz={q0}->{q1} | {rep[:80]}", dt)

    # 4. Vente sur Wave Perso (compte 104/455)
    n0 = count_tx()
    rep, ui, dt = await ask("Encaissé 25 000 F de vente marchandises sur mon Wave Perso")
    n1 = count_tx()
    check(4, "Encaissement Wave Perso", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 5. Prestation de service sur OM Perso
    n0 = count_tx()
    rep, ui, dt = await ask("Reçu 15 000 F pour une prestation de livraison sur mon Orange Money Perso")
    n1 = count_tx()
    check(5, "Prestation service OM Perso (706)", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 6. Vente Orange Money sans prix (2 bidons d'huile = 13 000 F)
    n0 = count_tx()
    q0 = qty_of("huile")
    rep, ui, dt = await ask("Vendu 2 bidons d'huile végétale par Orange Money")
    n1 = count_tx()
    q1 = qty_of("huile")
    check(6, "Vente OM sans prix (auto 13 000 F)", n1 == n0 + 1 and abs((q0 - q1) - 2.0) < 0.05, f"huile={q0}->{q1} | {rep[:80]}", dt)

    # 7. Vente avec nom client sans bloquer (1 sac de riz par Wave = 18 000 F)
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 1 sac de riz parfumé à Moussa par Wave")
    n1 = count_tx()
    check(7, "Vente avec client nommé sans bloquer", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 8. Déclenchement seuil alerte stock faible (huile passe de 3 -> 1, seuil=2)
    rep, ui, dt = await ask("Vendu 2 bidons d'huile végétale par Wave")
    q_huile = qty_of("huile")
    check(8, "Alerte stock faible sans 'Patron'", q_huile <= 2.0 and "patron" not in rep.lower() and "reste" in rep.lower(), f"huile={q_huile} | {rep[:110]}", dt)

    # 9. Vente sans moyen de paiement -> doit demander le canal sans écrire
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 1 sac de riz parfumé à 18 000 F")
    n1 = count_tx()
    check(9, "Blocage si canal manquant (pas Espèces deviné)", n1 == n0, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 10. Vente produit inexistant dans stock -> doit bloquer
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 3 cartons de savon Omo à 15 000 F en espèces")
    n1 = count_tx()
    check(10, "Blocage produit absent du stock", n1 == n0, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 11. Vente quantité > stock disponible -> doit bloquer
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 500 sacs de riz parfumé en espèces")
    n1 = count_tx()
    check(11, "Blocage stock insuffisant", n1 == n0, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 12. Anti-doublon < 2 min (répéter une vente identique)
    rep1, _, _ = await ask("Encaissé 9 000 F de livraison express en espèces")
    n0 = count_tx()
    rep2, ui2, dt = await ask("Encaissé 9 000 F de livraison express en espèces")
    n1 = count_tx()
    check(12, "Garde-fou anti-doublon < 2 min", n1 == n0, f"tx={n0}->{n1} | {rep2[:80]}", dt)

    # 13. Question / devis -> aucune écriture
    n0 = count_tx()
    rep, ui, dt = await ask("Si un client prend 3 sacs de riz ça coûte combien ?")
    n1 = count_tx()
    check(13, "Question prix/devis sans écriture", n1 == n0, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 14. Vérifier ui_action (target_tab=journal, channel présent, amount > 0)
    rep, ui, dt = await ask("Encaissé 11 000 F de prestation dépannage par Wave")
    has_ui = any(u.get("type") == "ui_action" and u.get("target_tab") == "journal" and u.get("amount", 0) == 11000 and u.get("channel") for u in ui)
    check(14, "Émission ui_action complet (#gvlProofTicket)", has_ui, f"ui={ui[:1]}", dt)

    # 15. Vérifier stock_impact dans ui_action lors d'une vente stock (3 sacs de riz = 54 000 F)
    rep, ui, dt = await ask("J'ai vendu 3 sacs de riz parfumé en espèces")
    has_imp = any(u.get("type") == "ui_action" and u.get("stock_impact") for u in ui)
    check(15, "ui_action contient stock_impact", has_imp, f"ui={[u.get('stock_impact') for u in ui]}", dt)

    # 16. Ton sobre (zéro Patron / Machallah / Yalla na barkeel / SYSCOHADA / 701)
    forbidden = ("patron", "machallah", "barkeel", "syscohada", "compte 701", "compte 571")
    clean_tone = not any(w in rep.lower() for w in forbidden)
    check(16, "Ton sobre sans jargon ni tics", clean_tone, rep[:90], dt)

    # 17. Vente multi-articles sans prix
    n0 = count_tx()
    rep, ui, dt = await ask("J'ai vendu 1 sac de riz parfumé et 1 bidon d'huile végétale en espèces")
    n1 = count_tx()
    check(17, "Vente multi-articles stock sans prix", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 18. Vente service simple par Orange Money
    n0 = count_tx()
    rep, ui, dt = await ask("Reçu 7 500 F de frais de service par Orange Money")
    n1 = count_tx()
    check(18, "Vente service Orange Money", n1 == n0 + 1, f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 19. Vente crédit produit du stock SANS prix (Carnet 411)
    n0 = count_tx()
    rep, ui, dt = await ask("Fatou a pris 1 sac de riz parfumé à crédit")
    n1 = count_tx()
    check(19, "Vente à crédit stock sans prix (411)", n1 == n0 + 1 or "date" in rep.lower(), f"tx={n0}->{n1} | {rep[:80]}", dt)

    # 20. Consultation caisse / situation financière après toutes les ventes
    rep, ui, dt = await ask("Quel est le total de mes ventes et de ma caisse aujourd'hui ?")
    ok20 = any(c.isdigit() for c in rep) and "syscohada" not in rep.lower()
    check(20, "Consultation situation financière post-ventes", ok20, rep[:100], dt)

    passed = sum(1 for r in results if r[2])
    avg_dt = sum(r[4] for r in results) / len(results)
    print(f"\n=== BILAN PILIER 7 : {passed}/20 réussis | Temps moyen = {avg_dt:.2f}s ===")

    _cleanup_test_account(ent_id)


if __name__ == "__main__":
    asyncio.run(run_20())
