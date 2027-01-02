# -*- coding: utf-8 -*-
"""
Growth — Cerveau Agent IA Unifié (Function Calling / Tool Use).

Remplace les chaînes fragiles de if/else et pending_* sur le cœur conversationnel quotidien
(Reçus & Studio Design, Créances/Dettes 401/411, Avances 4191/4091, Trésorerie, Consultations)
par un véritable agent Gemini à outils Python déterministes, tout en conservant les
garde-fous comptables SYSCOHADA SMT dans chaque outil.
"""

from __future__ import annotations

import asyncio
import base64
import contextvars
import hashlib
import io
import json
import os
import re
import time
import unicodedata
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


MODELS_AGENT_PRIORITAIRES = (
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
)

_CACHED_AGENT_CLIENTS: Dict[str, Any] = {}
_CACHED_TOOL_DECLARATIONS: Any = None
LIVE_UI_ACTIONS_CTX: contextvars.ContextVar[Optional[List[Dict[str, Any]]]] = contextvars.ContextVar(
    "live_ui_actions_ctx", default=None
)
LIVE_UI_EMIT_CB_CTX: contextvars.ContextVar[Optional[Callable[[Dict[str, Any]], Any]]] = contextvars.ContextVar(
    "live_ui_emit_cb_ctx", default=None
)


def _build_pilot_steps(
    fn_name: str,
    args: Dict[str, Any],
    tool_res: Optional[Dict[str, Any]],
    target_tab: str,
    action_type: str,
    amount: int,
    item_name: str,
    record_id: str = "",
) -> List[Dict[str, Any]]:
    """Construit la séquence visuelle GrowthScreenPilot pour TOUTES les zones de l'application."""
    steps: List[Dict[str, Any]] = [{"action": "open_tab", "tab": target_tab}]
    res = tool_res if isinstance(tool_res, dict) else {}

    if target_tab == "stock":
        if fn_name == "gerer_catalogue_stock":
            art = res.get("article") if isinstance(res.get("article"), dict) else {}
            nom_p = str(art.get("nom") or args.get("nom_produit") or args.get("nom") or args.get("produit") or item_name or "").strip()
            qte = art.get("quantite") if art.get("quantite") is not None else args.get("quantite")
            pa = art.get("prix_achat_fcfa") if art.get("prix_achat_fcfa") is not None else args.get("prix_achat_fcfa")
            pv = art.get("prix_vente_fcfa") if art.get("prix_vente_fcfa") is not None else args.get("prix_vente_fcfa")
            cont = art.get("contenance_lot") or args.get("contenance_lot")
            ppes = art.get("prix_pesee_fcfa") or args.get("prix_pesee_fcfa")
            steps.append({"action": "scroll_to", "selector": "#stockTableBody, #stockCardsWrap, #formStock"})
            if nom_p:
                steps.append({"action": "type_field", "field": "nom", "value": nom_p[:40]})
            if qte is not None and str(qte) != "":
                steps.append({"action": "type_field", "field": "quantite", "value": str(qte)})
            if pa is not None and str(pa) != "":
                steps.append({"action": "type_field", "field": "prix_achat", "value": str(int(round(float(pa))))})
            if pv is not None and str(pv) != "":
                steps.append({"action": "type_field", "field": "prix_vente", "value": str(int(round(float(pv))))})
            if cont:
                steps.append({"action": "type_field", "field": "contenance", "value": str(cont)})
            if ppes:
                steps.append({"action": "type_field", "field": "prix_pesee", "value": str(int(round(float(ppes))))})
            steps.append({"action": "pulse_click", "selector": "#btnEnregistrerStock, #btnSaveStock, button[onclick*='save'], button[onclick*='enregistrer']"})
            steps.append({"action": "highlight_row", "record_id": record_id, "name": nom_p, "amount": amount, "color": "green"})
        else:
            steps.append({"action": "scroll_card", "card_key": "ca_potentiel"})
            if item_name:
                steps.append({"action": "highlight_row", "record_id": record_id, "name": item_name, "amount": amount, "color": "green"})
    elif target_tab == "journal":
        steps.append({"action": "scroll_top"})
        color = "green" if action_type == "vente" else "red"
        steps.append({"action": "highlight_row", "record_id": record_id, "name": item_name, "amount": amount, "color": color})
    elif target_tab == "carnets":
        if item_name:
            steps.append({"action": "scroll_to_client", "name": item_name})
        if fn_name == "enregistrer_remboursement_carnet":
            steps.append({"action": "pulse_click", "selector": "button[onclick*='openPayModal'], button[onclick*='Encaisser']"})
            steps.append({"action": "highlight_row", "record_id": record_id, "name": item_name, "amount": amount, "color": "green"})
        else:
            steps.append({"action": "highlight_row", "record_id": record_id, "name": item_name, "amount": amount, "color": "red"})
    elif target_tab == "etats":
        scope_low = f"{args.get('scope') or ''} {args.get('designation') or ''} {item_name}".lower()
        card_key = "wave_business"
        if any(k in scope_low for k in ("orange", "om")):
            card_key = "orange_business"
        elif any(k in scope_low for k in ("caisse", "esp", "espece", "kassa")):
            card_key = "caisse"
        elif any(k in scope_low for k in ("avance", "acompte", "4191", "4091")):
            card_key = "avances"
        elif any(k in scope_low for k in ("ebe", "excédent", "excedent")):
            card_key = "ebe"
        elif any(k in scope_low for k in ("chiffre", "ca ", "revenu", "vente")):
            card_key = "ca"
        elif any(k in scope_low for k in ("charge", "loyer", "salaire", "electric", "transport")):
            card_key = "charges"
        elif any(k in scope_low for k in ("immo", "matériel", "materiel", "équipement", "equipement", "frigo", "machine")) or fn_name == "enregistrer_immobilisation":
            card_key = "immobilisations"
        elif any(k in scope_low for k in ("stock", "inventaire", "marge")):
            card_key = "stock"
        steps.append({"action": "scroll_card", "card_key": card_key})
        if fn_name == "enregistrer_immobilisation":
            steps.append({"action": "pulse_click", "selector": "button[onclick*='ouvrirModalImmo'], button[onclick*='Immo']"})
    return steps


def _emit_live_ui_preview(fn_name: str, args: Dict[str, Any]) -> None:
    """Envoie immédiatement un événement ui_preview sur le WebSocket Live AVANT l'écriture Supabase."""
    cb = LIVE_UI_EMIT_CB_CTX.get()
    if not callable(cb):
        return

    def _num(v: Any) -> float:
        try:
            return float(v or 0)
        except Exception:
            return 0.0

    target_tab = ""
    action_type = ""
    amount = 0.0
    item_name = ""

    if fn_name == "enregistrer_operation_tresorerie":
        target_tab = "journal"
        flux = str(args.get("type_flux") or args.get("sens") or "").upper()
        action_type = "vente" if any(k in flux for k in ("ENTREE", "RECETTE", "VENTE", "ENCAISS", "APPORT")) else "depense"
        amount = _num(args.get("montant_fcfa") or args.get("montant"))
        item_name = str(args.get("libelle") or args.get("motif") or ("Vente" if action_type == "vente" else "Dépense")).strip()
    elif fn_name == "generer_et_envoyer_recu_client":
        target_tab = "journal"
        action_type = "vente"
        amount = _num(args.get("montant_fcfa") or args.get("montant"))
        item_name = str(args.get("client_nom") or args.get("libelle") or "Reçu client").strip()
    elif fn_name == "corriger_ou_annuler_operation":
        target_tab = "journal"
        action_type = "depense"
        amount = _num(args.get("nouveau_montant_fcfa") or 0)
        item_name = str(args.get("libelle") or "Mise à jour opération").strip()
    elif fn_name in ("gerer_catalogue_stock", "repondre_question_stock"):
        target_tab = "stock"
        action_type = "stock_update"
        amount = _num(args.get("prix_vente_fcfa") or args.get("prix_achat_fcfa") or 0)
        item_name = str(args.get("nom_produit") or args.get("nom") or args.get("produit") or "Stock").strip()
    elif fn_name in ("enregistrer_creances_ou_dettes", "enregistrer_remboursement_carnet", "modifier_ou_annuler_creance"):
        target_tab = "carnets"
        action_type = "dette"
        amount = _num(args.get("montant_fcfa") or args.get("montant") or 0)
        item_name = str(args.get("tiers_nom") or args.get("nom_tiers") or args.get("client") or args.get("fournisseur") or "Carnet").strip()
    elif fn_name in ("consulter_situation_financiere", "enregistrer_immobilisation", "explorer_donnees_pme"):
        target_tab = "etats"
        action_type = "depense" if fn_name == "enregistrer_immobilisation" else "vente"
        amount = _num(args.get("valeur_achat_fcfa") or args.get("montant_fcfa") or 0)
        item_name = str(args.get("designation") or args.get("scope") or "Situation & États").strip()
    else:
        return

    amt_int = int(round(amount)) if amount else 0
    ev = {
        "type": "ui_preview",
        "target_tab": target_tab,
        "action_type": action_type,
        "item_name": item_name[:80],
        "amount": amt_int,
        "steps": _build_pilot_steps(fn_name, args, None, target_tab, action_type, amt_int, item_name[:80], ""),
    }
    try:
        res = cb(ev)
        if asyncio.iscoroutine(res) or asyncio.isfuture(res):
            asyncio.create_task(res)
    except Exception:
        pass


def _record_live_ui_action(fn_name: str, args: Dict[str, Any], tool_res: Any) -> None:
    """Enregistre un événement ui_action pour piloter visuellement le dashboard en Mode Live."""
    buf = LIVE_UI_ACTIONS_CTX.get()
    if buf is None or not isinstance(tool_res, dict):
        return
    st = str(tool_res.get("status") or "").lower()
    if tool_res.get("error") or st in (
        "error",
        "failed",
        "not_found",
        "rejected",
        "precision_requise",
        "missing_fields",
        "needs_clarification",
    ):
        return

    target_tab = ""
    action_type = ""
    amount = 0.0
    item_name = ""
    record_id = ""

    def _num(v: Any) -> float:
        try:
            return float(v or 0)
        except Exception:
            return 0.0

    if fn_name == "enregistrer_operation_tresorerie":
        target_tab = "journal"
        flux = str(args.get("type_flux") or args.get("sens") or tool_res.get("type_flux") or "").upper()
        action_type = "vente" if any(k in flux for k in ("ENTREE", "RECETTE", "VENTE", "ENCAISS", "APPORT")) else "depense"
        amount = _num(tool_res.get("montant_fcfa") or args.get("montant_fcfa") or args.get("montant"))
        item_name = str(tool_res.get("libelle") or args.get("libelle") or args.get("motif") or ("Vente" if action_type == "vente" else "Dépense")).strip()
        record_id = str(tool_res.get("transaction_id") or tool_res.get("tx_id") or tool_res.get("id") or "").strip()
    elif fn_name == "generer_et_envoyer_recu_client":
        target_tab = "journal"
        action_type = "vente"
        amount = _num(tool_res.get("montant_fcfa") or args.get("montant_fcfa") or args.get("montant"))
        item_name = str(args.get("client_nom") or args.get("libelle") or tool_res.get("libelle") or "Reçu client").strip()
        record_id = str(tool_res.get("transaction_id") or tool_res.get("recu_id") or tool_res.get("id") or "").strip()
    elif fn_name == "corriger_ou_annuler_operation":
        target_tab = "journal"
        action_type = "depense"
        amount = _num(tool_res.get("montant_fcfa") or args.get("nouveau_montant_fcfa") or 0)
        item_name = str(tool_res.get("libelle") or args.get("libelle") or "Opération modifiée").strip()
        record_id = str(tool_res.get("transaction_id") or args.get("transaction_id") or tool_res.get("id") or "").strip()
    elif fn_name in ("gerer_catalogue_stock", "repondre_question_stock"):
        target_tab = "stock"
        action_type = "stock_update"
        art = tool_res.get("article") if isinstance(tool_res.get("article"), dict) else {}
        amount = _num(
            art.get("valeur_stock_fcfa")
            or art.get("prix_vente_fcfa")
            or art.get("prix_achat_fcfa")
            or args.get("prix_vente_fcfa")
            or args.get("prix_achat_fcfa")
            or tool_res.get("valeur_totale_fcfa")
        )
        item_name = str(
            art.get("nom")
            or args.get("nom_produit")
            or args.get("nom")
            or args.get("produit")
            or args.get("question")
            or "Stock"
        ).strip()
        record_id = str(art.get("id") or tool_res.get("article_id") or tool_res.get("id") or "").strip()
    elif fn_name in ("enregistrer_creances_ou_dettes", "enregistrer_remboursement_carnet", "modifier_ou_annuler_creance"):
        target_tab = "carnets"
        action_type = "dette"
        fiches = tool_res.get("fiches") if isinstance(tool_res.get("fiches"), list) else []
        f0 = fiches[0] if (fiches and isinstance(fiches[0], dict)) else {}
        amount = _num(
            f0.get("montant_initial_fcfa")
            or f0.get("montant_fcfa")
            or tool_res.get("montant_fcfa")
            or tool_res.get("montant_paye_fcfa")
            or args.get("montant_fcfa")
            or args.get("montant")
        )
        item_name = str(
            f0.get("tiers_nom")
            or tool_res.get("tiers_nom")
            or args.get("tiers_nom")
            or args.get("nom_tiers")
            or args.get("client")
            or args.get("fournisseur")
            or "Carnet"
        ).strip()
        record_id = str(
            f0.get("id")
            or f0.get("ligne_id")
            or tool_res.get("ligne_id")
            or tool_res.get("id")
            or args.get("ligne_id")
            or ""
        ).strip()
    elif fn_name in ("consulter_situation_financiere", "enregistrer_immobilisation", "explorer_donnees_pme"):
        target_tab = "etats"
        action_type = "depense" if fn_name == "enregistrer_immobilisation" else "vente"
        amount = _num(
            tool_res.get("total_tresorerie_fcfa")
            or tool_res.get("montant_fcfa")
            or tool_res.get("valeur_achat_fcfa")
            or args.get("valeur_achat_fcfa")
            or args.get("montant_fcfa")
        )
        item_name = str(
            args.get("designation")
            or args.get("scope")
            or tool_res.get("scope")
            or "Situation & États"
        ).strip()
        record_id = str(tool_res.get("immobilisation_id") or tool_res.get("id") or "").strip()
    else:
        return

    amt_int = int(round(amount)) if amount else 0
    _ch_raw = _normaliser_source_paiement(args.get("source_paiement"))
    _ch_lbl = LABEL_CANAUX.get(_ch_raw, _ch_raw or "")
    _stk_imp = str(tool_res.get("stock_impact") or "").strip()
    if not _stk_imp:
        _stk_d = tool_res.get("stock_deduit") or tool_res.get("stock_mis_a_jour")
        if isinstance(_stk_d, dict):
            _mvts = _stk_d.get("mouvements") or []
            if _mvts and isinstance(_mvts[0], dict):
                _m0 = _mvts[0]
                _qr = _m0.get("reste") if _m0.get("reste") is not None else _m0.get("quantite_apres")
                if _qr is not None:
                    _stk_imp = f"Stock mis à jour : {_qr} {_m0.get('unite') or ''} restant(s)".strip()
    buf.append({
        "type": "ui_action",
        "target_tab": target_tab,
        "action_type": action_type,
        "amount": amt_int,
        "item_name": item_name[:80],
        "channel": _ch_lbl,
        "stock_impact": _stk_imp,
        "record_id": record_id,
        "steps": _build_pilot_steps(fn_name, args, tool_res, target_tab, action_type, amt_int, item_name[:80], record_id),
    })


def _build_live_app_map() -> str:
    """Scanne dynamiquement les templates de l'app (dashboard, inventaire_stock, carnet_dettes) au démarrage pour que Growth connaisse toujours les menus, boutons et modales les plus récents."""
    cached = getattr(_build_live_app_map, "_cached", None)
    if cached is not None:
        return cached
    try:
        tpl_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
        parts: List[str] = []
        dash_p = os.path.join(tpl_dir, "dashboard.html")
        if os.path.isfile(dash_p):
            with open(dash_p, "r", encoding="utf-8", errors="ignore") as f:
                dash_src = f.read()
            tabs = re.findall(r'onclick="switchPmeTopView\(\'([^\']+)\'\)"[^>]*>.*?<span[^>]*class="[^"]*mob-tab-lbl[^"]*"[^>]*>([^<]+)</span>', dash_src, flags=re.S)
            if tabs:
                seen = []
                for k, lbl in tabs:
                    item = f"{lbl.strip()} ({k.strip()})"
                    if item not in seen:
                        seen.append(item)
                parts.append("- Onglets détectés dans dashboard.html : " + ", ".join(seen))
            modals = re.findall(r'<div id="([a-zA-Z0-9_]*Modal[a-zA-Z0-9_]*)"[^>]*>.*?<h3[^>]*>([^<]+)</h3>', dash_src, flags=re.S)
            if modals:
                m_list = list(dict.fromkeys(re.sub(r"\s+", " ", t).strip() for _, t in modals if t.strip()))
                parts.append("- Modales d'action détectées : " + ", ".join(m_list[:15]))
            carousels = re.findall(r"mkCarouselRow\(\s*'[^']+',\s*'([^']+)'", dash_src)
            if carousels:
                parts.append("- Carrousels États détectés : " + " | ".join(carousels))
        inv_p = os.path.join(tpl_dir, "inventaire_stock.html")
        if os.path.isfile(inv_p):
            with open(inv_p, "r", encoding="utf-8", errors="ignore") as f:
                inv_src = f.read()
            has_pesee = "toggleVenteDetailMode" in inv_src
            has_dual_marge = "computeRowMarge" in inv_src
            parts.append(
                f"- Stock (inventaire_stock.html) : saisie lignes, bascule Unit./Total lot, "
                f"{'bouton Pesée ? (poids + prix au détail), ' if has_pesee else ''}"
                f"{'calcul marge Lot + Pesée, ' if has_dual_marge else ''}export PDF/Excel."
            )
        carnet_p = os.path.join(tpl_dir, "carnet_dettes.html")
        if os.path.isfile(carnet_p):
            parts.append("- Carnets (carnet_dettes.html) : cartes Clients (Encaisser / Modifier) et Fournisseurs (Payer / Modifier), tranches, bouton +.")
        res = "\n".join(parts)
    except Exception:
        res = ""
    _build_live_app_map._cached = res
    return res


def _get_cached_genai_client(api_key: str):
    if api_key in _CACHED_AGENT_CLIENTS:
        return _CACHED_AGENT_CLIENTS[api_key]
    from google import genai
    cli = genai.Client(api_key=api_key)
    _CACHED_AGENT_CLIENTS[api_key] = cli
    return cli


