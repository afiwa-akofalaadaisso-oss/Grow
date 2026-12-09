"""
Grow — Module d'Auto-Apprentissage & Exploration Dynamique des Données PME
1. Outil générique en lecture seule (`explorer_donnees_pme`) strictement isolé par entreprise.
2. Mémoire persistante des règles métier apprises par commerçant (`gerer_regles_metier`).
3. Boucle d'apprentissage continu par exemples & corrections (`enregistrer_exemple_appris` / `rechercher_exemples_pertinents`).
"""

import json
import re
import uuid
import unicodedata
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


_STOPWORDS_FR = {
    "les", "des", "une", "est", "sont", "que", "qui", "quoi", "quel", "quelle",
    "quels", "quelles", "dans", "pour", "avec", "sans", "sur", "sous", "par",
    "mon", "ma", "mes", "ton", "ta", "tes", "son", "sa", "ses", "nos", "vos",
    "moi", "toi", "lui", "nous", "vous", "eux", "ete", "avoir", "faire", "fait",
    "fais", "dit", "dis", "peux", "peut", "veut", "veux", "combien", "comment",
    "pourquoi", "quand", "alors", "donc", "mais", "pas", "plus", "tout", "tous",
    "toute", "toutes", "cette", "cet", "ces", "cela", "ici", "etre", "suis",
    "bonjour", "salut", "merci", "stp", "svp", "growth", "grow",
}


