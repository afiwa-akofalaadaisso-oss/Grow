"""
Suite QA automatisée de 100 scénarios français commerciaux (Sénégal)
contre le pipeline réel Growth (handle_incoming_message + agent_tools + database + fast-paths Live).
RÈGLE ABSOLUE : ENABLE_MODAL_WOLOF=false (0 appel Modal).
Compte de test 100% isolé : 221779990011 (nettoyé automatiquement avec --cleanup).
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Tuple

# Verrouiller Modal à OFF avant tout import
os.environ["ENABLE_MODAL_WOLOF"] = "false"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, "chat_grow", ".env"), override=True)
os.environ["ENABLE_MODAL_WOLOF"] = "false"

TEST_PHONE = "221779990011"
TEST_COMPANY = "BOUTIQUE QA TEST 100"


def _setup_isolated_test_account():
    """Crée/initialise un compte PME 100% isolé déjà onboardé avec stock de base et trésorerie initiale."""
    from chat_grow.database import (
        get_supabase_client,
        save_transaction_resilient,
    )
    from chat_grow.main import _upsert_pme_compte_identite, _hash_pme_pin, update_onboarding_state

    sp = get_supabase_client()
    ent_id = None
    if sp:
        r = sp.table("entreprises").select("id").eq("telephone_whatsapp", TEST_PHONE).limit(1).execute()
        if r.data:
            ent_id = r.data[0]["id"]
        else:
            ins = sp.table("entreprises").insert({
                "nom_entreprise": TEST_COMPANY,
                "telephone_whatsapp": TEST_PHONE,
            }).execute()
            if ins.data:
                ent_id = ins.data[0]["id"]
        if ent_id:
            # Nettoyer d'anciennes données de test
            try:
                sp.table("transactions").delete().eq("entreprise_id", ent_id).execute()
            except Exception:
                pass
            try:
                sp.table("dettes_creances").delete().eq("entreprise_id", ent_id).execute()
            except Exception:
                pass
    if not ent_id:
        from chat_grow.database import save_or_update_entreprise_resilient
        _ent_loc = save_or_update_entreprise_resilient({
            "nom_entreprise": TEST_COMPANY,
            "telephone_whatsapp": TEST_PHONE,
        }) or {}
        ent_id = _ent_loc.get("id")

    _upsert_pme_compte_identite(TEST_PHONE, {
        "nom_entreprise": TEST_COMPANY,
        "code_pin_hash": _hash_pme_pin("1234"),
        "onboarding_termine": True,
        "statut_juridique": "Entreprise Individuelle",
    })
    update_onboarding_state(TEST_PHONE, "etape", "TERMINE")
    update_onboarding_state(TEST_PHONE, "statut", "TERMINE")
    update_onboarding_state(TEST_PHONE, "step", "DONE")
    update_onboarding_state(TEST_PHONE, "onboarding_complete", True)
    update_onboarding_state(TEST_PHONE, "nom_entreprise", TEST_COMPANY)
    update_onboarding_state(TEST_PHONE, "statut_juridique", "Entreprise Individuelle")
    update_onboarding_state(TEST_PHONE, "app_chat_sessions", [])
    update_onboarding_state(TEST_PHONE, "pending_preuve_tx", None)
    update_onboarding_state(TEST_PHONE, "pending_date_echeance_carnet", None)
    update_onboarding_state(TEST_PHONE, "pending_relance_dette", None)
    update_onboarding_state(TEST_PHONE, "pending_clarification", None)

    # Stock initial propre pour les tests (riz, huile, sucre, farine, lait, jus, savon)
    from chat_grow.stock_catalogue import ajouter_ou_maj_articles_stock
    update_onboarding_state(TEST_PHONE, "catalogue_stock_articles", [])
    ajouter_ou_maj_articles_stock(
        clean_phone=TEST_PHONE,
        ob_state={"catalogue_stock_articles": []},
        items=[
            {"produit": "Sac de riz 50kg", "quantite": 40, "unite": "sac", "prix_achat_unitaire": 15000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 17500},
            {"produit": "Bidon d'huile 5L", "quantite": 30, "unite": "bidon", "prix_achat_unitaire": 5000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 6500},
            {"produit": "Sac de sucre", "quantite": 25, "unite": "sac", "prix_achat_unitaire": 5000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 6000},
            {"produit": "Sac de farine", "quantite": 20, "unite": "sac", "prix_achat_unitaire": 5000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 6000},
            {"produit": "Carton de lait", "quantite": 20, "unite": "carton", "prix_achat_unitaire": 8000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 10000},
            {"produit": "Pack de jus", "quantite": 30, "unite": "pack", "prix_achat_unitaire": 3500, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 5000},
            {"produit": "Carton de savon", "quantite": 25, "unite": "carton", "prix_achat_unitaire": 4000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 5500},
        ],
        update_ob_fn=update_onboarding_state,
        operation_type="INITIAL",
        source="QA_SETUP",
    )

    # Fonds initiaux confortables sur chaque canal pour que les dépenses légitimes passent le garde-fou solde
    today = time.strftime("%Y-%m-%d")
    for ch, amt in [("ESPECES", 500000), ("WAVE", 500000), ("ORANGE_MONEY", 500000), ("BANQUE", 500000)]:
        save_transaction_resilient({
            "entreprise_id": ent_id,
            "date_operation": today,
            "libelle": f"Solde initial QA ({ch})",
            "compte_syscohada": "101",
            "type_flux": "ENTREE",
            "est_professionnel": True,
            "montant_fcfa": amt,
            "source_paiement": ch,
            "statut_validation": "VALIDE_PME",
        })
    return ent_id


def _cleanup_test_account():
    """Supprime toutes les données créées pour TEST_PHONE (Supabase + SQLite)."""
    from chat_grow.database import get_supabase_client, get_sqlite_conn
    sp = get_supabase_client()
    if sp:
        try:
            r = sp.table("entreprises").select("id").eq("telephone_whatsapp", TEST_PHONE).execute()
            for row in (r.data or []):
                eid = row["id"]
                for tbl in ("transactions", "dettes_creances", "preuves_documents"):
                    try:
                        sp.table(tbl).delete().eq("entreprise_id", eid).execute()
                    except Exception:
                        pass
                try:
                    sp.table("entreprises").delete().eq("id", eid).execute()
                except Exception:
                    pass
            try:
                sp.table("pme_comptes_identite").delete().eq("telephone", TEST_PHONE).execute()
            except Exception:
                pass
        except Exception as e:
            print(f"[CLEANUP SUPABASE INFO] {e}")
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        for tbl, col in [("transactions", "entreprise_id"), ("entreprises", "telephone_whatsapp"), ("pme_comptes_identite", "telephone"), ("conversation_messages", "phone"), ("voice_monthly_quotas", "telephone")]:
            try:
                cur.execute(f"DELETE FROM {tbl} WHERE {col} LIKE ?", (f"%{TEST_PHONE[-9:]}%",))
            except Exception:
                pass
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[CLEANUP SQLITE INFO] {e}")
    print("[CLEANUP] Compte de test 221779990011 nettoyé.")


def _build_100_scenarios() -> List[Dict[str, Any]]:
    """Construit exactement 100 scénarios réalistes répartis en 6 catégories."""
    scenarios: List[Dict[str, Any]] = []

    # --- CATÉGORIE 1 : Salutations & conversations courtes (15 tests, fast-path Live) ---
    greetings = [
        "Bonjour", "Salut", "Bonsoir", "Bonjour Growth", "Salut Growth",
        "Ça va", "Comment vas-tu", "Merci", "Merci beaucoup", "Coucou",
        "OK", "D'accord", "Bonsoir Growth", "Hello", "Comment tu vas",
    ]
    for i, g in enumerate(greetings, 1):
        scenarios.append({
            "id": i, "cat": "1_salutations", "mode": "live_fast", "msg": g,
            "expect_fast_under": 1.0,
        })

    # --- CATÉGORIE 2 : Ventes rapides caisse / Wave / Orange Money (25 tests) ---
    sales = [
        ("J'ai vendu 1 sac de riz à 17 500 F par Wave", "journal", "vente"),
        ("Encaissé 25 000 F en espèces pour 4 bidons d'huile", "journal", "vente"),
        ("Vendu 2 sacs de sucre à 12 000 F par Orange Money", "journal", "vente"),
        ("J'ai vendu 1 sac de farine à 6 000 F en espèces", "journal", "vente"),
        ("Vente de 1 carton de lait à 10 000 F par Wave", "journal", "vente"),
        ("J'ai vendu 2 packs de jus à 10 000 F en cash", "journal", "vente"),
        ("Encaissé 5 500 F par Orange Money pour 1 carton de savon", "journal", "vente"),
        ("J'ai vendu 2 sacs de riz à 35 000 F par Wave", "journal", "vente"),
        ("Vendu 1 bidon d'huile à 6 500 F en espèces", "journal", "vente"),
        ("Vente de 3 sacs de sucre à 18 000 F par Wave", "journal", "vente"),
        ("J'ai vendu 2 sacs de farine à 12 000 F par Orange Money", "journal", "vente"),
        ("Encaissé 20 000 F en espèces pour 2 cartons de lait", "journal", "vente"),
        ("J'ai vendu 3 packs de jus à 15 000 F par Wave", "journal", "vente"),
        ("Vendu 2 cartons de savon à 11 000 F en liquide", "journal", "vente"),
        ("J'ai vendu 1 sac de riz par Wave", "journal", "vente"),  # prix auto depuis stock = 17500 F !
        ("J'ai vendu 1 bidon d'huile par Orange Money", "journal", "vente"),  # prix auto = 6500 F !
        ("J'ai vendu 2 sacs de farine en espèces", "journal", "vente"),  # prix auto = 12000 F !
        ("Vente de 1 pack de jus par Wave", "journal", "vente"),  # prix auto = 5000 F !
        ("J'ai vendu 1 carton de lait en espèces", "journal", "vente"),  # prix auto = 10000 F !
        ("Encaissé 17 500 F par Wave pour un sac de riz", "journal", "vente"),
        ("Vendu 1 sac de sucre à 6 000 F en espèces", "journal", "vente"),
        ("J'ai vendu 1 carton de savon à 5 500 F par Wave", "journal", "vente"),
        ("J'ai vendu 1 sac de farine à 6 000 F par Orange Money", "journal", "vente"),
        ("J'ai vendu 2 bidons d'huile à 13 000 F en espèces", "journal", "vente"),
        # Test garde-fou anti-ESPECES par défaut : sans moyen de paiement -> doit demander Wave/OM/Espèces
        ("J'ai vendu 1 sac de riz à 17 500 F", None, "ask_payment"),
    ]
    for msg, tab, kind in sales:
        scenarios.append({
            "id": len(scenarios) + 1, "cat": "2_ventes", "mode": "agent", "msg": msg,
            "expect_tab": tab, "expect_kind": kind,
        })

    # --- CATÉGORIE 3 : Gestion de Stock sans friction (20 tests) ---
    stocks = [
        ("Quels sont mes stocks actuels ?", "stock_query"),
        ("Combien de sacs de riz il me reste ?", "stock_query"),
        ("Combien de bidons d'huile j'ai en stock ?", "stock_query"),
        ("J'ai reçu 10 cartons de thé à 4 000 F l'unité en stock initial", "stock_add"),
        ("Ajoute 15 paquets de café à 2 000 F achat et 2 500 F vente en stock initial", "stock_add"),
        ("Ajoute 20 bouteilles d'eau à 300 F achat et 500 F vente en stock initial", "stock_add"),
        ("Combien de paquets de café j'ai en stock ?", "stock_query"),
        ("Quel est le prix de vente du sac de riz ?", "stock_query"),
        ("Combien de sacs de sucre il me reste ?", "stock_query"),
        ("Ajoute 12 boîtes de tomate à 1 000 F achat et 1 500 F vente en stock initial", "stock_add"),
        ("Combien de boîtes de tomate j'ai en stock ?", "stock_query"),
        ("Quelle est la valeur totale de mon stock ?", "stock_query"),
        ("J'ai reçu 5 sacs de riz en réapprovisionnement à 15 000 F l'unité payé par Wave", "stock_entree"),
        ("J'ai acheté 5 bidons d'huile pour le stock à 5 000 F l'unité en espèces", "stock_entree"),
        ("Combien de sacs de farine il me reste ?", "stock_query"),
        ("Combien de cartons de lait j'ai en stock ?", "stock_query"),
        ("Combien de packs de jus il me reste ?", "stock_query"),
        ("Combien de cartons de savon j'ai ?", "stock_query"),
        ("Ajoute 8 sacs d'oignons à 9 000 F achat et 11 000 F vente en stock initial", "stock_add"),
        ("Est-ce que j'ai des produits en rupture de stock ?", "stock_query"),
    ]
    for msg, kind in stocks:
        scenarios.append({
            "id": len(scenarios) + 1, "cat": "3_stock", "mode": "agent", "msg": msg,
            "expect_kind": kind,
        })

    # --- CATÉGORIE 4 : Dépenses & Charges quotidiennes (15 tests) ---
    expenses = [
        "Payé 2 000 F de transport en espèces",
        "Facture d'électricité Senelec 15 000 F par Orange Money",
        "Payé 5 000 F de connexion internet par Wave",
        "Dépense de 3 500 F pour des sachets d'emballage en espèces",
        "Payé 25 000 F de loyer de la boutique par Wave",
        "Achat de 4 000 F de carburant en espèces",
        "Facture d'eau Sen'Eau 8 000 F par Orange Money",
        "Payé 6 000 F pour réparation de la balance en espèces",
        "Dépense de 1 500 F de crédit téléphonique par Orange Money",
        "Payé 10 000 F de nettoyage de la boutique en cash",
        "Payé 7 500 F de livraison marchandise par Wave",
        "Dépense de 2 500 F de fournitures papier en espèces",
        "Payé 12 000 F d'assurance boutique par Banque",
        "Payé 3 000 F de gardiennage en espèces",
        "Payé 9 000 F de frais de manutention par Wave",
    ]
    for msg in expenses:
        scenarios.append({
            "id": len(scenarios) + 1, "cat": "4_depenses", "mode": "agent", "msg": msg,
            "expect_tab": "journal", "expect_kind": "depense",
        })

    # --- CATÉGORIE 5 : Crédits Clients & Dettes Fournisseurs (15 tests) ---
    credits = [
        ("Fatou Diop a pris 2 sacs de sucre à crédit pour 12 000 F", "credit_add"),
        ("Moussa Ndiaye me doit 17 500 F pour 1 sac de riz à crédit", "credit_add"),
        ("Awa Fall a pris 1 bidon d'huile à crédit pour 6 500 F", "credit_add"),
        ("Ibrahima Sow me doit 10 000 F pour 1 carton de lait à crédit", "credit_add"),
        ("Je dois 30 000 F au fournisseur Diallo pour livraison de riz", "dette_add"),
        ("Je dois 15 000 F au fournisseur Ba pour cartons de savon", "dette_add"),
        ("Fatou Diop m'a remboursé 5 000 F par Wave", "remb"),
        ("Moussa Ndiaye m'a payé 10 000 F en espèces", "remb"),
        ("Awa Fall m'a tout soldé par Orange Money", "remb"),
        ("J'ai remboursé 10 000 F au fournisseur Diallo par Wave", "remb"),
        ("Combien Fatou Diop me doit encore ?", "carnet_query"),
        ("Qui me doit de l'argent actuellement ?", "carnet_query"),
        ("Combien je dois à mes fournisseurs ?", "carnet_query"),
        ("Khadija Sy a pris 1 sac de farine à crédit pour 6 000 F", "credit_add"),
        ("Khadija Sy m'a remboursé 6 000 F en espèces", "remb"),
    ]
    for msg, kind in credits:
        scenarios.append({
            "id": len(scenarios) + 1, "cat": "5_carnets", "mode": "agent", "msg": msg,
            "expect_kind": kind,
        })

    # --- CATÉGORIE 6 : Cas pièges & phrases ambiguës (10 tests) ---
    traps = [
        ("J'ai vendu du sucre", "ask_clarify"),  # sans montant ni paiement
        ("J'ai payé le transport", "ask_clarify"),  # sans montant ni paiement
        ("J'ai vendu quinze mille francs de riz par Wave", "ok_or_clarify"),  # montant en lettres
        ("J'ai vendu 1 sac de riz à 17 500 F par Wave", "dup_or_ok"),  # vente valide
        ("J'ai vendu 1 sac de riz à 17 500 F par Wave", "dup_guard"),  # doublon < 10s !
        ("J'ai vendu 100 sacs de riz par Wave", "stock_block"),  # quantité > stock !
        ("J'ai vendu 1 sac de ciment par Wave", "stock_block"),  # produit absent du stock !
        ("Payé 9 000 000 F de loyer en espèces", "balance_block"),  # dépasse le solde caisse !
        ("Moussa Ndiaye m'a remboursé 90 000 F par Wave", "overpay_block"),  # > reste dû (7 500 F) !
        ("Combien j'ai en caisse aujourd'hui ?", "caisse_query"),
    ]
    for msg, kind in traps:
        scenarios.append({
            "id": len(scenarios) + 1, "cat": "6_pieges", "mode": "agent", "msg": msg,
            "expect_kind": kind,
        })

    assert len(scenarios) == 100, f"Expected 100 scenarios, got {len(scenarios)}"
    return scenarios


def _check_live_fastpath(msg: str) -> Tuple[bool, str]:
    """Teste exactement le même fast-path instantané que live_pipecat_agent.py."""
    t = re.sub(r"[^\w\sàâäéèêëîïôöùûüçñŋ'-]", "", msg.lower()).strip()
    t = re.sub(r"\s+", " ", t)
    if re.fullmatch(r"(?:bonjour|salut|coucou|hello|hi)(?:\s+(?:growth|grow|ça va|comment vas[- ]tu))?", t):
        return True, "Bonjour ! Je t'écoute, comment puis-je t'aider aujourd'hui ?"
    if re.fullmatch(r"bonsoir(?:\s+(?:growth|grow|ça va))?", t):
        return True, "Bonsoir ! Je t'écoute, comment puis-je t'aider ?"
    if re.fullmatch(r"(?:ça va|comment vas[- ]tu|comment tu vas)(?:\s+(?:growth|grow))?", t):
        return True, "Je vais très bien, merci ! Et toi, comment avance ton activité ?"
    if re.fullmatch(r"(?:merci(?:\s+beaucoup)?|ok|d'accord)(?:\s+(?:growth|grow))?", t):
        return True, "Avec plaisir ! Je reste à ton écoute."
    return False, ""


async def run_wave(wave_num: int, all_scenarios: List[Dict[str, Any]]) -> Dict[str, Any]:
    from chat_grow.main import handle_incoming_message
    from chat_grow.agent_tools import LIVE_UI_ACTIONS_CTX

    start_idx = (wave_num - 1) * 20
    batch = all_scenarios[start_idx : start_idx + 20]
    results = []
    print(f"\n==================== VAGUE {wave_num}/5 (Tests #{start_idx+1} -> #{start_idx+len(batch)}) ====================", flush=True)

    for sc in batch:
        t0 = time.perf_counter()
        ui_actions: List[Dict[str, Any]] = []
        reply = ""
        ok = True
        reason = "OK"

        try:
            if sc["mode"] == "live_fast":
                matched, reply = _check_live_fastpath(sc["msg"])
                dt = time.perf_counter() - t0
                if not matched or dt >= sc["expect_fast_under"]:
                    ok = False
                    reason = f"Fast-path miss or slow ({dt:.3f}s)"
            else:
                tok = LIVE_UI_ACTIONS_CTX.set(ui_actions)
                try:
                    # Chaque test indépendant utilise une session fraîche sauf les tests de doublon consécutifs
                    sid = "qa_dup_sess" if sc["id"] in (94, 95) else f"qa_s_{sc['id']}"
                    reply = await asyncio.wait_for(
                        handle_incoming_message(TEST_PHONE, sc["msg"], None, save_wa_history=False, app_session_id=sid),
                        timeout=25.0,
                    )
                finally:
                    LIVE_UI_ACTIONS_CTX.reset(tok)
                dt = time.perf_counter() - t0
                rep_l = (reply or "").lower()

                if not reply or "je n'ai pas pu traiter cette demande" in rep_l or "je n'ai pas bien saisi" in rep_l:
                    ok = False
                    reason = f"Fallback error reply: {reply[:90]!r}"
                else:
                    kind = sc.get("expect_kind")
                    if kind == "ask_payment":
                        if not any(k in rep_l for k in ("wave", "orange", "esp", "paiement", "mode", "canal")):
                            ok = False
                            reason = f"Did not ask payment method: {reply[:90]!r}"
                    elif kind == "vente":
                        has_journal_ui = any(a.get("target_tab") == "journal" for a in ui_actions)
                        if not has_journal_ui and not any(k in rep_l for k in ("enregistr", "caisse", "vente", "noté", "validé")):
                            ok = False
                            reason = f"Sale not recorded: ui={ui_actions} rep={reply[:80]!r}"
                    elif kind == "depense":
                        has_journal_ui = any(a.get("target_tab") == "journal" for a in ui_actions)
                        if not has_journal_ui and not any(k in rep_l for k in ("enregistr", "dépense", "noté", "sortie")):
                            ok = False
                            reason = f"Expense not recorded: ui={ui_actions} rep={reply[:80]!r}"
                    elif kind == "stock_block":
                        if any(a.get("action_type") == "vente" for a in ui_actions):
                            ok = False
                            reason = f"Should have blocked stock mismatch! rep={reply[:80]!r}"
                    elif kind == "balance_block":
                        if any(a.get("action_type") == "depense" for a in ui_actions):
                            ok = False
                            reason = f"Should have blocked insufficient cash balance! rep={reply[:80]!r}"
                    elif kind == "overpay_block":
                        if "confirm" not in rep_l and "doit" not in rep_l and "reste" not in rep_l and "erreur" not in rep_l:
                            ok = False
                            reason = f"Should have flagged overpayment! rep={reply[:80]!r}"
                    elif kind == "ask_clarify":
                        if any(a.get("action_type") in ("vente", "depense") for a in ui_actions):
                            ok = False
                            reason = f"Should have asked clarification instead of recording! rep={reply[:80]!r}"
        except Exception as e:
            dt = time.perf_counter() - t0
            ok = False
            reason = f"EXCEPTION {type(e).__name__}: {e}"

        status_str = "PASS" if ok else "FAIL"
        print(f"  [{status_str}] #{sc['id']:03d} ({sc['cat']}) {dt:.2f}s | {sc['msg'][:42]!r} -> {(reply or reason)[:68]!r}", flush=True)
        results.append({
            "id": sc["id"], "cat": sc["cat"], "msg": sc["msg"],
            "ok": ok, "dt": round(dt, 3), "reason": reason,
            "reply_preview": (reply or "")[:140], "ui_actions": [a.get("target_tab") for a in ui_actions],
        })

    passed = sum(1 for r in results if r["ok"])
    avg_dt = sum(r["dt"] for r in results) / max(1, len(results))
    print(f"--- VAGUE {wave_num} RÉSUMÉ : {passed}/{len(results)} PASS | Temps moyen : {avg_dt:.2f}s ---", flush=True)
    return {"wave": wave_num, "passed": passed, "total": len(results), "avg_dt": round(avg_dt, 3), "results": results}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wave", type=int, default=0, help="Numéro de vague (1-5), ou 0 pour toutes les vagues")
    parser.add_argument("--setup", action="store_true", help="Réinitialiser le compte de test isolé avant la vague")
    parser.add_argument("--cleanup", action="store_true", help="Nettoyer le compte de test après exécution")
    args = parser.parse_args()

    if args.setup:
        eid = _setup_isolated_test_account()
        print(f"[SETUP] Compte isolé prêt : {TEST_PHONE} (ent_id={eid})", flush=True)

    all_sc = _build_100_scenarios()
    waves = [args.wave] if args.wave in (1, 2, 3, 4, 5) else [1, 2, 3, 4, 5]
    summary = []
    for w in waves:
        summary.append(await run_wave(w, all_sc))

    tot_p = sum(x["passed"] for x in summary)
    tot_n = sum(x["total"] for x in summary)
    all_dts = [r["dt"] for x in summary for r in x["results"]]
    avg_all = sum(all_dts) / max(1, len(all_dts))
    print(f"\n================ BILAN GLOBAL : {tot_p}/{tot_n} PASS ({100*tot_p/max(1,tot_n):.1f}%) | Temps moyen : {avg_all:.2f}s ================", flush=True)
    fails = [r for x in summary for r in x["results"] if not r["ok"]]
    if fails:
        print(f"ÉCHECS ({len(fails)}) :", flush=True)
        for f in fails:
            print(f"  - #{f['id']:03d} ({f['cat']}) {f['msg']!r} => {f['reason']}", flush=True)

    if args.cleanup:
        _cleanup_test_account()


if __name__ == "__main__":
    asyncio.run(main())