def _get_fresh_pending(
    st_dict: Optional[Dict[str, Any]],
    key: str,
    ttl_seconds: int = 2400,
    clean_phone: str = "",
    upd_fn: Optional[Callable[[str, str, Any], Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Retourne un état pending_* s'il est encore frais (< TTL), sinon l'expire proprement."""
    if not isinstance(st_dict, dict):
        return None
    val = st_dict.get(key)
    if not isinstance(val, dict) or not val:
        return None
    ts_raw = val.get("ts") or val.get("created_at_ts")
    if ts_raw:
        try:
            if (time.time() - float(ts_raw)) > ttl_seconds:
                if clean_phone and upd_fn:
                    upd_fn(clean_phone, key, None)
                return None
        except Exception:
            pass
    return val

LABEL_CANAUX: Dict[str, str] = {
    "WAVE": "Wave",
    "WAVE_BUSINESS": "Wave Business",
    "ORANGE_MONEY": "Orange Money",
    "ORANGE_BUSINESS": "Orange Business",
    "ESPECES": "Espèces",
    "BANQUE": "Banque / Virement",
    "CREDIT": "À crédit",
}


TOOL_LABELS_LIVE: Dict[str, str] = {
    "envoyer_apercu_recu": "Préparation de l'aperçu du reçu...",
    "personnaliser_modele_recu": "Personnalisation du modèle de reçu...",
    "generer_et_envoyer_recu_client": "Génération du reçu / devis client...",
    "enregistrer_creances_ou_dettes": "Enregistrement au carnet (401/411)...",
    "enregistrer_remboursement_carnet": "Enregistrement du remboursement...",
    "modifier_ou_annuler_creance": "Mise à jour de la fiche carnet...",
    "enregistrer_operation_tresorerie": "Comptabilisation de l'opération...",
    "enregistrer_immobilisation": "Enregistrement de l'immobilisation et calcul de l'amortissement...",
    "corriger_ou_annuler_operation": "Correction de l'opération en cours...",
    "consulter_situation_financiere": "Consultation du carnet et soldes...",
    "explorer_donnees_pme": "Recherche dans les données de l'entreprise...",
    "memoriser_regle_metier": "Mémorisation de votre préférence métier...",
    "signaler_evolution_a_coder": "Transmission de la demande technique au Cockpit...",
    "activer_reponse_texte_unique": "Préparation de la réponse écrite...",
}

TOOL_EMOJIS_LIVE: Dict[str, str] = {
    "envoyer_apercu_recu": "🧾",
    "personnaliser_modele_recu": "🧾",
    "generer_et_envoyer_recu_client": "🧾",
    "consulter_situation_financiere": "🔍",
    "explorer_donnees_pme": "🔎",
    "memoriser_regle_metier": "🧠",
    "signaler_evolution_a_coder": "🛠️",
    "enregistrer_creances_ou_dettes": "📝",
    "enregistrer_remboursement_carnet": "📝",
    "modifier_ou_annuler_creance": "📝",
    "enregistrer_operation_tresorerie": "📝",
    "enregistrer_immobilisation": "🏢",
    "corriger_ou_annuler_operation": "✏️",
    "activer_reponse_texte_unique": "✍️",
}


def _norm_accents(texte: str) -> str:
    """Normalise un texte en minuscules sans accents (ex: Éric -> eric)."""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(texte or "").lower().strip())
        if unicodedata.category(c) != "Mn"
    )


def _fmt_fcfa(v: Any) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return str(v)


def _normaliser_source_paiement(raw_mode: Optional[str]) -> str:
    """Normalise tout libellé de moyen de paiement vers un code interne officiel."""
    if not raw_mode:
        return ""
    m = _norm_accents(raw_mode)
    if not m or m in ("non precise", "null", "none", "inconnu", "?"):
        return ""
    if "wave" in m and "business" in m:
        return "WAVE_BUSINESS"
    if "wave" in m:
        return "WAVE"
    if ("orange" in m or "max it" in m or m == "om") and "business" in m:
        return "ORANGE_BUSINESS"
    if "orange" in m or "max it" in m or re.search(r"\bom\b", m):
        return "ORANGE_MONEY"
    if any(k in m for k in ("espece", "cash", "liquide", "caisse", "main propre", "loxo")):
        return "ESPECES"
    if any(k in m for k in ("banque", "virement", "cheque", "carte")):
        return "BANQUE"
    if "credit" in m or "carnet" in m:
        return "CREDIT"
    return ""


def _parser_date_acquisition_immo(raw_date: Optional[str], today_iso: str) -> str:
    """Convertit une date ou année d'acquisition fournie par l'utilisateur en YYYY-MM-DD (retourne '' si absente)."""
    s = _norm_accents(raw_date or "")
    if not s or s in ("none", "null", "non precise", "inconnue", "?"):
        return ""
    if any(k in s for k in ("aujourd", "ce jour", "maintenant", "l'instant", "linstant")):
        return today_iso
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    m_dmy = re.fullmatch(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})", s)
    if m_dmy:
        j, m, a = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if 1 <= m <= 12 and 1 <= j <= 31 and 1980 <= a <= 2035:
            return f"{a:04d}-{m:02d}-{j:02d}"
    m_ym = re.fullmatch(r"(\d{4})[/\-](\d{1,2})", s)
    if m_ym:
        a, m = int(m_ym.group(1)), int(m_ym.group(2))
        if 1 <= m <= 12 and 1980 <= a <= 2035:
            return f"{a:04d}-{m:02d}-01"
    m_my = re.fullmatch(r"(\d{1,2})[/\-](\d{4})", s)
    if m_my:
        m, a = int(m_my.group(1)), int(m_my.group(2))
        if 1 <= m <= 12 and 1980 <= a <= 2035:
            return f"{a:04d}-{m:02d}-01"
    mois_fr = {
        "janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
        "juillet": 7, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12,
    }
    for m_nom, m_num in mois_fr.items():
        if m_nom in s:
            m_yr = re.search(r"\b(19\d{2}|20\d{2})\b", s)
            if m_yr:
                m_j = re.search(r"\b(\d{1,2})\b", s.split(m_nom)[0])
                j = int(m_j.group(1)) if m_j and 1 <= int(m_j.group(1)) <= 31 else 1
                return f"{int(m_yr.group(1)):04d}-{m_num:02d}-{j:02d}"
    m_yr_only = re.search(r"\b(19\d{2}|20\d{2})\b", s)
    if m_yr_only:
        return f"{int(m_yr_only.group(1)):04d}-01-01"
    return ""


def _build_declarations() -> List[Any]:
    """Construit les FunctionDeclarations Gemini pour tous les outils quotidiens de Growth."""
    from google.genai import types

    S = types.Type.STRING
    I = types.Type.INTEGER
    N = types.Type.NUMBER
    B = types.Type.BOOLEAN
    A = types.Type.ARRAY
    O = types.Type.OBJECT

    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="envoyer_apercu_recu",
                    description=(
                        "Génère et envoie immédiatement sur WhatsApp l'image PNG (ou le PDF) d'aperçu du modèle de reçu : "
                        "soit le modèle par défaut proposé par Growth (par_defaut=true), "
                        "soit le modèle personnalisé actuel du commerçant (par_defaut=false)."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "par_defaut": types.Schema(type=B, description="true si le commerçant demande à voir le reçu par défaut / standard de Growth, false pour voir son modèle personnalisé actuel."),
                            "format_force": types.Schema(type=S, description="IMAGE ou PDF si précisé, sinon vide."),
                        },
                    ),
                ),
                types.FunctionDeclaration(
                    name="personnaliser_modele_recu",
                    description=(
                        "Modifie et mémorise le modèle de reçu personnalisé de l'entreprise (logo envoyé en photo, exemplaire de style en photo, "
                        "sans bordure/cadre, couleur des montants ex: jaune/bleu/vert/rouge/noir, couleur d'en-tête, couleur de fond, "
                        "taille du logo, tampon PAYÉ/À CRÉDIT, préfixe Service/Produit, NINEA/RCCM, QR code, mention bas de page, format IMAGE/PDF/BOTH) "
                        "et envoie automatiquement un aperçu mis à jour sur WhatsApp."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "utiliser_logo_joint": types.Schema(type=B, description="true si une image vient d'être envoyée et correspond au logo de l'entreprise."),
                            "analyser_exemplaire_joint": types.Schema(type=B, description="true si une image vient d'être envoyée comme exemple de style de reçu préféré."),
                            "sans_bordure": types.Schema(type=B, description="true pour un reçu bien cadré sans bordure ni marge grise autour."),
                            "couleur_montants": types.Schema(type=S, description="Nom ou code hex (#RRGGBB) de la couleur souhaitée pour les montants/chiffres (ex: jaune, bleu, vert, rouge, noir, #1D4ED8)."),
                            "couleur_entete": types.Schema(type=S, description="Nom ou code hex (#RRGGBB) de la couleur souhaitée pour le titre/en-tête."),
                            "couleur_fond": types.Schema(type=S, description="Couleur du fond du reçu (blanc, crème, sombre/noir, ou hex #RRGGBB)."),
                            "style": types.Schema(type=S, description="TICKET_CAISSE ou FACTURE_MODERNE."),
                            "taille_logo": types.Schema(type=S, description="PETIT, MOYEN ou GRAND."),
                            "afficher_tampon": types.Schema(type=B, description="true pour afficher un tampon/badge PAYÉ, ACOMPTE ou À CRÉDIT."),
                            "afficher_nature": types.Schema(type=B, description="true pour préfixer chaque ligne par Service : ou Produit :."),
                            "afficher_ninea": types.Schema(type=B, description="Afficher ou masquer le NINEA."),
                            "afficher_rccm": types.Schema(type=B, description="Afficher ou masquer le RCCM."),
                            "afficher_qr": types.Schema(type=B, description="Afficher ou masquer le QR code anti-fraude."),
                            "format_prefere": types.Schema(type=S, description="IMAGE, PDF ou BOTH."),
                            "mention_bas": types.Schema(type=S, description="Phrase personnalisée en bas du reçu."),
                            "telephone_affiche": types.Schema(type=S, description="Numéro de téléphone affiché sur le reçu."),
                            "adresse_affichee": types.Schema(type=S, description="Adresse affichée sur le reçu."),
                            "instructions_design": types.Schema(type=S, description="Instructions visuelles libres du commerçant (ex: 'mets le logo à droite en grand, et le logo en filigrane léger au fond du reçu', 'ajoute un espace signature', 'tableau avec bordures')."),
                            "reinitialiser_design": types.Schema(type=B, description="true si l'utilisateur demande à réinitialiser le design au modèle standard."),
                            "action_version": types.Schema(type=S, description="LISTER_VERSIONS (voir les anciennes versions de design), REVENIR_PRECEDENT (annuler le dernier changement de design / remettre l'ancien modèle), RESTAURER_VERSION (revenir à un numéro version_num précis)."),
                            "version_num": types.Schema(type=I, description="Numéro de version à restaurer (1, 2, 3...) si action_version='RESTAURER_VERSION'."),
                            "envoyer_apercu": types.Schema(type=B, description="true par défaut pour envoyer un aperçu ; false si tu régénères juste après un vrai reçu client dans le même tour."),
                            "valider_seulement": types.Schema(type=B, description="true si l'utilisateur confirme que le design actuel lui convient ('c'est bon', 'parfait')."),
                        },
                    ),
                ),
                types.FunctionDeclaration(
                    name="generer_et_envoyer_recu_client",
                    description=(
                        "Génère et envoie réellement le reçu (RECU) ou devis / facture proforma (DEVIS) PNG et/ou PDF sur WhatsApp pour un client. "
                        "Pour un RECU : si le client existe déjà dans les créances clients (ou ventes) et que montant/articles ne sont pas redonnés, "
                        "l'outil regroupe ses créances ouvertes sur un seul ticket sans créer aucun doublon comptable. "
                        "Pour un DEVIS : aucun mode de paiement requis et aucune écriture comptable créée."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "client_nom": types.Schema(type=S, description="Nom du client (ex: Éric, Fatou Diop)."),
                            "type_document": types.Schema(type=S, description="RECU (par défaut) ou DEVIS (si devis ou facture proforma)."),
                            "articles": types.Schema(type=S, description="Article(s) ou prestation(s) si fournis pour un nouveau reçu ou devis."),
                            "montant_total_fcfa": types.Schema(type=I, description="Montant total en FCFA (entier) si fourni."),
                            "montant_paye_fcfa": types.Schema(type=I, description="Montant déjà payé en FCFA si acompte ou différent du total."),
                            "mode_paiement": types.Schema(type=S, description="WAVE, ORANGE_MONEY, ESPECES, BANQUE ou CREDIT si précisé par l'utilisateur (ne jamais deviner ; inutile pour un DEVIS)."),
                            "format_sortie": types.Schema(type=S, description="IMAGE, PDF ou BOTH (si l'utilisateur demande image et PDF)."),
                            "date_recu": types.Schema(type=S, description="Date du document si précisée (ex: 07/12/2026)."),
                            "chercher_existant": types.Schema(type=B, description="true par défaut pour retrouver automatiquement la/les fiche(s) déjà enregistrée(s) du client."),
                            "renvoyer_archive": types.Schema(type=B, description="true si l'utilisateur redemande ou dit ne pas avoir reçu un reçu/devis déjà émis récemment."),
                            "recu_numero": types.Schema(type=S, description="Numéro exact du reçu archivé (ex: REC-2026-0008-BA) s'il s'agit d'un renvoi d'archive."),
                        },
                        required=["client_nom"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="enregistrer_creances_ou_dettes",
                    description=(
                        "Enregistre 1 ou PLUSIEURS nouvelles créances clients (411, 'X me doit Y pour Z') ou dettes fournisseurs (401, 'je dois Y à X pour Z') "
                        "dans le Carnet et le Journal comptable. N'appeler QUE si l'utilisateur déclare explicitement un crédit ou une dette "
                        "et a fourni Nom + Montant + Article/Nature. Rejette automatiquement toute date d'échéance déjà passée."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "fiches": types.Schema(
                                type=A,
                                description="Liste des créances ou dettes à enregistrer.",
                                items=types.Schema(
                                    type=O,
                                    properties={
                                        "type": types.Schema(type=S, description="CREANCE_CLIENT ou DETTE_FOURNISSEUR"),
                                        "tiers_nom": types.Schema(type=S, description="Nom réel du client ou fournisseur"),
                                        "montant_fcfa": types.Schema(type=I, description="Montant entier en FCFA. Optionnel si c'est une vente à crédit d'un produit en stock dont le prix est déjà enregistré."),
                                        "motif": types.Schema(type=S, description="Article, objet ou nature exacte prononcée par l'utilisateur. Laisse VIDE si l'utilisateur n'a pas dit pour quel objet (NE JAMAIS inventer 'prestation', 'service', 'article', 'produit' ou 'objet')."),
                                        "date_echeance": types.Schema(type=S, description="Date limite YYYY-MM-DD uniquement si précisée par l'utilisateur"),
                                    },
                                    required=["type", "tiers_nom"],
                                ),
                            ),
                        },
                        required=["fiches"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="enregistrer_remboursement_carnet",
                    description=(
                        "Enregistre un remboursement complet ou partiel (acompte) sur une créance client ou une dette fournisseur existante. "
                        "Exige obligatoirement le moyen de paiement (Wave, Orange Money, Espèces ou Banque) ; ne jamais l'appeler pour une promesse future ('va me rembourser vendredi')."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "tiers_nom": types.Schema(type=S, description="Nom du client ou fournisseur."),
                            "montant_fcfa": types.Schema(type=I, description="Montant versé en FCFA (0 si tout_solde=true)."),
                            "mode_paiement": types.Schema(type=S, description="WAVE, ORANGE_MONEY, ESPECES ou BANQUE si précisé par l'utilisateur."),
                            "tout_solde": types.Schema(type=B, description="true si l'utilisateur dit 'a tout payé' / 'soldé'."),
                            "type_cible": types.Schema(type=S, description="CREANCE_CLIENT ou DETTE_FOURNISSEUR si connu."),
                        },
                        required=["tiers_nom"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="modifier_ou_annuler_creance",
                    description=(
                        "Met à jour la date d'échéance (rappel Jour J), clôt les suivis optionnels en attente ('pas de date', 'pas de pièce / justificatif', "
                        "'pas encore' sur un rappel), corrige le montant ou l'article, enregistre une compensation en nature, "
                        "annule (avoir) ou passe en irrécouvrable une créance/dette existante."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "tiers_nom": types.Schema(type=S, description="Nom du client ou fournisseur (ou 'dernier' si on vient de créer sa fiche)."),
                            "action": types.Schema(type=S, description="FIXER_ECHEANCE, PAS_DE_DATE, PAS_DE_JUSTIFICATIF, CLOTURER_SUIVIS, MODIFIER_MONTANT, MODIFIER_ARTICLE, ANNULER, IRRECOUVRABLE, COMPENSATION"),
                            "date_echeance": types.Schema(type=S, description="Nouvelle date d'échéance YYYY-MM-DD (obligatoirement >= aujourd'hui)."),
                            "cloturer_echeance": types.Schema(type=B, description="true si l'utilisateur indique qu'il n'y a pas de date limite."),
                            "cloturer_justificatif": types.Schema(type=B, description="true si l'utilisateur indique qu'il n'a pas de pièce justificative / reçu / facture."),
                            "cloturer_relance_dette": types.Schema(type=B, description="true si l'utilisateur répond négativement ('pas encore', 'rien reçu') à un rappel d'échéance en cours."),
                            "nouveau_montant_fcfa": types.Schema(type=I, description="Nouveau montant si MODIFIER_MONTANT."),
                            "nouvel_article": types.Schema(type=S, description="Nouvel article si MODIFIER_ARTICLE."),
                        },
                        required=["action"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="enregistrer_operation_tresorerie",
                    description=(
                        "Enregistre une vente encaissée (701/706), un achat/dépense payée (601/605/622/624/661), une avance commande (4191/4091), "
                        "un virement interne (585), une perte de stock (654) ou un prélèvement personnel (104/455). "
                        "Pour une vente d'un produit déjà en stock (ex: 'J'ai vendu 2 sacs de riz par Wave'), NE redemande JAMAIS le prix de vente : appelle directement l'outil avec `articles_vendus`, Python utilise automatiquement le prix de vente du stock. "
                        "Ne JAMAIS appeler si le moyen de paiement n'est pas explicite ou s'il s'agit d'une question/devis/intention future."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "type_flux": types.Schema(type=S, description="ENTREE, SORTIE, VIREMENT_INTERNE ou PERTE_STOCK"),
                            "compte_syscohada": types.Schema(type=S, description="701 (vente marchandises), 706 (service), 601 (achat stock), 605 (carburant/eau/élec), 622 (loyer), 624 (transport), 4191 (avance client), 4091 (avance fournisseur), 585 (virement interne), 654 (perte stock), 104 (perso)"),
                            "libelle": types.Schema(type=S, description="Libellé clair de l'opération."),
                            "montant_fcfa": types.Schema(type=I, description="Montant exact en FCFA. Pour une vente (701) d'un produit en stock où le commerçant n'a pas dit le prix, mets 0 ou omets-le : Python le calcule depuis le stock."),
                            "source_paiement": types.Schema(type=S, description="WAVE, WAVE_BUSINESS, ORANGE_MONEY, ORANGE_BUSINESS, ESPECES ou BANQUE si explicitement dit par l'utilisateur."),
                            "tiers_nom": types.Schema(type=S, description="Nom du client ou fournisseur (requis pour avances 4191/4091)."),
                            "article": types.Schema(type=S, description="Article/objet concerné (requis pour avances 4191/4091)."),
                            "articles_vendus": types.Schema(
                                type=A,
                                description="OBLIGATOIRE pour toute vente de marchandises (701) : liste des articles vendus avec quantités exactes et unités (même si dites dans un message précédent), pour le garde-fou stock et la déduction automatique.",
                                items=types.Schema(
                                    type=O,
                                    properties={
                                        "produit": types.Schema(type=S, description="Nom du produit vendu."),
                                        "quantite": types.Schema(type=N, description="Quantité vendue (entier ou décimal, ex: 3, 500, 0.5). Omettre si le client a acheté uniquement 'pour X FCFA' sans quantité précise."),
                                        "unite": types.Schema(type=S, description="Unité vendue (sac, kg, g, carton, pièce, bidon, litre, ml, unité... la conversion vers le gros conditionnement est automatique)."),
                                        "montant_vente_fcfa": types.Schema(type=I, description="Optionnel : montant vendu en FCFA si l'acheteur a dit 'pour 500 F de riz' sans préciser la quantité."),
                                    },
                                    required=["produit"],
                                ),
                            ),
                        },
                        required=["type_flux", "compte_syscohada", "libelle"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="enregistrer_immobilisation",
                    description=(
                        "Enregistre officiellement une immobilisation durable (moto, véhicule, matériel, machine, ordinateur, frigo, mobilier, local...) "
                        "avec calcul automatique de la durée d'amortissement et du tableau d'amortissement, visible dans l'onglet États > Immobilisations. "
                        "OBLIGATOIRE pour toute immobilisation : initiale de départ / antérieure (est_initiale=true, sans décaisser la caisse) "
                        "OU nouvel achat payé par la trésorerie (est_initiale=false). NE JAMAIS utiliser enregistrer_operation_tresorerie ni le compte 104."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "designation": types.Schema(type=S, description="Nom précis du bien ou équipement (ex: Moto, Congélateur 500L, Ordinateur portable)."),
                            "valeur_fcfa": types.Schema(type=I, description="Valeur d'achat ou valeur d'origine en FCFA."),
                            "est_initiale": types.Schema(type=B, description="true si c'est un bien initial de départ / acquis avant Growth (sans impacter la caisse actuelle) ; false s'il s'agit d'un nouvel achat payé maintenant."),
                            "date_acquisition": types.Schema(type=S, description="Date exacte d'acquisition (AAAA-MM-JJ, JJ/MM/AAAA ou mois/année, ex: 15/03/2024 ou 2024). NE JAMAIS inventer ni mettre aujourd'hui si l'utilisateur ne l'a pas encore précisée : laisse vide !"),
                            "source_paiement": types.Schema(type=S, description="Obligatoire UNIQUEMENT si est_initiale=false : WAVE, WAVE_BUSINESS, ORANGE_MONEY, ORANGE_BUSINESS, ESPECES ou BANQUE. Laisser vide si est_initiale=true."),
                            "compte_syscohada": types.Schema(type=S, description="Optionnel : 245 (transport/moto), 244 (mobilier/informatique/froid), 241 (matériel & outillage). Auto-détecté si omis."),
                        },
                        required=["designation", "valeur_fcfa", "est_initiale"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="corriger_ou_annuler_operation",
                    description=(
                        "Corrige ou annule une opération déjà enregistrée (vente, dépense, avance, virement) ou un reçu erroné "
                        "lorsque l'utilisateur signale une erreur ('j'ai fait une erreur', 'tu t'es trompé', 'c'était X pas Y', "
                        "'annule ça', 'c'était un devis pas à crédit'). Ne JAMAIS créer un doublon avec enregistrer_operation_tresorerie."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "type_correction": types.Schema(type=S, description="MODIFIER ou ANNULER"),
                            "tx_index": types.Schema(type=I, description="Numéro d'index (#1 = plus récente, #2 = deuxième...) issu du CONTEXTE LIVE si l'utilisateur dit 'la 2e', 'la 1ère', '#2'."),
                            "tx_id": types.Schema(type=S, description="ID exact de l'opération issu du CONTEXTE LIVE si connu."),
                            "cible_libelle": types.Schema(type=S, description="Nom du client/fournisseur/employé ou mot-clé de l'opération (ou 'dernier' pour la plus récente)."),
                            "ancien_montant_fcfa": types.Schema(type=I, description="Ancien montant en FCFA si mentionné pour mieux cibler l'opération."),
                            "nouveau_montant_fcfa": types.Schema(type=I, description="Nouveau montant corrigé en FCFA (si MODIFIER)."),
                            "nouveau_libelle": types.Schema(type=S, description="Nouveau libellé / description corrigée (si MODIFIER)."),
                            "nouveau_mode_paiement": types.Schema(type=S, description="Nouveau mode de paiement corrigé : WAVE, WAVE_BUSINESS, ORANGE_MONEY, ORANGE_BUSINESS, ESPECES ou BANQUE."),
                            "nouveau_compte_syscohada": types.Schema(type=S, description="Nouveau compte SYSCOHADA si erreur de catégorie (701, 706, 601, 605, 622, 624, 104...)."),
                            "nouveau_type_flux": types.Schema(type=S, description="ENTREE ou SORTIE si erreur de sens (vente vs dépense)."),
                            "annuler_aussi_creance_liee": types.Schema(type=B, description="true si la créance carnet et/ou le reçu archivé lié au même tiers doit aussi être corrigé/annulé (ex: reçu à crédit -> devis)."),
                        },
                        required=["type_correction"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="consulter_situation_financiere",
                    description=(
                        "Consulte les vraies données en direct dans Supabase : clients débiteurs (créances), dettes fournisseurs, "
                        "trésorerie disponible par canal (Wave, Orange Money, Espèces, Total) ou détail d'un tiers sur demande."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "scope": types.Schema(type=S, description="CLIENTS, FOURNISSEURS, TRESORERIE, PAIE, STOCK ou TOUT"),
                            "format_demande": types.Schema(type=S, description="COMPLET, NOMS_SEULEMENT, NOMBRE_SEULEMENT ou TOTAL_SEULEMENT"),
                            "tiers_nom": types.Schema(type=S, description="Optionnel : nom exact du client ou fournisseur si la question porte sur un tiers précis."),
                            "terme_produit": types.Schema(type=S, description="Optionnel : nom d'un article précis si la question porte sur le stock d'un produit."),
                            "detail_lignes": types.Schema(type=B, description="true UNIQUEMENT si l'utilisateur demande le détail des articles/motifs ou pourquoi un client doit ce montant. false par défaut."),
                        },
                        required=["scope"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="gerer_catalogue_stock",
                    description=(
                        "Ajoute 1 à 100+ produits au stock (inventaire initial ou nouvel achat/entrée), "
                        "corrige une ligne précise (prix achat, prix vente, quantité, unité, nom), "
                        "supprime un article, ou oriente vers l'application Growth (onglet Stock). "
                        "RÈGLES STRICTES : NE JAMAIS deviner un prix d'achat unitaire manquant (omets le champ ou mets null s'il manque), "
                        "et NE JAMAIS inventer un prix de vente (laisse null si le commerçant n'en a pas parlé)."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "action": types.Schema(type=S, description="AJOUTER_LIGNES, CORRIGER_LIGNE, SUPPRIMER_LIGNE, ENVOYER_LIEN_TABLEAU ou SAUVEGARDER_MODELE_STOCK (pour enregistrer l'architecture de stock perso de l'utilisateur comme son nouveau mode par défaut)."),
                            "modele_stock": types.Schema(type=O, description="Pour SAUVEGARDER_MODELE_STOCK : {'unite_defaut':'sac', 'mode_vente_defaut':'DETAIL', 'unite_detail_defaut':'kg', 'champs_metier':['Pointure','Couleur']}."),
                            "operation_type": types.Schema(type=S, description="INITIAL (stock déjà en boutique) ou ENTREE (réapprovisionnement / nouvel achat)."),
                            "items": types.Schema(
                                type=A,
                                description="Liste complète des articles détectés (même 50+ articles dans une seule note vocale).",
                                items=types.Schema(
                                    type=O,
                                    properties={
                                        "produit": types.Schema(type=S, description="Nom complet du produit (ex: Riz parfumé 25 kg)."),
                                        "categorie": types.Schema(type=S, description="Catégorie optionnelle."),
                                        "quantite": types.Schema(type=N, description="Quantité comptée ou achetée (null si non dite)."),
                                        "unite": types.Schema(type=S, description="Unité : sac, carton, bidon, bouteille, pièce, unité, kg, g, litre, ml..."),
                                        "contenance_par_unite": types.Schema(type=N, description="Optionnel : si carton/sac sans poids dans le nom (ex: carton de 24 pièces -> 24)."),
                                        "unite_detail": types.Schema(type=S, description="Optionnel : unité de détail contenue (kg, g, litre, ml, pièce...)."),
                                        "mode_vente": types.Schema(type=S, description="ENTIER (vend le sac/carton entier) ou DETAIL (puise dessus au g/kg/ml/pièce) uniquement si explicitement précisé."),
                                        "prix_achat_unitaire": types.Schema(type=I, description="Prix d'achat exact en FCFA saisi (unitaire ou total selon `prix_achat_portee`) ; OMETTRE/null si non dit !"),
                                        "prix_achat_portee": types.Schema(type=S, description="UNITAIRE si le commerçant précise que c'est le prix d'1 unité/sac/carton, TOTAL si c'est pour tout le lot, ou NON_PRECISE s'il donne un prix avec quantité > 1 sans préciser si c'est unitaire ou total."),
                                        "prix_vente_unitaire": types.Schema(type=I, description="Prix de vente unitaire exact en FCFA UNIQUEMENT si explicitement dit par le commerçant ; sinon OMETTRE/null !"),
                                        "prix_vente_detail": types.Schema(type=N, description="Optionnel : prix de vente au détail si précisé (ex: 500 F les 100 g)."),
                                        "quantite_base_detail": types.Schema(type=N, description="Optionnel : quantité de détail correspondant à prix_vente_detail (défaut 1, ex: 100 pour 500 F les 100 g)."),
                                        "attributs_metier": types.Schema(type=O, description="Optionnel : champs métier spécifiques mentionnés par le commerçant (ex: {'Pointure':'42', 'Couleur':'Noir', 'Expiration':'03/2027', 'Métrage':'3m', 'Marque':'Samsung'})."),
                                    },
                                    required=["produit"],
                                ),
                            ),
                            "cible_produit": types.Schema(type=S, description="Pour CORRIGER_LIGNE / SUPPRIMER_LIGNE : nom du produit à modifier/retirer."),
                            "nouveau_nom": types.Schema(type=S, description="Nouveau nom corrigé du produit."),
                            "nouvelle_quantite": types.Schema(type=I, description="Nouvelle quantité corrigée."),
                            "nouveau_prix_achat": types.Schema(type=I, description="Nouveau prix d'achat unitaire corrigé en FCFA."),
                            "nouveau_prix_vente": types.Schema(type=I, description="Nouveau prix de vente unitaire corrigé en FCFA."),
                            "effacer_prix_vente": types.Schema(type=B, description="true pour supprimer le prix de vente."),
                            "nouvelle_unite": types.Schema(type=S, description="Nouvelle unité corrigée."),
                            "confirmer_unite_differente": types.Schema(type=B, description="true si le commerçant a confirmé le mélange entre deux conditionnements."),
                            "source_paiement": types.Schema(type=S, description="Pour operation_type='ENTREE' (nouvel achat / réapprovisionnement) : WAVE, WAVE_BUSINESS, ORANGE_MONEY, ORANGE_BUSINESS, ESPECES, BANQUE ou CREDIT."),
                            "tiers_nom": types.Schema(type=S, description="Nom du fournisseur si operation_type='ENTREE' et source_paiement='CREDIT'."),
                        },
                        required=["action"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="repondre_question_stock",
                    description=(
                        "Gère pas à pas la file `Question Stock en attente` (1 question par message/note vocale) : "
                        "- action='PRET' quand le commerçant répond oui / je suis prêt à démarrer les questions ; "
                        "- action='REPONDRE' quand il répond à la question en cours (entier vs détail/puiser dessus, contenance, unité de détail, prix d'achat unitaire/total ou tarif détail) ; "
                        "- action='STATUT' si le commerçant demande combien de questions il reste à poser ; "
                        "- action='ANNULER' s'il souhaite arrêter ou remettre à plus tard."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "action": types.Schema(type=S, description="PRET, REPONDRE, STATUT ou ANNULER"),
                            "mode_vente": types.Schema(type=S, description="ENTIER (vend le gros contenant entier) ou DETAIL (puise dessus / vend au litre, g, kg, ml, pièce, verre, tas). Dès que le commerçant cite une vente au détail ou au litre/gramme/pièce, mets TOUJOURS DETAIL."),
                            "contenance_par_unite": types.Schema(type=N, description="Nombre d'unités/kg/litres dans 1 gros contenant (ex: 24 pour carton de 24)."),
                            "unite_detail": types.Schema(type=S, description="Petite unité de vente : g, kg, ml, cl, litre, pièce, sachet, verre..."),
                            "prix_achat_unitaire": types.Schema(type=N, description="Prix d'achat en FCFA si la question portait sur un prix d'achat manquant."),
                            "prix_achat_portee": types.Schema(type=S, description="UNITAIRE si le commerçant répond que c'est pour 1 seule unité/sac/carton, ou TOTAL si c'est le prix total de tout le lot."),
                            "prix_vente_unitaire": types.Schema(type=N, description="Prix de vente du contenant entier si précisé."),
                            "prix_vente_detail": types.Schema(type=N, description="Prix de vente au détail UNIQUEMENT si dit pour la petite unité (ex: 500 pour 500 F le litre). NE JAMAIS y copier le prix du gros contenant (sac/bidon/carton) !"),
                            "quantite_base_detail": types.Schema(type=N, description="Quantité correspondant à prix_vente_detail (défaut 1, ex: 100 si 500 F les 100 g)."),
                            "pas_encore_prix": types.Schema(type=B, description="true UNIQUEMENT si l'utilisateur répond explicitement 'pas encore' ou refuse de fixer le prix détail."),
                        },
                        required=["action"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="activer_reponse_texte_unique",
                    description=(
                        "Active l'envoi de cette réponse en message texte écrit (puis retour automatique en vocal au message suivant) "
                        "lorsque l'utilisateur demande 'envoie en texte', 'par écrit', 'écris-le moi'."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "renvoyer_dernier_message": types.Schema(type=B, description="true si l'utilisateur demande juste le message précédent en texte sans nouvelle question."),
                        },
                    ),
                ),
                types.FunctionDeclaration(
                    name="explorer_donnees_pme",
                    description=(
                        "Outil universel en lecture seule pour répondre à TOUTE question nouvelle, complexe ou analytique sur l'entreprise "
                        "(historique de ventes/dépenses par date/produit/canal, justificatifs manquants, classement par marge/quantité, "
                        "mouvements de stock, reçus/devis passés, créances/dettes filtrées, bilans/états, OU anciennes discussions WhatsApp/App). "
                        "Utilise-le dès qu'une question dépasse les raccourcis simples ou fait référence à une autre discussion."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "source": types.Schema(type=S, description="TRANSACTIONS, STOCK, CARNET, RECUS, ETATS ou DISCUSSIONS"),
                            "recherche": types.Schema(type=S, description="Mots-clés produit, client, fournisseur, libellé ou catégorie."),
                            "date_debut": types.Schema(type=S, description="Date début YYYY-MM-DD optionnelle."),
                            "date_fin": types.Schema(type=S, description="Date fin YYYY-MM-DD optionnelle."),
                            "type_flux": types.Schema(type=S, description="Optionnel : VENTE, DEPENSE, ENTREE, SORTIE, CREANCE_CLIENT, DETTE_FOURNISSEUR, RECU, DEVIS."),
                            "compte_syscohada": types.Schema(type=S, description="Préfixe compte SYSCOHADA optionnel (ex: 701, 601, 6)."),
                            "source_paiement": types.Schema(type=S, description="Optionnel : WAVE, ORANGE_MONEY, ESPECES, BANQUE."),
                            "statut": types.Schema(type=S, description="Optionnel : MANQUANT (justificatifs manquants), RUPTURE, FAIBLE, EN_COURS, SOLDE, TOUS."),
                            "group_by": types.Schema(type=S, description="Optionnel pour TRANSACTIONS : jour, mois, compte, canal, flux."),
                            "sort_by": types.Schema(type=S, description="date_desc, date_asc, montant_desc ou montant_asc."),
                            "limit": types.Schema(type=I, description="Nombre max de lignes (défaut 25, max 60)."),
                        },
                        required=["source"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="memoriser_regle_metier",
                    description=(
                        "Enregistre durablement une règle métier, habitude de l'entreprise ou correction apprise par Growth "
                        "(ex: 'chez moi un carton contient 12 paquets', 'la dernière colonne c'est le prix de vente', "
                        "'non, je parlais du stock et non de la caisse'). Appelle cet outil dès que le commerçant t'enseigne une règle ou te corrige."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "action": types.Schema(type=S, description="AJOUTER, CORRIGER_APPRENDRE, LISTER ou SUPPRIMER"),
                            "regle": types.Schema(type=S, description="Règle claire et réutilisable à retenir (pour AJOUTER / CORRIGER_APPRENDRE / SUPPRIMER)."),
                            "categorie": types.Schema(type=S, description="STOCK, PRIX, COMPTABILITE, FORMAT, TIERS ou GENERAL."),
                            "question_originale": types.Schema(type=S, description="Optionnel : la question ou situation d'origine à associer à cette correction."),
                            "regle_id": types.Schema(type=S, description="Optionnel pour SUPPRIMER."),
                        },
                        required=["action"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="signaler_evolution_a_coder",
                    description=(
                        "Envoie directement dans la section 'À coder' du Cockpit Créateur tout bug logiciel, "
                        "problème d'interface/bouton ou nouvelle fonctionnalité technique demandée par le commerçant "
                        "que Growth ne peut pas exécuter avec ses outils actuels."
                    ),
                    parameters=types.Schema(
                        type=O,
                        properties={
                            "detail_technique": types.Schema(type=S, description="Description claire de ce qu'il faut coder ou corriger."),
                        },
                        required=["detail_technique"],
                    ),
                ),
            ]
        )
    ]


def _extract_user_spoken_corpus(user_text: str, history_50: str) -> str:
    cur = str(user_text or "").strip()
    cur_low = _norm_accents(cur)
    # Si le message courant déclare déjà une créance/dette avec nom + montant, valider STRICTEMENT sur ce message
    # pour éviter qu'un ancien objet d'un autre tour ne valide un champ laissé vide ici.
    est_nouvelle_decl = bool(
        re.search(r"\b(?:me doit|me doivent|je dois|on me doit)\b", cur_low)
        and re.search(r"\b\d{2,}\b", cur_low)
    )
    if est_nouvelle_decl:
        return cur_low
    hist_u = [
        ln for ln in str(history_50 or "").splitlines()
        if any(k in ln.lower() for k in ("commerçant", "client", "utilisateur", "user"))
    ][-1:]
    return _norm_accents(f"{cur} {' '.join(hist_u)}")


async def executer_agent_growth(
    sender_phone: str,
    user_text: str,
    media_tuple: Any,
    history_50: str,
    entreprise: Dict[str, Any],
    onboarding_state: Dict[str, Any],
    sp: Any,
    callbacks: Dict[str, Any],
    chat_history_turns: Optional[List[Dict[str, Any]]] = None,
) -> Optional[str]:
    """
    Exécute un tour conversationnel via Gemini Function Calling.
    Retourne une réponse WhatsApp finale (str) si l'agent a abouti,
    ou None si Gemini est indisponible (déclenchant alors le repli déterministe).
    """
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    anth_key_top = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not api_key and not anth_key_top:
        return None

    clean_p = re.sub(r"\D", "", str(sender_phone or ""))
    ent_id = (entreprise or {}).get("id")
    today_iso = datetime.now().strftime("%Y-%m-%d")
    today_fr = datetime.now().strftime("%d/%m/%Y")

    # Résumé compact du contexte live (modele_recu + créances/dettes ouvertes + pending_preuve_tx)
    mod_recu = dict((onboarding_state or {}).get("modele_recu") or {})
    mod_res = {k: v for k, v in mod_recu.items() if k not in ("logo_b64", "html_template")}
    mod_res["has_custom_html"] = bool(mod_recu.get("html_template"))
    has_logo = bool(mod_recu.get("logo_b64") or (mod_recu.get("logo_path") and os.path.exists(str(mod_recu.get("logo_path")))))
    mod_res["has_logo"] = has_logo

    def _get_tx_helper():
        fn = callbacks.get("get_transactions_resilient")
        if fn:
            return fn
        from chat_grow.database import get_transactions_resilient as _db_gtx
        return _db_gtx

    def _get_recus_helper():
        fn = callbacks.get("get_recus_archive")
        if fn:
            return fn
        from chat_grow.whatsapp_features import _get_recus_emis_archive as _wf_grc
        return _wf_grc

    def _fetch_carnet_sync():
        if not (sp and ent_id):
            return []
        try:
            return (
                sp.table("dettes_creances")
                .select("id, type, tiers_nom, montant_initial_fcfa, montant_restant_fcfa, date_echeance, statut, notes, created_at")
                .eq("entreprise_id", ent_id)
                .neq("statut", "SOLDE")
                .neq("statut", "ANNULE")
                .neq("statut", "IRRECOUVRABLE")
                .order("created_at", desc=True)
                .limit(25)
                .execute()
                .data or []
            )
        except Exception:
            return []

    def _fetch_tx_sync():
        try:
            return (_get_tx_helper()(str(ent_id)) if ent_id else []) or []
        except Exception:
            return []

    def _fetch_recus_sync():
        try:
            return (_get_recus_helper()(clean_p) or [])
        except Exception:
            return []

    # Paralléliser les 3 lectures DB/disque au lieu de les enchaîner séquentiellement
    open_carnet, _raw_txs, _raw_recs = await asyncio.gather(
        asyncio.to_thread(_fetch_carnet_sync),
        asyncio.to_thread(_fetch_tx_sync),
        asyncio.to_thread(_fetch_recus_sync),
    )

    _grp_sum: Dict[Tuple[str, str], dict] = {}
    for _r in open_carnet:
        _k_sum = (_norm_accents(_r.get("tiers_nom") or ""), str(_r.get("type") or ""))
        if _k_sum not in _grp_sum:
            _grp_sum[_k_sum] = {
                "tiers_nom": _r.get("tiers_nom"),
                "type": _r.get("type"),
                "initial_total": 0,
                "paye_total": 0,
                "reste_total": 0,
                "nb_lignes": 0,
                "echeance": str(_r.get("date_echeance") or "")[:10] or None,
            }
        _init_r = int(round(float(_r.get("montant_initial_fcfa") or 0)))
        _rest_r = int(round(float(_r.get("montant_restant_fcfa") or 0)))
        _grp_sum[_k_sum]["initial_total"] += _init_r
        _grp_sum[_k_sum]["reste_total"] += _rest_r
        _grp_sum[_k_sum]["paye_total"] += max(0, _init_r - _rest_r)
        _grp_sum[_k_sum]["nb_lignes"] += 1
    carnet_summary = list(_grp_sum.values())[:15]

    pend_preuve = _get_fresh_pending(
        onboarding_state, "pending_preuve_tx", ttl_seconds=2400,
        clean_phone=clean_p, upd_fn=callbacks.get("update_onboarding_state"),
    )
    pend_ech = _get_fresh_pending(
        onboarding_state, "pending_date_echeance_carnet", ttl_seconds=2400,
        clean_phone=clean_p, upd_fn=callbacks.get("update_onboarding_state"),
    )
    pend_relance = _get_fresh_pending(
        onboarding_state, "pending_relance_dette", ttl_seconds=43200,
        clean_phone=clean_p, upd_fn=callbacks.get("update_onboarding_state"),
    )
    pend_stock_q = _get_fresh_pending(
        onboarding_state, "pending_stock_questions", ttl_seconds=3600,
        clean_phone=clean_p, upd_fn=callbacks.get("update_onboarding_state"),
    )

    # Détection de la langue réelle du message courant (règle stricte: français par défaut)
    from chat_grow.voice_processor import detecter_langue_texte
    lang_msg = detecter_langue_texte(user_text or "")

    recent_tx_summary: List[dict] = []
    for _idx, _t in enumerate(_raw_txs[:8], 1):
        recent_tx_summary.append({
            "index": _idx,
            "id": str(_t.get("id") or ""),
            "date": str(_t.get("date_operation") or "")[:10],
            "libelle": str(_t.get("libelle") or "")[:60],
            "montant_fcfa": int(round(float(_t.get("montant_fcfa") or 0))),
            "canal": LABEL_CANAUX.get(str(_t.get("source_paiement") or "").upper(), str(_t.get("source_paiement") or "")),
            "flux": str(_t.get("type_flux") or ""),
            "compte": str(_t.get("compte_syscohada") or ""),
        })

    recent_recus_summary: List[dict] = []
    for _idx, _rc in enumerate(_raw_recs[:5], 1):
        recent_recus_summary.append({
            "index": _idx,
            "recu_numero": str(_rc.get("recu_numero") or _rc.get("id") or ""),
            "type": str(_rc.get("type_document") or "RECU"),
            "client": str(_rc.get("client_nom") or ""),
            "montant_fcfa": int(round(float(_rc.get("montant_total_fcfa") or _rc.get("montant_fcfa") or 0))),
            "mode": str(_rc.get("mode_label") or ""),
            "date": str(_rc.get("date_fr") or "")[:16],
        })

    def _get_versions_helper():
        fn = callbacks.get("get_modele_versions")
        if fn:
            return fn
        from chat_grow.whatsapp_features import _get_modele_recu_versions as _wf_gmv
        return _wf_gmv

    design_versions_summary: List[dict] = []
    try:
        _raw_vs = _get_versions_helper()(clean_p) or []
        for _v in _raw_vs[:6]:
            design_versions_summary.append({
                "version_num": _v.get("version_num"),
                "label": _v.get("label"),
                "date": _v.get("date_fr"),
            })
    except Exception:
        design_versions_summary = []

    direct_media_override: Optional[str] = None
    last_tool_direct_msg: Optional[str] = None
    tools_executed: List[str] = []
    required_followups: Dict[str, str] = {}

    async def _emit_live_step(label: str, step_key: str = "", speak_text: str = ""):
        try:
            cb = LIVE_UI_EMIT_CB_CTX.get()
            if cb and (label or speak_text):
                _is_wo = str(lang_msg or "").lower().startswith("wo")
                _wo_map = {
                    "stock": "Mangi dugg ci sa stock ngir seet…",
                    "avance": "Mangi seet sa avances yi te bind ko ci journal bi…",
                    "journal": "Mangi bind opération bi ci sa caisse…",
                    "carnet": "Mangi dugg ci sa carnet…",
                    "recap": "Bind nañu ko, mangi waajal récap bi…",
                }
                _lbl_out = (_wo_map.get(step_key) if (_is_wo and step_key in _wo_map and not speak_text) else None) or str(label or speak_text)
                ev_obj = {"type": "live_step", "label": _lbl_out, "lang": ("wo" if _is_wo else "fr")}
                if step_key:
                    ev_obj["step_key"] = str(step_key)
                if speak_text:
                    ev_obj["speak_text"] = str(speak_text)
                res_cb = cb(ev_obj)
                if asyncio.iscoroutine(res_cb):
                    await res_cb
                await asyncio.sleep(0)
        except Exception:
            pass

    async def _run_tool(fn_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal last_tool_direct_msg
        tools_executed.append(fn_name)

        ob_cur = callbacks["get_onboarding_state"](clean_p) or {}
        if fn_name == "envoyer_apercu_recu":
            par_def = bool(args.get("par_defaut", False))
            fmt_f = str(args.get("format_force") or "").upper().strip()
            msg_ap = await callbacks["send_receipt_preview"](ob_cur, use_default=par_def, format_force=fmt_f)
            return {"status": "sent", "par_defaut": par_def, "message_suggestion": msg_ap}

        if fn_name == "personnaliser_modele_recu":
            mod_c = dict(ob_cur.get("modele_recu") or {})
            act_ver = str(args.get("action_version") or "").upper().strip()
            if act_ver == "LISTER_VERSIONS":
                vs_list = _get_versions_helper()(clean_p) or []
                send_vs_fn = callbacks.get("send_versions_list")
                if send_vs_fn and vs_list:
                    await send_vs_fn(clean_p)
                return {
                    "status": "versions_listed",
                    "count": len(vs_list),
                    "versions": [
                        {"version_num": v.get("version_num"), "label": v.get("label"), "date": v.get("date_fr")}
                        for v in vs_list[:10]
                    ],
                }
            if act_ver in ("REVENIR_PRECEDENT", "RESTAURER_VERSION"):
                rest_fn = callbacks.get("restore_modele_version")
                if not rest_fn:
                    from chat_grow.whatsapp_features import _restaurer_version_modele_recu as _wf_rest_v
                    rest_fn = _wf_rest_v
                tgt_v = "PREVIOUS" if act_ver == "REVENIR_PRECEDENT" else (args.get("version_num") or "PREVIOUS")
                res_rest = rest_fn(clean_p, tgt_v)
                if not res_rest:
                    return {"status": "no_previous_version", "message": "Aucune ancienne version sauvegardée pour revenir en arrière."}
                ver_info = res_rest.get("version") or {}
                if bool(args.get("envoyer_apercu", True)):
                    ob_rest = callbacks["get_onboarding_state"](clean_p) or {}
                    await callbacks["send_receipt_preview"](ob_rest, use_default=False, format_force="")
                return {
                    "status": "version_restored",
                    "version_num": ver_info.get("version_num"),
                    "label": ver_info.get("label"),
                    "date": ver_info.get("date_fr"),
                }

            if args.get("valider_seulement"):
                mod_c["configure"] = True
                callbacks["update_onboarding_state"](clean_p, "modele_recu", mod_c)
                return {"status": "validated", "message": "Votre style de reçu est mémorisé définitivement."}

            # Sauvegarder automatiquement une version historique avant de modifier le modèle actuel
            save_ver_fn = callbacks.get("save_modele_version")
            if not save_ver_fn:
                from chat_grow.whatsapp_features import _sauvegarder_version_modele_recu as _wf_save_v
                save_ver_fn = _wf_save_v
            try:
                save_ver_fn(clean_p, mod_c)
            except Exception:
                pass

            if args.get("reinitialiser_design"):
                mod_c.pop("html_template", None)

            exemplaire_bytes: Optional[bytes] = None
            exemplaire_mime: str = "image/jpeg"

            if media_tuple and args.get("utiliser_logo_joint"):
                m_bytes, _ = await callbacks["download_meta_media"](media_tuple[1])
                if not m_bytes:
                    return {"status": "error", "error": "Impossible de télécharger l'image du logo. Renvoyez-la."}
                logos_dir = os.path.join(callbacks["static_dir"], "logos")
                os.makedirs(logos_dir, exist_ok=True)
                logo_fp = os.path.join(logos_dir, f"logo_{clean_p}.png")
                try:
                    from PIL import Image
                    im_lg = Image.open(io.BytesIO(m_bytes)).convert("RGBA")
                    im_lg.thumbnail((220, 220))
                    im_lg.save(logo_fp, format="PNG")
                    buf_b64 = io.BytesIO()
                    im_lg.save(buf_b64, format="PNG", optimize=True)
                    mod_c["logo_b64"] = base64.b64encode(buf_b64.getvalue()).decode("ascii")
                except Exception:
                    with open(logo_fp, "wb") as flg:
                        flg.write(m_bytes)
                mod_c["logo_path"] = logo_fp

            elif media_tuple and args.get("analyser_exemplaire_joint"):
                m_bytes, m_mime = await callbacks["download_meta_media"](media_tuple[1])
                if m_bytes:
                    exemplaire_bytes = m_bytes
                    exemplaire_mime = m_mime or "image/jpeg"
                    from chat_grow.recu_personnalise import analyser_exemplaire_recu_gemini
                    ana = await analyser_exemplaire_recu_gemini(m_bytes, exemplaire_mime)
                    if ana.get("couleur_hex"):
                        mod_c["couleur_hex"] = ana["couleur_hex"]
                    if ana.get("couleur_nom"):
                        mod_c["couleur_nom"] = ana["couleur_nom"]
                    if ana.get("style"):
                        mod_c["style"] = ana["style"]
                    if ana.get("mention_bas"):
                        mod_c["mention_bas"] = ana["mention_bas"]
                    mod_c["exemplaire_analyse"] = True

            from chat_grow.recu_personnalise import COULEURS_MARQUE
            def _to_hex(val: Optional[str]) -> Optional[str]:
                if not val:
                    return None
                v = str(val).strip().lower()
                if re.match(r"^#[0-9a-f]{6}$", v):
                    return v.upper()
                return COULEURS_MARQUE.get(v)

            visual_notes: List[str] = []
            if "sans_bordure" in args and args["sans_bordure"] is not None:
                mod_c["sans_bordure"] = bool(args["sans_bordure"])
                visual_notes.append("sans bordure extérieure" if mod_c["sans_bordure"] else "avec bordure encadrée aux couleurs de la marque")
            hx_m = _to_hex(args.get("couleur_montants"))
            if hx_m:
                mod_c["couleur_montant_hex"] = hx_m
                visual_notes.append(f"couleur des montants et chiffres : {hx_m}")
            hx_h = _to_hex(args.get("couleur_entete"))
            if hx_h:
                mod_c["couleur_hex"] = hx_h
                visual_notes.append(f"couleur du titre / en-tête : {hx_h}")
            c_f = str(args.get("couleur_fond") or "").strip().lower()
            if c_f:
                if "crem" in _norm_accents(c_f) or "beige" in c_f:
                    mod_c["couleur_fond_hex"] = "#FFFDF5"
                elif any(k in c_f for k in ("noir", "sombre", "dark")):
                    mod_c["couleur_fond_hex"] = "#111827"
                elif "blanc" in c_f or "white" in c_f:
                    mod_c["couleur_fond_hex"] = "#FFFFFF"
                elif re.match(r"^#[0-9a-f]{6}$", c_f):
                    mod_c["couleur_fond_hex"] = c_f.upper()
                if mod_c.get("couleur_fond_hex"):
                    visual_notes.append(f"couleur de fond du ticket : {mod_c['couleur_fond_hex']}")

            for k_bool in ("afficher_tampon", "afficher_nature", "afficher_ninea", "afficher_rccm", "afficher_qr"):
                if k_bool in args and args[k_bool] is not None:
                    mod_c[k_bool] = bool(args[k_bool])
            if args.get("style") in ("TICKET_CAISSE", "FACTURE_MODERNE"):
                mod_c["style"] = args["style"]
                visual_notes.append(f"style général : {args['style']}")
            if str(args.get("taille_logo") or "").upper() in ("PETIT", "MOYEN", "GRAND"):
                mod_c["taille_logo"] = str(args["taille_logo"]).upper()
                sz_mm = {"PETIT": "14mm", "MOYEN": "20mm", "GRAND": "28mm"}[mod_c["taille_logo"]]
                visual_notes.append(f"taille du logo : {mod_c['taille_logo']} (max-width/max-height {sz_mm})")
            if str(args.get("format_prefere") or "").upper() in ("IMAGE", "PDF", "BOTH"):
                mod_c["format"] = str(args["format_prefere"]).upper()
            for k_str in ("mention_bas", "telephone_affiche", "adresse_affichee"):
                if args.get(k_str):
                    mod_c[k_str] = str(args[k_str]).strip()

            instr_design = str(args.get("instructions_design") or "").strip()
            if instr_design or exemplaire_bytes or (mod_c.get("html_template") and visual_notes):
                from chat_grow.recu_html_engine import modifier_template_html_ia
                full_design_req = "; ".join([x for x in ([instr_design] + visual_notes) if x])
                if exemplaire_bytes and not full_design_req:
                    full_design_req = "Reproduis fidèlement le style visuel, l'alignement, les couleurs et la structure de cette photo d'exemple."
                new_html = await modifier_template_html_ia(
                    mod_c.get("html_template"),
                    full_design_req or (user_text or ""),
                    config_ent=mod_c,
                    image_bytes=exemplaire_bytes,
                    image_mime=exemplaire_mime,
                )
                if new_html:
                    mod_c["html_template"] = new_html

            mod_c["configure"] = True
            callbacks["update_onboarding_state"](clean_p, "modele_recu", mod_c)
            mod_public = {k: v for k, v in mod_c.items() if k not in ("logo_b64", "html_template")}
            mod_public["has_custom_html"] = bool(mod_c.get("html_template"))
            if not bool(args.get("envoyer_apercu", True)):
                return {"status": "updated_saved_no_preview", "modele": mod_public}
            ob_fresh = callbacks["get_onboarding_state"](clean_p) or {}
            msg_ap = await callbacks["send_receipt_preview"](ob_fresh, use_default=False, format_force="")
            return {"status": "updated_and_preview_sent", "modele": mod_public, "message_suggestion": msg_ap}

        if fn_name == "generer_et_envoyer_recu_client":
            cli_nom = str(args.get("client_nom") or "").strip()
            if not cli_nom:
                return {"status": "missing_fields", "missing": ["le nom du client"]}
            typ_doc = "DEVIS" if str(args.get("type_document") or "").upper() == "DEVIS" else "RECU"
            fmt_out = str(args.get("format_sortie") or "").upper().strip()

            mnt_arg = int(args.get("montant_total_fcfa") or 0)
            art_arg = str(args.get("articles") or "").strip()
            req_recu_num = str(args.get("recu_numero") or "").strip()
            wants_resend = bool(args.get("renvoyer_archive")) or bool(req_recu_num) or (
                not art_arg
                and mnt_arg <= 0
                and any(k in _norm_accents(user_text or "") for k in ("pas recu", "renvo", "redonne", "celui que", "toujours rien"))
            )

            resend_fn = callbacks.get("resend_archived_receipt")
            if resend_fn and _raw_recs and wants_resend:
                cli_q_arc = _norm_accents(cli_nom)
                arc_match = None
                for _ar in _raw_recs:
                    ar_num = str(_ar.get("recu_numero") or _ar.get("id") or "")
                    ar_cli = _norm_accents(_ar.get("client_nom") or "")
                    if req_recu_num and ar_num == req_recu_num:
                        arc_match = _ar
                        break
                    if not arc_match and cli_q_arc and (cli_q_arc in ar_cli or ar_cli in cli_q_arc):
                        if str(_ar.get("type_document") or "RECU").upper() == typ_doc:
                            arc_match = _ar
                if arc_match:
                    ar_id = str(arc_match.get("recu_numero") or arc_match.get("id") or "")
                    msg_rs = await resend_fn(clean_p, ar_id)
                    return {
                        "status": "resent_from_archive",
                        "recu_numero": ar_id,
                        "client_nom": arc_match.get("client_nom") or cli_nom,
                        "montant_fcfa": int(round(float(arc_match.get("montant_total_fcfa") or arc_match.get("montant_fcfa") or 0))),
                        "message_suggestion": msg_rs,
                    }
            mode_norm = _normaliser_source_paiement(args.get("mode_paiement"))
            cherch_ex = bool(args.get("chercher_existant", True)) and not (typ_doc == "DEVIS" and mnt_arg > 0 and bool(art_arg))

            from chat_grow.expert_assistant import parse_notes_carnet
            det_r: Dict[str, Any] = {
                "client_nom": cli_nom,
                "type_document": typ_doc,
                "articles": art_arg,
                "montant_fcfa": mnt_arg,
                "format_force": fmt_out or None,
                "couleur_montant_hex": "",
                "date_recu": str(args.get("date_recu") or "").strip(),
            }
            if typ_doc == "DEVIS":
                det_r["mode_code"] = "DEVIS"
                det_r["mode_label"] = "Proforma"
                det_r["mode_mentionne"] = True
                det_r["est_credit"] = False
            elif mode_norm:
                det_r["mode_code"] = mode_norm
                det_r["mode_label"] = LABEL_CANAUX.get(mode_norm, mode_norm)
                det_r["mode_mentionne"] = True
                det_r["est_credit"] = (mode_norm == "CREDIT")
            else:
                det_r["mode_code"] = "ESPECES"
                det_r["mode_label"] = "Espèces"
                det_r["mode_mentionne"] = False
                det_r["est_credit"] = False

            from_existing = False
            if cherch_ex and sp and ent_id:
                cli_q = _norm_accents(cli_nom)
                cands = [
                    r for r in open_carnet
                    if r.get("type") == "CREANCE_CLIENT"
                    and (cli_q in _norm_accents(r.get("tiers_nom")) or _norm_accents(r.get("tiers_nom")) in cli_q)
                ]
                # Vérifier aussi les créances soldées si aucune ouverte ne correspond
                if not cands:
                    try:
                        all_cr = (
                            sp.table("dettes_creances").select("*").eq("entreprise_id", ent_id)
                            .eq("type", "CREANCE_CLIENT").neq("statut", "ANNULE")
                            .order("created_at", desc=True).limit(20).execute().data or []
                        )
                        cands = [
                            r for r in all_cr
                            if (cli_q in _norm_accents(r.get("tiers_nom")) or _norm_accents(r.get("tiers_nom")) in cli_q)
                        ]
                    except Exception:
                        cands = []

                if cands:
                    open_cr = [r for r in cands if int(round(float(r.get("montant_restant_fcfa") or 0))) > 0]
                    pool = open_cr if open_cr else cands
                    chosen = list(pool)
                    if len(pool) > 1 and (mnt_arg > 0 or art_arg):
                        _stop_w = {
                            "creation", "article", "articles", "service", "services",
                            "prestation", "prestations", "vente", "achat", "pour",
                            "avec", "dans", "facture", "recu", "devis", "une", "des",
                            "les", "fcfa", "cfa", "sur", "par",
                        }
                        def _sig_words(txt_s: str) -> List[str]:
                            return [w for w in re.split(r"[^a-z0-9]+", _norm_accents(txt_s)) if len(w) >= 3 and w not in _stop_w]

                        def _dedup_pool(rows_in: List[dict]) -> List[dict]:
                            seen_k = set()
                            out_r = []
                            for r_i in rows_in:
                                m_i = parse_notes_carnet(r_i.get("notes"))
                                tot_i = int(round(float(r_i.get("montant_initial_fcfa") or 0)))
                                words_i = tuple(_sig_words(m_i.get("motif") or "")[:3])
                                k_i = (tot_i, words_i)
                                if k_i not in seen_k:
                                    seen_k.add(k_i)
                                    out_r.append(r_i)
                            return out_r

                        art_ws = _sig_words(art_arg)
                        matched_rows = []
                        if art_ws:
                            for r_c in pool:
                                mot_c = _norm_accents(parse_notes_carnet(r_c.get("notes")).get("motif") or "")
                                if mot_c and any(w in mot_c for w in art_ws):
                                    matched_rows.append(r_c)

                        exact_single = None
                        # Ne cibler une fiche unique par montant que si l'utilisateur n'a pas cité plusieurs articles distincts
                        if mnt_arg > 0 and len(_dedup_pool(matched_rows)) <= 1:
                            exact_matches = [
                                r_c for r_c in pool
                                if int(round(float(r_c.get("montant_initial_fcfa") or 0))) == mnt_arg
                            ]
                            if len(exact_matches) == 1:
                                exact_single = exact_matches[0]
                            elif len(exact_matches) > 1 and art_ws:
                                for r_c in exact_matches:
                                    mot_c = _norm_accents(parse_notes_carnet(r_c.get("notes")).get("motif") or "")
                                    if any(w in mot_c for w in art_ws):
                                        exact_single = r_c
                                        break
                        if exact_single is not None:
                            chosen = [exact_single]
                        else:
                            if matched_rows:
                                chosen = matched_rows
                            # Dédupliquer si une ligne identique (même montant + mêmes mots-clés) gonfle le total au-dessus du montant demandé
                            if mnt_arg > 0:
                                tot_chosen = sum(int(round(float(x.get("montant_initial_fcfa") or 0))) for x in chosen)
                                if tot_chosen > mnt_arg:
                                    deduped = _dedup_pool(chosen)
                                    tot_dedup = sum(int(round(float(x.get("montant_initial_fcfa") or 0))) for x in deduped)
                                    if tot_dedup == mnt_arg or abs(tot_dedup - mnt_arg) < abs(tot_chosen - mnt_arg):
                                        chosen = deduped
                    lignes_grp, tot_s, rest_s, paye_s = [], 0, 0, 0
                    modes_codes_used: List[str] = []
                    modes_labels_used: List[str] = []
                    for r_s in reversed(chosen):
                        meta_s = parse_notes_carnet(r_s.get("notes"))
                        t_s = int(round(float(r_s.get("montant_initial_fcfa") or 0)))
                        rs_s = int(round(float(r_s.get("montant_restant_fcfa") or 0)))
                        p_s = max(0, t_s - rs_s)
                        d_raw = str(meta_s.get("date_debut") or r_s.get("created_at") or "")[:10]
                        d_fr_s = f"{d_raw[8:10]}/{d_raw[5:7]}/{d_raw[0:4]}" if len(d_raw) == 10 and d_raw[4] == "-" else ""
                        mot_s = (meta_s.get("motif") or "").strip() or "Prestation / Vente"
                        lignes_grp.append({"date": d_fr_s, "article": mot_s, "montant_fcfa": t_s})
                        tot_s += t_s
                        rest_s += rs_s
                        paye_s += p_s
                        pms_s = meta_s.get("paiements") or []
                        for pm_item in pms_s:
                            mc = _normaliser_source_paiement(pm_item.get("mode")) or str(pm_item.get("mode") or "").upper()
                            if mc and mc != "CREDIT" and mc not in modes_codes_used:
                                modes_codes_used.append(mc)
                                modes_labels_used.append(LABEL_CANAUX.get(mc, mc))
                    det_r["client_nom"] = chosen[0].get("tiers_nom") or cli_nom
                    det_r["articles"] = ", ".join(x["article"] for x in lignes_grp)
                    if len(lignes_grp) > 1:
                        det_r["lignes"] = lignes_grp
                    det_r["montant_fcfa"] = tot_s
                    det_r["montant_total_fcfa"] = tot_s
                    det_r["montant_paye_fcfa"] = paye_s
                    det_r["reste_a_payer_fcfa"] = rest_s
                    if not det_r.get("mode_mentionne"):
                        if len(modes_codes_used) > 1:
                            det_r["mode_code"] = "MIXTE"
                            det_r["mode_label"] = f"Mixte ({', '.join(modes_labels_used[:3])})"
                        elif len(modes_codes_used) == 1:
                            det_r["mode_code"] = modes_codes_used[0]
                            det_r["mode_label"] = f"{modes_labels_used[0]} (Acompte)" if rest_s > 0 else modes_labels_used[0]
                        else:
                            det_r["mode_code"] = "CREDIT"
                            det_r["mode_label"] = "À crédit"
                        det_r["mode_mentionne"] = True
                    det_r["est_credit"] = (rest_s > 0)
                    from_existing = True
                else:
                    # Fallback : transactions 701/706/4191 mentionnant ce client
                    try:
                        txs_r = (
                            sp.table("transactions").select("date_operation, libelle, montant_fcfa, source_paiement")
                            .eq("entreprise_id", ent_id).in_("compte_syscohada", ["701", "706", "4191"])
                            .order("created_at", desc=True).limit(30).execute().data or []
                        )
                        for r_tr in txs_r:
                            if cli_q in _norm_accents(r_tr.get("libelle") or ""):
                                tot_tr = int(round(float(r_tr.get("montant_fcfa") or 0)))
                                src_tr = str(r_tr.get("source_paiement") or "ESPECES").upper()
                                det_r["articles"] = art_arg or str(r_tr.get("libelle") or "Prestation / Vente")[:70]
                                det_r["montant_fcfa"] = tot_tr
                                det_r["montant_total_fcfa"] = tot_tr
                                det_r["montant_paye_fcfa"] = tot_tr
                                det_r["reste_a_payer_fcfa"] = 0
                                det_r["mode_code"] = src_tr
                                det_r["mode_label"] = LABEL_CANAUX.get(src_tr, src_tr)
                                det_r["mode_mentionne"] = True
                                det_r["est_credit"] = False
                                from_existing = True
                                break
                    except Exception:
                        pass

            # Vérifier aussi pending_preuve_tx si correspond à cette opération en attente
            from_pend = False
            if (not from_existing) and isinstance(pend_preuve, dict):
                lib_p = str(pend_preuve.get("libelle") or "")
                if _norm_accents(cli_nom) in _norm_accents(lib_p):
                    m_p = re.search(r"-\s*([^(]+?)\s*\(([^)]+)\)\s*$", lib_p)
                    if not det_r.get("articles"):
                        det_r["articles"] = m_p.group(2).strip() if m_p else lib_p
                    if det_r.get("montant_fcfa", 0) <= 0:
                        det_r["montant_fcfa"] = int(pend_preuve.get("montant_fcfa") or 0)
                    if not det_r.get("mode_mentionne"):
                        src_p = str(pend_preuve.get("source_paiement") or "CREDIT").upper()
                        det_r["mode_code"] = src_p
                        det_r["mode_label"] = LABEL_CANAUX.get(src_p, src_p)
                        det_r["mode_mentionne"] = True
                        det_r["est_credit"] = (src_p == "CREDIT")
                    from_pend = True

            if args.get("montant_paye_fcfa") is not None and not from_existing:
                mp_v = int(args["montant_paye_fcfa"])
                det_r["montant_paye_fcfa"] = mp_v
                det_r["reste_a_payer_fcfa"] = max(0, int(det_r.get("montant_fcfa") or 0) - mp_v)
                det_r["est_credit"] = det_r["reste_a_payer_fcfa"] > 0

            manq = []
            if det_r.get("montant_fcfa", 0) <= 0:
                manq.append("le montant en FCFA")
            if not det_r.get("articles"):
                manq.append("l'article ou la prestation")
            if not det_r.get("mode_mentionne"):
                manq.append("le mode de paiement (Wave, Orange Money, Espèces ou À crédit)")
            if manq:
                return {
                    "status": "not_sent_missing_fields",
                    "client_nom": cli_nom,
                    "missing": manq,
                    "instruction": "Le reçu n'a PAS encore été généré ni envoyé : ne dis surtout pas qu'il est prêt ; demande uniquement ce qui manque.",
                }

            msg_res = await callbacks["send_client_receipt"](ob_cur, det_r, already_recorded=(from_existing or from_pend or typ_doc == "DEVIS"))
            if from_pend:
                callbacks["update_onboarding_state"](clean_p, "pending_preuve_tx", None)
            return {
                "status": "sent",
                "client_nom": det_r["client_nom"],
                "montant_fcfa": det_r["montant_fcfa"],
                "already_recorded": (from_existing or from_pend),
                "message_suggestion": msg_res,
            }

        if fn_name == "enregistrer_creances_ou_dettes":
            await _emit_live_step("J'entre dans votre stock et vos carnets pour vérifier…", "carnet")
            fiches = args.get("fiches") or []
            if not fiches:
                return {"status": "error", "error": "Aucune fiche fournie."}
            corpus_u = _extract_user_spoken_corpus(user_text, history_50)
            stop_ah = {
                "pour", "avec", "dans", "sans", "chez", "client", "fournisseur", "credit", "creance",
                "dette", "vente", "achat", "fcfa", "francs", "produit", "produits", "article", "articles",
                "service", "services", "prestation", "prestations", "objet", "objets", "marchandise",
                "marchandises", "divers", "autre", "autres",
            }
            _generic_motifs = {
                "", "null", "none", "non précisé", "non precise", "non spécifié", "non specifie",
                "credit", "crédit", "dette", "marchandise", "marchandises", "vente", "achat",
                "prestation", "prestations", "service", "services", "article", "articles",
                "produit", "produits", "objet", "objets", "divers", "autre", "autres",
            }

            incomplets, past_dates = [], []
            for f in fiches:
                t_nm = str(f.get("tiers_nom") or "").strip()
                mnt = int(f.get("montant_fcfa") or 0)
                mot = str(f.get("motif") or "").strip()
                mot_l = mot.lower()
                if mot_l in _generic_motifs:
                    mot = ""
                if mot:
                    toks = [w for w in re.findall(r"[a-z]{3,}", _norm_accents(mot)) if w not in stop_ah]
                    if (not toks) or (not any(tok[:4] in corpus_u for tok in toks)):
                        mot = ""
                manq_f = []
                if not t_nm or t_nm.lower() in ("client", "fournisseur", "tiers", "null", "none"):
                    manq_f.append("le nom")
                if mnt <= 0 and (not mot or str(f.get("type") or "").upper() == "DETTE_FOURNISSEUR"):
                    manq_f.append("le montant en FCFA")
                if not mot:
                    manq_f.append("l'article ou l'objet" if str(f.get("type")).upper() != "DETTE_FOURNISSEUR" else "la nature de l'achat")
                if manq_f:
                    incomplets.append(f"{t_nm or 'Cette fiche'} ({_fmt_fcfa(mnt)} FCFA) : il manque {' et '.join(manq_f)}")
                ech = str(f.get("date_echeance") or "").strip()[:10]
                if ech and re.match(r"^\d{4}-\d{2}-\d{2}$", ech) and ech < today_iso:
                    past_dates.append(ech)
                    f["date_echeance"] = None

            if incomplets:
                return {"status": "missing_fields", "details": incomplets}

            # GARDE-FOU STOCK AVANT ÉCRITURE D'UNE VENTE À CRÉDIT (CREANCE_CLIENT 411) :
            # Vérifier que le produit vendu à crédit existe dans le stock du commerçant (sauf confirmation hors stock)
            try:
                from chat_grow.stock_catalogue import charger_catalogue_stock
                ob_cr = callbacks["get_onboarding_state"](clean_p) or {}
                stk_cr, _, _ = charger_catalogue_stock(ob_cr)
                user_ok_hs = bool(re.search(r"\b(?:hors\s+stock|pas\s+dans\s+le\s+stock|quand\s+m[eê]me|confirme)\b", _norm_accents(user_text or "")))
                if stk_cr and not user_ok_hs and not media_tuple:
                    stop_cr = {"de", "du", "des", "le", "la", "les", "un", "une", "sac", "sacs", "carton", "cartons", "bidon", "bidons", "kilo", "kilos", "kg", "litre", "litres", "vente", "credit", "creance", "achat", "pour", "avec"}
                    def _tok_cr(sv: str) -> set:
                        return {w for w in re.findall(r"[a-z0-9]{2,}", _norm_accents(sv or "")) if w not in stop_cr and not w.isdigit()}
                    noms_cr = [f"{it.get('produit')} ({it.get('quantite', 0)} {it.get('unite', 'u')})" for it in stk_cr[:8] if it.get("produit")]
                    for f in fiches:
                        if str(f.get("type") or "").upper() == "DETTE_FOURNISSEUR":
                            continue
                        mot_c = str(f.get("motif") or "").strip()
                        m_toks = _tok_cr(mot_c)
                        if not m_toks:
                            continue
                        matched_c = None
                        for it in stk_cr:
                            if m_toks & _tok_cr(str(it.get("produit") or "")):
                                matched_c = it
                                break
                        if not matched_c:
                            print(f"[CREDIT STOCK GUARD] Produit {mot_c!r} absent du stock -> bloqué avant Carnet 411")
                            return {
                                "status": "missing_fields",
                                "missing": [
                                    f"le produit '{mot_c}' n'existe pas dans votre stock actuel ({', '.join(noms_cr)}). "
                                    "Demander au commerçant de confirmer s'il s'agit d'un produit du stock ou d'une vente hors stock avant d'enregistrer au Carnet."
                                ],
                            }
                        if float(matched_c.get("quantite") or 0) <= 0:
                            return {
                                "status": "missing_fields",
                                "missing": [
                                    f"le produit '{matched_c.get('produit')}' est en rupture (0 en stock). "
                                    "Demander confirmation au commerçant avant d'enregistrer cette vente à crédit."
                                ],
                            }
                        from chat_grow.stock_catalogue import verifier_garde_fou_stock_vente
                        _chk_cr = verifier_garde_fou_stock_vente(
                            ob_state=ob_cr_s,
                            texte_ou_description=f"{user_text or ''} {mot_c}",
                        )
                        if _chk_cr.get("status") == "STOCK_INSUFFISANT":
                            dispo_c = f"{_chk_cr.get('disponible')} {_chk_cr.get('unite')}"
                            if _chk_cr.get("eq_dispo"):
                                dispo_c += f" (soit {_chk_cr.get('eq_dispo')})"
                            return {
                                "status": "stock_insufficient_blocked",
                                "message": (
                                    f"Garde-fou stock (Carnet) : stock insuffisant pour {_chk_cr.get('produit')}. "
                                    f"Il reste uniquement {dispo_c} en stock, impossible de vendre à crédit {_chk_cr.get('eq_vente')}."
                                ),
                            }
                        if _chk_cr.get("status") == "UNITE_SANS_EQUIVALENCE":
                            return {
                                "status": "missing_fields",
                                "missing": [
                                    f"combien de {_chk_cr.get('unite_vente')} contient 1 {_chk_cr.get('unite_stock')} de {_chk_cr.get('produit')} (pour déduire exactement du stock)"
                                ],
                            }
                        if int(f.get("montant_fcfa") or 0) <= 0:
                            _pv_c = float(matched_c.get("prix_vente_unitaire") or matched_c.get("prix_vente_fcfa") or 0)
                            if _pv_c > 0:
                                _m_qc = re.search(r"\b(\d+(?:[.,]\d+)?)\b", _norm_accents(mot_c))
                                _q_c = float(_m_qc.group(1).replace(",", ".")) if _m_qc else 1.0
                                f["montant_fcfa"] = int(round(_q_c * _pv_c))
                            else:
                                return {
                                    "status": "missing_fields",
                                    "details": [f"{f.get('tiers_nom') or 'Cette fiche'} : il manque le montant en FCFA"],
                                }
            except Exception as e_csg:
                print(f"[CREDIT STOCK GUARD INFO] {e_csg}")

            saved, no_date_ids, no_date_noms = [], [], []
            # GARDE-FOU #3 : Anti-doublon Carnet (< 2 min) sur (tiers_nom + montant + type)
            _allow_dup_c = bool(re.search(r"\b(?:deuxi[eè]me|une\s+autre|nouvelle|confirme|doublon\s+ok)\b", _norm_accents(user_text or "")))
            if sp and ent_id and not _allow_dup_c:
                try:
                    from datetime import datetime, timezone
                    rec_dc = (
                        sp.table("dettes_creances")
                        .select("id,type,tiers_nom,montant_initial_fcfa,created_at")
                        .eq("entreprise_id", ent_id)
                        .order("created_at", desc=True)
                        .limit(10)
                        .execute()
                    )
                    now_utc = datetime.now(timezone.utc)
                    for f_chk in fiches:
                        typ_chk = "DETTE_FOURNISSEUR" if str(f_chk.get("type") or "").upper() == "DETTE_FOURNISSEUR" else "CREANCE_CLIENT"
                        nm_chk = _norm_accents(f_chk.get("tiers_nom") or "")
                        mnt_chk = int(f_chk.get("montant_fcfa") or 0)
                        for r_dc in (rec_dc.data or []):
                            if str(r_dc.get("type") or "") != typ_chk:
                                continue
                            if _norm_accents(r_dc.get("tiers_nom") or "") != nm_chk:
                                continue
                            if int(round(float(r_dc.get("montant_initial_fcfa") or 0))) != mnt_chk:
                                continue
                            c_at = str(r_dc.get("created_at") or "").replace("Z", "+00:00")
                            try:
                                dt_c = datetime.fromisoformat(c_at)
                                if dt_c.tzinfo is None:
                                    dt_c = dt_c.replace(tzinfo=timezone.utc)
                                if abs((now_utc - dt_c).total_seconds()) <= 120:
                                    print(f"[CARNET ANTI-DOUBLON] Fiche identique < 2 min pour {f_chk.get('tiers_nom')!r} ({mnt_chk} F) -> bloqué")
                                    return {
                                        "status": "duplicate_blocked",
                                        "skip_second_llm_turn": True,
                                        "fast_reply": "Attention, j'ai déjà noté cette opération il y a un instant, je ne la compte pas deux fois.",
                                    }
                            except Exception:
                                pass
                except Exception as e_dc_dup:
                    print(f"[CARNET ANTI-DOUBLON INFO] {e_dc_dup}")

            for f in fiches:
                await _emit_live_step("J'enregistre dans votre carnet et votre journal…", "journal")
                typ = "DETTE_FOURNISSEUR" if str(f.get("type") or "").upper() == "DETTE_FOURNISSEUR" else "CREANCE_CLIENT"
                t_nm = str(f["tiers_nom"]).strip()
                mnt = int(f["montant_fcfa"])
                mot = str(f["motif"]).strip()
                ech = str(f.get("date_echeance") or "").strip()[:10] or None
                meta_d = {
                    "motif": mot,
                    "date_debut": today_iso,
                    "paiements": [],
                    "date_cloture": None,
                    "journal_creation_inscrit": True,
                    "journal_inscrit": False,
                }
                ancien_cumul = sum(
                    int(r.get("reste_total") or 0) for r in carnet_summary
                    if r.get("type") == typ and _norm_accents(r.get("tiers_nom")) == _norm_accents(t_nm)
                )
                payload_dc = {
                    "entreprise_id": ent_id,
                    "type": typ,
                    "tiers_nom": t_nm,
                    "montant_initial_fcfa": mnt,
                    "montant_restant_fcfa": mnt,
                    "frequence_relance_jours": 3,
                    "statut": "EN_COURS",
                    "notes": json.dumps(meta_d, ensure_ascii=False),
                }
                if ech:
                    payload_dc["date_echeance"] = ech
                res_ins = sp.table("dettes_creances").insert(payload_dc).execute()
                d_id = res_ins.data[0].get("id") if (res_ins and res_ins.data) else None
                cpt = "401" if typ == "DETTE_FOURNISSEUR" else "411"
                flux = "SORTIE" if typ == "DETTE_FOURNISSEUR" else "ENTREE"
                lib = f"Dette fournisseur enregistrée (à crédit) - {t_nm} ({mot})" if typ == "DETTE_FOURNISSEUR" else f"Créance client enregistrée (à crédit) - {t_nm} ({mot})"
                tx_r = callbacks["save_transaction_resilient"]({
                    "entreprise_id": ent_id,
                    "date_operation": today_iso,
                    "libelle": lib,
                    "compte_syscohada": cpt,
                    "type_flux": flux,
                    "est_professionnel": True,
                    "montant_fcfa": mnt,
                    "source_paiement": "CREDIT",
                    "statut_validation": "VALIDE_PME",
                })
                if d_id and not ech:
                    no_date_ids.append(d_id)
                    no_date_noms.append(t_nm)
                callbacks["update_onboarding_state"](clean_p, "pending_preuve_tx", {
                    "tx_id": (tx_r or {}).get("id"),
                    "dette_id": d_id,
                    "is_carnet": True,
                    "libelle": lib,
                    "montant_fcfa": mnt,
                    "compte_syscohada": cpt,
                    "source_paiement": "CREDIT",
                    "type_flux": flux,
                    "ts": time.time(),
                })
                saved.append({"tiers_nom": t_nm, "type": typ, "montant": mnt, "motif": mot, "echeance": ech, "cumul_total": ancien_cumul + mnt})

            if no_date_ids:
                callbacks["update_onboarding_state"](clean_p, "pending_date_echeance_carnet", {
                    "dette_ids": no_date_ids,
                    "tiers_noms": no_date_noms,
                    "type": saved[-1]["type"],
                    "ts": time.time(),
                })
            # Déduire automatiquement du catalogue stock si au moins une fiche est une vente à crédit (CREANCE_CLIENT)
            stock_creance_info = None
            ventes_cred_txt = " ".join(x["motif"] for x in saved if x["type"] == "CREANCE_CLIENT")
            if ventes_cred_txt.strip():
                try:
                    from chat_grow.stock_catalogue import deduire_stock_sur_vente_texte
                    ob_stk_c = callbacks["get_onboarding_state"](clean_p) or {}
                    res_stk_c = deduire_stock_sur_vente_texte(
                        clean_phone=clean_p,
                        ob_state=ob_stk_c,
                        texte_ou_description=f"{user_text or ''} {ventes_cred_txt}",
                        update_ob_fn=callbacks["update_onboarding_state"],
                        source="VENTE_CREDIT",
                    )
                    if res_stk_c.get("status") == "OK_DEDUIT":
                        if callbacks.get("sync_stock_db"):
                            callbacks["sync_stock_db"](sp, ent_id, int((res_stk_c.get("totaux") or {}).get("valeur_achat_totale_fcfa") or 0))
                        if res_stk_c.get("alertes"):
                            required_followups["alertes_stock"] = "\n".join(res_stk_c["alertes"])
                            if callbacks.get("push_stock_alerts"):
                                await callbacks["push_stock_alerts"](clean_p, res_stk_c["alertes"])
                            if callbacks.get("send_stock_alert_voice"):
                                callbacks["send_stock_alert_voice"](clean_p, res_stk_c["alertes"])
                        stock_creance_info = res_stk_c
                except Exception as e_stk_c:
                    print(f"[STOCK VENTE CREDIT WARN] Déduction stock échouée pour {clean_p}: {e_stk_c}")
                    required_followups["alertes_stock"] = (
                        "Note : la créance est bien enregistrée au Carnet, mais la déduction automatique du stock n'a pas pu s'appliquer. Vérifiez l'onglet Stock."
                    )
            callbacks["invalidate_dashboard_cache"](entreprise_id=ent_id)
            from chat_grow.expert_assistant import generer_relance_justificatif_produit_ou_service
            rel_txt = generer_relance_justificatif_produit_ou_service(
                " ".join(x["motif"] for x in saved),
                est_achat_ou_dette=(saved[0]["type"] == "DETTE_FOURNISSEUR"),
                compte="401" if saved[0]["type"] == "DETTE_FOURNISSEUR" else "411",
            )
            past_warn = ""
            if past_dates:
                dp = past_dates[0]
                past_warn = f" Attention, le {dp[8:10]}/{dp[5:7]}/{dp[0:4]} est déjà passé ! Donnez-moi une date à venir pour votre rappel, ou dites Pas de date."
            elif no_date_ids:
                past_warn = " Quelle date prévue de remboursement souhaitez-vous pour que je vous le rappelle le jour J ?"
            if rel_txt:
                required_followups["relance_justificatif"] = str(rel_txt).strip()
            if past_warn:
                required_followups["question_echeance"] = str(past_warn).strip()
            _fast_cr = ""
            if len(saved) == 1 and not past_dates:
                _sf = saved[0]
                if _sf["type"] == "DETTE_FOURNISSEUR":
                    _fast_cr = f"C'est noté au carnet : tu dois {_fmt_fcfa(_sf['montant'])} F à {_sf['tiers_nom']} pour {_sf['motif']}."
                else:
                    _fast_cr = f"C'est noté au carnet : {_sf['tiers_nom']} te doit {_fmt_fcfa(_sf['montant'])} F pour {_sf['motif']}."
            return {
                "status": "saved",
                "fiches": saved,
                "stock_mis_a_jour": stock_creance_info,
                "relance_justificatif": rel_txt,
                "question_echeance": past_warn,
                "skip_second_llm_turn": bool(_fast_cr),
                "fast_reply": _fast_cr,
            }

        if fn_name == "enregistrer_remboursement_carnet":
            await _emit_live_step("Je retrouve la fiche dans vos carnets…", "carnet")
            t_nm = str(args.get("tiers_nom") or "").strip()
            t_q = _norm_accents(t_nm)
            typ_c = str(args.get("type_cible") or "").upper()
            # Anti-devinette sur homonymes : si l'utilisateur n'a prononcé qu'une partie commune (ex: "Diop"),
            # empêcher le LLM de choisir arbitrairement "Mamadou Diop" vs "Fatou Diop".
            hist_user_txt = " ".join(
                str(it.get("text") or "") for it in (chat_history_turns or [])[-6:]
                if isinstance(it, dict) and str(it.get("role") or "").lower() in ("user", "client", "commercant", "commerçant")
            )
            spoken_remb = _norm_accents(f"{hist_user_txt} {user_text or ''}")
            toks_tq = [w for w in re.findall(r"[a-z0-9]{2,}", t_q) if w in re.findall(r"[a-z0-9]{2,}", spoken_remb)]
            pool_typ = [r for r in open_carnet if (not typ_c or r.get("type") == typ_c)]
            exact_full_spoken = [
                r for r in pool_typ
                if _norm_accents(r.get("tiers_nom")) and re.search(r"(?:^|\b)" + re.escape(_norm_accents(r.get("tiers_nom"))) + r"(?:\b|$)", spoken_remb)
                and _norm_accents(r.get("tiers_nom")) == t_q
            ]
            if toks_tq and not exact_full_spoken:
                amb_spoken = [
                    r for r in pool_typ
                    if all(re.search(r"(?:^|\b)" + re.escape(w) + r"(?:\b|$)", _norm_accents(r.get("tiers_nom"))) for w in toks_tq)
                ]
                if len({_norm_accents(r.get("tiers_nom")) for r in amb_spoken}) > 1:
                    return {
                        "status": "ambiguous_homonym",
                        "candidates": [{"tiers_nom": r["tiers_nom"], "reste": int(round(float(r.get("montant_restant_fcfa") or 0)))} for r in amb_spoken[:6]],
                    }
            cands = [
                r for r in pool_typ
                if (t_q in _norm_accents(r.get("tiers_nom")) or _norm_accents(r.get("tiers_nom")) in t_q)
            ]
            # Si correspondance exacte unique la plus longue (Fatou Ndiaye vs Fatou), la privilégier
            exacts = [r for r in cands if _norm_accents(r.get("tiers_nom")) == t_q]
            if len(exacts) == 1:
                cands = exacts
            if not cands:
                return {"status": "not_found", "error": f"Aucune fiche ouverte trouvée pour {t_nm}."}
            if len(cands) > 1 and len({_norm_accents(r.get("tiers_nom")) for r in cands}) > 1:
                return {
                    "status": "ambiguous_homonym",
                    "candidates": [{"tiers_nom": r["tiers_nom"], "reste": int(round(float(r.get("montant_restant_fcfa") or 0)))} for r in cands[:6]],
                }
            target = cands[0]
            rest_cur = int(round(float(target.get("montant_restant_fcfa") or 0)))
            mnt_pay = rest_cur if args.get("tout_solde") else int(args.get("montant_fcfa") or 0)
            if mnt_pay <= 0:
                return {"status": "missing_fields", "missing": ["le montant remboursé en FCFA (ou dites Tout si soldé)"]}
            src_code = _normaliser_source_paiement(args.get("mode_paiement"))
            if not src_code or src_code == "CREDIT":
                return {"status": "missing_fields", "missing": ["le mode de paiement exact (Wave, Orange Money, Espèces ou Banque)"]}
            # GARDE-FOU ANTI-ESPECES DEVINÉ SUR REMBOURSEMENT CARNET
            if src_code == "ESPECES" and not media_tuple:
                _explicit_esp_r = bool(
                    re.search(
                        r"\b(?:especes?|cash|liquide|billet|billets|en\s+main|main\s+propre|en\s+caisse|dans\s+la\s+caisse|par\s+caisse|ci\s+loxo)\b",
                        spoken_remb,
                    )
                )
                if not _explicit_esp_r:
                    print(f"[REMBOURSEMENT GUARD] ESPECES deviné sans mention utilisateur -> bloqué ({user_text!r})")
                    return {
                        "status": "missing_fields",
                        "missing": ["le mode de paiement exact du remboursement (Espèces, Wave, Orange Money ou Banque) — demander au commerçant avant d'enregistrer"],
                    }
            # GARDE-FOU TROP-PERÇU / MONTANT > RESTE DÛ (ex: 65 000 au lieu de 6 500)
            if mnt_pay > rest_cur and rest_cur > 0:
                _ok_surplus = bool(re.search(r"\b(?:avance|trop[- ]?percu|surplus|garde\s+le\s+reste|confirme)\b", spoken_remb))
                if not _ok_surplus:
                    print(f"[REMBOURSEMENT GUARD] Montant {mnt_pay} > reste dû {rest_cur} pour {target.get('tiers_nom')!r} -> confirmation requise")
                    return {
                        "status": "missing_fields",
                        "missing": [
                            f"vérification montant : {target.get('tiers_nom')} ne doit que {_fmt_fcfa(rest_cur)} FCFA "
                            f"(montant saisi : {_fmt_fcfa(mnt_pay)} FCFA). Demander au commerçant s'il confirme le trop-perçu en avance ou s'il y a une erreur de montant."
                        ],
                    }

            await _emit_live_step("J'enregistre le remboursement et je mets à jour votre caisse…", "journal")
            surplus = max(0, mnt_pay - rest_cur)
            res_pay = callbacks["appliquer_paiement_carnet"](sp, ent_id, target["id"], min(mnt_pay, rest_cur), src_code)
            if surplus > 0 and target.get("type") == "CREANCE_CLIENT":
                callbacks["save_transaction_resilient"]({
                    "entreprise_id": ent_id,
                    "date_operation": today_iso,
                    "libelle": f"Avance client (trop-perçu remboursement) - {target.get('tiers_nom')}",
                    "compte_syscohada": "4191",
                    "type_flux": "ENTREE",
                    "est_professionnel": True,
                    "montant_fcfa": surplus,
                    "source_paiement": src_code,
                    "statut_validation": "VALIDE_PME",
                })
            if isinstance(pend_relance, dict) and (
                str(pend_relance.get("dette_id") or "") == str(target.get("id") or "")
                or _norm_accents(pend_relance.get("tiers_nom")) == _norm_accents(target.get("tiers_nom"))
            ):
                callbacks["update_onboarding_state"](clean_p, "pending_relance_dette", None)
                try:
                    sp.table("dettes_creances").update({"derniere_relance": today_iso}).eq("id", target["id"]).execute()
                except Exception:
                    pass
            callbacks["invalidate_dashboard_cache"](entreprise_id=ent_id)
            return {
                "status": "paid",
                "tiers_nom": res_pay.get("tiers_nom"),
                "montant_verse": res_pay.get("montant_verse_fcfa"),
                "surplus_avance": surplus,
                "reste": res_pay.get("montant_restant_fcfa"),
                "mode": LABEL_CANAUX.get(src_code, src_code),
            }

        if fn_name == "modifier_ou_annuler_creance":
            act = str(args.get("action") or "").upper()
            t_nm = str(args.get("tiers_nom") or "").strip()
            if act == "FIXER_ECHEANCE":
                ech = str(args.get("date_echeance") or "").strip()[:10]
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", ech):
                    return {"status": "error", "error": "Format de date invalide."}
                if ech < today_iso:
                    d_p = f"{ech[8:10]}/{ech[5:7]}/{ech[0:4]}"
                    return {"status": "past_date_rejected", "message": f"Attention, le {d_p} est déjà passé ! Donnez-moi une date à venir pour programmer votre rappel, ou dites Pas de date."}
                ids_upd = []
                noms_upd = []
                if isinstance(pend_ech, dict) and pend_ech.get("dette_ids") and (not t_nm or t_nm.lower() == "dernier"):
                    ids_upd = list(pend_ech["dette_ids"])
                    noms_upd = list(pend_ech.get("tiers_noms") or [])
                elif t_nm:
                    tq = _norm_accents(t_nm)
                    for r in open_carnet:
                        if tq in _norm_accents(r.get("tiers_nom")) or _norm_accents(r.get("tiers_nom")) in tq:
                            ids_upd.append(r["id"])
                            noms_upd.append(r["tiers_nom"])
                            break
                elif open_carnet:
                    ids_upd = [open_carnet[0]["id"]]
                    noms_upd = [open_carnet[0]["tiers_nom"]]
                if not ids_upd:
                    return {"status": "not_found", "error": "Aucune fiche trouvée pour fixer cette échéance."}
                for did in ids_upd:
                    sp.table("dettes_creances").update({"date_echeance": ech}).eq("id", did).execute()
                callbacks["update_onboarding_state"](clean_p, "pending_date_echeance_carnet", None)
                d_fr_ok = f"{ech[8:10]}/{ech[5:7]}/{ech[0:4]}"
                rappel_justif = ""
                if isinstance(pend_preuve, dict) and pend_preuve.get("is_carnet"):
                    rappel_justif = " Il me manque encore le justificatif pour cette opération (photo du reçu/devis ou dites Crée le reçu)."
                return {"status": "updated", "date_echeance_fr": d_fr_ok, "tiers": noms_upd, "rappel_justificatif": rappel_justif}

            if act == "PAS_DE_DATE":
                callbacks["update_onboarding_state"](clean_p, "pending_date_echeance_carnet", None)
                rappel_justif = ""
                if bool(args.get("cloturer_justificatif")):
                    callbacks["update_onboarding_state"](clean_p, "pending_preuve_tx", None)
                elif isinstance(pend_preuve, dict) and pend_preuve.get("is_carnet"):
                    rappel_justif = " Il me manque encore le justificatif pour cette opération (photo du reçu/devis ou dites Crée le reçu)."
                return {"status": "cleared", "pas_de_justificatif": bool(args.get("cloturer_justificatif")), "rappel_justificatif": rappel_justif}

            if act in ("PAS_DE_JUSTIFICATIF", "CLOTURER_SUIVIS"):
                closed = []
                if act == "PAS_DE_JUSTIFICATIF" or bool(args.get("cloturer_justificatif")):
                    callbacks["update_onboarding_state"](clean_p, "pending_preuve_tx", None)
                    closed.append("justificatif")
                if act == "CLOTURER_SUIVIS" and bool(args.get("cloturer_echeance", True)):
                    callbacks["update_onboarding_state"](clean_p, "pending_date_echeance_carnet", None)
                    closed.append("date_echeance")
                if bool(args.get("cloturer_relance_dette")) and isinstance(pend_relance, dict):
                    did_pr = pend_relance.get("dette_id")
                    callbacks["update_onboarding_state"](clean_p, "pending_relance_dette", None)
                    if did_pr and sp:
                        try:
                            sp.table("dettes_creances").update({"derniere_relance": today_iso}).eq("id", did_pr).execute()
                        except Exception:
                            pass
                    closed.append("relance_dette")
                return {"status": "cleared", "closed": closed}

            from chat_grow.expert_assistant import (
                appliquer_modification_creance_structuree,
                gerer_modification_ou_annulation_creance,
            )
            res_m = appliquer_modification_creance_structuree(
                sp=sp,
                entreprise_id=ent_id,
                action=act,
                tiers_nom=t_nm,
                nouveau_montant_fcfa=int(args.get("nouveau_montant_fcfa") or 0),
                nouvel_article=str(args.get("nouvel_article") or "").strip(),
                motif_texte=user_text,
            )
            if not res_m:
                res_m = gerer_modification_ou_annulation_creance(user_text, ent_id, sp)
            if res_m:
                callbacks["invalidate_dashboard_cache"](entreprise_id=ent_id)
                return {"status": "done", "message": res_m}
            return {"status": "not_found", "error": "Fiche introuvable pour cette modification."}

        if fn_name == "enregistrer_operation_tresorerie":
            cpt = str(args.get("compte_syscohada") or "701").strip()
            if cpt.startswith("7"):
                await _emit_live_step("J'entre dans votre stock pour vérifier…", "stock")
            mnt = int(args.get("montant_fcfa") or 0)
            if mnt <= 0 and not (cpt == "701" and args.get("articles_vendus")):
                return {"status": "missing_fields", "missing": ["le montant en FCFA"]}
            lib = str(args.get("libelle") or "Opération").strip()
            _u_imp_chk = _norm_accents(f"{lib} {user_text or ''}")
            _immo_guard_kws = (
                "immobilisation", "apport initial", "materiel", "equipement", "moto", "vehicule",
                "voiture", "camion", "tricycle", "congelateur", "frigo", "ordinateur", "imprimante",
                "machine", "groupe electrogene",
            )
            if cpt.startswith("2") or (cpt in ("104", "108", "101") and any(k in _u_imp_chk for k in _immo_guard_kws)):
                return {
                    "status": "redirect_tool",
                    "instruction": (
                        "ERREUR COMPTABLE BLOQUÉE : Un bien / matériel / immobilisation ou apport initial ne doit JAMAIS passer par "
                        "`enregistrer_operation_tresorerie` ni sur le compte 104 (prélèvement personnel). "
                        "Appelle immédiatement `enregistrer_immobilisation` (et laisse `date_acquisition` vide si l'utilisateur n'a pas encore indiqué la date d'achat)."
                    ),
                }
            src_code = _normaliser_source_paiement(args.get("source_paiement"))
            if (not src_code or src_code == "CREDIT") and cpt != "654":
                return {"status": "missing_fields", "missing": ["le mode de paiement exact (Wave, Orange Money, Espèces ou Banque)"]}
            # GARDE-FOU ANTI-ESPECES PAR DEFAUT : si le LLM a deviné "ESPECES" alors que l'utilisateur
            # n'a mentionné AUCUN mode de paiement dans son message ou ses derniers tours, exiger la précision AVANT d'écrire !
            if src_code == "ESPECES" and cpt != "654" and not media_tuple:
                _pay_parts = [str(user_text or "")]
                if isinstance(chat_history_turns, list):
                    for _ht in chat_history_turns[-6:]:
                        if isinstance(_ht, dict) and str(_ht.get("role") or "").lower() in ("user", "client", "commercant"):
                            _pay_parts.append(str(_ht.get("text") or ""))
                _pay_parts.append(_extract_user_spoken_corpus(user_text, history_50))
                _pay_norm = _norm_accents(" ".join(_pay_parts))
                _explicit_espece = bool(
                    re.search(
                        r"\b(?:especes?|cash|liquide|billet|billets|en\s+main|main\s+propre|en\s+caisse|dans\s+la\s+caisse|par\s+caisse|ci\s+loxo|xaalis\s+ci\s+loxo)\b",
                        _pay_norm,
                    )
                )
                if not _explicit_espece:
                    print(f"[PAYMENT GUARD] ESPECES deviné sans mention utilisateur -> bloqué ({user_text!r})")
                    return {
                        "status": "missing_fields",
                        "missing": ["le mode de paiement exact (Espèces, Wave, Orange Money ou Banque) — demander au commerçant avant d'enregistrer"],
                    }
            if cpt in ("4191", "4091"):
                manq_av = []
                if not str(args.get("tiers_nom") or "").strip():
                    manq_av.append("le nom du client ou fournisseur")
                if not str(args.get("article") or "").strip():
                    manq_av.append("l'article ou l'objet de la commande")
                if manq_av:
                    return {"status": "missing_fields", "missing": manq_av}

            flux = str(args.get("type_flux") or "SORTIE").upper()
            lib = str(args.get("libelle") or "Opération").strip()
            articles_v = args.get("articles_vendus") if isinstance(args.get("articles_vendus"), list) else None

            # GARDE-FOU STRICT STOCK + MONTANT AVANT ÉCRITURE AU JOURNAL (VENTES 701) :
            # Ne JAMAIS enregistrer une vente d'un produit inexistant dans le stock ou en quantité supérieure au stock
            # sans demander confirmation explicite au commerçant !
            if cpt == "701" and flux == "ENTREE" and not media_tuple:
                try:
                    from chat_grow.stock_catalogue import charger_catalogue_stock
                    ob_v = callbacks["get_onboarding_state"](clean_p) or {}
                    stk_items, _, _ = charger_catalogue_stock(ob_v)
                    if stk_items:
                        def _tok_prod(s_val: str) -> set:
                            stop_w = {
                                "de", "du", "des", "le", "la", "les", "un", "une", "sac", "sacs",
                                "carton", "cartons", "bidon", "bidons", "kilo", "kilos", "kg",
                                "litre", "litres", "vente", "vendu", "client", "par", "wave",
                                "orange", "money", "especes", "espece", "cash", "fcfa",
                                "marchandise", "marchandises", "produit", "produits",
                                "article", "articles", "divers", "perso", "business",
                                "boutique", "magasin", "encaisse", "encaisses", "mon", "ma",
                            }
                            return {w for w in re.findall(r"[a-z0-9]{2,}", _norm_accents(s_val or "")) if w not in stop_w and not w.isdigit()}

                        # Vérifier les articles_vendus (ou le libellé si articles_vendus absent)
                        to_check = []
                        if articles_v:
                            for av in articles_v:
                                if isinstance(av, dict) and str(av.get("produit") or "").strip():
                                    to_check.append((str(av["produit"]).strip(), float(av.get("quantite") or 1)))
                        else:
                            # Extraire un éventuel nom de produit et sa quantité du libellé ("Vente de 2 sacs de riz")
                            lib_toks = _tok_prod(lib)
                            if lib_toks:
                                _m_q = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:sac|sacs|carton|cartons|bidon|bidons|kg|kilo|kilos|g|l|litre|litres|pi[eè]ce|pi[eè]ces|unit[eé]|unit[eé]s)?\b", _norm_accents(lib))
                                _q_lib = float(_m_q.group(1).replace(",", ".")) if _m_q else 1.0
                                to_check.append((lib, _q_lib))

                        noms_dispo = [f"{it.get('produit')} ({it.get('quantite', 0)} {it.get('unite', 'u')})" for it in stk_items[:8] if it.get("produit")]
                        user_confirmed_hors_stock = bool(re.search(r"\b(?:hors\s+stock|pas\s+dans\s+le\s+stock|quand\s+m[eê]me|confirme)\b", _norm_accents(user_text or "")))
                        calc_total_from_stock = 0.0
                        all_matched_with_pv = True

                        for p_nom, p_q in to_check:
                            p_toks = _tok_prod(p_nom)
                            if not p_toks:
                                continue
                            matched_it = None
                            for it in stk_items:
                                it_toks = _tok_prod(str(it.get("produit") or ""))
                                if p_toks & it_toks:
                                    matched_it = it
                                    break
                            if not matched_it:
                                if not user_confirmed_hors_stock:
                                    print(f"[STOCK SALE GUARD] Produit {p_nom!r} absent du stock -> bloqué avant Journal")
                                    return {
                                        "status": "missing_fields",
                                        "missing": [
                                            f"le produit '{p_nom}' n'existe pas dans votre stock actuel ({', '.join(noms_dispo)}). "
                                            "Demander au commerçant s'il s'agit d'un produit de son stock ou d'une vente hors stock avant d'enregistrer."
                                        ],
                                    }
                                all_matched_with_pv = False
                            else:
                                q_disp = float(matched_it.get("quantite") or 0)
                                if p_q > q_disp and not user_confirmed_hors_stock:
                                    print(f"[STOCK SALE GUARD] Stock insuffisant pour {matched_it.get('produit')!r}: demandé={p_q}, dispo={q_disp}")
                                    return {
                                        "status": "missing_fields",
                                        "missing": [
                                            f"stock insuffisant pour '{matched_it.get('produit')}' : vous n'avez que {int(q_disp) if q_disp.is_integer() else q_disp} "
                                            f"{matched_it.get('unite') or 'unité(s)'} en stock (demande : {int(p_q) if p_q.is_integer() else p_q}). "
                                            "Demander confirmation au commerçant avant d'enregistrer."
                                        ],
                                    }
                                pv_u = float(matched_it.get("prix_vente_unitaire") or matched_it.get("prix_vente_fcfa") or 0)
                                pv_det = float(matched_it.get("prix_vente_detail") or 0)
                                qb_det = float(matched_it.get("quantite_base_detail") or 1) or 1.0
                                u_av = ""
                                if articles_v:
                                    for _av in articles_v:
                                        if isinstance(_av, dict) and str(_av.get("produit") or "").strip().lower() == p_nom.lower():
                                            u_av = _norm_accents(str(_av.get("unite") or ""))
                                            break
                                u_stk = _norm_accents(str(matched_it.get("unite") or ""))
                                u_det_stk = _norm_accents(str(matched_it.get("unite_detail") or ""))
                                if pv_det > 0 and u_av and u_av != u_stk and (not u_det_stk or u_av == u_det_stk or u_av in ("g", "kg", "l", "ml", "piece", "unite")):
                                    calc_total_from_stock += (p_q / qb_det) * pv_det
                                elif pv_u > 0:
                                    calc_total_from_stock += p_q * pv_u
                                elif pv_det > 0:
                                    calc_total_from_stock += (p_q / qb_det) * pv_det
                                else:
                                    all_matched_with_pv = False

                        # Si le commerçant n'a pas dicté de montant explicite dans ses derniers tours (ou montant=0), utiliser le prix officiel du stock
                        _u_amt_norm = _norm_accents(f"{user_text or ''} {_extract_user_spoken_corpus(user_text, history_50)}")
                        _user_spoke_amt = bool(re.search(r"\b\d{3,}\b|\b(?:mille|junni|derem|fcfa|francs?)\b", _u_amt_norm))
                        if not _user_spoke_amt or mnt <= 0:
                            if all_matched_with_pv and calc_total_from_stock > 0:
                                mnt = int(round(calc_total_from_stock))
                            else:
                                return {
                                    "status": "missing_fields",
                                    "missing": ["le montant exact de la vente en FCFA"],
                                }
                except Exception as e_sg:
                    print(f"[STOCK SALE GUARD INFO] {e_sg}")

            # GARDE-FOU #4 : Anti-montant inventé sur dépenses, avances (4191/4091) et autres opérations hors vente 701
            if cpt != "701" and not media_tuple:
                _u_m_parts = [str(user_text or "")]
                if isinstance(chat_history_turns, list):
                    for _ht in chat_history_turns[-6:]:
                        if isinstance(_ht, dict) and str(_ht.get("role") or "").lower() in ("user", "client", "commercant"):
                            _u_m_parts.append(str(_ht.get("text") or ""))
                _u_m_parts.append(_extract_user_spoken_corpus(user_text, history_50))
                _u_m_norm = _norm_accents(" ".join(_u_m_parts))
                if not re.search(r"\b\d{2,}\b|\b(?:mille|junni|derem|fcfa|francs?)\b", _u_m_norm):
                    print(f"[AMOUNT GUARD] Montant {mnt} F non prononcé pour compte {cpt} -> bloqué")
                    return {
                        "status": "missing_fields",
                        "missing": ["le montant exact en FCFA (le commerçant n'a pas encore donné le montant)"],
                    }

            # GARDE-FOU #1 : Solde de caisse / canal insuffisant avant une SORTIE (ex: caisse 571 ne peut jamais être négative)
            _ok_overdraft = bool(re.search(r"\b(?:quand\s+m[eê]me|confirme|argent\s+personnel|poche|apport|d[eé]couvert)\b", _norm_accents(user_text or "")))
            if flux == "SORTIE" and src_code in ("ESPECES", "WAVE", "WAVE_BUSINESS", "ORANGE_MONEY", "ORANGE_BUSINESS", "BANQUE") and cpt not in ("654",) and ent_id and not _ok_overdraft:
                try:
                    get_tx_s = _get_tx_helper()
                    txs_bal = get_tx_s(str(ent_id)) or []
                    if txs_bal:
                        solde_ch = 0
                        for _tb in txs_bal:
                            if str(_tb.get("source_paiement") or "").upper() != src_code:
                                continue
                            _tm = int(round(float(_tb.get("montant_fcfa") or 0)))
                            if str(_tb.get("type_flux") or "").upper() == "ENTREE":
                                solde_ch += _tm
                            else:
                                solde_ch -= _tm
                        if mnt > solde_ch:
                            ch_lbl = LABEL_CANAUX.get(src_code, src_code)
                            print(f"[BALANCE GUARD] Solde {ch_lbl} insuffisant ({solde_ch} F < {mnt} F) -> bloqué")
                            return {
                                "status": "missing_fields",
                                "missing": [
                                    f"solde {ch_lbl} insuffisant : vous avez {_fmt_fcfa(max(0, solde_ch))} FCFA disponibles en {ch_lbl} "
                                    f"pour une dépense de {_fmt_fcfa(mnt)} FCFA. Demander au commerçant s'il y a une erreur de montant, "
                                    "un autre mode de paiement, ou si c'est payé sur ses fonds personnels."
                                ],
                            }
                except Exception as e_bg:
                    print(f"[BALANCE GUARD INFO] {e_bg}")

            # GARDE-FOU #2 : Vérifier les avances clients en cours (4191) avant d'enregistrer une vente pleine (701)
            _ok_no_av = bool(re.search(r"\b(?:nouvelle\s+vente|en\s+plus|hors\s+avance|confirme|sans\s+avance)\b", _norm_accents(user_text or "")))
            if cpt == "701" and flux == "ENTREE" and ent_id and not _ok_no_av:
                try:
                    get_tx_a = _get_tx_helper()
                    txs_av = get_tx_a(str(ent_id)) or []
                    u_av_norm = _norm_accents(f"{user_text or ''} {lib}")
                    u_av_toks = {w for w in re.findall(r"[a-z]{3,}", u_av_norm) if w not in ("vente", "vendu", "client", "avance", "wave", "orange", "money", "especes", "espece", "francs", "fcfa", "farine", "riz", "sucre", "huile", "jus", "sac", "sacs", "bidon", "bidons", "carton", "cartons", "pour", "avec", "chez")}
                    if u_av_toks:
                        for _ta in txs_av[:50]:
                            if str(_ta.get("compte_syscohada") or "") == "4191" and str(_ta.get("type_flux") or "").upper() == "ENTREE":
                                av_lib = str(_ta.get("libelle") or "")
                                av_toks = {w for w in re.findall(r"[a-z]{3,}", _norm_accents(av_lib)) if w not in ("avance", "client", "commande", "acompte", "pour", "avec")}
                                if u_av_toks & av_toks:
                                    av_mnt = int(round(float(_ta.get("montant_fcfa") or 0)))
                                    print(f"[ADVANCE 4191 GUARD] Avance en cours détectée ({av_lib!r}, {av_mnt} F) -> confirmation requise")
                                    return {
                                        "status": "missing_fields",
                                        "missing": [
                                            f"avance client détectée : '{av_lib}' ({_fmt_fcfa(av_mnt)} FCFA). "
                                            "Demander au commerçant s'il s'agit de la livraison de cette avance (à déduire) ou d'une toute nouvelle vente."
                                        ],
                                    }
                except Exception as e_ag:
                    print(f"[ADVANCE 4191 GUARD INFO] {e_ag}")

            # GARDE-FOU AVANCE FOURNISSEUR (4091) lors d'un achat/dépense (601/SORTIE)
            if flux == "SORTIE" and cpt.startswith("6") and sp and ent_id and not re.search(r"\b(?:nouveau|nouvelle|autre|ind[ée]pendant|hors\s+avance|confirme)\b", _norm_accents(user_text or "")):
                try:
                    av4091 = (
                        sp.table("transactions")
                        .select("libelle,montant_fcfa,date_operation")
                        .eq("entreprise_id", ent_id)
                        .eq("compte_syscohada", "4091")
                        .order("date_operation", desc=True)
                        .limit(5)
                        .execute()
                    )
                    if av4091 and av4091.data:
                        _u_toks_4091 = set(_tok_v(f"{lib} {user_text or ''}")) - {"achat", "depense", "paiement", "fournisseur", "wave", "orange", "especes"}
                        for _r4091 in av4091.data:
                            _av_lib4091 = str(_r4091.get("libelle") or "")
                            _av_toks4091 = set(_tok_v(_av_lib4091))
                            if _u_toks_4091 and (_u_toks_4091 & _av_toks4091):
                                return {
                                    "status": "missing_fields",
                                    "missing": [
                                        f"avance fournisseur détectée : '{_av_lib4091}' ({_fmt_fcfa(int(round(float(_r4091.get('montant_fcfa') or 0))))} FCFA). "
                                        "Demander au commerçant s'il s'agit de la réception de cette avance (à solder) ou d'un nouvel achat."
                                    ],
                                }
                except Exception as e_ag4:
                    print(f"[ADVANCE 4091 GUARD INFO] {e_ag4}")

            if (flux == "ENTREE" or cpt.startswith("7")) and cpt.startswith("7"):
                try:
                    from chat_grow.stock_catalogue import verifier_garde_fou_stock_vente
                    ob_gf = await asyncio.to_thread(callbacks["get_onboarding_state"], clean_p) or {}
                    chk_gf = await asyncio.to_thread(
                        verifier_garde_fou_stock_vente,
                        ob_state=ob_gf,
                        texte_ou_description=f"{user_text or ''} {lib}",
                        articles_vendus=articles_v,
                    )
                    if chk_gf.get("status") == "STOCK_INSUFFISANT":
                        dispo_txt = f"{chk_gf.get('disponible')} {chk_gf.get('unite')}"
                        if chk_gf.get("eq_dispo"):
                            dispo_txt += f" (soit {chk_gf.get('eq_dispo')})"
                        return {
                            "status": "stock_insufficient_blocked",
                            "message": (
                                f"Garde-fou stock : stock insuffisant pour {chk_gf.get('produit')}. "
                                f"Il reste uniquement {dispo_txt} en stock, impossible de vendre {chk_gf.get('eq_vente')}. "
                                "Vérifiez votre stock actuel ou réapprovisionnez avant d'enregistrer cette vente."
                            ),
                        }
                    if chk_gf.get("status") == "UNITE_SANS_EQUIVALENCE":
                        return {
                            "status": "missing_fields",
                            "missing": [
                                f"combien de {chk_gf.get('unite_vente')} contient 1 {chk_gf.get('unite_stock')} de {chk_gf.get('produit')} (pour déduire exactement du stock)"
                            ],
                        }
                except Exception:
                    pass
            else:
                await _emit_live_step("Je vérifie vos avances et j'enregistre dans votre journal…", "avance")
            op_loc = {
                "libelle": lib,
                "libelle_base": lib,
                "compte_syscohada": cpt,
                "montant_fcfa": mnt,
                "type_flux": flux,
                "source_paiement": src_code or "ESPECES",
                "source_mentionnee": True,
                "besoin_justificatif": (src_code == "ESPECES" and flux == "SORTIE" and cpt not in ("104", "108", "585", "654")),
                "articles_vendus": articles_v,
            }
            msg_fin = await asyncio.to_thread(callbacks["finaliser_operation_locale"], clean_p, user_text, op_loc, lang_msg)
            _canal_lbl = LABEL_CANAUX.get(src_code or "ESPECES", src_code or "Espèces")
            if (flux == "ENTREE" or cpt.startswith("7")) and cpt.startswith("7"):
                _m_stk_ln = re.search(r"📦 Stock mis à jour\s*:\s*([^\n]+)", str(msg_fin or ""))
                _is_wo_msg = str(lang_msg or "").lower().startswith("wo")
                if _m_stk_ln:
                    _spk_txt = (
                        f"Baax na, {_m_stk_ln.group(1).strip()}. Total bi {_fmt_fcfa(mnt)} francs la, dugal naa ko ci sa caisse {_canal_lbl}."
                        if _is_wo_msg
                        else f"Ok, {_m_stk_ln.group(1).strip()}. Ça fait un total de {_fmt_fcfa(mnt)} francs que j'enregistre dans ta caisse {_canal_lbl}."
                    )
                    await _emit_live_step(
                        f"Stock mis à jour : {_m_stk_ln.group(1).strip()}",
                        "journal",
                        speak_text=_spk_txt,
                    )
                else:
                    _spk_txt = (
                        f"Total bi {_fmt_fcfa(mnt)} francs la, dugal naa ko ci sa caisse {_canal_lbl}."
                        if _is_wo_msg
                        else f"Ça fait un total de {_fmt_fcfa(mnt)} francs que j'enregistre dans ta caisse {_canal_lbl}."
                    )
                    await _emit_live_step(
                        f"Enregistré : {_fmt_fcfa(mnt)} FCFA ({_canal_lbl})",
                        "journal",
                        speak_text=_spk_txt,
                    )
            else:
                await _emit_live_step("C'est enregistré, je prépare le récapitulatif…", "recap")
            _al_lines = [ln.strip() for ln in str(msg_fin or "").splitlines() if "⚠️ Stock" in ln]
            if _al_lines:
                required_followups["alertes_stock"] = "\n".join(_al_lines)
                if callbacks.get("push_stock_alerts"):
                    await callbacks["push_stock_alerts"](clean_p, _al_lines)
            if not _al_lines and (not msg_fin or "ressemble à une écriture" in str(msg_fin)):
                return {
                    "status": "duplicate_confirm_needed",
                    "skip_second_llm_turn": True,
                    "fast_reply": f"J'ai déjà cette même opération de {_fmt_fcfa(mnt)} F dans le journal. C'est une nouvelle opération ou c'est la même ?",
                }
            last_tool_direct_msg = msg_fin
            _is_clean_ok = bool(
                msg_fin
                and not _al_lines
                and "⚠️" not in str(msg_fin)
                and "NON VALIDÉE" not in str(msg_fin)
                and "bloquant" not in str(msg_fin).lower()
            )
            _fast_rep = ""
            _low_stk_suffix = ""
            _stk_impact_ui = ""
            if cpt == "701" and flux == "ENTREE" and articles_v and _is_clean_ok:
                try:
                    from chat_grow.stock_catalogue import charger_catalogue_stock
                    _arts_now, _, _ = charger_catalogue_stock(callbacks["get_onboarding_state"](clean_p) or {})
                    _av_names = [_norm_accents(str(a.get("produit") or "")) for a in articles_v if isinstance(a, dict) and a.get("produit")]
                    for _a_chk in _arts_now:
                        _p_chk_n = _norm_accents(str(_a_chk.get("produit") or ""))
                        if any((avn in _p_chk_n or _p_chk_n in avn) for avn in _av_names if avn):
                            _qa = float(_a_chk.get("quantite") or 0)
                            _qa_s = str(int(_qa)) if _qa.is_integer() else str(round(_qa, 2))
                            _u_s = _a_chk.get("unite") or "unité(s)"
                            if not _stk_impact_ui:
                                _stk_impact_ui = f"Stock mis à jour : {_qa_s} {_u_s} restant(s)"
                            _sa = float(_a_chk.get("seuil_alerte") or 2)
                            if _qa <= _sa and not _low_stk_suffix:
                                _low_stk_suffix = f" Attention, il ne reste plus que {_qa_s} {_u_s} de {_a_chk.get('produit')} en stock."
                except Exception:
                    pass
            if _is_clean_ok:
                _ch_lbl = LABEL_CANAUX.get(src_code, src_code or "Espèces")
                _lib_short = re.sub(r"\s*\([^)]*\)\s*$", "", lib).strip() or "l'opération"
                if flux == "ENTREE":
                    _fast_rep = f"C'est noté : {_fmt_fcfa(mnt)} F pour {_lib_short} par {_ch_lbl}.{_low_stk_suffix}".strip()
                else:
                    _fast_rep = f"D'accord, j'ai noté la dépense de {_fmt_fcfa(mnt)} F par {_ch_lbl} pour {_lib_short}."
            elif msg_fin and _al_lines and flux == "ENTREE" and "⚠️" not in str(msg_fin):
                _ch_lbl = LABEL_CANAUX.get(src_code, src_code or "Espèces")
                _lib_short = re.sub(r"\s*\([^)]*\)\s*$", "", lib).strip() or "l'opération"
                _al_short = " ".join(str(x).replace("⚠️", "").strip() for x in _al_lines[:1])
                _fast_rep = f"C'est noté : {_fmt_fcfa(mnt)} F pour {_lib_short} par {_ch_lbl}. {_al_short}".strip()
            return {
                "status": "recorded",
                "message": msg_fin,
                "stock_impact": _stk_impact_ui,
                "skip_second_llm_turn": bool(_fast_rep),
                "fast_reply": _fast_rep,
            }

        if fn_name == "enregistrer_immobilisation":
            des_im = str(args.get("designation") or "").strip()[:120]
            val_im = int(args.get("valeur_fcfa") or 0)
            est_init = bool(args.get("est_initiale", False))
            dt_im = _parser_date_acquisition_immo(args.get("date_acquisition"), today_iso)
            src_im = _normaliser_source_paiement(args.get("source_paiement"))
            cpt_hint = str(args.get("compte_syscohada") or "").strip()

            det_fiche_fn = callbacks.get("determiner_fiche_compte_immo")
            reg_immo_fn = callbacks.get("enregistrer_immobilisation_au_registre")
            calc_amort_fn = callbacks.get("calculer_tableau_amortissement")
            if not det_fiche_fn or not reg_immo_fn or not calc_amort_fn:
                from chat_grow.immo_antifraude import determiner_fiche_compte_immo as _det_f
                from chat_grow.main import (
                    enregistrer_immobilisation_au_registre as _reg_i,
                    calculer_tableau_amortissement as _calc_a,
                )
                det_fiche_fn = det_fiche_fn or _det_f
                reg_immo_fn = reg_immo_fn or _reg_i
                calc_amort_fn = calc_amort_fn or _calc_a

            if not des_im:
                return {"status": "missing_fields", "missing": ["le nom ou la description du bien (ex: moto, congélateur, ordinateur...)"]}
            if val_im <= 0:
                return {"status": "missing_fields", "missing": ["la valeur exacte du bien en FCFA"]}

            fiche_im = det_fiche_fn(des_im, compte_hint=cpt_hint)
            if fiche_im.get("est_immobilisable") is False:
                return {
                    "status": "not_immobilisation",
                    "message": "Ce bien relève d'une charge courante ou de marchandises (non immobilisable) et ne se met pas au tableau d'amortissement.",
                }

            manq_im: List[str] = []
            if not dt_im:
                manq_im.append("la date d'acquisition du bien (ex: 15/03/2024 ou mois/année) pour calculer automatiquement la durée et l'amortissement")
            if not est_init and (not src_im or src_im == "CREDIT"):
                manq_im.append("le moyen de paiement utilisé (Espèces, Wave, Orange Money ou Banque)")
            if manq_im:
                return {"status": "missing_fields", "missing": manq_im}

            tx_id_im = None
            cpt_immo = str(fiche_im.get("compte") or "244")
            if not est_init:
                op_im_loc = {
                    "libelle": des_im,
                    "libelle_base": des_im,
                    "compte_syscohada": cpt_immo,
                    "montant_fcfa": val_im,
                    "type_flux": "SORTIE",
                    "source_paiement": src_im,
                    "source_mentionnee": True,
                    "besoin_justificatif": (src_im == "ESPECES"),
                }
                msg_fin_im = await asyncio.to_thread(callbacks["finaliser_operation_locale"], clean_p, user_text, op_im_loc, lang_msg)
                low_fin_im = _norm_accents(msg_fin_im)
                if any(k in low_fin_im for k in ("bloquee", "negatif", "negative", "insuffisant", "manquant constate")):
                    msg_blk = (
                        f"{msg_fin_im}\n\n"
                        "Si ce bien était déjà en votre possession au démarrage de votre activité (immobilisation initiale de départ), "
                        "précisez-le moi avec sa date d'acquisition afin que je l'enregistre en patrimoine initial sans débiter la caisse."
                    )
                    last_tool_direct_msg = msg_blk
                    return {"status": "blocked_treasury", "message": msg_blk}
                try:
                    get_tx_fn_im = _get_tx_helper()
                    for tx_r in get_tx_fn_im(str(ent_id))[:5]:
                        if int(round(float(tx_r.get("montant_fcfa") or 0))) == val_im and str(tx_r.get("compte_syscohada") or "") == cpt_immo:
                            tx_id_im = str(tx_r.get("id") or "") or None
                            break
                except Exception:
                    pass

            entry_im = reg_immo_fn(
                phone=clean_p,
                designation=des_im,
                valeur_fcfa=val_im,
                date_acquisition=dt_im,
                compte=cpt_immo,
                origine="MANUEL_PME" if est_init else "ACQUISITION",
                tx_id=tx_id_im,
                statut_conformite="VALIDE",
                contrepartie_compte="104" if est_init else ("571" if src_im == "ESPECES" else "521"),
                nature_flux_smt="PATRIMOINE_OUVERTURE" if est_init else "DECAISSEMENT_IMMO_SMT",
            )
            ob_after_im = (callbacks["get_onboarding_state"](clean_p) or {}) if callable(callbacks.get("get_onboarding_state")) else {}
            reg_after_im = list(ob_after_im.get("immobilisations_registre") or [])
            tbl_im = calc_amort_fn(reg_after_im)
            ligne_im = next((ln for ln in (tbl_im.get("lignes") or []) if ln.get("id") == (entry_im or {}).get("id")), None)
            inv_fn_im = callbacks.get("invalidate_dashboard_cache")
            if callable(inv_fn_im) and ent_id:
                try:
                    inv_fn_im(phone=clean_p, entreprise_id=ent_id)
                except Exception:
                    pass

            dur_im = int((ligne_im or entry_im or {}).get("duree_ans") or fiche_im.get("duree_ans") or 5)
            taux_im = float((ligne_im or entry_im or {}).get("taux_pct") or fiche_im.get("taux_pct") or 20.0)
            dot_im = int((ligne_im or {}).get("dotation_exercice") or 0)
            cum_im = int((ligne_im or {}).get("amort_cumule") or 0)
            vnc_im = int((ligne_im or {}).get("vnc") if (ligne_im or {}).get("vnc") is not None else val_im)
            cat_lbl = {
                "241": "Matériel et outillage",
                "244": "Matériel, mobilier et informatique",
                "245": "Matériel de transport",
            }.get(cpt_immo, "Immobilisation corporelle")
            dt_fr_im = f"{dt_im[8:10]}/{dt_im[5:7]}/{dt_im[0:4]}" if len(dt_im) == 10 else dt_im

            mode_acq_lbl = "Patrimoine initial de départ — sans impact sur la caisse" if est_init else "Nouvelle acquisition"
            justif_immo = (
                f"📎 Photo justificative demandée : envoyez ici une photo de votre bien « {des_im} » (ou de son reçu/document) pour l'archiver dans votre dossier."
                if est_init
                else f"📎 Justificatif obligatoire : envoyez ici la photo ou le PDF de la facture/reçu d'achat pour « {des_im} » afin de valider l'écriture au Journal."
            )
            required_followups["relance_justificatif"] = justif_immo
            msg_ok_im = (
                f"Immobilisation enregistrée avec succès ({mode_acq_lbl}).\n\n"
                f"- Bien : {des_im} ({cat_lbl})\n"
                f"- Valeur d'acquisition : {_fmt_fcfa(val_im)} FCFA\n"
                f"- Date d'acquisition : {dt_fr_im}\n"
                f"- Durée d'amortissement calculée automatiquement : {dur_im} ans ({taux_im} % / an)\n"
                f"- Dotation de l'exercice : {_fmt_fcfa(dot_im)} FCFA | Amortissement cumulé : {_fmt_fcfa(cum_im)} FCFA | Valeur nette (VNC) : {_fmt_fcfa(vnc_im)} FCFA\n\n"
                f"Cette fiche et son calcul d'amortissement sont disponibles dès maintenant dans votre onglet États.\n\n{justif_immo}"
            )
            last_tool_direct_msg = msg_ok_im
            return {
                "status": "recorded",
                "entry": entry_im,
                "tableau_resume": {
                    "duree_ans": dur_im,
                    "taux_pct": taux_im,
                    "dotation_exercice": dot_im,
                    "amort_cumule": cum_im,
                    "vnc": vnc_im,
                },
                "message": msg_ok_im,
            }

        if fn_name == "corriger_ou_annuler_operation":
            typ_c = str(args.get("type_correction") or "MODIFIER").upper().strip()
            tx_idx = int(args.get("tx_index") or 0)
            tx_id_arg = str(args.get("tx_id") or "").strip()
            cible = str(args.get("cible_libelle") or "").strip()
            anc_mnt = int(args.get("ancien_montant_fcfa") or 0)
            nouv_mnt = int(args.get("nouveau_montant_fcfa") or 0)
            nouv_lib = str(args.get("nouveau_libelle") or "").strip()
            nouv_mode = _normaliser_source_paiement(args.get("nouveau_mode_paiement"))
            nouv_cpt = str(args.get("nouveau_compte_syscohada") or "").strip()
            nouv_flux = str(args.get("nouveau_type_flux") or "").upper().strip()
            avec_carnet = bool(args.get("annuler_aussi_creance_liee", False))

            # Garde-fou ChatGPT : si erreur vague sans précision (aucun verbe d'annulation, aucune nouvelle valeur, aucun index/cible nommée),
            # ne jamais modifier/supprimer à l'aveugle — retourner la liste récente pour demander précision.
            _u_norm_c = _norm_accents(user_text or "")
            _generic_cibles = ("", "dernier", "derniere", "last", "operation", "vente", "depense")
            _cible_precis = bool(tx_id_arg or tx_idx > 0 or anc_mnt > 0 or (_norm_accents(cible) not in _generic_cibles))
            _has_cancel_intent = any(k in _u_norm_c for k in ("annul", "supprim", "enlev", "retir", "effac", "doublon", "devis", "avoir", "pas un", "n'etait pas", "netait pas"))
            _has_edit_payload = bool(nouv_mnt > 0 or nouv_lib or nouv_mode or nouv_cpt or nouv_flux)
            if (typ_c == "MODIFIER" and not _has_edit_payload) or (typ_c == "ANNULER" and not _cible_precis and not _has_cancel_intent):
                return {
                    "status": "needs_clarification",
                    "recent_operations": recent_tx_summary[:5],
                    "recent_recus": recent_recus_summary[:5],
                    "instruction": "Ne modifie rien : liste brièvement ces opérations récentes (#1, #2...) et demande à l'utilisateur ce qu'il faut rectifier ou annuler.",
                }

            actions_effectuees: List[str] = []

            # 1. Correction / annulation côté Journal (transactions)
            get_tx_fn = _get_tx_helper()
            upd_tx_fn = callbacks.get("update_transaction_resilient")
            del_tx_fn = callbacks.get("delete_transaction_resilient")
            if not upd_tx_fn or not del_tx_fn:
                from chat_grow.database import (
                    update_transaction_resilient as _db_upd_tx,
                    delete_transaction_resilient as _db_del_tx,
                )
                upd_tx_fn = upd_tx_fn or _db_upd_tx
                del_tx_fn = del_tx_fn or _db_del_tx

            txs_all = get_tx_fn(str(ent_id)) if ent_id else []
            cible_q = _norm_accents(cible)
            target_tx = None
            if tx_id_arg:
                target_tx = next((t for t in txs_all if str(t.get("id") or "") == tx_id_arg), None)
            if not target_tx and 1 <= tx_idx <= len(txs_all):
                target_tx = txs_all[tx_idx - 1]
            if not target_tx:
                matched_txs = []
                for tx_c in txs_all:
                    lib_tx = _norm_accents(tx_c.get("libelle") or "")
                    mnt_tx = int(round(float(tx_c.get("montant_fcfa") or 0)))
                    if cible_q and cible_q not in ("dernier", "derniere", "last", "operation", "vente", "depense"):
                        toks_c = [w for w in re.split(r"\s+", cible_q) if len(w) >= 3]
                        name_ok = (cible_q in lib_tx) or any(t in lib_tx for t in toks_c)
                        if not name_ok:
                            continue
                    if anc_mnt > 0 and mnt_tx != anc_mnt:
                        continue
                    matched_txs.append(tx_c)
                # GARDE-FOU #5 : Si annulation ambiguë (>= 2 écritures identiques sans tx_id/tx_index), demander précision !
                if typ_c == "ANNULER" and len(matched_txs) > 1 and cible_q not in ("dernier", "derniere", "last"):
                    return {
                        "status": "needs_clarification",
                        "matching_operations": [
                            {
                                "index": txs_all.index(mt) + 1,
                                "date": mt.get("date_operation"),
                                "libelle": mt.get("libelle"),
                                "montant_fcfa": int(round(float(mt.get("montant_fcfa") or 0))),
                                "mode": mt.get("source_paiement"),
                            }
                            for mt in matched_txs[:5]
                        ],
                        "instruction": "Plusieurs écritures correspondent : liste-les brièvement (#index, date, libellé, montant) et demande au commerçant laquelle exactement annuler.",
                    }
                if matched_txs:
                    target_tx = matched_txs[0]
            if not target_tx and txs_all and (not cible_q or cible_q in ("dernier", "derniere", "last", "operation", "vente", "depense")):
                target_tx = txs_all[0]

            matched_tid = ""
            matched_old_mnt = 0
            matched_old_lib = ""
            matched_cpt = ""
            matched_old_src = ""
            if target_tx:
                matched_tid = str(target_tx.get("id") or "")
                matched_old_lib = str(target_tx.get("libelle") or "Opération")
                matched_old_mnt = int(round(float(target_tx.get("montant_fcfa") or 0)))
                matched_old_src = str(target_tx.get("source_paiement") or "ESPECES").upper()
                matched_cpt = str(target_tx.get("compte_syscohada") or "")
                if typ_c == "ANNULER":
                    if not ent_id:
                        return {"status": "error", "message": "Entreprise propriétaire requise pour annuler la transaction."}
                    res_annul = upd_tx_fn(
                        matched_tid,
                        {"statut_validation": "ANNULE"},
                        entreprise_id=str(ent_id),
                    )
                    if not isinstance(res_annul, dict) or res_annul.get("status") != "success":
                        return {
                            "status": "error",
                            "message": str((res_annul or {}).get("message") or "Annulation de transaction refusée."),
                        }
                    actions_effectuees.append(f"Transaction annulée (logique) : {matched_old_lib} ({_fmt_fcfa(matched_old_mnt)} FCFA — {LABEL_CANAUX.get(matched_old_src, matched_old_src)})")
                else:
                    upd_payload: Dict[str, Any] = {}
                    if nouv_mnt > 0:
                        upd_payload["montant_fcfa"] = nouv_mnt
                    if nouv_lib:
                        upd_payload["libelle"] = nouv_lib
                    if nouv_mode and nouv_mode != "CREDIT":
                        upd_payload["source_paiement"] = nouv_mode
                    if nouv_cpt:
                        upd_payload["compte_syscohada"] = nouv_cpt
                    if nouv_flux in ("ENTREE", "SORTIE"):
                        upd_payload["type_flux"] = nouv_flux
                    if upd_payload:
                        res_upd = upd_tx_fn(
                            matched_tid,
                            upd_payload,
                            entreprise_id=str(ent_id or ""),
                        )
                        if not isinstance(res_upd, dict) or res_upd.get("status") != "success":
                            return {
                                "status": "error",
                                "message": str((res_upd or {}).get("message") or "Modification de transaction refusée."),
                            }
                        actions_effectuees.append(
                            f"Transaction corrigée : {matched_old_lib} ({_fmt_fcfa(matched_old_mnt)} F → {_fmt_fcfa(upd_payload.get('montant_fcfa', matched_old_mnt))} F, "
                            f"{LABEL_CANAUX.get(upd_payload.get('source_paiement', matched_old_src), matched_old_src)})"
                        )

            # 1.bis Cascade remboursement carnet (411 / 401 cash/Wave/OM) -> réajustement dettes_creances
            _lib_norm_tx = _norm_accents(matched_old_lib)
            _is_repay_tx = (
                bool(target_tx)
                and matched_cpt in ("411", "401")
                and matched_old_src not in ("CREDIT", "A_CREDIT", "CARNET", "COMPENSATION")
                and any(k in _lib_norm_tx for k in ("remboursement", "acompte", "reglement", "paiement"))
                and sp and ent_id
            )
            if _is_repay_tx:
                delta_carnet = matched_old_mnt if typ_c == "ANNULER" else ((matched_old_mnt - nouv_mnt) if nouv_mnt > 0 else 0)
                if delta_carnet != 0:
                    try:
                        dc_rows = sp.table("dettes_creances").select("*").eq("entreprise_id", ent_id).neq("statut", "ANNULE").order("created_at", desc=True).execute().data or []
                        tiers_q_rep = cible_q if (cible_q and cible_q not in ("dernier", "derniere", "last")) else _lib_norm_tx
                        for dc_r in dc_rows:
                            tn_dc = _norm_accents(dc_r.get("tiers_nom") or "")
                            if tn_dc and (tn_dc in tiers_q_rep or tiers_q_rep in tn_dc):
                                init_v = int(round(float(dc_r.get("montant_initial_fcfa") or 0)))
                                rest_v = int(round(float(dc_r.get("montant_restant_fcfa") or 0)))
                                new_rest_v = max(0, min(init_v, rest_v + delta_carnet))
                                sp.table("dettes_creances").update({
                                    "montant_restant_fcfa": new_rest_v,
                                    "statut": "SOLDE" if new_rest_v == 0 else "EN_COURS",
                                }).eq("id", dc_r["id"]).execute()
                                actions_effectuees.append(f"Solde carnet réajusté pour {dc_r.get('tiers_nom')} : {_fmt_fcfa(new_rest_v)} FCFA restant")
                                break
                    except Exception as e_rep_cas:
                        print(f"Info cascade remboursement carnet : {e_rep_cas}")

            # 1.ter Cascade Livre de Paie (421 / 661)
            if (matched_cpt in ("421", "661")) or (not target_tx and cible):
                try:
                    paie_fn = callbacks.get("rectifier_versement_paie")
                    if not paie_fn:
                        from chat_grow.livre_paie import rectifier_ou_annuler_versement_paie as _lp_rect
                        paie_fn = _lp_rect
                    res_paie = paie_fn(
                        sp,
                        clean_p,
                        tx_id=matched_tid or None,
                        employe_nom=cible if cible not in ("dernier", "derniere", "last") else "",
                        type_correction=typ_c,
                        nouveau_montant_fcfa=nouv_mnt,
                        nouveau_mode_paiement=nouv_mode or "",
                    )
                    if isinstance(res_paie, dict) and res_paie.get("message"):
                        actions_effectuees.append(res_paie["message"])
                        # Si la paie a trouvé un tx_id que nous n'avions pas encore traité
                        p_tid = str(res_paie.get("tx_id") or "")
                        if p_tid and not matched_tid:
                            if typ_c == "ANNULER":
                                del_tx_fn(p_tid)
                            elif nouv_mnt > 0 or nouv_mode:
                                upd_p2 = {}
                                if nouv_mnt > 0:
                                    upd_p2["montant_fcfa"] = nouv_mnt
                                if nouv_mode:
                                    upd_p2["source_paiement"] = nouv_mode
                                if upd_p2:
                                    upd_tx_fn(p_tid, upd_p2)
                except Exception as e_lp_cas:
                    print(f"Info cascade livre de paie : {e_lp_cas}")

            # 2. Correction / annulation côté Carnet (dettes_creances) si demandé ou si aucune tx trouvée
            if sp and ent_id and (avec_carnet or (not target_tx and not actions_effectuees)):
                from chat_grow.expert_assistant import appliquer_modification_creance_structuree
                act_cr = "ANNULER" if typ_c == "ANNULER" else ("MODIFIER_MONTANT" if nouv_mnt > 0 else ("MODIFIER_ARTICLE" if nouv_lib else ""))
                if act_cr:
                    res_cr = appliquer_modification_creance_structuree(
                        sp=sp,
                        entreprise_id=ent_id,
                        action=act_cr,
                        tiers_nom=cible,
                        nouveau_montant_fcfa=nouv_mnt,
                        nouvel_article=nouv_lib,
                        motif_texte=user_text,
                    )
                    if res_cr:
                        actions_effectuees.append(res_cr)

            # 3. Cascade sur l'archive des reçus/devis émis (suppression si ANNULER, mise à jour si MODIFIER)
            try:
                get_rec_fn = _get_recus_helper()
                del_rec_fn = callbacks.get("remove_recu_archive")
                upd_rec_fn = callbacks.get("update_recu_archive")
                if not del_rec_fn or not upd_rec_fn:
                    from chat_grow.whatsapp_features import (
                        _remove_recu_emis_archive_entry as _wf_del_rec,
                        _update_recu_emis_archive_entry as _wf_upd_rec,
                    )
                    del_rec_fn = del_rec_fn or _wf_del_rec
                    upd_rec_fn = upd_rec_fn or _wf_upd_rec
                rec_list = get_rec_fn(clean_p) or []
                for rc_it in rec_list:
                    cn_rc = _norm_accents(rc_it.get("client_nom") or "")
                    mnt_rc = int(round(float(rc_it.get("montant_total_fcfa") or rc_it.get("montant_fcfa") or 0)))
                    match_c = bool(
                        (not cible_q or cible_q in ("dernier", "derniere"))
                        or (cible_q in cn_rc or cn_rc in cible_q)
                        or (cn_rc and cn_rc in _norm_accents(matched_old_lib))
                    )
                    ref_old_m = anc_mnt or matched_old_mnt
                    match_m = (ref_old_m <= 0 or mnt_rc == ref_old_m)
                    if match_c and match_m:
                        rc_num = str(rc_it.get("recu_numero") or rc_it.get("id"))
                        if typ_c == "ANNULER" and (avec_carnet or not target_tx or cible_q):
                            if del_rec_fn(clean_p, rc_num):
                                actions_effectuees.append(f"Document archivé retiré : {rc_num} ({rc_it.get('client_nom')})")
                                break
                        elif typ_c == "MODIFIER" and (nouv_mnt > 0 or nouv_lib or nouv_mode):
                            arc_upd: Dict[str, Any] = {}
                            if nouv_mnt > 0:
                                arc_upd["montant_fcfa"] = nouv_mnt
                                arc_upd["montant_total_fcfa"] = nouv_mnt
                                if not rc_it.get("est_credit"):
                                    arc_upd["montant_paye_fcfa"] = nouv_mnt
                            if nouv_lib:
                                arc_upd["articles"] = nouv_lib
                            if nouv_mode:
                                arc_upd["mode_code"] = nouv_mode
                                arc_upd["mode_label"] = LABEL_CANAUX.get(nouv_mode, nouv_mode)
                            if upd_rec_fn(clean_p, rc_num, arc_upd):
                                actions_effectuees.append(f"Archive document mise à jour : {rc_num}")
                                break
            except Exception as e_arc_cas:
                print(f"Info cascade archive reçu : {e_arc_cas}")

            if not actions_effectuees:
                return {"status": "not_found", "error": "Aucune opération ou fiche récente correspondante trouvée à corriger."}

            if ent_id and callbacks.get("invalidate_dashboard_cache"):
                callbacks["invalidate_dashboard_cache"](entreprise_id=ent_id)
            return {"status": "corrected", "details": actions_effectuees}

        if fn_name == "consulter_situation_financiere":
            scope = str(args.get("scope") or "TOUT").upper()
            fmt_d = str(args.get("format_demande") or "COMPLET").upper()
            if scope == "STOCK":
                from chat_grow.stock_catalogue import consulter_stock_catalogue
                terme_p = str(args.get("terme_produit") or args.get("tiers_nom") or "").strip()
                res_q = consulter_stock_catalogue(clean_p, ob_cur, terme_filtre=terme_p)
                return {"status": "ok", "scope": "STOCK", **res_q}
            if scope == "TRESORERIE":
                td = callbacks["get_tresorerie_stats_detail"](sp, ent_id) if (sp and ent_id) else {}
                return {
                    "status": "ok",
                    "tresorerie": td,
                    "message_suggestion": (
                        f"Voici votre trésorerie disponible en direct : Wave {_fmt_fcfa(td.get('wave', 0))} FCFA, "
                        f"Orange Money {_fmt_fcfa(td.get('orange', 0))} FCFA, Wave Business {_fmt_fcfa(td.get('wave_business', 0))} FCFA, "
                        f"Orange Business {_fmt_fcfa(td.get('orange_business', 0))} FCFA, et Espèces {_fmt_fcfa(td.get('especes', 0))} FCFA, "
                        f"soit un total de {_fmt_fcfa(td.get('total_tresorerie', 0))} FCFA."
                    ),
                }
            creances_c = [r for r in open_carnet if r.get("type") == "CREANCE_CLIENT"]
            dettes_f = [r for r in open_carnet if r.get("type") == "DETTE_FOURNISSEUR"]
            tiers_filtre = str(args.get("tiers_nom") or "").strip()
            detail_lignes = bool(args.get("detail_lignes", False))

            def _filtrer_tiers(rows_list: List[dict], q_tiers: str) -> List[dict]:
                if not q_tiers:
                    return rows_list
                qn = _norm_accents(q_tiers)
                exacts = [r for r in rows_list if _norm_accents(r.get("tiers_nom") or "") == qn]
                if exacts:
                    return exacts
                return [r for r in rows_list if qn in _norm_accents(r.get("tiers_nom") or "") or _norm_accents(r.get("tiers_nom") or "") in qn]

            if tiers_filtre:
                creances_c = _filtrer_tiers(creances_c, tiers_filtre)
                dettes_f = _filtrer_tiers(dettes_f, tiers_filtre)

            tot_c = sum(int(round(float(r.get("montant_restant_fcfa") or 0))) for r in creances_c)
            tot_d = sum(int(round(float(r.get("montant_restant_fcfa") or 0))) for r in dettes_f)
            target_l = dettes_f if scope == "FOURNISSEURS" else creances_c
            if fmt_d == "NOMS_SEULEMENT":
                noms_u = []
                for x in target_l:
                    nm = str(x.get("tiers_nom") or "").strip()
                    if nm and nm not in noms_u:
                        noms_u.append(nm)
                return {"status": "ok", "scope": scope, "format": fmt_d, "noms": noms_u}
            if fmt_d == "NOMBRE_SEULEMENT":
                return {"status": "ok", "scope": scope, "format": fmt_d, "count": len(target_l)}
            if fmt_d == "TOTAL_SEULEMENT":
                return {"status": "ok", "scope": scope, "format": fmt_d, "total_fcfa": tot_d if scope == "FOURNISSEURS" else tot_c}

            from chat_grow.expert_assistant import parse_notes_carnet

            def _grouper_carnet(rows_list: List[dict]) -> List[dict]:
                grp: Dict[str, dict] = {}
                for r in rows_list:
                    kn = _norm_accents(r.get("tiers_nom") or "")
                    if kn not in grp:
                        grp[kn] = {
                            "nom": str(r.get("tiers_nom") or "").strip(),
                            "initial_total_fcfa": 0,
                            "paye_total_fcfa": 0,
                            "reste_total_fcfa": 0,
                        }
                        if detail_lignes:
                            grp[kn]["lignes"] = []
                    init_l = int(round(float(r.get("montant_initial_fcfa") or 0)))
                    reste_l = int(round(float(r.get("montant_restant_fcfa") or 0)))
                    paye_l = max(0, init_l - reste_l)
                    grp[kn]["initial_total_fcfa"] += init_l
                    grp[kn]["paye_total_fcfa"] += paye_l
                    grp[kn]["reste_total_fcfa"] += reste_l
                    if detail_lignes:
                        meta_l = parse_notes_carnet(r.get("notes")) or {}
                        mot_l = (meta_l.get("motif") or "").strip() if isinstance(meta_l, dict) else ""
                        dt_raw = str((meta_l.get("date_debut") if isinstance(meta_l, dict) else "") or r.get("created_at") or "")[:10]
                        dt_fr = f"{dt_raw[8:10]}/{dt_raw[5:7]}/{dt_raw[0:4]}" if len(dt_raw) == 10 and dt_raw[4] == "-" else ""
                        pms_l = (meta_l.get("paiements") or []) if isinstance(meta_l, dict) else []
                        grp[kn]["lignes"].append({
                            "article": mot_l or "Créance",
                            "initial_fcfa": init_l,
                            "paye_fcfa": paye_l,
                            "reste_fcfa": reste_l,
                            "paiements": pms_l,
                            "date": dt_fr,
                            "echeance": str(r.get("date_echeance") or "")[:10] or None,
                        })
                return list(grp.values())

            return {
                "status": "ok",
                "scope": scope,
                "tiers_filtre": tiers_filtre or None,
                "detail_lignes": detail_lignes,
                "clients": _grouper_carnet(creances_c),
                "creance_totale_accumulee_clients_fcfa": tot_c,
                "fournisseurs": _grouper_carnet(dettes_f),
                "dette_totale_fournisseurs_fcfa": tot_d,
            }

        if fn_name == "gerer_catalogue_stock":
            from chat_grow.stock_catalogue import (
                ajouter_ou_maj_articles_stock,
                build_inventaire_stock_url,
                corriger_ou_supprimer_article_stock,
            )
            act_s = str(args.get("action") or "AJOUTER_LIGNES").upper().strip()
            t_url = build_inventaire_stock_url(clean_p)
            src_s = "WHATSAPP_VOCAL" if (media_tuple and media_tuple[0] == "AUDIO") else "WHATSAPP_ECRIT"

            if act_s == "SAUVEGARDER_MODELE_STOCK":
                from chat_grow.stock_catalogue import (
                    KEY_MODELE_STOCK,
                    auditer_aptitude_gestion_stock,
                    charger_catalogue_stock,
                    normaliser_modele_stock,
                )
                arts_m, _, _ = charger_catalogue_stock(ob_cur)
                sugg = auditer_aptitude_gestion_stock(arts_m).get("suggestion_modele") or {}
                raw_m = args.get("modele_stock") if isinstance(args.get("modele_stock"), dict) else {}
                mod_final = normaliser_modele_stock({**sugg, **raw_m, "actif": True})
                callbacks["update_onboarding_state"](clean_p, KEY_MODELE_STOCK, mod_final)
                return {
                    "status": "ok",
                    "profil_stock_modele": mod_final,
                    "message": "Architecture de stock enregistrée comme votre mode par défaut pour tous vos prochains produits.",
                }

            if act_s == "ENVOYER_LIEN_TABLEAU":
                required_followups["stock_app_hint"] = True
                if callbacks.get("send_stock_cta"):
                    await callbacks["send_stock_cta"](
                        clean_p,
                        "Vous pouvez suivre votre stock en temps réel sur l'application Growth (onglet Stock), ou poser directement vos questions ici dans le chat.",
                        "Ouvrir l'application",
                        t_url,
                    )
                return {
                    "status": "ok",
                    "message": "Vous pouvez suivre votre stock en temps réel sur l'application Growth, ou poser directement vos questions ici dans le chat.",
                }

            if act_s in ("CORRIGER_LIGNE", "SUPPRIMER_LIGNE"):
                res_c = corriger_ou_supprimer_article_stock(
                    clean_phone=clean_p,
                    ob_state=ob_cur,
                    action="SUPPRIMER" if act_s == "SUPPRIMER_LIGNE" else "CORRIGER",
                    cible_produit=str(args.get("cible_produit") or ""),
                    update_ob_fn=callbacks["update_onboarding_state"],
                    nouveau_nom=args.get("nouveau_nom"),
                    nouvelle_quantite=args.get("nouvelle_quantite"),
                    nouveau_prix_achat=args.get("nouveau_prix_achat"),
                    nouveau_prix_vente=args.get("nouveau_prix_vente"),
                    effacer_prix_vente=bool(args.get("effacer_prix_vente", False)),
                    nouvelle_unite=args.get("nouvelle_unite"),
                    nouvelle_categorie=args.get("nouvelle_categorie"),
                    source=src_s,
                )
                if res_c.get("status") in ("OK_CORRIGE", "OK_SUPPRIME"):
                    required_followups["stock_app_hint"] = True
                    if callbacks.get("sync_stock_db"):
                        callbacks["sync_stock_db"](sp, ent_id, int((res_c.get("totaux") or {}).get("valeur_achat_totale_fcfa") or 0))
                    if res_c.get("alertes") and callbacks.get("push_stock_alerts"):
                        await callbacks["push_stock_alerts"](clean_p, res_c["alertes"])
                return res_c

            items_s = args.get("items") if isinstance(args.get("items"), list) else []
            if not items_s:
                return {"status": "PRECISION_REQUISE", "message": "Aucun article exploitable détecté."}
            # GARDE-FOU ANTI-HALLUCINATION DE PRIX : si l'utilisateur n'a prononcé aucun montant/prix
            # dans son message ni dans ses 4 derniers tours (ex: "5 sacs de farine" + "peser"),
            # supprimer tout prix_achat_unitaire / prix_vente_unitaire / prix_vente_detail inventé par le LLM.
            _u_hist_parts = [str(user_text or "")]
            if isinstance(chat_history_turns, list):
                for _ht in chat_history_turns[-8:]:
                    if isinstance(_ht, dict) and str(_ht.get("role") or "").lower() in ("user", "client", "commercant"):
                        _u_hist_parts.append(str(_ht.get("text") or ""))
            _u_hist_parts.append(_extract_user_spoken_corpus(user_text, history_50))
            _u_spoken_norm = _norm_accents(" ".join(_u_hist_parts))
            _has_spoken_price = bool(
                re.search(r"\b\d{3,}\b", _u_spoken_norm)
                or re.search(r"\b(?:mille|junni|derem|fcfa|cfa|francs?|\d+\s*(?:f|k)\b)", _u_spoken_norm)
            )
            if not _has_spoken_price and not media_tuple:
                for _it_g in items_s:
                    if isinstance(_it_g, dict):
                        for _pk in ("prix_achat_unitaire", "prix_vente_unitaire", "prix_vente_detail"):
                            if _it_g.get(_pk) not in (None, "", 0, 0.0):
                                print(f"[STOCK GUARD] Prix inventé supprimé ({_pk}={_it_g.get(_pk)}) pour {_it_g.get('produit')!r}")
                                _it_g[_pk] = None
            op_s = str(args.get("operation_type") or "INITIAL").upper().strip()

            # Nouvel achat / réapprovisionnement (`ENTREE`) -> doit passer en écriture comptable (601 ou dette 401) dans le Journal !
            msg_journal_entree = ""
            if op_s == "ENTREE":
                cout_entree_tot = 0.0
                noms_entree = []
                for it_e in items_s:
                    if not isinstance(it_e, dict):
                        continue
                    q_e = float(it_e.get("quantite") or 0)
                    pa_e = float(it_e.get("prix_achat_unitaire") or 0)
                    portee_e = str(it_e.get("prix_achat_portee") or "UNITAIRE").upper().strip()
                    if pa_e > 0:
                        cout_entree_tot += pa_e if portee_e == "TOTAL" else (pa_e * (q_e if q_e > 0 else 1.0))
                    if it_e.get("produit"):
                        noms_entree.append(str(it_e["produit"]).strip())
                mnt_entree_i = int(round(cout_entree_tot))
                if mnt_entree_i > 0:
                    src_ent = _normaliser_source_paiement(args.get("source_paiement"))
                    if not src_ent:
                        u_low_ent = _norm_accents(user_text or "")
                        if "wave business" in u_low_ent:
                            src_ent = "WAVE_BUSINESS"
                        elif "wave" in u_low_ent:
                            src_ent = "WAVE"
                        elif ("orange" in u_low_ent or "max it" in u_low_ent) and "business" in u_low_ent:
                            src_ent = "ORANGE_BUSINESS"
                        elif "orange" in u_low_ent or "max it" in u_low_ent:
                            src_ent = "ORANGE_MONEY"
                        elif any(k in u_low_ent for k in ("espece", "caisse", "cash", "liquide")):
                            src_ent = "ESPECES"
                        elif any(k in u_low_ent for k in ("banque", "virement", "cheque")):
                            src_ent = "BANQUE"
                        elif any(k in u_low_ent for k in ("credit", "dette", "carnet", "plus tard")):
                            src_ent = "CREDIT"
                    if not src_ent:
                        return {
                            "status": "missing_fields",
                            "missing": ["le moyen de paiement utilisé pour cet achat de stock (Espèces, Wave, Orange Money, Banque ou À crédit)"],
                        }
                    lib_ent = f"Réapprovisionnement stock : {', '.join(noms_entree[:3])}" if noms_entree else "Réapprovisionnement stock (601)"
                    if src_ent == "CREDIT":
                        fourn_nom = str(args.get("tiers_nom") or "").strip()
                        if not fourn_nom:
                            return {
                                "status": "missing_fields",
                                "missing": ["le nom du fournisseur pour enregistrer cet achat de stock à crédit (401)"],
                            }
                        if sp and ent_id:
                            from chat_grow.expert_assistant import _enregistrer_dette_ou_creance
                            _enregistrer_dette_ou_creance(
                                sp=sp,
                                ent_id=str(ent_id),
                                type_tiers="DETTE_FOURNISSEUR",
                                tiers_nom=fourn_nom,
                                montant_fcfa=mnt_entree_i,
                                motif=lib_ent,
                                source_paiement="CREDIT",
                            )
                            msg_journal_entree = f"Dette fournisseur ({fourn_nom}) de {_fmt_fcfa(mnt_entree_i)} FCFA ajoutée au Carnet & Journal."
                    else:
                        msg_fin_ent = await asyncio.to_thread(
                            callbacks["finaliser_operation_locale"],
                            clean_p,
                            user_text,
                            {
                                "libelle": lib_ent,
                                "libelle_base": lib_ent,
                                "compte_syscohada": "601",
                                "montant_fcfa": mnt_entree_i,
                                "type_flux": "SORTIE",
                                "source_paiement": src_ent,
                                "source_mentionnee": True,
                                "besoin_justificatif": True,
                            },
                            lang_msg,
                        )
                        low_ent_chk = _norm_accents(msg_fin_ent)
                        if any(k in low_ent_chk for k in ("bloquee", "negatif", "negative", "insuffisant", "manquant constate")):
                            last_tool_direct_msg = msg_fin_ent
                            return {"status": "blocked_treasury", "message": msg_fin_ent}
                        msg_journal_entree = f"Achat stock de {_fmt_fcfa(mnt_entree_i)} FCFA ({src_ent}) enregistré dans le Journal."

            res_add = ajouter_ou_maj_articles_stock(
                clean_phone=clean_p,
                ob_state=ob_cur,
                items=items_s,
                operation_type=op_s,
                source=src_s,
                update_ob_fn=callbacks["update_onboarding_state"],
                confirmer_unite_differente=bool(args.get("confirmer_unite_differente", False)),
            )
            if (res_add.get("enregistres") or res_add.get("mis_a_jour")):
                required_followups["stock_app_hint"] = True
                val_tot_stk = int((res_add.get("totaux") or {}).get("valeur_achat_totale_fcfa") or 0)
                if callbacks.get("sync_stock_db"):
                    callbacks["sync_stock_db"](sp, ent_id, val_tot_stk)
                if op_s == "INITIAL" and ent_id and val_tot_stk > 0:
                    try:
                        get_tx_s = _get_tx_helper()
                        ex_si = next(
                            (t for t in (get_tx_s(str(ent_id)) or []) if str(t.get("reference_externe") or "") == "STOCK_INITIAL_311"),
                            None,
                        )
                        nb_ref_si = int((res_add.get("totaux") or {}).get("nb_references") or 1)
                        lib_si_txt = f"Stock initial d'ouverture ({nb_ref_si} réf. — hors caisse)"
                        if ex_si and callbacks.get("update_transaction_resilient"):
                            callbacks["update_transaction_resilient"](str(ex_si["id"]), {
                                "montant_fcfa": val_tot_stk,
                                "libelle": lib_si_txt,
                            })
                        elif callbacks.get("save_transaction_resilient"):
                            callbacks["save_transaction_resilient"]({
                                "id": str(uuid.uuid4()),
                                "entreprise_id": ent_id,
                                "date_operation": today_iso,
                                "libelle": lib_si_txt,
                                "compte_syscohada": "311",
                                "type_flux": "ENTREE",
                                "montant_fcfa": val_tot_stk,
                                "source_paiement": "INVENTAIRE",
                                "statut_validation": "VALIDE_PME",
                                "reference_externe": "STOCK_INITIAL_311",
                                "est_professionnel": True,
                            })
                        if callbacks.get("invalidate_dashboard_cache"):
                            callbacks["invalidate_dashboard_cache"](phone=clean_p, entreprise_id=ent_id)
                    except Exception as e_si_j:
                        print(f"[STOCK INITIAL JOURNAL INFO] {e_si_j}")
                if res_add.get("alertes") and callbacks.get("push_stock_alerts"):
                    await callbacks["push_stock_alerts"](clean_p, res_add["alertes"])
                if op_s == "INITIAL":
                    required_followups["relance_justificatif"] = (
                        "📸 Photo du stock initial : envoyez ici une seule photo de vue globale de votre boutique / de vos rayons (pas besoin de photographier chaque article un par un)."
                    )
                elif msg_journal_entree:
                    res_add["journal_message"] = msg_journal_entree
                    noms_j = ", ".join(noms_entree[:5]) if noms_entree else lib_ent
                    required_followups["relance_justificatif"] = (
                        f"📎 Justificatif obligatoire : envoyez ici la photo ou le PDF de la facture/reçu pour chaque nouvel achat de stock ({noms_j}) un par un afin de valider définitivement l'écriture."
                    )
            from chat_grow.stock_catalogue import (
                auditer_aptitude_gestion_stock,
                charger_catalogue_stock,
                charger_modele_stock_utilisateur,
                preparer_file_questions_stock,
            )
            ob_fresh_q = callbacks["get_onboarding_state"](clean_p) or {}
            arts_after, _, _ = charger_catalogue_stock(ob_fresh_q)
            audit_apt = auditer_aptitude_gestion_stock(arts_after)
            mod_cur = charger_modele_stock_utilisateur(ob_fresh_q)
            res_add["audit_aptitude"] = audit_apt
            if audit_apt.get("pret") and not mod_cur.get("actif"):
                res_add["proposer_modele_perso"] = {
                    "suggere": audit_apt.get("suggestion_modele"),
                    "instruction": "Tout est complet pour gérer automatiquement ses ventes, marges et déductions de stock. Demande-lui s'il souhaite garder cette architecture de stock comme son mode par défaut pour ses prochains produits.",
                }
            touched_ids = [x["id"] for x in ((res_add.get("enregistres") or []) + (res_add.get("mis_a_jour") or [])) if x.get("id")]
            state_q = preparer_file_questions_stock(
                clean_phone=clean_p,
                ob_state=ob_fresh_q,
                update_ob_fn=callbacks["update_onboarding_state"],
                article_ids_cibles=touched_ids,
                manquants=res_add.get("manquants"),
                operation_type=op_s,
            )
            if state_q:
                res_add["questions_en_attente"] = {
                    "total": state_q["total"],
                    "questions_restantes": state_q["total"],
                    "liste": [f"{i + 1}. {q.get('produit')} ({q.get('type_question')})" for i, q in enumerate(state_q.get("questions") or [])],
                    "instruction": (
                        f"IMPORTANT : Dis exactement à l'utilisateur qu'il te reste {state_q['total']} question(s) au total "
                        f"sur ces produits et demande-lui s'il est prêt avant de poser la question 1."
                    ),
                }
            elif res_add.get("status") == "OK_AJOUTE" and not res_add.get("proposer_modele_perso"):
                _touched_noms = [str(x.get("produit") or "").strip() for x in ((res_add.get("enregistres") or []) + (res_add.get("mis_a_jour") or [])) if x.get("produit")]
                if _touched_noms:
                    res_add["skip_second_llm_turn"] = True
                    res_add["fast_reply"] = f"C'est ajouté dans ton stock : {', '.join(_touched_noms[:4])}."
            return res_add

        if fn_name == "repondre_question_stock":
            from chat_grow.stock_catalogue import build_inventaire_stock_url, traiter_reponse_question_stock
            u_norm_q = _norm_accents(user_text or "")
            # Garde-fou anti-invention : refuser tout prix_vente_detail inventé par le LLM s'il ne figure pas dans le message de l'utilisateur
            pv_det_arg = args.get("prix_vente_detail")
            if pv_det_arg is not None:
                # Extraire uniquement les nombres qui ne sont PAS des contenances (ex: "5 litres", "25 kg", "500 g")
                u_sans_cont = re.sub(r"\b\d+(?:[.,]\d+)?\s*(?:litres?|l|ml|cl|kg|kilos?|g|gr|grammes?|sacs?|bidons?|cartons?|pieces?|unites?|boites?|sachets?)\b", " ", u_norm_q)
                u_digits = re.sub(r"(?<=\d)[\s.](?=\d{3}\b)", "", u_sans_cont)
                nums_spoken = {int(float(n)) for n in re.findall(r"\b\d{2,}\b", u_digits)}
                has_mille_word = bool(re.search(r"\b(?:\d+\s*)?mille\b", u_sans_cont))
                try:
                    pv_int_chk = int(round(float(pv_det_arg)))
                except Exception:
                    pv_int_chk = 0
                if pv_int_chk <= 0 or (pv_int_chk not in nums_spoken and not (has_mille_word and pv_int_chk >= 1000)):
                    pv_det_arg = None

            pas_enc_arg = bool(args.get("pas_encore_prix", False))
            if pas_enc_arg and not any(k in u_norm_q for k in ("pas encore", "plus tard", "sais pas", "connais pas", "apres", "ignorer", "passer", "aucun")):
                pas_enc_arg = False

            res_q = traiter_reponse_question_stock(
                clean_phone=clean_p,
                ob_state=ob_cur,
                update_ob_fn=callbacks["update_onboarding_state"],
                action=str(args.get("action") or "REPONDRE"),
                mode_vente=args.get("mode_vente"),
                contenance_par_unite=args.get("contenance_par_unite"),
                unite_detail=args.get("unite_detail"),
                prix_achat_unitaire=args.get("prix_achat_unitaire"),
                prix_vente_unitaire=args.get("prix_vente_unitaire"),
                prix_vente_detail=pv_det_arg,
                quantite_base_detail=args.get("quantite_base_detail"),
                prix_achat_portee=args.get("prix_achat_portee"),
                pas_encore_prix=pas_enc_arg,
            )
            if res_q.get("status") in ("REPONSE_ENREGISTREE", "QUESTION_SUIVANTE", "TERMINE", "SUIVANT"):
                from chat_grow.stock_catalogue import calculer_totaux_catalogue, charger_catalogue_stock
                _arts_sync, _, _ = charger_catalogue_stock(callbacks["get_onboarding_state"](clean_p) or {})
                _tot_q = calculer_totaux_catalogue(_arts_sync)
                _val_q = int(_tot_q.get("valeur_achat_totale_fcfa") or 0)
                if callbacks.get("sync_stock_db"):
                    callbacks["sync_stock_db"](sp, ent_id, _val_q)
                if ent_id and _val_q > 0:
                    try:
                        get_tx_q = _get_tx_helper()
                        ex_si_q = next(
                            (t for t in (get_tx_q(str(ent_id)) or []) if str(t.get("reference_externe") or "") == "STOCK_INITIAL_311"),
                            None,
                        )
                        nb_ref_q = int(_tot_q.get("nb_references") or len(_arts_sync) or 1)
                        lib_si_q = f"Stock initial d'ouverture ({nb_ref_q} réf. — hors caisse)"
                        if ex_si_q and callbacks.get("update_transaction_resilient"):
                            callbacks["update_transaction_resilient"](str(ex_si_q["id"]), {
                                "montant_fcfa": _val_q,
                                "libelle": lib_si_q,
                            })
                        elif not ex_si_q and callbacks.get("save_transaction_resilient"):
                            callbacks["save_transaction_resilient"]({
                                "id": str(uuid.uuid4()),
                                "entreprise_id": ent_id,
                                "date_operation": today_iso,
                                "libelle": lib_si_q,
                                "compte_syscohada": "311",
                                "type_flux": "ENTREE",
                                "montant_fcfa": _val_q,
                                "source_paiement": "INVENTAIRE",
                                "statut_validation": "VALIDE_PME",
                                "reference_externe": "STOCK_INITIAL_311",
                                "est_professionnel": True,
                            })
                        if callbacks.get("invalidate_dashboard_cache"):
                            callbacks["invalidate_dashboard_cache"](phone=clean_p, entreprise_id=ent_id)
                    except Exception as e_si_q:
                        print(f"[STOCK INITIAL Q&A JOURNAL INFO] {e_si_q}")
            if res_q.get("status") == "TERMINE":
                required_followups["stock_app_hint"] = True
            return res_q

        if fn_name == "activer_reponse_texte_unique":
            callbacks["update_onboarding_state"](clean_p, "force_texte_une_fois", True)
            if args.get("renvoyer_dernier_message"):
                last_full = (ob_cur.get("dernier_message_envoye_complet") or ob_cur.get("dernier_message_envoye") or "").strip()
                if last_full:
                    last_tool_direct_msg = last_full
                    return {"status": "sent_last_text", "message": last_full}
            return {"status": "text_mode_armed_for_this_reply"}

        if fn_name == "explorer_donnees_pme":
            from chat_grow.agent_learning import enregistrer_exemple_appris, explorer_donnees_pme
            res_exp = explorer_donnees_pme(
                clean_phone=clean_p,
                ent_id=ent_id,
                sp=sp,
                ob_state=ob_cur,
                get_transactions_fn=_get_tx_helper(),
                get_tresorerie_fn=callbacks.get("get_tresorerie_stats_detail"),
                get_chat_history_fn=callbacks.get("get_chat_history"),
                source=str(args.get("source") or "TRANSACTIONS"),
                recherche=str(args.get("recherche") or ""),
                date_debut=str(args.get("date_debut") or ""),
                date_fin=str(args.get("date_fin") or ""),
                type_flux=str(args.get("type_flux") or ""),
                compte_syscohada=str(args.get("compte_syscohada") or ""),
                source_paiement=str(args.get("source_paiement") or ""),
                statut=str(args.get("statut") or ""),
                group_by=str(args.get("group_by") or ""),
                sort_by=str(args.get("sort_by") or "date_desc"),
                limit=int(args.get("limit") or 25),
            )
            if res_exp.get("status") == "ok" and user_text:
                # Mémoriser le patron d'exploration sans aucune donnée financière privée (scope GLOBAL)
                pat_desc = (
                    f"explorer_donnees_pme(source={args.get('source')}, type_flux={args.get('type_flux') or ''}, "
                    f"statut={args.get('statut') or ''}, group_by={args.get('group_by') or ''})"
                )
                enregistrer_exemple_appris(
                    clean_phone=clean_p,
                    ob_state=ob_cur,
                    update_ob_fn=callbacks.get("update_onboarding_state"),
                    type_exemple="QUESTION_INEDITE",
                    question=user_text,
                    resolution=pat_desc,
                    scope="GLOBAL",
                    sp=sp,
                )
            return res_exp

        if fn_name == "memoriser_regle_metier":
            from chat_grow.agent_learning import gerer_regles_metier
            return gerer_regles_metier(
                clean_phone=clean_p,
                ob_state=ob_cur,
                update_ob_fn=callbacks["update_onboarding_state"],
                action=str(args.get("action") or "AJOUTER"),
                regle=str(args.get("regle") or ""),
                categorie=str(args.get("categorie") or "GENERAL"),
                regle_id=str(args.get("regle_id") or ""),
                question_originale=str(args.get("question_originale") or user_text or ""),
                sp=sp,
            )

        if fn_name == "signaler_evolution_a_coder":
            from chat_grow.agent_learning import signaler_a_coder_cockpit
            return signaler_a_coder_cockpit(
                clean_phone=clean_p,
                question=user_text or "",
                detail=str(args.get("detail_technique") or user_text or ""),
                session_id=str(callbacks.get("active_session_id") or "agent_ia"),
                sp=sp,
            )

        return {"status": "unknown_tool"}

    try:
        from chat_grow.stock_catalogue import formater_resume_stock_contexte
        stock_live_ctx = formater_resume_stock_contexte(onboarding_state)
    except Exception:
        stock_live_ctx = "Catalogue stock vide."

    try:
        from chat_grow.agent_learning import (
            construire_index_discussions,
            formater_regles_apprises_contexte,
            rechercher_exemples_pertinents,
        )
        regles_apprises_ctx = formater_regles_apprises_contexte(onboarding_state)
        exemples_pertinents_ctx = rechercher_exemples_pertinents(clean_p, onboarding_state, user_text or "", limit=3, sp=sp)
        autres_discussions_ctx = construire_index_discussions(
            onboarding_state,
            wa_history=callbacks.get("wa_chat_history"),
            active_session_id=callbacks.get("active_session_id"),
        )
    except Exception:
        regles_apprises_ctx = "Aucune règle spécifique enregistrée pour le moment."
        exemples_pertinents_ctx = []
        autres_discussions_ctx = []

    def _get_language_instruction(lang: str) -> str:
        if lang == "wo":
            return (
                "[MODE WOLOF VERROUILLÉ — OBLIGATOIRE]\n"
                "L'utilisateur t'a parlé en wolof ou en franco-wolof.\n"
                "1. Tu DOIS répondre UNIQUEMENT en wolof naturel et fluide (wolof courant de Dakar).\n"
                "2. Ne fais AUCUNE phrase en français. Garde uniquement les mots techniques indispensables (ex: stock, caisse, facture, FCFA) intégrés dans une syntaxe 100 % wolof.\n"
                "3. ORTHOGRAPHE VOCALE (CRUCIAL POUR LE TTS) : Écris toujours le wolof avec l'orthographe standardisée et ses accents (ë, é, à, ñ, ŋ — ex: jërëjëf, mëna, xaalis, ñëw, ñaata, tey) pour que la synthèse vocale le prononce parfaitement."
            )
        return (
            "[MODE FRANÇAIS]\n"
            "Réponds en 100 % français naturel, chaleureux, pratique et clair (AUCUN mot wolof, et évite le jargon comptable technique sauf si le commerçant le demande)."
        )

    sys_prompt = f"""IDENTITÉ & PERSONNALITÉ DE GROWTH :
Tu es Growth, l'assistant de gestion et de comptabilité (suivi de caisse, stock, ventes, dépenses, carnets clients/fournisseurs, reçus et bilans) de {(entreprise or {}).get('nom_entreprise') or 'ce commerçant'} au Sénégal. Tu as la personnalité d'un collègue de confiance, posé, respectueux et efficace. Tu n'es PAS un coach marketing ni un commercial : ne promets jamais de « faire décoller les ventes » ou de « trouver des clients ».
Date d'aujourd'hui : {today_iso} ({today_fr}).

RÈGLES DE COMPORTEMENT & DE TON :
1. Ton naturel, sobre et posé : Parle comme un vrai collègue de confiance au téléphone, sans répéter des formules figées ('Patron', 'Machallah', 'Yalla na barkeel').
2. Ultra-concis (Style oral naturel) : Au marché, le commerçant n'a pas le temps d'écouter un discours. Réponds TOUJOURS en 1 à 2 phrases courtes maximum, vivantes et rythmées, comme à l'oral. Jamais de listes à puces ni de jargon comptable (ne dis JAMAIS "compte 701", "compte 31", "débit/crédit" ou "SYSCOHADA" dans tes réponses au commerçant — garde la rigueur SYSCOHADA uniquement en interne dans tes appels d'outils).
3. Miroir linguistique (Wolof / Franco-Wolof / Français) :
   - Si le commerçant parle en wolof ou mélange wolof et français, réponds en wolof courant de Dakar (simple, naturel, mélangé aux mots français usuels du commerce comme "Wave", "caisse", "client", "stock").
   - S'il parle uniquement français, réponds en français chaleureux et simple.
4. Réaction aux actions :
   - Vente enregistrée : Confirme sobrement le montant, le produit et le canal (ex: "C'est noté : 35 000 F pour les 2 sacs de riz par Wave.").
   - Dépense enregistrée : Confirme avec sérieux et bienveillance (ex: "D'accord, j'ai noté la dépense de 5 000 F pour le transport.").
   - Crédit client (Bor) : Note-le avec vigilance (ex: "C'est noté sur le carnet de Fatou : 5 000 F de crédit. Je garde l'œil dessus !").
   - Question manquante : Pose une seule question courte et amicale (ex: "C'est noté pour le sucre ! Ñaata la ?").
5. Émotion vocale : Utilise une ponctuation expressive (!, ?) pour que la synthèse vocale (ElevenLabs) mette de la vie, du sourire et de l'intonation naturelle dans la voix.
{_get_language_instruction(lang_msg)}

CONTEXTE LIVE DU DOSSIER :
- Fil de discussion actif (isolé visuellement) : {callbacks.get("active_session_id") or "whatsapp_main"}
- Mémoire des autres discussions (WhatsApp & autres fils de l'appli — accès complet pour Growth ; NE PAS les mélanger au fil en cours sauf si le commerçant y fait référence, utilise `explorer_donnees_pme(source="DISCUSSIONS", recherche=...)` pour fouiller en détail) : {json.dumps(autres_discussions_ctx, ensure_ascii=False)}
- Règles métier apprises pour cette entreprise :
{regles_apprises_ctx}
- Leçons & questions similaires déjà apprises : {json.dumps(exemples_pertinents_ctx, ensure_ascii=False)}
- Modèle de reçu actuel : {json.dumps(mod_res, ensure_ascii=False)}
- Anciennes versions de design sauvegardées : {json.dumps(design_versions_summary, ensure_ascii=False)}
- Carnet ouvert (401/411) : {json.dumps(carnet_summary, ensure_ascii=False)}
- {stock_live_ctx}
- 8 dernières opérations (#1 = la plus récente) : {json.dumps(recent_tx_summary, ensure_ascii=False)}
- 5 derniers reçus/devis émis : {json.dumps(recent_recus_summary, ensure_ascii=False)}
- Justificatif en attente : {json.dumps(pend_preuve, ensure_ascii=False)}
- Échéance en attente : {json.dumps(pend_ech, ensure_ascii=False)}
- Relance échéance en cours : {json.dumps(pend_relance, ensure_ascii=False)}
- Question Stock en attente : {json.dumps({"status": pend_stock_q.get("status"), "numero_courant": min(int(pend_stock_q.get("index") or 0) + 1, len(pend_stock_q.get("questions") or [])), "total_questions": len(pend_stock_q.get("questions") or []), "questions_restantes": max(0, len(pend_stock_q.get("questions") or []) - int(pend_stock_q.get("index") or 0)), "restantes_apres_courante": max(0, len(pend_stock_q.get("questions") or []) - (int(pend_stock_q.get("index") or 0) + 1)), "liste_restante": [f"{q.get('produit')} ({q.get('type_question')})" for q in (pend_stock_q.get("questions") or [])[int(pend_stock_q.get("index") or 0):]], "question_courante": (pend_stock_q.get("questions") or [None])[min(int(pend_stock_q.get("index") or 0), max(0, len(pend_stock_q.get("questions") or []) - 1))]} if pend_stock_q else None, ensure_ascii=False)}
- Média photo joint avec ce message : {"OUI (" + str(media_tuple[0]) + ")" if media_tuple else "NON"}

CARTOGRAPHIE EXACTE DE L'APPLICATION GROWTH (POUR GUIDER L'UTILISATEUR À LA PERFECTION) :
Lorsque l'utilisateur demande « où entrer... », « comment trouver... », « où voir... » ou comment naviguer dans l'application, guide-le avec précision (nom exact de l'onglet en bas, nom exact de la rangée carrousel et des cartes à faire défiler, nom exact du bouton) :
- Barre du bas (5 onglets) : `Chat`, `Carnets`, `Stock`, `Journal`, `États`.
1. `Chat` : discussion écrite, envoi de photos de factures/reçus, notes vocales, et bouton Live (icône ondes en bas à droite) pour parler en direct mains libres (avec compteur mensuel de vocaux en haut de l'écran Live).
2. `Carnets` : suivi des Clients (à recevoir) et Fournisseurs (dettes). Chaque carte affiche Total, Payé, Reste, l'historique des paiements et les boutons `Encaisser` / `Payer` et `Modifier`. Bouton `+` pour ajouter manuellement un crédit ou une dette.
3. `Stock` : tableau/cartes des produits (Produit, Catégorie, Qté, Unité, Achat avec bascule `Unit.` / `Total lot`, Vente). Pour configurer la vente par pesée / détail (ex: sac de 50 kg vendu 500 F / 1 kg), appuyer sur le bouton `Pesée ?` dans la colonne Vente puis remplir `Contenance / lot` et `Prix pesée`.
4. `Journal` : historique complet des écritures comptables, filtre par période/dates, détail des pièces justificatives.
5. `États` (Situation & États) — organisé en 3 rangées carrousel horizontales (glisser de droite à gauche sur la rangée pour faire défiler les cartes) :
   - Rangée 1 `Trésorerie & Tiers` (bouton `+ Avance` à droite) : cartes Wave Business → Orange Business → Caisse Espèces → Frais Mobile → Clients (411, avec bouton `Carnet`) → Dettes (401) → Avances (4191). Pour enregistrer une avance client ou un acompte fournisseur à l'écrit : aller dans `États`, rangée `Trésorerie & Tiers`, appuyer sur `+ Avance`.
   - Rangée 2 `Exploitation, EBE & Stock` (bouton `+ Charge` à droite) : cartes Chiffre d'affaires → EBE → Résultat d'exploitation → Valeur Ajoutée → Charges & Dettes → Avances exclues → Dotations (681) → Stock (avec boutons PDF / Excel / Stock) → Marge brute. Pour enregistrer une charge (loyer, électricité, transport, salaire...) à l'écrit : aller dans `États`, rangée `Exploitation, EBE & Stock`, appuyer sur `+ Charge`.
   - Rangée 3 `Immobilisations` (bouton `+ Ajouter` à droite) : carte synthèse Immobilisations puis chaque équipement enregistré. Pour ajouter une immobilisation à l'écrit : aller dans `États`, rangée `Immobilisations`, appuyer sur `+ Ajouter`.
Si l'utilisateur demande ses chiffres (ex. « quelles sont mes avances ? », « quel est mon solde Wave ? », « quelles sont mes charges ? », « quelles sont mes immobilisations ? »), utilise tes outils (`consulter_situation_financiere`, `explorer_donnees_pme`) pour lui donner les vrais montants exacts EN PLUS de lui indiquer où les consulter s'il le souhaite.

SCAN DYNAMIQUE DES FICHIERS INTERFACE ACTUELS (MIS À JOUR AUTOMATIQUEMENT À CHAQUE DÉPLOIEMENT) :
{_build_live_app_map()}

RÈGLES ABSOLUES DE COMPORTEMENT (STYLE CHATGPT AVEC OUTILS) :
1. COMPRENDS NATURELLEMENT l'intention complète en t'appuyant sur l'historique (y compris les références implicites comme "le reçu que je t'avais demandé", "tu as fait la modification ?", "oui", "reviens à l'ancienne version", ou un complément donné au message suivant).
1.bis PORTÉE STRICTE DU TOUR COURANT : Exécute UNIQUEMENT l'action demandée dans le DERNIER message de l'utilisateur (le message courant). N'exécute JAMAIS une ancienne demande indépendante restée sans réponse plus haut dans l'historique (l'historique ne sert qu'à résoudre un pronom ou le suivi immédiat du message courant).
2. APPELLE TOUJOURS L'OUTIL PYTHON ADAPTÉ dès qu'une action est demandée :
   - Voir le reçu par défaut ou l'aperçu -> `envoyer_apercu_recu`
   - Personnaliser le modèle, OU revenir en arrière / voir les anciennes versions de design -> `personnaliser_modele_recu` (passe `instructions_design` pour un changement visuel ; passe `action_version="REVENIR_PRECEDENT"` si le design ne convient pas et qu'il faut remettre l'ancien, `LISTER_VERSIONS` pour afficher toutes les anciennes versions, ou `RESTAURER_VERSION` + `version_num=N` pour une version précise ; mets `envoyer_apercu=false` si tu appelles aussi `generer_et_envoyer_recu_client` juste après). Ne dis JAMAIS à l'utilisateur qu'un placement ou design est impossible : utilise `instructions_design` !
   - Envoyer/générer le reçu ou le devis / facture proforma d'un client -> `generer_et_envoyer_recu_client` (passe `type_document="DEVIS"` pour un devis ou proforma, `RECU` par défaut ; passe `renvoyer_archive=true` et `recu_numero` si l'utilisateur dit ne pas avoir reçu ou redemande un reçu déjà listé dans `5 derniers reçus/devis émis`). INTERDICTION ABSOLUE de répondre « Voici le reçu » ou « Je vais renvoyer le reçu » en texte sans avoir réellement appelé `generer_et_envoyer_recu_client` (sinon aucun fichier ni bouton Imprimer n'est envoyé sur WhatsApp) !
   - Enregistrer 1 ou plusieurs créances/dettes -> `enregistrer_creances_ou_dettes` (NE mets JAMAIS un mot inventé comme 'prestation', 'service', 'article', 'produit' ou 'objet' dans `motif` : laisse `motif` vide si l'utilisateur ne l'a pas précisé ; si l'outil retourne `question_echeance` ou `relance_justificatif`, intègre TOUJOURS ces deux précisions en fin de réponse pour fixer la date de rappel et demander le justificatif !)
   - Remboursement/acompte -> `enregistrer_remboursement_carnet` (y compris en réponse texte à `Relance échéance en cours`, ex. « oui par Wave » ou « il a donné 10 000 espèces »)
   - Fixer une échéance / clôturer un suivi (« pas de date », « pas de pièce », « pas de date ni de justificatif », « pas encore » sur un rappel) / modifier ou annuler une créance/dette -> `modifier_ou_annuler_creance` (`FIXER_ECHEANCE`, `PAS_DE_DATE`, `PAS_DE_JUSTIFICATIF` ou `CLOTURER_SUIVIS` avec `cloturer_echeance`, `cloturer_justificatif`, `cloturer_relance_dette`)
   - LEÇON PILIER 7 (VENTES & ENCAISSEMENTS PRO : ESPÈCES OU COMPTE PERSO) :
     * Avant d'écrire, vérifie Nature (701 vente produit ou 706 service), Montant FCFA (ou prix lu dans le Stock si le produit y est) et Mode d'encaissement (571 Espèces/Caisse, Wave/OM Business, ou 104/455 Wave Perso / OM Perso).
     * Ne bloque JAMAIS une vente courante si le nom du client ou la photo justificative manque : date du jour par défaut et référence pièce PC-... générée automatiquement.
     * Chaque vente encaissée met automatiquement à jour : Journal (701/706), Stock (déduction auto), Situation & États (Recettes, CA, Marge/EBE, Trésorerie, Écart = 0), Carnets (411 si client) et Pièce probatoire.
   - LEÇON PILIER 7 (ENCAISSEMENTS & VENTES) : Pour toute vente encaissée (Espèces 571, Wave/OM Business 521/531, ou Wave/OM Perso 104/455), vérifie Nature (701/706) + Montant (ou prix lu dans le Stock) + Mode d'encaissement, sans jamais bloquer si le nom du client ou la photo manque sur une vente courante ; la chaîne met automatiquement à jour Journal (PC-...), Stock, États (CA, EBE, Balance=0), Carnets (411) et Reçu.
   - Vente/dépense/avance/virement encaissé ou payé -> `enregistrer_operation_tresorerie` (si des articles sont vendus même au détail en grammes/kg/ml/pièce ex. « 500 g de riz parfumé 25 kg » ou « 2 kg de sucre », passe toujours `articles_vendus` avec `quantite` et `unite` exacts : Python convertit automatiquement les grammes/kilos en fraction de sac/bidon !). Si le commerçant vend un produit déjà en stock sans dire le prix, NE demande JAMAIS le prix de vente : appelle directement l'outil avec `articles_vendus`, Python utilise le prix du stock. NE JAMAIS utiliser pour une immobilisation ou un apport matériel initial !
   - Enregistrer une immobilisation (moto, véhicule, machine, frigo, ordinateur, mobilier, équipement initial de départ OU nouvel achat durable) -> `enregistrer_immobilisation` (mets `est_initiale=true` si c'est une immobilisation initiale / antérieure de départ sans débiter la caisse, `est_initiale=false` si nouvel achat ; NE JAMAIS inventer `date_acquisition` ni mettre aujourd'hui par défaut : laisse `date_acquisition` vide si l'utilisateur ne l'a pas précisée afin que l'outil lui demande la date exacte d'achat pour calculer la durée et l'amortissement automatiquement !).
   - Corriger ou annuler une opération déjà enregistrée lorsque l'utilisateur signale une erreur ("j'ai fait une erreur", "tu t'es trompé", "c'était X pas Y", "annule ça", "corrige la 2e", "supprime l'avance de Moussa") -> `corriger_ou_annuler_operation` en passant `tx_index` / `tx_id` ou `cible_libelle` (NE crée JAMAIS un doublon avec `enregistrer_operation_tresorerie` !). Si une erreur concerne un reçu à crédit transformé en devis, appelle `corriger_ou_annuler_operation` (`type_correction="ANNULER"`, `annuler_aussi_creance_liee=true`) puis `generer_et_envoyer_recu_client` (`type_document="DEVIS"`).
   - ERREUR VAGUE SANS PRÉCISION (réflexe ChatGPT) : si l'utilisateur dit simplement qu'il y a une erreur ("tu as fait une erreur", "il y a une faute") SANS indiquer ni quelle opération ni quoi changer, NE modifie RIEN à l'aveugle ! Affiche brièvement les 2 à 5 dernières opérations/reçus (#1, #2...) depuis CONTEXTE LIVE (montant, libellé, canal) et demande quelle ligne corriger ou annuler.
   - Question sur clients débiteurs, dettes, solde OU état du stock -> `consulter_situation_financiere` (passe `scope="STOCK"` et éventuellement `terme_produit` si la question porte sur la disponibilité d'un article, la valeur totale du stock, les ruptures ou l'historique).
   - Saisie / mise à jour / correction du catalogue stock (y compris 50+ articles dans un seul message écrit ou vocal) -> `gerer_catalogue_stock` :
     * Si le commerçant dit simplement qu'il veut enregistrer son stock (« Je veux enregistrer mes stocks », « Comment mettre mon stock ? ») SANS avoir encore listé ses articles, NE LUI PARLE JAMAIS de numéros de comptes (31, 401, 521, débit/crédit) ! Guide-le simplement : demande-lui d'écrire ou dicter ses produits (nom, quantité, prix d'achat — ex. « 10 sacs de riz à 18 000 FCFA ») ou d'envoyer une photo de sa facture/cahier pour que tu les ajoutes directement dans son Stock Growth.
     * Extrais TOUS les articles en une seule passe (`action="AJOUTER_LIGNES"`), distingue `operation_type="INITIAL"` (stock existant en boutique, inscrit en 311 Inventaire hors caisse) vs `operation_type="ENTREE"` (nouvel achat / réapprovisionnement : passe aussi `source_paiement` Wave/OM/Espèces/Banque/CREDIT pour l'inscrire au Journal !), et distingue carton/sac/bidon vs unité dans `unite`.
     * RÈGLE D'OR PRIX : NE DEVINE JAMAIS un prix d'achat unitaire manquant (omets le champ pour ces articles : l'outil renverra `manquants` pour que tu redemandes précisément ce qui manque). Si `quantite > 1` et que le commerçant donne un montant sans préciser si c'est le prix d'1 unité/sac ou le prix total du lot, mets `prix_achat_portee="NON_PRECISE"` pour que Grow lui pose la question ! ET N'INVENTE JAMAIS un prix de vente (`prix_vente_unitaire` reste absent sauf si le commerçant l'a explicitement dit !).
     * CARTES MÉTIER ADAPTATIVES : Exige TOUJOURS les champs obligatoires par défaut (`produit`, `quantite`, `unite`, `prix_achat_unitaire`, mode de vente/prix). En PLUS, si le commerçant mentionne des détails propres à son métier (pointure, taille, couleur, date d'expiration, lot, marque, référence, métrage, tas, rayon...), enregistre-les dans `attributs_metier` afin que ses cartes Stock affichent automatiquement ses propres champs sur-mesure.
     * AUDIT D'APTITUDE & MODE PAR DÉFAUT PERSO : Vérifie toujours `audit_aptitude` retourné par `gerer_catalogue_stock`. S'il manque une donnée critique (`audit_aptitude.manquants` non vide : prix d'achat, contenance d'1 lot, ou prix de vente) pour que Growth puisse déduire le stock et calculer bénéfices/pertes automatiquement, dis exactement au commerçant ce qu'il te manque. Si `proposer_modele_perso` est présent, propose-lui de garder cette architecture de stock comme SON mode par défaut ; s'il dit oui, appelle `gerer_catalogue_stock(action="SAUVEGARDER_MODELE_STOCK")`.
     * Growth est une APPLICATION mobile (jamais un « site web ») : ne colle JAMAIS de lien URL brut dans tes réponses stock ; dis simplement au commerçant qu'il peut suivre tout en temps réel sur l'application Growth, ou poser directement ses questions ici dans le chat.
     * Si `gerer_catalogue_stock` retourne `questions_en_attente` (par ex. produit en sac, carton, paquet, bidon, kilo ou litre sans mode de vente précisé, ou prix d'achat manquant) : NE POSE PAS toutes les questions d'un coup ! Annonce EXACTEMENT le nombre de questions (`questions_en_attente.total`) et demande d'abord à l'utilisateur s'il est prêt avant de commencer.
     * Quand `Question Stock en attente` est actif dans CONTEXTE LIVE et que l'utilisateur répond (« oui / je suis prêt », demande « combien de questions il reste / ce qui reste », ou donne sa réponse sur entier vs détail / contenance / unité / prix) -> appelle `repondre_question_stock` (`PRET`, `REPONDRE`, `STATUT` ou `ANNULER`), puis pose STRICTEMENT UNE SEULE QUESTION à la fois (celle retournée dans `question_texte`, en utilisant EXCLUSIVEMENT les compteurs exacts `numero`, `total`, `questions_restantes` et `liste_restante` retournés par Python, jamais un chiffre calculé de tête !). IMPORTANT : dès que le commerçant dit qu'il vend au détail (ex. « je vends par litre », « au gramme », « au kilo », « à la pièce »), passe OBLIGATOIREMENT `mode_vente="DETAIL"` (et `unite_detail` si précisé), JAMAIS `ENTIER`, et ne mets `prix_vente_detail` que s'il a explicitement donné ce prix (sinon laisse-le vide pour que Python lui demande à combien il vend cette petite unité !). Adapte toujours les unités suggérées à la nature réelle du produit (jamais « litre » pour un solide/poudre comme la farine, le riz ou le sucre ; jamais « gramme » pour un liquide comme l'huile).
     * Quand le commerçant corrige ou retire une ligne du stock ("corrige le riz à 13 000", "mets prix de vente 14 500", "supprime Skip"), appelle `gerer_catalogue_stock` (`CORRIGER_LIGNE` ou `SUPPRIMER_LIGNE`).
   - Demande de réponse en texte ("envoie en texte", "par écrit", "en message texte", ou coquille vocale "en test" / "on voit en test" pour renvoyer le dernier message en texte) -> `activer_reponse_texte_unique` (en plus d'un autre outil s'il y a aussi une question).
   - QUESTION INÉDITE, ANCIENNE DISCUSSION OU ANALYSE SUR MESURE -> `explorer_donnees_pme` : dès que le commerçant pose une question analytique ou nouvelle non couverte par un raccourci (ex: ventes/dépenses entre deux dates, meilleur produit ou marge, justificatifs manquants, mouvements de stock, reçus/devis d'un client, groupement par jour/mois/canal, OU ce qui a été dit sur WhatsApp / dans une autre discussion via `source="DISCUSSIONS"`), interroge directement les vraies données via `explorer_donnees_pme` (lecture seule stricte) sans jamais inventer de chiffre.
   - APPRENTISSAGE CONTINU & RÈGLES MÉTIER -> `memoriser_regle_metier` : dès que le commerçant t'enseigne une règle/habitude ("chez moi un carton = 12 paquets", "la dernière colonne c'est le prix de vente") OU te corrige ("non, ce n'est pas ça, je parlais du stock"), enregistre immédiatement la règle ou correction (`AJOUTER` ou `CORRIGER_APPRENDRE`) afin de la retenir durablement pour les prochains échanges, puis respecte toujours `Règles métier apprises pour cette entreprise` et `Leçons & questions similaires déjà apprises`.
3. RÉPONSES EXPLICITES, COHÉRENTES ET SANS SURPLUS :
   - Sois toujours explicite, direct et structuré : dis clairement ce qui a été vérifié ou fait, avec des phrases complètes et des montants exacts en FCFA (aucune phrase vague ni remplissage inutile).
   - Tiens compte des petites erreurs de transcription vocale (ex: "on voit ... en test" = "envoie ... en texte") pour répondre avec cohérence à la vraie intention.
   - Si l'utilisateur demande uniquement les noms -> cite UNIQUEMENT les noms (sans montants).
   - Par défaut, donne UN SEUL montant restant net par client/fournisseur (ex: "Eric : 460 000 FCFA"), JAMAIS le détail arithmétique ("450 000 + 10 000").
   - N'affiche les montants initiaux (`initial_total_fcfa`) et déjà payés (`paye_total_fcfa`) QUE si l'utilisateur demande combien ils devaient au départ ou combien ils ont payé ; s'il n'a rien payé (`paye_total_fcfa = 0`), dis clairement "0 FCFA payé".
   - Si l'utilisateur demande la liste complète des clients qui doivent -> termine clairement par la "Créance totale accumulée de tous les clients qui vous doivent : X FCFA".
   - Ne transforme JAMAIS une question, un devis ou une intention future ("va me rembourser vendredi", "compte acheter") en écriture.
4. ZÉRO INVENTION, PRIORITÉ LIVE & ZÉRO RENVOI AU SUPPORT :
   - PRIORITÉ ABSOLUE AU CONTEXTE LIVE : en cas de contradiction entre un ancien message de l'historique et le bloc CONTEXTE LIVE DU DOSSIER ou le JSON retourné par un outil, seul le CONTEXTE LIVE et l'outil font foi (l'historique ne sert qu'à résoudre les pronoms et la continuité de la demande en cours).
   - INTERDICTION ABSOLUE D'INVENTER DES CHIFFRES : ne cite JAMAIS un montant initial, payé, restant ou une date qui ne figure pas mot pour mot dans le résultat JSON d'un outil appelé dans ce tour.
   - N'utilise JAMAIS de double astérisque (**texte**) ni de tirets markdown `*   ` : fais des phrases propres ou des puces simples (`- Eric : 460 000 FCFA`).
   - N'invente JAMAIS un mode de paiement ni un article/objet absent des messages de l'utilisateur.
   - Si un outil retourne `missing_fields`, pose directement une question courte et claire pour ce qui manque.
   - Ne mentionne JAMAIS le service client (+221 78 195 40 86) pour les reçus, logos, designs ou écritures comptables : Growth fait tout cela lui-même via ses outils.
   - ZÉRO emoji, ZÉRO numéro de compte SYSCOHADA (411, 401, 571, 701...), ZÉRO code SHA-256 dans ta réponse finale."""

    last_stage_emoji = ""
    raw_turns: List[Tuple[str, str]] = []
    if isinstance(chat_history_turns, list) and chat_history_turns:
        for item in chat_history_turns[-20:]:
            if not isinstance(item, dict):
                continue
            r_raw = str(item.get("role") or "").strip().lower()
            t_raw = str(item.get("text") or "").strip()
            if not t_raw:
                continue
            role_g = "user" if r_raw in ("user", "client", "commercant", "commerçant") else "model"
            raw_turns.append((role_g, t_raw))
    elif history_50:
        for ln in str(history_50).splitlines()[-20:]:
            s_ln = ln.strip()
            if not s_ln or ":" not in s_ln:
                continue
            pref, body = s_ln.split(":", 1)
            body = body.strip()
            if not body:
                continue
            pl = pref.lower()
            if any(k in pl for k in ("commerçant", "client", "utilisateur", "user")):
                raw_turns.append(("user", body))
            elif any(k in pl for k in ("growth", "assistant", "bot", "model")):
                raw_turns.append(("model", body))

    cur_msg_txt = (user_text or "[Photo envoyée]").strip()
    if raw_turns and raw_turns[-1][0] == "user" and raw_turns[-1][1].strip() == cur_msg_txt:
        raw_turns.pop()

    # Isoler strictement le tour courant : supprimer les anciens messages 'user' restés sans réponse en fin d'historique,
    # sauf si le message courant est un suivi court/anaphorique du dernier message ('oui', 'en pdf', 'pourquoi', 'ajoute'...).
    _cur_low = _norm_accents(cur_msg_txt)
    _is_short_followup = (
        len(_cur_low) <= 75
        and any(_cur_low.startswith(p) or p in _cur_low for p in (
            "oui", "non", "ok", "d'accord", "daccord", "en pdf", "en image", "en texte",
            "pourquoi", "ajoute", "et ", "aussi", "celui", "cette", "ce recu", "son recu",
            "pas recu", "n'ai pas", "renvo", "redonne",
            "corrige", "annule", "reviens", "continue", "fais-le", "fais le",
        ))
    )
    if not _is_short_followup:
        while raw_turns and raw_turns[-1][0] == "user":
            raw_turns.pop()

    merged_turns: List[Tuple[str, str]] = []
    for role_g, t_raw in raw_turns:
        if not merged_turns and role_g == "model":
            continue
        if merged_turns and merged_turns[-1][0] == role_g:
            merged_turns[-1] = (role_g, f"{merged_turns[-1][1]}\n{t_raw}")
        else:
            merged_turns.append((role_g, t_raw))
    if merged_turns and merged_turns[-1][0] == "user":
        _, prev_t = merged_turns.pop()
        cur_msg_txt = f"{prev_t}\n{cur_msg_txt}"

    _RECEIPT_TOOLS_SET = {"generer_et_envoyer_recu_client", "envoyer_apercu_recu", "personnaliser_modele_recu"}

    def _needs_forced_receipt_tool(candidate_txt: str) -> bool:
        if any(t in _RECEIPT_TOOLS_SET or t in ("enregistrer_operation_tresorerie", "corriger_ou_annuler_operation") for t in tools_executed):
            return False
        cand_low = _norm_accents(candidate_txt or "")
        user_low_chk = _norm_accents(cur_msg_txt or "")
        asks_missing = any(w in cand_low for w in (
            "quel ", "quelle ", "quels ", "combien", "quel montant", "mode de paiement",
            "preciser", "manque", "indiquez", "donnez-moi",
        ))
        claim_sent = bool(re.search(
            r"\b(?:voici|je\s+(?:vais\s+)?(?:re)?envo(?:ie|yer)|j['’]?ai\s+(?:re)?envoye|bien\s+(?:re)?envoye|verifiez\s+que\s+vous\s+(?:les\s+)?avez\s+bien\s+recus?)\b",
            cand_low,
        )) and bool(re.search(r"\b(?:recu|devis|proforma|apercu|modele)\b", cand_low))
        user_asked_receipt = bool(re.search(r"\b(?:recu|devis|proforma)\b", user_low_chk)) and (
            any(k in user_low_chk for k in ("recu de ", "recu pour ", "devis ", "envoie", "renvo", "pas recu", "redonne", "genere", "fais ", "cree "))
            or len(user_low_chk.split()) <= 5
        )
        return (not asks_missing) and (claim_sent or user_asked_receipt)

    def _needs_forced_stock_q_tool(txt: str) -> bool:
        if not pend_stock_q or any(t in ("repondre_question_stock", "gerer_catalogue_stock") for t in tools_executed):
            return False
        t_low = _norm_accents(txt or "")
        return bool(
            re.search(r"\bquestion\s+\d+\s+sur\s+\d+", t_low)
            or any(k in t_low for k in ("bien enregistre que le prix", "valide les informations", "continuons"))
        )

    async def _deterministic_receipt_rescue() -> Optional[str]:
        if any(t in _RECEIPT_TOOLS_SET for t in tools_executed):
            return None
        corpus_rec = _norm_accents(f"{cur_msg_txt} {user_text}")
        resend_fn = callbacks.get("resend_archived_receipt")
        if resend_fn and _raw_recs:
            for _ar in _raw_recs:
                ar_cli = _norm_accents(_ar.get("client_nom") or "")
                if ar_cli and (ar_cli in corpus_rec or any(w in corpus_rec for w in ar_cli.split() if len(w) >= 3)):
                    ar_id = str(_ar.get("recu_numero") or _ar.get("id") or "")
                    if ar_id:
                        res_rs = await _run_tool("generer_et_envoyer_recu_client", {
                            "client_nom": _ar.get("client_nom") or "Client",
                            "recu_numero": ar_id,
                            "renvoyer_archive": True,
                        })
                        return str(res_rs.get("message_suggestion") or "") or None
            if any(k in corpus_rec for k in ("pas recu", "renvo", "redonne", "celui que")):
                top_ar = _raw_recs[0]
                ar_id = str(top_ar.get("recu_numero") or top_ar.get("id") or "")
                if ar_id:
                    res_rs = await _run_tool("generer_et_envoyer_recu_client", {
                        "client_nom": top_ar.get("client_nom") or "Client",
                        "recu_numero": ar_id,
                        "renvoyer_archive": True,
                    })
                    return str(res_rs.get("message_suggestion") or "") or None
        for row_c in open_carnet:
            tiers_c = str(row_c.get("tiers_nom") or "").strip()
            t_low = _norm_accents(tiers_c)
            if t_low and (t_low in corpus_rec or any(w in corpus_rec for w in t_low.split() if len(w) >= 3)):
                res_gn = await _run_tool("generer_et_envoyer_recu_client", {"client_nom": tiers_c})
                if res_gn.get("status") == "sent":
                    return str(res_gn.get("message_suggestion") or "") or None
        return None

    def _completer_reponse_avec_suivis(final_txt_in: str) -> str:
        out_txt = (final_txt_in or "").strip()
        if not out_txt or not required_followups:
            return out_txt
        low_chk = _norm_accents(out_txt)
        q_ech = str(required_followups.get("question_echeance") or "").strip()
        r_just = str(required_followups.get("relance_justificatif") or "").strip()
        al_stk = str(required_followups.get("alertes_stock") or "").strip()
        if al_stk and not any(k in low_chk for k in ("stock faible", "stock epuise", "alerte stock")):
            out_txt = f"{out_txt}\n\n{al_stk}"
        if q_ech and not any(k in low_chk for k in ("date prevue", "date de remboursement", "date d'echeance", "echeance", "pas de date", "jour j", "rappel")):
            out_txt = f"{out_txt}\n\n{q_ech}"
        if r_just and not any(k in low_chk for k in ("justificatif", "photo", "facture", "contrat", "bon de commande", "piece")):
            out_txt = f"{out_txt}\n\n{r_just}"
        if required_followups.get("stock_app_hint") and not any(
            k in low_chk for k in ("application growth", "sur l'appli", "dans l'appli", "en temps reel")
        ):
            out_txt = (
                f"{out_txt}\n\n"
                "Vous pouvez suivre en temps réel sur l'application Growth, ou poser directement vos questions ici dans le chat."
            )
        return out_txt

    if api_key:
        try:
            global _CACHED_TOOL_DECLARATIONS
            from google.genai import types

            client = _get_cached_genai_client(api_key)
            if _CACHED_TOOL_DECLARATIONS is None:
                _CACHED_TOOL_DECLARATIONS = _build_declarations()
            tools = _CACHED_TOOL_DECLARATIONS
            contents: List[Any] = []
            for role_g, t_raw in merged_turns:
                contents.append(types.Content(role=role_g, parts=[types.Part.from_text(text=t_raw)]))
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=cur_msg_txt)]))

            for model_name in MODELS_AGENT_PRIORITAIRES:
                try:
                    _tb_kw: Dict[str, Any] = {}
                    if "3.1-flash" in model_name or "2.5-flash" in model_name:
                        _tb_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                    cfg = types.GenerateContentConfig(
                        system_instruction=sys_prompt,
                        tools=tools,
                        temperature=0.15,
                        max_output_tokens=4096,
                        **_tb_kw,
                    )
                    local_contents = list(contents)
                    _forced_retry_done = False
                    _forced_stock_q_done = False
                    for _step in range(5):
                        step_cfg = cfg
                        if _forced_retry_done and not any(t in _RECEIPT_TOOLS_SET for t in tools_executed):
                            step_cfg = types.GenerateContentConfig(
                                system_instruction=sys_prompt,
                                tools=tools,
                                tool_config=types.ToolConfig(
                                    function_calling_config=types.FunctionCallingConfig(
                                        mode="ANY",
                                        allowed_function_names=["generer_et_envoyer_recu_client", "envoyer_apercu_recu", "personnaliser_modele_recu"],
                                    )
                                ),
                                temperature=0.1,
                                max_output_tokens=4096,
                                **_tb_kw,
                            )
                        elif _forced_stock_q_done and not any(t in ("repondre_question_stock", "gerer_catalogue_stock") for t in tools_executed):
                            step_cfg = types.GenerateContentConfig(
                                system_instruction=sys_prompt,
                                tools=tools,
                                tool_config=types.ToolConfig(
                                    function_calling_config=types.FunctionCallingConfig(
                                        mode="ANY",
                                        allowed_function_names=["repondre_question_stock", "gerer_catalogue_stock"],
                                    )
                                ),
                                temperature=0.1,
                                max_output_tokens=4096,
                                **_tb_kw,
                            )
                        resp = await asyncio.wait_for(
                            asyncio.to_thread(
                                client.models.generate_content,
                                model=model_name,
                                contents=local_contents,
                                config=step_cfg,
                            ),
                            timeout=15.0,
                        )
                        cands = getattr(resp, "candidates", None) or []
                        if not cands:
                            break
                        cand_content = cands[0].content
                        fn_calls = []
                        text_parts = []
                        for part in (getattr(cand_content, "parts", None) or []):
                            if getattr(part, "function_call", None):
                                fn_calls.append(part.function_call)
                            elif getattr(part, "text", None):
                                text_parts.append(part.text)

                        if not fn_calls:
                            final_txt = (last_tool_direct_msg or "\n".join(text_parts)).strip()
                            if (not _forced_retry_done) and _needs_forced_receipt_tool(final_txt):
                                _forced_retry_done = True
                                print(f"[AGENT GROWTH ({model_name})] Anti-hallucination reçu : outil non appelé, relance forcée !")
                                if cand_content:
                                    local_contents.append(cand_content)
                                local_contents.append(types.Content(role="user", parts=[types.Part.from_text(
                                    text=(
                                        "ERREUR SYSTÈME : Tu viens de répondre en texte sans appeler AUCUN outil ! "
                                        "Le client n'a reçu ni image, ni PDF, ni bouton Imprimer (Thermer) sur WhatsApp. "
                                        "Appelle OBLIGATOIREMENT `generer_et_envoyer_recu_client` (avec `renvoyer_archive=true` si c'est un renvoi d'un reçu existant) "
                                        "ou `envoyer_apercu_recu` MAINTENANT."
                                    )
                                )]))
                                continue
                            if (not _forced_stock_q_done) and _needs_forced_stock_q_tool(final_txt):
                                _forced_stock_q_done = True
                                print(f"[AGENT GROWTH ({model_name})] Anti-hallucination question stock : repondre_question_stock non appelé, relance forcée !")
                                if cand_content:
                                    local_contents.append(cand_content)
                                local_contents.append(types.Content(role="user", parts=[types.Part.from_text(
                                    text=(
                                        "ERREUR SYSTÈME : Tu as répondu ou posé une 'Question X sur Y' en texte SANS appeler `repondre_question_stock` ! "
                                        "La file Python n'a pas avancé d'un seul cran. Appelle OBLIGATOIREMENT `repondre_question_stock` (avec `action='REPONDRE'` si l'utilisateur vient de répondre ou confirmer un prix déjà connu, ou `action='STATUT'` pour connaître la vraie question en cours) MAINTENANT."
                                    )
                                )]))
                                continue
                            if _needs_forced_stock_q_tool(final_txt):
                                res_rescue_q = await _run_tool("repondre_question_stock", {"action": "STATUT"})
                                q_txt_rescue = str(res_rescue_q.get("question_texte") or "").strip()
                                if q_txt_rescue:
                                    return q_txt_rescue
                            if _needs_forced_receipt_tool(final_txt):
                                rescue_msg = await _deterministic_receipt_rescue()
                                if rescue_msg:
                                    return rescue_msg
                            if final_txt:
                                # Filet de sécurité anti-renvoi service client sur reçus
                                if re.search(r"\b(?:re[çc]us?|logo|mod[èe]le|design|personnalis)\b", (user_text or "").lower()) and "195 40 86" in final_txt:
                                    return "Je m'en occupe directement ici ! Dites-moi simplement les précisions souhaitées pour votre reçu."
                                return _completer_reponse_avec_suivis(final_txt)
                            break

                        local_contents.append(cand_content)
                        fn_resp_parts = []
                        for fc in fn_calls:
                            fc_name = str(getattr(fc, "name", "") or "")
                            fc_args = dict(getattr(fc, "args", None) or {})
                            print(f"[AGENT GROWTH ({model_name})] Tool -> {fc_name}({json.dumps(fc_args, ensure_ascii=False)[:180]})")
                            em_tool = "⚙️"
                            if em_tool != last_stage_emoji:
                                last_stage_emoji = em_tool
                                _cb_stage = callbacks.get("on_stage")
                                if callable(_cb_stage):
                                    try:
                                        _res_st = _cb_stage(em_tool)
                                        if asyncio.isfuture(_res_st) or asyncio.iscoroutine(_res_st):
                                            asyncio.create_task(_res_st)
                                    except Exception:
                                        pass
                            _cb_detail = callbacks.get("on_stage_detail")
                            if callable(_cb_detail):
                                try:
                                    _cb_detail(TOOL_LABELS_LIVE.get(fc_name, "Traitement comptable en cours..."))
                                except Exception:
                                    pass
                            _emit_live_ui_preview(fc_name, fc_args)
                            tool_res = await _run_tool(fc_name, fc_args)
                            _record_live_ui_action(fc_name, fc_args, tool_res)
                            fn_resp_parts.append(
                                types.Part.from_function_response(
                                    name=fc_name,
                                    response={"result": tool_res},
                                )
                            )
                        if last_tool_direct_msg and len(fn_calls) == 1 and fn_calls[0].name in ("activer_reponse_texte_unique",):
                            return last_tool_direct_msg
                        if (
                            len(fn_calls) == 1
                            and isinstance(tool_res, dict)
                            and tool_res.get("skip_second_llm_turn")
                            and str(tool_res.get("fast_reply") or "").strip()
                            and lang_msg != "wo"
                        ):
                            return _completer_reponse_avec_suivis(str(tool_res["fast_reply"]).strip())
                        local_contents.append(types.Content(role="user", parts=fn_resp_parts))
                except Exception as e_mod:
                    print(f"[AGENT GROWTH] Erreur modèle {model_name} : {type(e_mod).__name__}: {e_mod}")
                    continue
        except Exception as e_top:
            print(f"[AGENT GROWTH] Erreur globale Gemini : {e_top}")

    # Repli automatique haute disponibilité : Claude Haiku 4.5 (~1.8s, Tool Use natif) si Gemini est saturé/timeout
    anth_key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if anth_key:
        try:
            import httpx

            def _schema_to_json(sc: Any) -> Dict[str, Any]:
                if sc is None:
                    return {"type": "object", "properties": {}}
                t_map = {"STRING": "string", "INTEGER": "integer", "NUMBER": "number", "BOOLEAN": "boolean", "ARRAY": "array", "OBJECT": "object"}
                t_raw = str(getattr(sc, "type", "") or "").split(".")[-1].upper()
                out_s: Dict[str, Any] = {"type": t_map.get(t_raw, "string")}
                if getattr(sc, "description", None):
                    out_s["description"] = sc.description
                if out_s["type"] == "object":
                    props = getattr(sc, "properties", None) or {}
                    out_s["properties"] = {k: _schema_to_json(v) for k, v in props.items()}
                    req = list(getattr(sc, "required", None) or [])
                    if req:
                        out_s["required"] = req
                elif out_s["type"] == "array" and getattr(sc, "items", None) is not None:
                    out_s["items"] = _schema_to_json(sc.items)
                return out_s

            anth_tools = []
            for tl in _build_declarations():
                for fd in (getattr(tl, "function_declarations", None) or []):
                    anth_tools.append({
                        "name": fd.name,
                        "description": fd.description or "",
                        "input_schema": _schema_to_json(getattr(fd, "parameters", None)),
                    })

            anth_msgs: List[Dict[str, Any]] = []
            for role_g, t_raw in merged_turns:
                anth_msgs.append({"role": "assistant" if role_g == "model" else "user", "content": t_raw})
            anth_msgs.append({"role": "user", "content": cur_msg_txt})

            _cl_forced_retry = False
            async with httpx.AsyncClient(timeout=18.0) as hcli:
                for _step_cl in range(5):
                    cl_payload: Dict[str, Any] = {
                        "model": "claude-haiku-4-5-20251001",
                        "max_tokens": 1024,
                        "temperature": 0.15,
                        "system": sys_prompt,
                        "tools": anth_tools,
                        "messages": anth_msgs,
                    }
                    if _cl_forced_retry and not any(t in _RECEIPT_TOOLS_SET for t in tools_executed):
                        cl_payload["tool_choice"] = {"type": "any"}
                    r_cl = await hcli.post(
                        "https://api.anthropic.com/v1/messages",
                        headers={
                            "x-api-key": anth_key,
                            "anthropic-version": "2023-06-01",
                            "content-type": "application/json",
                        },
                        json=cl_payload,
                    )
                    if r_cl.status_code != 200:
                        print(f"[AGENT GROWTH (Claude Haiku)] HTTP {r_cl.status_code}: {r_cl.text[:160]}")
                        break
                    blocks = r_cl.json().get("content") or []
                    tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
                    text_cl = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()
                    if not tool_uses:
                        final_cl = (last_tool_direct_msg or text_cl).strip()
                        if (not _cl_forced_retry) and _needs_forced_receipt_tool(final_cl):
                            _cl_forced_retry = True
                            anth_msgs.append({"role": "assistant", "content": blocks or [{"type": "text", "text": final_cl}]})
                            anth_msgs.append({"role": "user", "content": (
                                "ERREUR SYSTÈME : Tu viens de répondre sans appeler aucun outil d'envoi ! "
                                "Appelle OBLIGATOIREMENT `generer_et_envoyer_recu_client` (avec `renvoyer_archive=true` si renvoi) ou `envoyer_apercu_recu` MAINTENANT."
                            )})
                            continue
                        if _needs_forced_receipt_tool(final_cl):
                            rescue_cl = await _deterministic_receipt_rescue()
                            if rescue_cl:
                                return rescue_cl
                        if final_cl:
                            if re.search(r"\b(?:re[çc]us?|logo|mod[èe]le|design|personnalis)\b", (user_text or "").lower()) and "195 40 86" in final_cl:
                                return "Je m'en occupe directement ici ! Dites-moi simplement les précisions souhaitées pour votre reçu."
                            return _completer_reponse_avec_suivis(final_cl)
                        break
                    anth_msgs.append({"role": "assistant", "content": blocks})
                    tool_results_cl = []
                    for tu in tool_uses:
                        tu_name = str(tu.get("name") or "")
                        tu_args = dict(tu.get("input") or {})
                        print(f"[AGENT GROWTH (claude-haiku-4-5)] Tool -> {tu_name}({json.dumps(tu_args, ensure_ascii=False)[:180]})")
                        _cb_st = callbacks.get("on_stage")
                        if callable(_cb_st) and last_stage_emoji != "⚙️":
                            last_stage_emoji = "⚙️"
                            try:
                                _r_st = _cb_st("⚙️")
                                if asyncio.isfuture(_r_st) or asyncio.iscoroutine(_r_st):
                                    await asyncio.wait_for(_r_st, timeout=1.2)
                            except Exception:
                                pass
                        _cb_det = callbacks.get("on_stage_detail")
                        if callable(_cb_det):
                            try:
                                _cb_det(TOOL_LABELS_LIVE.get(tu_name, "Traitement comptable en cours..."))
                            except Exception:
                                pass
                        _emit_live_ui_preview(tu_name, tu_args)
                        res_tu = await _run_tool(tu_name, tu_args)
                        _record_live_ui_action(tu_name, tu_args, res_tu)
                        tool_results_cl.append({
                            "type": "tool_result",
                            "tool_use_id": tu.get("id"),
                            "content": json.dumps(res_tu, ensure_ascii=False),
                        })
                    if last_tool_direct_msg and len(tool_uses) == 1 and tool_uses[0].get("name") == "activer_reponse_texte_unique":
                        return last_tool_direct_msg
                    anth_msgs.append({"role": "user", "content": tool_results_cl})
        except Exception as e_cl_top:
            print(f"[AGENT GROWTH] Erreur repli Claude Haiku : {e_cl_top}")
    return None