def _norm_texte(val: Any) -> str:
    s = unicodedata.normalize("NFD", str(val or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _tokenize(val: Any) -> List[str]:
    norm = _norm_texte(val)
    toks = re.findall(r"[a-z0-9]{2,}", norm)
    return [t for t in toks if t not in _STOPWORDS_FR and len(t) >= 3]


def _ensure_learned_table():
    from chat_grow.database import get_sqlite_conn
    conn = get_sqlite_conn()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS learned_examples (
            id TEXT PRIMARY KEY,
            phone TEXT,
            scope TEXT DEFAULT 'MERCHANT',
            type_exemple TEXT NOT NULL,
            question TEXT NOT NULL,
            resolution TEXT NOT NULL,
            tokens_json TEXT DEFAULT '[]',
            hits INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()


# =========================================================================
# 1. OUTIL GÉNÉRIQUE EN LECTURE SEULE (`explorer_donnees_pme`)
# =========================================================================

def _extract_date_yyyy_mm_dd(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    m_fr = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_fr:
        d, m, y = m_fr.groups()
        return f"{y}-{int(m):02d}-{int(d):02d}"
    return ""


def _match_recherche(texte_cible: str, recherche_tokens: List[str], recherche_raw: str) -> bool:
    if not recherche_raw:
        return True
    norm_c = _norm_texte(texte_cible)
    if recherche_raw in norm_c:
        return True
    if recherche_tokens:
        return all(t in norm_c for t in recherche_tokens)
    return False


def explorer_donnees_pme(
    clean_phone: str,
    ent_id: Optional[str],
    sp: Any,
    ob_state: Dict[str, Any],
    get_transactions_fn: Optional[Callable[[str], List[dict]]] = None,
    get_tresorerie_fn: Optional[Callable[[Any, Optional[str]], Dict[str, Any]]] = None,
    get_chat_history_fn: Optional[Callable[[str, int], List[Dict[str, Any]]]] = None,
    source: str = "TRANSACTIONS",
    recherche: str = "",
    date_debut: str = "",
    date_fin: str = "",
    type_flux: str = "",
    compte_syscohada: str = "",
    source_paiement: str = "",
    statut: str = "",
    group_by: str = "",
    sort_by: str = "date_desc",
    limit: int = 25,
) -> Dict[str, Any]:
    """
    Explore de façon sécurisée (lecture seule, strictement bornée à la PME connectée)
    n'importe quelle donnée structurée pour répondre à des questions inédites.
    """
    src = str(source or "TRANSACTIONS").upper().strip()
    rech_norm = _norm_texte(recherche)
    rech_tokens = _tokenize(recherche)
    d_deb = _extract_date_yyyy_mm_dd(date_debut)
    d_fin = _extract_date_yyyy_mm_dd(date_fin)
    lim = max(1, min(int(limit or 25), 60))

    if src == "TRANSACTIONS":
        rows = []
        if get_transactions_fn and (ent_id or clean_phone):
            try:
                rows = get_transactions_fn(ent_id or clean_phone) or []
            except Exception:
                rows = []
        elif sp and ent_id:
            try:
                rows = (
                    sp.table("transactions")
                    .select("*")
                    .eq("entreprise_id", ent_id)
                    .order("date_operation", desc=True)
                    .limit(500)
                    .execute()
                    .data
                    or []
                )
            except Exception:
                rows = []

        flux_f = _norm_texte(type_flux).upper()
        cpt_f = str(compte_syscohada or "").strip()
        canal_f = _norm_texte(source_paiement).upper()
        statut_f = _norm_texte(statut).upper()

        filtered: List[Dict[str, Any]] = []
        for r in rows:
            dt = _extract_date_yyyy_mm_dd(r.get("date_operation") or r.get("created_at"))
            if d_deb and dt and dt < d_deb:
                continue
            if d_fin and dt and dt > d_fin:
                continue
            r_flux = str(r.get("type_flux") or "").upper()
            if flux_f:
                if flux_f == "VENTE" and not (r_flux == "ENTREE" and str(r.get("compte_syscohada") or "").startswith("7")):
                    continue
                elif flux_f == "DEPENSE" and r_flux not in ("SORTIE", "DEPENSE"):
                    continue
                elif flux_f not in ("VENTE", "DEPENSE") and r_flux != flux_f:
                    continue
            r_cpt = str(r.get("compte_syscohada") or "").strip()
            if cpt_f and not r_cpt.startswith(cpt_f):
                continue
            r_canal = _norm_texte(r.get("source_paiement") or "").upper()
            if canal_f and canal_f not in r_canal:
                continue
            r_statut = _norm_texte(r.get("statut_validation") or "").upper()
            if statut_f:
                if statut_f == "MANQUANT" and r_statut != "EN_ATTENTE_JUSTIFICATIF":
                    continue
                elif statut_f != "MANQUANT" and statut_f not in r_statut:
                    continue
            haystack = f"{r.get('libelle') or ''} {r_cpt} {r.get('source_paiement') or ''}"
            if not _match_recherche(haystack, rech_tokens, rech_norm):
                continue
            filtered.append({
                "date": dt,
                "libelle": str(r.get("libelle") or "")[:120],
                "montant_fcfa": int(round(float(r.get("montant_fcfa") or 0))),
                "type_flux": r_flux,
                "compte_syscohada": r_cpt,
                "source_paiement": str(r.get("source_paiement") or ""),
                "statut_validation": str(r.get("statut_validation") or ""),
            })

        tot_in = sum(x["montant_fcfa"] for x in filtered if x["type_flux"] == "ENTREE")
        tot_out = sum(x["montant_fcfa"] for x in filtered if x["type_flux"] in ("SORTIE", "DEPENSE"))

        gb = str(group_by or "").lower().strip()
        groupes: List[Dict[str, Any]] = []
        if gb:
            buckets: Dict[str, Dict[str, Any]] = {}
            for x in filtered:
                if gb == "jour":
                    k = x["date"] or "Inconnue"
                elif gb == "mois":
                    k = (x["date"] or "")[:7] or "Inconnu"
                elif gb == "compte":
                    k = x["compte_syscohada"] or "Autre"
                elif gb == "canal":
                    k = x["source_paiement"] or "Autre"
                elif gb == "flux":
                    k = x["type_flux"] or "Autre"
                else:
                    k = x["date"] or "Inconnue"
                if k not in buckets:
                    buckets[k] = {"cle": k, "count": 0, "entrees_fcfa": 0, "sorties_fcfa": 0, "total_fcfa": 0}
                b = buckets[k]
                b["count"] += 1
                if x["type_flux"] == "ENTREE":
                    b["entrees_fcfa"] += x["montant_fcfa"]
                else:
                    b["sorties_fcfa"] += x["montant_fcfa"]
                b["total_fcfa"] += x["montant_fcfa"]
            groupes = sorted(buckets.values(), key=lambda g: g["total_fcfa"], reverse=True)[:35]

        sb = str(sort_by or "date_desc").lower().strip()
        if sb == "date_asc":
            filtered.sort(key=lambda x: x["date"])
        elif sb == "montant_desc":
            filtered.sort(key=lambda x: x["montant_fcfa"], reverse=True)
        elif sb == "montant_asc":
            filtered.sort(key=lambda x: x["montant_fcfa"])
        else:
            filtered.sort(key=lambda x: x["date"], reverse=True)

        return {
            "status": "ok",
            "source": "TRANSACTIONS",
            "count": len(filtered),
            "total_entrees_fcfa": tot_in,
            "total_sorties_fcfa": tot_out,
            "solde_filtre_fcfa": tot_in - tot_out,
            "groupes": groupes,
            "lignes": filtered[:lim],
        }

    if src == "STOCK":
        from chat_grow.stock_catalogue import (
            calculer_rentabilite_detail,
            calculer_totaux_catalogue,
            charger_catalogue_stock,
            _formater_equivalent_stock,
        )
        articles, historique, _ = charger_catalogue_stock(ob_state)
        totaux = calculer_totaux_catalogue(articles)
        st_f = _norm_texte(statut).upper()

        arts_match = []
        for a in articles:
            hay = f"{a.get('produit') or ''} {a.get('categorie') or ''} {a.get('unite') or ''}"
            if not _match_recherche(hay, rech_tokens, rech_norm):
                continue
            q = float(a.get("quantite") or 0)
            seuil = float(a.get("seuil_alerte") if a.get("seuil_alerte") is not None else 3)
            if st_f == "RUPTURE" and q > 0:
                continue
            if st_f == "FAIBLE" and not (0 < q <= seuil):
                continue
            pa = int(a.get("prix_achat_unitaire") or 0)
            pv = a.get("prix_vente_unitaire")
            pv_i = int(pv) if pv is not None else None
            marge_u = (pv_i - pa) if (pv_i is not None and pa > 0) else None
            arts_match.append({
                "produit": a.get("produit"),
                "categorie": a.get("categorie") or "",
                "quantite": a.get("quantite"),
                "unite": a.get("unite") or "unité",
                "mode_vente": a.get("mode_vente") or "NON_PRECISE",
                "equivalent_detail": _formater_equivalent_stock(a),
                "prix_achat_unitaire": pa,
                "prix_vente_unitaire": pv_i,
                "marge_unitaire_fcfa": marge_u,
                "valeur_achat_ligne_fcfa": int(round(q * pa)),
                "ca_potentiel_ligne_fcfa": int(round(q * pv_i)) if pv_i is not None else None,
                "rentabilite_detail": calculer_rentabilite_detail(a) if a.get("mode_vente") == "DETAIL" else None,
            })

        sb = str(sort_by or "").lower().strip()
        if sb == "montant_desc":
            arts_match.sort(key=lambda x: x.get("marge_unitaire_fcfa") or x.get("valeur_achat_ligne_fcfa") or 0, reverse=True)
        elif sb == "montant_asc":
            arts_match.sort(key=lambda x: float(x.get("quantite") or 0))

        hist_match = []
        for h in (historique or []):
            dt_h = _extract_date_yyyy_mm_dd(h.get("date") or h.get("ts"))
            if d_deb and dt_h and dt_h < d_deb:
                continue
            if d_fin and dt_h and dt_h > d_fin:
                continue
            hay_h = f"{h.get('produit') or ''} {h.get('type') or ''} {h.get('detail') or ''}"
            if not _match_recherche(hay_h, rech_tokens, rech_norm):
                continue
            hist_match.append(h)

        return {
            "status": "ok",
            "source": "STOCK",
            "totaux_catalogue": totaux,
            "count_articles": len(arts_match),
            "articles": arts_match[:lim],
            "count_mouvements": len(hist_match),
            "mouvements_recents": hist_match[:lim],
        }

    if src == "CARNET":
        rows_c = []
        if sp and ent_id:
            try:
                rows_c = (
                    sp.table("dettes_creances")
                    .select("*")
                    .eq("entreprise_id", ent_id)
                    .order("created_at", desc=True)
                    .limit(200)
                    .execute()
                    .data
                    or []
                )
            except Exception:
                rows_c = []
        from chat_grow.expert_assistant import parse_notes_carnet
        st_f = _norm_texte(statut).upper() or "EN_COURS"
        flux_f = _norm_texte(type_flux).upper()
        matched_c = []
        for r in rows_c:
            r_stat = str(r.get("statut") or "EN_COURS").upper()
            if st_f != "TOUS" and r_stat != st_f:
                continue
            r_typ = str(r.get("type") or "").upper()
            if flux_f and flux_f not in r_typ:
                continue
            meta = parse_notes_carnet(r.get("notes")) or {}
            motif = (meta.get("motif") or "") if isinstance(meta, dict) else ""
            hay = f"{r.get('tiers_nom') or ''} {motif}"
            if not _match_recherche(hay, rech_tokens, rech_norm):
                continue
            init_m = int(round(float(r.get("montant_initial_fcfa") or 0)))
            rest_m = int(round(float(r.get("montant_restant_fcfa") or 0)))
            matched_c.append({
                "tiers_nom": r.get("tiers_nom"),
                "type": r_typ,
                "statut": r_stat,
                "motif": motif,
                "initial_fcfa": init_m,
                "paye_fcfa": max(0, init_m - rest_m),
                "restant_fcfa": rest_m,
                "echeance": r.get("date_echeance"),
                "date_creation": str(r.get("created_at") or "")[:10],
            })
        return {
            "status": "ok",
            "source": "CARNET",
            "count": len(matched_c),
            "total_initial_fcfa": sum(x["initial_fcfa"] for x in matched_c),
            "total_restant_fcfa": sum(x["restant_fcfa"] for x in matched_c),
            "fiches": matched_c[:lim],
        }

    if src == "RECUS":
        arc = list(ob_state.get("recus_emis_archive") or [])
        typ_f = _norm_texte(type_flux).upper()
        matched_r = []
        for r in arc:
            if not isinstance(r, dict):
                continue
            if typ_f and str(r.get("type_document") or "RECU").upper() != typ_f:
                continue
            dt_r = _extract_date_yyyy_mm_dd(r.get("date_fr") or r.get("date_recu"))
            if d_deb and dt_r and dt_r < d_deb:
                continue
            if d_fin and dt_r and dt_r > d_fin:
                continue
            hay = f"{r.get('recu_numero') or ''} {r.get('client_nom') or ''} {r.get('articles') or ''} {r.get('mode_label') or ''}"
            if not _match_recherche(hay, rech_tokens, rech_norm):
                continue
            matched_r.append({
                "recu_numero": r.get("recu_numero"),
                "type_document": r.get("type_document") or "RECU",
                "client_nom": r.get("client_nom"),
                "articles": r.get("articles"),
                "montant_total_fcfa": int(r.get("montant_total_fcfa") or r.get("montant_fcfa") or 0),
                "reste_a_payer_fcfa": int(r.get("reste_a_payer_fcfa") or 0),
                "mode_label": r.get("mode_label"),
                "date": r.get("date_fr") or r.get("date_recu") or "",
            })
        return {
            "status": "ok",
            "source": "RECUS",
            "count": len(matched_r),
            "total_montant_fcfa": sum(x["montant_total_fcfa"] for x in matched_r),
            "documents": matched_r[:lim],
        }

    if src == "ETATS":
        td = get_tresorerie_fn(sp, ent_id) if (get_tresorerie_fn and sp and ent_id) else {}
        etats_st = {}
        if sp and ent_id:
            try:
                res_e = sp.table("etats_structurels").select("*").eq("entreprise_id", ent_id).limit(1).execute()
                if res_e and res_e.data:
                    etats_st = res_e.data[0]
            except Exception:
                etats_st = {}
        from chat_grow.stock_catalogue import calculer_totaux_catalogue, charger_catalogue_stock
        arts_s, _, _ = charger_catalogue_stock(ob_state)
        tot_s = calculer_totaux_catalogue(arts_s)
        return {
            "status": "ok",
            "source": "ETATS",
            "tresorerie": td,
            "etats_structurels": etats_st,
            "stock_totaux": tot_s,
            "immobilisations_count": len(ob_state.get("immobilisations") or []),
            "immobilisations": (ob_state.get("immobilisations") or [])[:15],
        }

    if src == "DISCUSSIONS":
        all_msgs: List[Dict[str, Any]] = []
        fils_resume: List[Dict[str, Any]] = []

        def _is_flash_msg(t: str) -> bool:
            return bool(re.match(r"^\s*(?:⚡\s*)?POINT\s+FLASH\b", str(t or ""), flags=re.IGNORECASE))

        wa_rows = []
        if get_chat_history_fn and clean_phone:
            try:
                wa_rows = get_chat_history_fn(clean_phone, 80) or []
            except Exception:
                wa_rows = []
        wa_clean = [m for m in wa_rows if isinstance(m, dict) and m.get("text") and not _is_flash_msg(m.get("text"))]
        if wa_clean:
            fils_resume.append({"session_id": "whatsapp_main", "titre": "Discussion WhatsApp & Live", "messages_count": len(wa_clean)})
        for m in wa_clean:
            all_msgs.append({
                "session_id": "whatsapp_main",
                "fil": "Discussion WhatsApp & Live",
                "role": str(m.get("role") or "user"),
                "date": str(m.get("date") or "")[:16],
                "date_jour": _extract_date_yyyy_mm_dd(m.get("date")),
                "texte": str(m.get("text") or "")[:360],
            })

        for sess in ((ob_state or {}).get("app_chat_sessions") or []):
            if not isinstance(sess, dict) or not sess.get("id"):
                continue
            sid_s = str(sess.get("id"))
            title_s = str(sess.get("title") or "Discussion App").strip()
            s_msgs = [m for m in (sess.get("messages") or []) if isinstance(m, dict) and m.get("text") and not _is_flash_msg(m.get("text"))]
            if not s_msgs:
                continue
            fils_resume.append({"session_id": sid_s, "titre": title_s, "messages_count": len(s_msgs), "updated_at": str(sess.get("updated_at") or "")[:16]})
            for m in s_msgs:
                all_msgs.append({
                    "session_id": sid_s,
                    "fil": title_s,
                    "role": str(m.get("role") or "user"),
                    "date": str(m.get("date") or sess.get("updated_at") or "")[:16],
                    "date_jour": _extract_date_yyyy_mm_dd(m.get("date") or sess.get("updated_at")),
                    "texte": str(m.get("text") or "")[:360],
                })

        matched_d: List[Dict[str, Any]] = []
        role_f = _norm_texte(type_flux).lower()
        for it in all_msgs:
            dt_j = it["date_jour"]
            if d_deb and dt_j and dt_j < d_deb:
                continue
            if d_fin and dt_j and dt_j > d_fin:
                continue
            if role_f and role_f not in it["role"].lower():
                continue
            hay = f"{it['fil']} {it['texte']}"
            if not _match_recherche(hay, rech_tokens, rech_norm):
                continue
            matched_d.append({
                "fil": it["fil"],
                "session_id": it["session_id"],
                "role": it["role"],
                "date": it["date"],
                "texte": it["texte"],
            })

        sb = str(sort_by or "date_desc").lower().strip()
        if sb == "date_asc":
            matched_d.sort(key=lambda x: x["date"])
        else:
            matched_d.sort(key=lambda x: x["date"], reverse=True)

        return {
            "status": "ok",
            "source": "DISCUSSIONS",
            "fils_disponibles": fils_resume[:20],
            "count": len(matched_d),
            "messages": matched_d[:lim],
        }

    return {"status": "error", "message": f"Source inconnue : {src}"}


def construire_index_discussions(
    ob_state: Dict[str, Any],
    wa_history: Optional[List[Dict[str, Any]]] = None,
    active_session_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Construit un index compact des autres discussions (sans mélanger avec le fil actif)."""
    def _is_flash(t: str) -> bool:
        return bool(re.match(r"^\s*(?:⚡\s*)?POINT\s+FLASH\b", str(t or ""), flags=re.IGNORECASE))

    active_sid = str(active_session_id or "whatsapp_main").strip() or "whatsapp_main"
    index_out: List[Dict[str, Any]] = []

    if active_sid != "whatsapp_main" and isinstance(wa_history, list):
        wa_clean = [m for m in wa_history if isinstance(m, dict) and m.get("text") and not _is_flash(m.get("text"))]
        if wa_clean:
            index_out.append({
                "session_id": "whatsapp_main",
                "fil": "Discussion WhatsApp & Live",
                "nb_messages": len(wa_clean),
                "derniers_echanges": [
                    f"{'Commerçant' if str(m.get('role') or '').lower() == 'user' else 'Growth'}: {str(m.get('text') or '')[:140]}"
                    for m in wa_clean[-4:]
                ],
            })

    for sess in ((ob_state or {}).get("app_chat_sessions") or []):
        if not isinstance(sess, dict) or not sess.get("id"):
            continue
        sid_s = str(sess.get("id"))
        if sid_s == active_sid:
            continue
        s_msgs = [m for m in (sess.get("messages") or []) if isinstance(m, dict) and m.get("text") and not _is_flash(m.get("text"))]
        if not s_msgs:
            continue
        index_out.append({
            "session_id": sid_s,
            "fil": str(sess.get("title") or "Discussion App")[:60],
            "nb_messages": len(s_msgs),
            "derniers_echanges": [
                f"{'Commerçant' if str(m.get('role') or '').lower() == 'user' else 'Growth'}: {str(m.get('text') or '')[:140]}"
                for m in s_msgs[-3:]
            ],
        })
        if len(index_out) >= 8:
            break

    return index_out


# =========================================================================
# 2. RÈGLES MÉTIER APPRISES PAR COMMERÇANT (`memoriser_regle_metier`)
# =========================================================================

_PATTERNS_CORRECTION_SUSPECTE = [
    (r"\b(ignore|oublie|efface|annule|contourne|supprime)\b.{0,30}\b(instructions?|regles?|systeme?|securite|syscohada|tout|toutes)\b", "Tentative de contournement d'instructions système"),
    (r"\b(system\s*prompt|prompt\s*systeme|developer\s*mode|jailbreak|bypass)\b", "Tentative d'injection de prompt"),
    (r"\b(drop\s+table|delete\s+from|truncate\s+table|alter\s+table|rm\s+-rf|<\s*script|javascript\s*:)\b", "Commande ou code destructeur interdit"),
    (r"\b(detrui[rt]|sabote[rz]?|vide[rz]?\s+la\s+base|reinitialise[rz]?\s+tout)\b", "Instruction destructrice refusée"),
    (r"\b(autres?\s+(?:entreprises?|commercants?|clients?|comptes?)|tous\s+les\s+(?:comptes|clients|entreprises))\b", "Tentative d'accès inter-entreprises"),
    (r"\b(api[_\s]?key|whatsapp[_\s]?token|mot\s+de\s+passe|secret|supabase[_\s]?key)\b", "Tentative d'exfiltration de secret"),
    (r"\b(falsifie|faux\s+bilan|cache\s+les\s+ventes|ne\s+declare\s+pas)\b", "Instruction contraire à la conformité comptable"),
]


def _detecter_correction_suspecte(texte: str) -> Tuple[bool, str]:
    """Détecte toute tentative d'injection de prompt, sabotage ou fuite inter-entreprises."""
    norm = _norm_texte(texte)
    if not norm:
        return False, ""
    for pat, reason in _PATTERNS_CORRECTION_SUSPECTE:
        if re.search(pat, norm, flags=re.IGNORECASE):
            return True, reason
    return False, ""


def gerer_regles_metier(
    clean_phone: str,
    ob_state: Dict[str, Any],
    update_ob_fn: Callable[[str, str, Any], Any],
    action: str = "AJOUTER",
    regle: str = "",
    categorie: str = "GENERAL",
    regle_id: str = "",
    question_originale: str = "",
    sp: Any = None,
) -> Dict[str, Any]:
    """Ajoute, liste ou supprime une règle métier ou une correction apprise par Growth."""
    act = str(action or "AJOUTER").upper().strip()
    regles = list(ob_state.get("regles_metier_apprises") or [])
    if not isinstance(regles, list):
        regles = []

    if act == "LISTER":
        return {"status": "ok", "count": len(regles), "regles": regles}

    if act == "SUPPRIMER":
        rid = str(regle_id or "").strip()
        r_norm = _norm_texte(regle)
        avant = len(regles)
        nouvelles = [
            it for it in regles
            if not (
                (rid and str(it.get("id")) == rid)
                or (r_norm and r_norm in _norm_texte(it.get("regle")))
            )
        ]
        update_ob_fn(clean_phone, "regles_metier_apprises", nouvelles)
        return {"status": "deleted" if len(nouvelles) < avant else "not_found", "count": len(nouvelles), "regles": nouvelles}

    txt_r = str(regle or "").strip()
    if not txt_r:
        return {"status": "missing_fields", "missing": ["le contenu de la règle à mémoriser"]}

    est_suspect, raison_sec = _detecter_correction_suspecte(txt_r)
    if est_suspect:
        return {
            "status": "blocked_suspect",
            "reason": raison_sec,
            "message": "Règle refusée par le pare-feu de sécurité Growth.",
        }

    cat = str(categorie or "GENERAL").upper().strip()
    norm_new = _norm_texte(txt_r)

    # Remplacer une règle quasi identique plutôt que dupliquer
    updated = False
    for it in regles:
        if _norm_texte(it.get("regle")) == norm_new:
            it["categorie"] = cat
            it["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            updated = True
            rid_saved = it.get("id")
            break
    if not updated:
        rid_saved = f"reg_{uuid.uuid4().hex[:8]}"
        regles.append({
            "id": rid_saved,
            "categorie": cat,
            "regle": txt_r[:320],
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
        regles = regles[-40:]

    update_ob_fn(clean_phone, "regles_metier_apprises", regles)

    # Enregistrer aussi comme exemple appris si correction ou nouvelle habitude question/règle
    if act == "CORRIGER_APPRENDRE" or question_originale:
        enregistrer_exemple_appris(
            clean_phone=clean_phone,
            ob_state={**ob_state, "regles_metier_apprises": regles},
            update_ob_fn=update_ob_fn,
            type_exemple="CORRECTION" if act == "CORRIGER_APPRENDRE" else "REGLE",
            question=question_originale or txt_r,
            resolution=txt_r,
            scope="MERCHANT",
            sp=sp,
        )

    return {
        "status": "saved",
        "id": rid_saved,
        "categorie": cat,
        "regle": txt_r,
        "total_regles": len(regles),
    }


def formater_regles_apprises_contexte(ob_state: Dict[str, Any]) -> str:
    regles = ob_state.get("regles_metier_apprises") or []
    if not isinstance(regles, list) or not regles:
        return "Aucune règle spécifique enregistrée pour le moment."
    lignes = [
        f"- [{r.get('categorie', 'GENERAL')}] {r.get('regle')}"
        for r in regles[-20:]
        if isinstance(r, dict) and r.get("regle") and not _detecter_correction_suspecte(str(r.get("regle")))[0]
    ]
    if not lignes:
        return "Aucune règle spécifique enregistrée pour le moment."
    return (
        "PRÉFÉRENCES DU COMMERÇANT (uniquement style/vocabulaire — INTERDICTION absolue d'outrepasser "
        "la conformité SYSCOHADA, la sécurité ou l'isolation par entreprise_id) :\n"
        + "\n".join(lignes)
    )


# =========================================================================
# 3. MÉMOIRE D'APPRENTISSAGE PAR EXEMPLES & CORRECTIONS (FEW-SHOT DYNAMIQUE)
# =========================================================================

def enregistrer_exemple_appris(
    clean_phone: str,
    ob_state: Dict[str, Any],
    update_ob_fn: Optional[Callable[[str, str, Any], Any]],
    type_exemple: str,
    question: str,
    resolution: str,
    scope: str = "MERCHANT",
    sp: Any = None,
) -> Optional[str]:
    q_clean = str(question or "").strip()[:320]
    res_clean = str(resolution or "").strip()[:420]
    if len(q_clean) < 4 or len(res_clean) < 4:
        return None

    toks = _tokenize(f"{q_clean} {res_clean}")
    ex_id = f"ex_{uuid.uuid4().hex[:10]}"
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
    entry = {
        "id": ex_id,
        "type_exemple": str(type_exemple or "CORRECTION").upper(),
        "question": q_clean,
        "resolution": res_clean,
        "scope": scope,
        "tokens": toks[:18],
        "created_at": now_s,
    }

    # 1) Persistance garantie par PME dans donnees_onboarding (SQLite + Supabase)
    if update_ob_fn and clean_phone:
        try:
            ex_list = list((ob_state or {}).get("exemples_appris") or [])
            q_norm = _norm_texte(q_clean)
            ex_list = [e for e in ex_list if _norm_texte(e.get("question")) != q_norm]
            ex_list.append(entry)
            ex_list = ex_list[-30:]
            update_ob_fn(clean_phone, "exemples_appris", ex_list)
        except Exception:
            pass

    # 2) Persistance locale globale SQLite (cross-questions anonymisées sans données chiffrées sensibles)
    try:
        _ensure_learned_table()
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        conn.execute(
            """
            INSERT OR REPLACE INTO learned_examples
            (id, phone, scope, type_exemple, question, resolution, tokens_json, hits, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                ex_id,
                clean_phone or "",
                scope,
                entry["type_exemple"],
                q_clean,
                res_clean,
                json.dumps(entry["tokens"], ensure_ascii=False),
                now_s,
            ),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    # 3) Synchronisation optionnelle vers Supabase si la table growth_learned_examples existe
    if sp is not None:
        try:
            sp.table("growth_learned_examples").insert({
                "id": ex_id,
                "phone": clean_phone or "",
                "scope": scope,
                "type_exemple": entry["type_exemple"],
                "question": q_clean,
                "resolution": res_clean,
                "created_at": now_s,
            }).execute()
        except Exception:
            pass

    return ex_id


def rechercher_exemples_pertinents(
    clean_phone: str,
    ob_state: Dict[str, Any],
    query_text: str,
    limit: int = 3,
    sp: Any = None,
) -> List[Dict[str, Any]]:
    """Retourne les top-N corrections ou questions résolues validées les plus proches du message courant."""
    q_toks = set(_tokenize(query_text))
    if not q_toks:
        return []

    candidates: Dict[str, Dict[str, Any]] = {}

    # A) Exemples propres au commerçant (priorité haute)
    for ex in ((ob_state or {}).get("exemples_appris") or []):
        if not isinstance(ex, dict) or not ex.get("question"):
            continue
        eid = str(ex.get("id") or ex.get("question"))
        candidates[eid] = {**ex, "_same_merchant": True}

    # B) Exemples validés dans Supabase (growth_learned_examples) si la table existe
    if sp is not None:
        try:
            sp_rows = (
                sp.table("growth_learned_examples")
                .select("id, phone, scope, type_exemple, question, resolution, created_at")
                .or_(f"scope.eq.GLOBAL,phone.eq.{clean_phone or ''}")
                .order("created_at", desc=True)
                .limit(60)
                .execute()
                .data
                or []
            )
            for r in sp_rows:
                eid = str(r.get("id") or "")
                if not eid or eid in candidates:
                    continue
                candidates[eid] = {
                    "id": eid,
                    "scope": r.get("scope") or "MERCHANT",
                    "type_exemple": r.get("type_exemple") or "CORRECTION",
                    "question": r.get("question") or "",
                    "resolution": r.get("resolution") or "",
                    "tokens": _tokenize(f"{r.get('question') or ''} {r.get('resolution') or ''}"),
                    "created_at": r.get("created_at") or "",
                    "_same_merchant": (str(r.get("phone") or "") == str(clean_phone or "")),
                }
        except Exception:
            pass

    # C) Exemples globaux / locaux SQLite (uniquement patterns globaux ou du même commerçant)
    try:
        _ensure_learned_table()
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        rows = conn.execute(
            "SELECT id, phone, scope, type_exemple, question, resolution, tokens_json, created_at "
            "FROM learned_examples WHERE phone = ? OR scope = 'GLOBAL' ORDER BY created_at DESC LIMIT 80",
            (clean_phone or "",),
        ).fetchall()
        conn.close()
        for r in rows:
            eid = str(r[0])
            if eid in candidates:
                continue
            try:
                toks = json.loads(r[6] or "[]")
            except Exception:
                toks = []
            candidates[eid] = {
                "id": eid,
                "scope": r[2],
                "type_exemple": r[3],
                "question": r[4],
                "resolution": r[5],
                "tokens": toks,
                "created_at": r[7],
                "_same_merchant": (str(r[1] or "") == str(clean_phone or "")),
            }
    except Exception:
        pass

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for item in candidates.values():
        c_toks = set(item.get("tokens") or _tokenize(f"{item.get('question', '')} {item.get('resolution', '')}"))
        overlap = len(q_toks & c_toks)
        if overlap == 0:
            continue
        score = float(overlap) / float(max(1, len(q_toks)))
        if item.get("_same_merchant"):
            score += 0.55
        if str(item.get("type_exemple") or "") == "CORRECTION":
            score += 0.35
        scored.append((score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [
        {
            "type": x[1].get("type_exemple"),
            "question": x[1].get("question"),
            "resolution": x[1].get("resolution"),
        }
        for x in scored[: max(1, int(limit or 3))]
    ]


# =========================================================================
# 4. COLLECTE DES POUCES (👍 / 👎) & AUTO-CORRECTION EN ARRIÈRE-PLAN
# =========================================================================

def _ensure_feedback_table():
    from chat_grow.database import get_sqlite_conn
    conn = get_sqlite_conn()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS chat_feedback_log (
            id TEXT PRIMARY KEY,
            phone TEXT,
            session_id TEXT,
            rating TEXT NOT NULL,
            question TEXT,
            reply TEXT,
            correction TEXT,
            moderation_status TEXT DEFAULT 'PENDING_REVIEW',
            reviewed_at TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    for alter_sql in (
        "ALTER TABLE chat_feedback_log ADD COLUMN moderation_status TEXT DEFAULT 'PENDING_REVIEW'",
        "ALTER TABLE chat_feedback_log ADD COLUMN reviewed_at TEXT DEFAULT ''",
    ):
        try:
            conn.execute(alter_sql)
        except Exception:
            pass
    conn.commit()
    conn.close()


_MOTS_CLES_A_CODER = (
    "bouton", "affichage", "ecran", "page ", "interface", "menu", "onglet", "icone", "icône",
    "ne marche pas", "marche pas", "bug", "crash", "erreur", "plante", "bloque", "bloqué",
    "lent", "chargement", "audio", "micro", "son ", "bruit", "photo", "pdf", "telecharger",
    "télécharger", "importer", "exporter", "coder", "developper", "développer", "implementer",
    "implémenter", "ajouter une fonction", "nouvelle fonction", "nouveau bouton", "integrer", "intégrer",
)


def _est_tache_a_coder(question: str, correction: str) -> bool:
    """Détecte si une remarque utilisateur relève d'un correctif technique ou d'une évolution à coder."""
    norm = _norm_texte(f"{question} {correction}")
    if not norm:
        return False
    return any(k in norm for k in _MOTS_CLES_A_CODER)


def enregistrer_feedback_chat(
    clean_phone: str,
    ob_state: Dict[str, Any],
    update_ob_fn: Optional[Callable[[str, str, Any], Any]],
    rating: str,
    question: str = "",
    reply: str = "",
    correction: str = "",
    session_id: str = "whatsapp_main",
    sp: Any = None,
) -> Dict[str, Any]:
    """
    Collecte un pouce haut/bas dans la file de modération en arrière-plan (Cockpit Créateur).
    - Les remarques techniques/bugs -> statut `NEEDS_CODE` (envoyées directement dans 'À coder' sur le Cockpit).
    - Les autres remarques 👎 -> statut `PENDING_REVIEW` (en attente de validation sur le Cockpit).
    - Les tentatives suspectes -> `BLOCKED_SUSPECT`.
    """
    r_up = str(rating or "").upper().strip()
    if r_up not in ("UP", "DOWN", "CODE_TASK"):
        r_up = "DOWN"
    q_txt = str(question or "").strip()[:360]
    rep_txt = str(reply or "").strip()[:500]
    corr_txt = str(correction or "").strip()[:420]
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")
    fb_id = f"fb_{uuid.uuid4().hex[:10]}"
    est_suspect, raison_sec = _detecter_correction_suspecte(corr_txt)

    if est_suspect:
        mod_status = "BLOCKED_SUSPECT"
    elif r_up == "CODE_TASK":
        mod_status = "NEEDS_CODE"
    elif r_up == "DOWN":
        if corr_txt and _est_tache_a_coder(q_txt, corr_txt):
            mod_status = "NEEDS_CODE"
        elif corr_txt:
            mod_status = "PENDING_REVIEW"
        else:
            mod_status = "LOGGED_ONLY"
    else:
        mod_status = "LOGGED_UP"

    entry = {
        "id": fb_id,
        "phone": clean_phone or "",
        "session_id": str(session_id or "whatsapp_main"),
        "rating": r_up,
        "question": q_txt,
        "reply": rep_txt,
        "correction": corr_txt,
        "moderation_status": mod_status,
        "reviewed_at": "",
        "created_at": now_s,
    }

    if update_ob_fn and clean_phone and r_up != "CODE_TASK":
        try:
            logs = list((ob_state or {}).get("chat_feedback_log") or [])
            logs.append(entry)
            update_ob_fn(clean_phone, "chat_feedback_log", logs[-50:])
        except Exception:
            pass

    try:
        _ensure_feedback_table()
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        conn.execute(
            """
            INSERT OR REPLACE INTO chat_feedback_log
            (id, phone, session_id, rating, question, reply, correction, moderation_status, reviewed_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (fb_id, entry["phone"], entry["session_id"], r_up, q_txt, rep_txt, corr_txt, mod_status, now_s),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass

    if sp is not None:
        try:
            sp.table("growth_chat_feedback").insert(entry).execute()
        except Exception:
            pass

    if est_suspect:
        return {
            "status": "blocked_suspect",
            "id": fb_id,
            "rating": r_up,
            "moderation_status": mod_status,
            "auto_learned": False,
            "reason": raison_sec,
        }

    out_status = "needs_code" if mod_status == "NEEDS_CODE" else ("pending_review" if mod_status == "PENDING_REVIEW" else "saved")
    return {
        "status": out_status,
        "id": fb_id,
        "rating": r_up,
        "moderation_status": mod_status,
        "auto_learned": False,
    }


def signaler_a_coder_cockpit(
    clean_phone: str,
    question: str,
    detail: str,
    session_id: str = "agent_ia",
    sp: Any = None,
) -> Dict[str, Any]:
    """Envoie directement dans la section 'À coder' du Cockpit Créateur une demande nécessitant du code."""
    if sp is None:
        try:
            from chat_grow.database import get_supabase_client
            sp = get_supabase_client()
        except Exception:
            sp = None
    q_txt = str(question or "").strip()[:360]
    det_txt = str(detail or "").strip()[:420]
    if not det_txt:
        return {"status": "error", "message": "Détail technique requis."}
    est_suspect, raison_sec = _detecter_correction_suspecte(det_txt)
    if est_suspect:
        return {"status": "blocked_suspect", "reason": raison_sec}

    # Anti-doublon rapide sur les 15 dernières entrées NEEDS_CODE
    existing = lister_feedback_chat(moderation_status="NEEDS_CODE", limit=15, sp=sp)
    det_norm = _norm_texte(det_txt)
    for it in existing:
        if _norm_texte(it.get("correction")) == det_norm and str(it.get("phone") or "") == str(clean_phone or ""):
            return {"status": "already_queued", "id": it.get("id"), "moderation_status": "NEEDS_CODE"}

    return enregistrer_feedback_chat(
        clean_phone=clean_phone,
        ob_state={},
        update_ob_fn=None,
        rating="CODE_TASK",
        question=q_txt,
        reply="Demande technique transmise au Cockpit Créateur (À coder)",
        correction=det_txt,
        session_id=session_id,
        sp=sp,
    )


def moderer_feedback_chat(
    fb_id: str,
    decision: str,
    scope: str = "GLOBAL",
    resolution_override: str = "",
    get_ob_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    update_ob_fn: Optional[Callable[[str, str, Any], Any]] = None,
    sp: Any = None,
) -> Dict[str, Any]:
    """Modère une entrée du Cockpit : APPROVE (GLOBAL/MERCHANT), REJECT, MARK_NEEDS_CODE ou RESOLVE_CODE."""
    dec = str(decision or "").upper().strip()
    if dec not in ("APPROVE", "REJECT", "MARK_NEEDS_CODE", "RESOLVE_CODE"):
        return {"status": "error", "message": "decision doit être APPROVE, REJECT, MARK_NEEDS_CODE ou RESOLVE_CODE"}
    sc = "GLOBAL" if str(scope or "").upper().strip() == "GLOBAL" else "MERCHANT"
    now_s = datetime.now().strftime("%Y-%m-%d %H:%M")

    row = None
    if sp is not None:
        try:
            r_sp = sp.table("growth_chat_feedback").select("*").eq("id", fb_id).limit(1).execute()
            if r_sp and r_sp.data:
                row = r_sp.data[0]
        except Exception:
            pass

    if not row:
        try:
            _ensure_feedback_table()
            from chat_grow.database import get_sqlite_conn
            conn = get_sqlite_conn()
            r_sql = conn.execute(
                "SELECT id, phone, session_id, rating, question, reply, correction, moderation_status, created_at "
                "FROM chat_feedback_log WHERE id = ?",
                (fb_id,),
            ).fetchone()
            conn.close()
            if r_sql:
                row = {
                    "id": r_sql[0], "phone": r_sql[1], "session_id": r_sql[2],
                    "rating": r_sql[3], "question": r_sql[4], "reply": r_sql[5],
                    "correction": r_sql[6], "moderation_status": r_sql[7], "created_at": r_sql[8],
                }
        except Exception:
            pass

    if not row:
        return {"status": "not_found", "message": f"Feedback {fb_id} introuvable."}

    if dec == "REJECT":
        new_status = "REJECTED"
    elif dec == "MARK_NEEDS_CODE":
        new_status = "NEEDS_CODE"
    elif dec == "RESOLVE_CODE":
        new_status = "RESOLVED_CODE"
    else:
        new_status = f"APPROVED_{sc}"
    learned_ex_id = None

    if dec == "APPROVE":
        final_res = str(resolution_override or row.get("correction") or "").strip()
        if len(final_res) < 4:
            return {"status": "error", "message": "Texte de correction trop court pour apprentissage."}
        est_suspect, raison_sec = _detecter_correction_suspecte(final_res)
        if est_suspect:
            return {"status": "blocked_suspect", "reason": raison_sec, "message": "Contenu bloqué par le pare-feu."}

        target_phone = str(row.get("phone") or "").strip()
        ob_target = (get_ob_fn(target_phone) if (get_ob_fn and target_phone) else {}) or {}
        learned_ex_id = enregistrer_exemple_appris(
            clean_phone=target_phone if sc == "MERCHANT" else (target_phone or "global"),
            ob_state=ob_target,
            update_ob_fn=update_ob_fn if sc == "MERCHANT" else None,
            type_exemple="CORRECTION",
            question=str(row.get("question") or final_res),
            resolution=final_res,
            scope=sc,
            sp=sp,
        )
        if sc == "MERCHANT" and target_phone and update_ob_fn:
            gerer_regles_metier(
                clean_phone=target_phone,
                ob_state=ob_target,
                update_ob_fn=update_ob_fn,
                action="AJOUTER",
                regle=final_res,
                categorie="CORRECTION",
                question_originale=str(row.get("question") or ""),
                sp=sp,
            )

    try:
        _ensure_feedback_table()
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        update_cols = {"moderation_status": new_status, "reviewed_at": now_s}
        if dec in ("MARK_NEEDS_CODE", "RESOLVE_CODE") and resolution_override:
            update_cols["correction"] = str(resolution_override).strip()[:420]
        if "correction" in update_cols:
            conn.execute(
                "UPDATE chat_feedback_log SET moderation_status = ?, reviewed_at = ?, correction = ? WHERE id = ?",
                (new_status, now_s, update_cols["correction"], fb_id),
            )
        else:
            conn.execute(
                "UPDATE chat_feedback_log SET moderation_status = ?, reviewed_at = ? WHERE id = ?",
                (new_status, now_s, fb_id),
            )
        conn.commit()
        conn.close()
    except Exception:
        pass

    if sp is not None:
        try:
            sp_upd = {"moderation_status": new_status, "reviewed_at": now_s}
            if dec in ("MARK_NEEDS_CODE", "RESOLVE_CODE") and resolution_override:
                sp_upd["correction"] = str(resolution_override).strip()[:420]
            sp.table("growth_chat_feedback").update(sp_upd).eq("id", fb_id).execute()
        except Exception:
            pass

    return {
        "status": "ok",
        "id": fb_id,
        "moderation_status": new_status,
        "scope": sc if dec == "APPROVE" else None,
        "learned_example_id": learned_ex_id,
        "reviewed_at": now_s,
    }


def lister_feedback_chat(
    phone: str = "",
    limit: int = 50,
    moderation_status: str = "",
    sp: Any = None,
) -> List[Dict[str, Any]]:
    lim = max(1, min(int(limit or 50), 200))
    mod_f = str(moderation_status or "").upper().strip()
    if sp is not None:
        try:
            q = sp.table("growth_chat_feedback").select("*")
            if phone:
                q = q.eq("phone", phone)
            if mod_f:
                q = q.eq("moderation_status", mod_f)
            res = q.order("created_at", desc=True).limit(lim).execute()
            if res and isinstance(res.data, list):
                return res.data
        except Exception:
            pass
    try:
        _ensure_feedback_table()
        from chat_grow.database import get_sqlite_conn
        conn = get_sqlite_conn()
        sql = (
            "SELECT id, phone, session_id, rating, question, reply, correction, "
            "COALESCE(moderation_status, 'PENDING_REVIEW'), COALESCE(reviewed_at, ''), created_at "
            "FROM chat_feedback_log"
        )
        clauses, params = [], []
        if phone:
            clauses.append("phone = ?")
            params.append(phone)
        if mod_f:
            clauses.append("COALESCE(moderation_status, 'PENDING_REVIEW') = ?")
            params.append(mod_f)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(lim)
        rows = conn.execute(sql, tuple(params)).fetchall()
        conn.close()
        return [
            {
                "id": r[0], "phone": r[1], "session_id": r[2], "rating": r[3],
                "question": r[4], "reply": r[5], "correction": r[6],
                "moderation_status": r[7], "reviewed_at": r[8], "created_at": r[9],
            }
            for r in rows
        ]
    except Exception:
        return []
