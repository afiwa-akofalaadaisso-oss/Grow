"""
Gestion centralisée du catalogue produits, des entrées/initialisations de stock,
de l'historique des mouvements, de la déduction automatique sur ventes et des KPIs.

Règles strictes métier :
1. L'IA ne devine JAMAIS un prix d'achat unitaire manquant (rejet/attente de précision).
2. L'IA n'invente JAMAIS un prix de vente : s'il n'est pas donné par le commerçant, il reste None.
3. Séparation explicite Inventaire Initial (`INITIAL`) vs Entrée / Réapprovisionnement (`ENTREE`).
4. Distinction claire du conditionnement (`carton`, `sac`, `bidon`, `unité`, etc.).
5. Détection des doublons avant fusion + conservation de l'historique complet des mouvements.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import unicodedata
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple


KEY_ARTICLES = "catalogue_stock_articles"
KEY_HISTORIQUE = "catalogue_stock_historique"
KEY_META = "catalogue_stock_meta"
KEY_STOCK_QUESTIONS = "pending_stock_questions"

UNITES_FRACTIONNABLES = {"carton", "sac", "bidon", "pack", "lot", "douzaine", "paquet", "boîte", "bouteille", "kg", "litre"}

UNITES_CONNU = {
    "u": "unité",
    "unite": "unité",
    "unites": "unité",
    "unité": "unité",
    "unités": "unité",
    "pcs": "pièce",
    "pc": "pièce",
    "piece": "pièce",
    "pieces": "pièce",
    "pièce": "pièce",
    "pièces": "pièce",
    "sac": "sac",
    "sacs": "sac",
    "carton": "carton",
    "cartons": "carton",
    "ctn": "carton",
    "bidon": "bidon",
    "bidons": "bidon",
    "bouteille": "bouteille",
    "bouteilles": "bouteille",
    "btl": "bouteille",
    "paquet": "paquet",
    "paquets": "paquet",
    "pkt": "paquet",
    "boite": "boîte",
    "boites": "boîte",
    "boîte": "boîte",
    "boîtes": "boîte",
    "kg": "kg",
    "kilo": "kg",
    "kilos": "kg",
    "g": "g",
    "gr": "g",
    "gramme": "g",
    "grammes": "g",
    "l": "litre",
    "litre": "litre",
    "litres": "litre",
    "ml": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "cl": "cl",
    "centilitre": "cl",
    "centilitres": "cl",
    "pot": "pot",
    "pots": "pot",
    "flacon": "flacon",
    "flacons": "flacon",
    "lot": "lot",
    "lots": "lot",
    "pack": "pack",
    "packs": "pack",
    "douzaine": "douzaine",
    "douzaines": "douzaine",
    "morceau": "pièce",
    "morceaux": "pièce",
    "verre": "verre",
    "verres": "verre",
}

UNITES_GROS = {"carton", "sac", "bidon", "pack", "lot", "douzaine"}
UNITES_DETAIL = {"unité", "pièce", "bouteille", "paquet", "boîte", "pot", "flacon", "g", "kg", "ml", "cl", "litre", "verre"}

STOPWORDS_VENTE = {
    "de", "du", "des", "la", "le", "les", "un", "une", "d", "l", "a", "au", "aux",
    "en", "et", "pour", "par", "sur", "avec", "sans", "dans", "vente", "vendu",
    "vendue", "vendus", "client", "wave", "orange", "money", "om", "especes",
    "espece", "cash", "caisse", "banque", "credit", "fcfa", "cfa", "fr", "franc",
    "francs", "f", "total", "prix", "unite", "unité",
}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _norm_texte(val: Any) -> str:
    raw = str(val or "").strip().lower()
    raw = unicodedata.normalize("NFKD", raw)
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    raw = re.sub(r"[^a-z0-9]+", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def _normaliser_attributs_metier(raw_attrs: Any, base_attrs: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Normalise les champs métier dynamiques propres à l'utilisateur (ex: Pointure, Couleur, Expiration, Métrage)."""
    out: Dict[str, str] = {}
    if isinstance(base_attrs, dict):
        for k, v in base_attrs.items():
            ks = str(k or "").strip()[:40]
            vs = str(v or "").strip()[:100]
            if ks and vs:
                out[ks] = vs
    src = raw_attrs
    if isinstance(src, str) and src.strip().startswith("{"):
        try:
            src = json.loads(src)
        except Exception:
            src = None
    if isinstance(src, dict):
        for k, v in src.items():
            ks = str(k or "").strip()[:40]
            if not ks:
                continue
            vs = str(v or "").strip()[:100]
            if vs:
                out[ks] = vs
            elif ks in out:
                del out[ks]
            if len(out) >= 12:
                break
    return out


KEY_MODELE_STOCK = "profil_stock_modele"


def normaliser_modele_stock(raw_mod: Any) -> Dict[str, Any]:
    """Normalise l'architecture de stock personnalisée d'un commerçant (son mode par défaut)."""
    m = raw_mod if isinstance(raw_mod, dict) else {}
    champs = []
    if isinstance(m.get("champs_metier"), list):
        for c in m["champs_metier"]:
            cs = str(c or "").strip()[:40]
            if cs and cs not in champs:
                champs.append(cs)
            if len(champs) >= 12:
                break
    mv = str(m.get("mode_vente_defaut") or "NON_PRECISE").upper().strip()
    if mv not in {"ENTIER", "DETAIL", "NON_PRECISE"}:
        mv = "NON_PRECISE"
    return {
        "actif": bool(m.get("actif")),
        "unite_defaut": normaliser_unite(m.get("unite_defaut") or "unité"),
        "mode_vente_defaut": mv,
        "unite_detail_defaut": normaliser_unite(m.get("unite_detail_defaut")) if m.get("unite_detail_defaut") else "kg",
        "quantite_base_detail_defaut": _clean_float_display(_parse_nombre(m.get("quantite_base_detail_defaut"))) if _parse_nombre(m.get("quantite_base_detail_defaut")) else None,
        "champs_metier": champs,
    }


def charger_modele_stock_utilisateur(ob_state: Dict[str, Any]) -> Dict[str, Any]:
    st = ob_state if isinstance(ob_state, dict) else {}
    return normaliser_modele_stock(st.get(KEY_MODELE_STOCK))


def auditer_aptitude_gestion_stock(articles: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Vérifie si Growth possède toutes les informations nécessaires sur ce catalogue pour :
    - déduire / augmenter le stock sans erreur,
    - calculer le bénéfice, la marge et les pertes,
    - suivre le stock restant exact.
    Retourne aussi une suggestion d'architecture par défaut adaptée au métier de cet utilisateur.
    """
    manquants: List[Dict[str, Any]] = []
    unit_counts: Dict[str, int] = {}
    detail_count = 0
    detail_units: Dict[str, int] = {}
    champs_metier: List[str] = []

    for art in articles or []:
        if not isinstance(art, dict) or not str(art.get("produit") or "").strip():
            continue
        nom = str(art.get("produit") or "").strip()
        u = normaliser_unite(art.get("unite") or "unité")
        unit_counts[u] = unit_counts.get(u, 0) + 1
        mv = str(art.get("mode_vente") or "NON_PRECISE").upper().strip()
        if mv == "DETAIL":
            detail_count += 1
            ud = normaliser_unite(art.get("unite_detail")) if art.get("unite_detail") else "kg"
            detail_units[ud] = detail_units.get(ud, 0) + 1
        am = art.get("attributs_metier")
        if isinstance(am, dict):
            for k in am.keys():
                ks = str(k or "").strip()[:40]
                if ks and ks not in champs_metier:
                    champs_metier.append(ks)

        raisons: List[str] = []
        pa = _parse_nombre(art.get("prix_achat_unitaire"))
        pv = _parse_nombre(art.get("prix_vente_unitaire"))
        pvd = _parse_nombre(art.get("prix_vente_detail"))
        if pa is None or pa <= 0:
            raisons.append("prix d'achat (nécessaire pour calculer bénéfices et pertes)")
        if mv == "DETAIL":
            c_val, c_unit = _inferer_contenance(art)
            if u in UNITES_FRACTIONNABLES and u not in {"kg", "litre"} and (not c_val or not c_unit):
                raisons.append(f"contenance d'1 {u} (nécessaire pour déduire le stock sur chaque pesée/détail)")
            if not pvd or pvd <= 0:
                raisons.append("prix de vente par pesée/détail")
        elif (pv is None or pv <= 0) and (pvd is None or pvd <= 0):
            raisons.append("prix de vente (lot ou pesée) pour calculer la marge")

        if raisons:
            manquants.append({"produit": nom, "raisons": raisons})

    top_unit = max(unit_counts.items(), key=lambda kv: kv[1])[0] if unit_counts else "unité"
    top_det_unit = max(detail_units.items(), key=lambda kv: kv[1])[0] if detail_units else "kg"
    suggestion = {
        "actif": True,
        "unite_defaut": top_unit,
        "mode_vente_defaut": "DETAIL" if detail_count > 0 else "ENTIER",
        "unite_detail_defaut": top_det_unit,
        "champs_metier": champs_metier[:12],
    }
    return {
        "pret": len(manquants) == 0 and len(articles or []) > 0,
        "nb_articles": len([a for a in (articles or []) if isinstance(a, dict) and str(a.get("produit") or "").strip()]),
        "nb_incomplets": len(manquants),
        "manquants": manquants[:10],
        "suggestion_modele": suggestion,
    }


def normaliser_unite(unite: Any) -> str:
    raw = str(unite or "").strip().lower()
    if not raw:
        return "unité"
    norm = _norm_texte(raw)
    if norm in UNITES_CONNU:
        return UNITES_CONNU[norm]
    if raw in UNITES_CONNU:
        return UNITES_CONNU[raw]
    return raw[:32]


def _parse_nombre(val: Any) -> Optional[float]:
    """Convertit une saisie numérique (ou None/vide) en float propre, sans jamais inventer."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return None if fval != fval else round(fval, 3)
    s = str(val).strip()
    if not s or s.lower() in {"none", "null", "na", "n/a", "-", "?", "inconnu", "manquant"}:
        return None
    s = s.replace("\u00a0", "").replace(" ", "").replace("FCFA", "").replace("fcfa", "").replace("CFA", "").replace("cfa", "")
    s = re.sub(r"[Ff]$", "", s)
    # Traiter les points suivis d'exactement 3 chiffres (ex: 18.000, 1.500.000) comme séparateurs de milliers
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    else:
        s = s.replace(",", ".")
    if not re.match(r"^-?\d+(\.\d+)?$", s):
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m:
            return None
        s = m.group(0)
    try:
        return round(float(s), 3)
    except Exception:
        return None


def _clean_float_display(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    r = round(float(val), 4)
    return int(r) if abs(r - round(r)) < 1e-6 else r


def _convertir_meme_famille(q: float, u_src: str, u_dst: str) -> Optional[float]:
    """Convertit entre unités compatibles SI ou pièces (kg<->g, litre<->cl<->ml, unité<->pièce)."""
    us = normaliser_unite(u_src)
    ud = normaliser_unite(u_dst)
    if us == ud:
        return float(q)
    if {us, ud} <= {"unité", "pièce"}:
        return float(q)
    poids_en_g = {"g": 1.0, "kg": 1000.0}
    if us in poids_en_g and ud in poids_en_g:
        return (float(q) * poids_en_g[us]) / poids_en_g[ud]
    vol_en_ml = {"ml": 1.0, "cl": 10.0, "litre": 1000.0}
    if us in vol_en_ml and ud in vol_en_ml:
        return (float(q) * vol_en_ml[us]) / vol_en_ml[ud]
    return None


def _inferer_contenance(art: Dict[str, Any]) -> Tuple[Optional[float], Optional[str]]:
    """
    Détermine la contenance d'un gros conditionnement (ex: 'Riz parfumé 25 kg' en sac -> (25.0, 'kg'),
    'Bidon d'huile 5 L' -> (5.0, 'litre'), ou champs explicites contenance_par_unite + unite_detail).
    """
    c_exp = _parse_nombre(art.get("contenance_par_unite"))
    u_exp = art.get("unite_detail")
    if c_exp and c_exp > 0 and u_exp:
        return float(c_exp), normaliser_unite(u_exp)

    u_stock = normaliser_unite(art.get("unite") or "unité")
    if u_stock == "douzaine":
        return 12.0, "pièce"
    if u_stock not in UNITES_GROS and u_stock not in {"paquet", "boîte", "bouteille"}:
        return None, None

    src_txt = f"{art.get('produit') or ''} {art.get('conditionnement_detail') or ''}"
    m = re.search(
        r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|g|gr|grammes?|l|litres?|ml|cl|pcs|pc|pi[eè]ces?|unit[eé]s?|bouteilles?)\b",
        src_txt,
        flags=re.IGNORECASE,
    )
    if not m:
        return None, None
    val_num = _parse_nombre(m.group(1))
    u_det = normaliser_unite(m.group(2))
    if val_num and val_num > 0:
        return float(val_num), u_det
    return None, None


def _convertir_quantite_vers_unite_stock(
    art: Dict[str, Any],
    q_vente: float,
    unite_vente: Optional[str],
) -> Tuple[float, str, bool]:
    """
    Convertit une quantité vendue au détail (ex: 500 g, 2 kg, 250 ml, 3 pièces)
    dans l'unité de stockage du catalogue (ex: sac de 25 kg -> 0.02 sac).
    Retourne (delta_stock, libelle_equivalence, conversion_ok).
    """
    u_stock = normaliser_unite(art.get("unite") or "unité")
    if not unite_vente:
        return float(q_vente), f"{_clean_float_display(q_vente)} {u_stock}", True

    u_v = normaliser_unite(unite_vente)
    direct = _convertir_meme_famille(q_vente, u_v, u_stock)
    if direct is not None:
        if u_v == u_stock:
            return direct, f"{_clean_float_display(q_vente)} {u_v}", True
        return direct, f"{_clean_float_display(q_vente)} {u_v} (= {_clean_float_display(direct)} {u_stock})", True

    cont_val, cont_unit = _inferer_contenance(art)
    if cont_val and cont_unit:
        in_detail = _convertir_meme_famille(q_vente, u_v, cont_unit)
        if in_detail is not None:
            delta_stk = in_detail / cont_val
            return delta_stk, f"{_clean_float_display(q_vente)} {u_v} (= {_clean_float_display(delta_stk)} {u_stock})", True

    return float(q_vente), f"{_clean_float_display(q_vente)} {u_v}", False


def _formater_equivalent_stock(art: Dict[str, Any]) -> Optional[str]:
    q = float(art.get("quantite") or 0.0)
    u_stock = normaliser_unite(art.get("unite") or "unité")
    cont_val, cont_unit = _inferer_contenance(art)
    if cont_val and cont_unit:
        tot_det = _clean_float_display(q * cont_val)
        return f"{tot_det} {cont_unit}"
    if u_stock == "kg":
        return f"{_clean_float_display(q * 1000)} g"
    if u_stock == "litre":
        return f"{_clean_float_display(q * 1000)} ml"
    return None


def calculer_rentabilite_detail(art: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calcule le coût de revient et la marge sur l'unité de vente au détail
    (ex: sac 25 kg acheté 12 500 F vendu au gramme/kg, ou 1 kg acheté 10 000 F vendu par 100 g à 1 500 F).
    """
    pa = float(art.get("prix_achat_unitaire") or 0.0)
    u_stock = normaliser_unite(art.get("unite") or "unité")
    u_det = normaliser_unite(art.get("unite_detail")) if art.get("unite_detail") else None
    pv_det = _parse_nombre(art.get("prix_vente_detail"))
    q_base = _parse_nombre(art.get("quantite_base_detail")) or 1.0
    if q_base <= 0:
        q_base = 1.0

    # Si pas d'unite_detail explicite mais contenance connue, utiliser l'unité de contenance
    cont_val, cont_unit = _inferer_contenance(art)
    if not u_det:
        u_det = cont_unit or ("g" if u_stock == "kg" else ("ml" if u_stock == "litre" else u_stock))

    # Calculer combien d'unités `u_det` se trouvent dans 1 unité `u_stock`
    nb_det_par_stock: Optional[float] = None
    if u_det == u_stock:
        nb_det_par_stock = 1.0
    elif _convertir_meme_famille(1.0, u_stock, u_det) is not None:
        nb_det_par_stock = _convertir_meme_famille(1.0, u_stock, u_det)
    elif cont_val and cont_unit:
        conv_c = _convertir_meme_famille(cont_val, cont_unit, u_det)
        if conv_c is not None:
            nb_det_par_stock = conv_c

    cout_pour_base: Optional[float] = None
    marge_pour_base: Optional[float] = None
    alerte_perte = False
    if pa > 0 and nb_det_par_stock and nb_det_par_stock > 0:
        cout_unitaire_det = pa / nb_det_par_stock
        cout_pour_base = round(cout_unitaire_det * q_base, 2)
        if pv_det is not None and pv_det > 0:
            marge_pour_base = round(pv_det - cout_pour_base, 2)
            alerte_perte = marge_pour_base < 0

    return {
        "unite_detail": u_det,
        "quantite_base_detail": _clean_float_display(q_base),
        "nb_details_par_unite_stock": _clean_float_display(nb_det_par_stock) if nb_det_par_stock else None,
        "cout_achat_detail": cout_pour_base,
        "prix_vente_detail": _clean_float_display(pv_det) if pv_det else None,
        "marge_detail": marge_pour_base,
        "alerte_perte": alerte_perte,
    }


def _tokens_produit(nom_norm: str) -> List[str]:
    return [t for t in nom_norm.split() if t not in STOPWORDS_VENTE and (len(t) >= 2 or t.isdigit())]


def build_inventaire_stock_url(clean_phone: str, base_url: str = "") -> str:
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    base = (base_url or os.environ.get("APP_BASE_URL") or os.environ.get("PUBLIC_BASE_URL") or "https://grow-2epo.onrender.com").rstrip("/")
    return f"{base}/inventaire-stock?phone={clean_p}" if clean_p else f"{base}/inventaire-stock"


def charger_catalogue_stock(ob_state: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    st = ob_state if isinstance(ob_state, dict) else {}
    raw_arts = st.get(KEY_ARTICLES)
    raw_hist = st.get(KEY_HISTORIQUE)
    raw_meta = st.get(KEY_META)
    articles = [dict(a) for a in raw_arts if isinstance(a, dict)] if isinstance(raw_arts, list) else []
    historique = [dict(h) for h in raw_hist if isinstance(h, dict)] if isinstance(raw_hist, list) else []
    meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}

    for a in articles:
        a.setdefault("id", f"stk_{uuid.uuid4().hex[:8]}")
        a["produit"] = str(a.get("produit") or "Article").strip()
        a["nom_normalise"] = _norm_texte(a["produit"])
        a["categorie"] = str(a.get("categorie") or "").strip()
        a["unite"] = normaliser_unite(a.get("unite") or "unité")
        q = _parse_nombre(a.get("quantite"))
        a["quantite"] = _clean_float_display(q if q is not None else 0.0)
        pa = _parse_nombre(a.get("prix_achat_unitaire"))
        a["prix_achat_unitaire"] = _clean_float_display(pa if pa is not None and pa >= 0 else 0.0)
        pv = _parse_nombre(a.get("prix_vente_unitaire"))
        # Règle stricte : prix de vente reste None s'il n'a pas été saisi explicitement (> 0)
        a["prix_vente_unitaire"] = _clean_float_display(pv) if (pv is not None and pv > 0) else None
        seuil = _parse_nombre(a.get("seuil_alerte"))
        a["seuil_alerte"] = _clean_float_display(seuil if seuil is not None and seuil >= 0 else 3)
        mv_raw = str(a.get("mode_vente") or "NON_PRECISE").upper().strip()
        a["mode_vente"] = mv_raw if mv_raw in {"ENTIER", "DETAIL", "NON_PRECISE"} else "NON_PRECISE"
        c_exp = _parse_nombre(a.get("contenance_par_unite"))
        a["contenance_par_unite"] = _clean_float_display(c_exp) if (c_exp is not None and c_exp > 0) else None
        a["unite_detail"] = normaliser_unite(a.get("unite_detail")) if a.get("unite_detail") else None
        pvd = _parse_nombre(a.get("prix_vente_detail"))
        a["prix_vente_detail"] = _clean_float_display(pvd) if (pvd is not None and pvd > 0) else None
        qbd = _parse_nombre(a.get("quantite_base_detail"))
        a["quantite_base_detail"] = _clean_float_display(qbd if (qbd is not None and qbd > 0) else 1.0)
        a.setdefault("type_dernier_ajout", "INITIAL")
        a.setdefault("statut", "ACTIF")

    return articles, historique, meta


def calculer_totaux_catalogue(articles: List[Dict[str, Any]]) -> Dict[str, Any]:
    actifs = [a for a in articles if a.get("statut", "ACTIF") == "ACTIF"]
    nb_refs = len(actifs)
    qte_totale = 0.0
    valeur_achat_totale = 0.0
    ca_lot_total = 0.0
    cout_lot_tarifes = 0.0
    ca_pesee_total = 0.0
    cout_pesee_tarifes = 0.0
    nb_avec_pv = 0
    nb_lot = 0
    nb_pesee = 0
    nb_perte = 0
    nb_rupture = 0
    nb_faible = 0

    for a in actifs:
        q = max(0.0, float(a.get("quantite") or 0.0))
        pa = max(0.0, float(a.get("prix_achat_unitaire") or 0.0))
        pv = _parse_nombre(a.get("prix_vente_unitaire"))
        seuil = float(a.get("seuil_alerte") if a.get("seuil_alerte") is not None else 3)
        qte_totale += q
        valeur_achat_totale += q * pa
        if q <= 0:
            nb_rupture += 1
        elif q <= seuil:
            nb_faible += 1

        has_l = pv is not None and pv > 0
        pv_pesee_lot = None
        if str(a.get("mode_vente") or "").upper() == "DETAIL":
            rent = calculer_rentabilite_detail(a)
            nb_det = rent.get("nb_details_par_unite_stock")
            pv_det = rent.get("prix_vente_detail")
            q_base = rent.get("quantite_base_detail") or 1.0
            if nb_det and pv_det and q_base > 0:
                pv_pesee_lot = (float(nb_det) / float(q_base)) * float(pv_det)
        has_p = pv_pesee_lot is not None and pv_pesee_lot > 0
        if has_l:
            nb_lot += 1
            if pa > 0 and pv < pa:
                nb_perte += 1
        if has_p:
            nb_pesee += 1
            if pa > 0 and pv_pesee_lot < pa:
                nb_perte += 1
        if has_l or has_p:
            nb_avec_pv += 1
            ca_lot_total += q * (float(pv) if has_l else float(pv_pesee_lot))
            cout_lot_tarifes += q * pa
            ca_pesee_total += q * (float(pv_pesee_lot) if has_p else float(pv))
            cout_pesee_tarifes += q * pa

    marge_lot = ca_lot_total - cout_lot_tarifes if nb_avec_pv > 0 else None
    taux_lot = (round((marge_lot / ca_lot_total) * 100.0, 1) if (marge_lot is not None and ca_lot_total > 0) else None)
    marge_pesee = ca_pesee_total - cout_pesee_tarifes if nb_avec_pv > 0 else None
    taux_pesee = (round((marge_pesee / ca_pesee_total) * 100.0, 1) if (marge_pesee is not None and ca_pesee_total > 0) else None)

    return {
        "nb_references": nb_refs,
        "quantite_totale": _clean_float_display(qte_totale),
        "valeur_achat_totale_fcfa": int(round(valeur_achat_totale)),
        "ca_potentiel_fcfa": int(round(ca_lot_total)) if nb_avec_pv > 0 else None,
        "ca_potentiel_pesee_fcfa": int(round(ca_pesee_total)) if (nb_avec_pv > 0 and nb_pesee > 0) else None,
        "marge_previsionnelle_fcfa": int(round(marge_lot)) if marge_lot is not None else None,
        "marge_previsionnelle_pesee_fcfa": int(round(marge_pesee)) if (marge_pesee is not None and nb_pesee > 0) else None,
        "taux_marge_pct": taux_lot,
        "taux_marge_pesee_pct": taux_pesee if nb_pesee > 0 else None,
        "nb_avec_prix_vente": nb_avec_pv,
        "nb_sans_prix_vente": max(0, nb_refs - nb_avec_pv),
        "nb_lot": nb_lot,
        "nb_pesee": nb_pesee,
        "nb_perte": nb_perte,
        "nb_rupture": nb_rupture,
        "nb_stock_faible": nb_faible,
    }


def _ajouter_mouvement(
    historique: List[Dict[str, Any]],
    type_mouvement: str,
    article: Dict[str, Any],
    q_avant: float,
    q_apres: float,
    source: str,
    note: str = "",
    montant_vente_fcfa: Optional[float] = None,
) -> None:
    historique.insert(0, {
        "id": f"mvt_{uuid.uuid4().hex[:8]}",
        "date": _now_iso(),
        "type_mouvement": type_mouvement,
        "produit_id": article.get("id"),
        "produit": article.get("produit"),
        "quantite_delta": _clean_float_display(q_apres - q_avant),
        "quantite_avant": _clean_float_display(q_avant),
        "quantite_apres": _clean_float_display(q_apres),
        "prix_achat_unitaire": article.get("prix_achat_unitaire"),
        "prix_vente_unitaire": article.get("prix_vente_unitaire"),
        "montant_vente_fcfa": int(round(float(montant_vente_fcfa))) if montant_vente_fcfa is not None else None,
        "unite": article.get("unite", "unité"),
        "source": source,
        "note": note[:220],
    })
    if len(historique) > 500:
        del historique[500:]


def sauvegarder_catalogue_stock(
    clean_phone: str,
    articles: List[Dict[str, Any]],
    historique: List[Dict[str, Any]],
    meta: Dict[str, Any],
    update_ob_fn: Callable[[str, str, Any], Any],
    sync_valeur_stock: bool = True,
) -> Dict[str, Any]:
    totaux = calculer_totaux_catalogue(articles)
    meta["updated_at"] = _now_iso()
    meta["totaux"] = totaux
    batch_payload = {
        KEY_ARTICLES: articles,
        KEY_HISTORIQUE: historique[:500],
        KEY_META: meta,
    }
    if sync_valeur_stock:
        batch_payload["valeur_stock_fcfa"] = int(totaux["valeur_achat_totale_fcfa"])
        batch_payload["module_stock_actif"] = True
    if getattr(update_ob_fn, "__name__", "") == "update_onboarding_state":
        try:
            from chat_grow.main import update_onboarding_state_batch
            update_onboarding_state_batch(clean_phone, batch_payload)
            return totaux
        except Exception:
            pass
    for _bk, _bv in batch_payload.items():
        update_ob_fn(clean_phone, _bk, _bv)
    return totaux


def _trouver_correspondance_article(
    articles: List[Dict[str, Any]],
    nom_recherche: str,
    unite_recherche: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], str]:
    """
    Cherche un article existant pour éviter les doublons ou appliquer une correction.
    Retourne (article_unique, candidats, raison_ambigue).
    """
    norm_q = _norm_texte(nom_recherche)
    if not norm_q:
        return None, [], ""
    u_q = normaliser_unite(unite_recherche) if unite_recherche else None

    exacts = [a for a in articles if a.get("nom_normalise") == norm_q]
    if len(exacts) == 1:
        art = exacts[0]
        if u_q and art.get("unite") and u_q != art.get("unite") and (
            (u_q in UNITES_GROS and art.get("unite") in UNITES_DETAIL)
            or (u_q in UNITES_DETAIL and art.get("unite") in UNITES_GROS)
        ):
            return art, [art], "UNITE_DIFFERENTE"
        return art, [art], ""
    if len(exacts) > 1:
        if u_q:
            same_u = [a for a in exacts if a.get("unite") == u_q]
            if len(same_u) == 1:
                return same_u[0], same_u, ""
        return None, exacts, "DOUBLON_EXACT"

    q_toks = set(_tokens_produit(norm_q))
    q_nums = {t for t in norm_q.split() if t.isdigit()}
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for a in articles:
        a_norm = a.get("nom_normalise") or _norm_texte(a.get("produit"))
        a_nums = {t for t in a_norm.split() if t.isdigit()}
        # Ne jamais fusionner deux calibres/variantes numériques distincts (ex: "Riz 25 kg" vs "Riz 50 kg", "Huile 1 L" vs "Huile 5 L")
        if q_nums and a_nums and q_nums != a_nums:
            continue
        a_toks = set(_tokens_produit(a_norm))
        score = 0.0
        if q_toks and a_toks:
            inter = q_toks & a_toks
            union = q_toks | a_toks
            jacc = len(inter) / max(1, len(union))
            cov_q = len(inter) / max(1, len(q_toks))
            score = 0.65 * cov_q + 0.35 * jacc
        seq = difflib.SequenceMatcher(None, norm_q, a_norm).ratio()
        final_s = max(score, seq)
        if norm_q in a_norm or a_norm in norm_q:
            final_s = max(final_s, 0.86)
        if final_s >= 0.72:
            scored.append((final_s, a))

    if not scored:
        return None, [], ""
    scored.sort(key=lambda x: x[0], reverse=True)
    best_s, best_a = scored[0]
    if len(scored) > 1 and (scored[0][0] - scored[1][0]) < 0.08 and scored[1][0] >= 0.78:
        return None, [x[1] for x in scored[:4]], "PLUSIEURS_CANDIDATS"
    if best_s >= 0.78:
        if u_q and best_a.get("unite") and u_q != best_a.get("unite") and (
            (u_q in UNITES_GROS and best_a.get("unite") in UNITES_DETAIL)
            or (u_q in UNITES_DETAIL and best_a.get("unite") in UNITES_GROS)
        ):
            return best_a, [best_a], "UNITE_DIFFERENTE"
        return best_a, [best_a], ""
    return None, [x[1] for x in scored[:3]], "CORRESPONDANCE_PARTIELLE"


def ajouter_ou_maj_articles_stock(
    clean_phone: str,
    ob_state: Dict[str, Any],
    items: List[Dict[str, Any]],
    operation_type: str,
    source: str,
    update_ob_fn: Callable[[str, str, Any], Any],
    replace_all: bool = False,
    confirmer_unite_differente: bool = False,
) -> Dict[str, Any]:
    """
    Ajoute ou met à jour une série d'articles (1 à 150+ articles dans la même passe).
    - operation_type: "INITIAL" (stock existant en boutique) ou "ENTREE" (réapprovisionnement / nouvel achat)
    - replace_all=True utilisé uniquement par le Tableau Web quand l'utilisateur enregistre le tableau entier édité.
    Règles strictes :
      * Prix d'achat manquant => article mis dans `manquants` (jamais deviné !).
      * Prix de vente absent => reste None (jamais inventé !).
    """
    op_type = "ENTREE" if str(operation_type or "").upper() in {"ENTREE", "ENTREE_ACHAT", "REAPPROVISIONNEMENT"} else "INITIAL"
    articles, historique, meta = charger_catalogue_stock(ob_state)

    if replace_all:
        existants_map = {a["id"]: a for a in articles}
        nouveaux: List[Dict[str, Any]] = []
        manquants: List[Dict[str, Any]] = []
        for idx, raw in enumerate(items or []):
            nom = str(raw.get("produit") or "").strip()
            if not nom:
                continue
            q = _parse_nombre(raw.get("quantite"))
            pa = _parse_nombre(raw.get("prix_achat_unitaire"))
            pv = _parse_nombre(raw.get("prix_vente_unitaire"))
            if q is None or q < 0:
                manquants.append({"index": idx + 1, "produit": nom, "champ_manquant": "quantite"})
                continue
            if pa is None or pa < 0:
                manquants.append({"index": idx + 1, "produit": nom, "champ_manquant": "prix_achat_unitaire"})
                continue
            rid = str(raw.get("id") or "").strip() or f"stk_{uuid.uuid4().hex[:8]}"
            prev = existants_map.get(rid)
            unite = normaliser_unite(raw.get("unite") or (prev.get("unite") if prev else "unité"))
            art = {
                "id": rid,
                "produit": nom,
                "nom_normalise": _norm_texte(nom),
                "categorie": str(raw.get("categorie") or "").strip(),
                "quantite": _clean_float_display(q),
                "unite": unite,
                "conditionnement_detail": str(raw.get("conditionnement_detail") or "").strip(),
                "contenance_par_unite": _clean_float_display(_parse_nombre(raw.get("contenance_par_unite"))) if raw.get("contenance_par_unite") is not None else (prev.get("contenance_par_unite") if prev else None),
                "unite_detail": normaliser_unite(raw.get("unite_detail")) if raw.get("unite_detail") else (prev.get("unite_detail") if prev else None),
                "mode_vente": str(raw.get("mode_vente") or (prev.get("mode_vente") if prev else "NON_PRECISE")).upper().strip(),
                "prix_vente_detail": _clean_float_display(_parse_nombre(raw.get("prix_vente_detail"))) if _parse_nombre(raw.get("prix_vente_detail")) else (prev.get("prix_vente_detail") if prev else None),
                "quantite_base_detail": _clean_float_display(_parse_nombre(raw.get("quantite_base_detail")) or (prev.get("quantite_base_detail") if prev else 1.0)),
                "prix_achat_unitaire": _clean_float_display(pa),
                "prix_vente_unitaire": _clean_float_display(pv) if (pv is not None and pv > 0) else None,
                "seuil_alerte": _clean_float_display(_parse_nombre(raw.get("seuil_alerte")) if raw.get("seuil_alerte") is not None else (prev.get("seuil_alerte") if prev else 3)),
                "attributs_metier": _normaliser_attributs_metier(
                    raw.get("attributs_metier"),
                    prev.get("attributs_metier") if (prev and "attributs_metier" not in raw) else None,
                ),
                "image_url": str(raw.get("image_url") if "image_url" in raw else ((prev.get("image_url") if prev else "") or "")).strip(),
                "type_dernier_ajout": op_type,
                "statut": "ACTIF",
                "created_at": (prev.get("created_at") if prev else _now_iso()),
                "updated_at": _now_iso(),
            }
            if prev:
                if prev.get("quantite") != art["quantite"] or prev.get("prix_achat_unitaire") != art["prix_achat_unitaire"]:
                    _ajouter_mouvement(
                        historique,
                        "CORRECTION",
                        art,
                        float(prev.get("quantite") or 0.0),
                        float(art["quantite"] or 0.0),
                        source,
                        note=f"Édition tableau ({prev.get('prix_achat_unitaire')} -> {art['prix_achat_unitaire']} F)",
                    )
            else:
                _ajouter_mouvement(historique, op_type, art, 0.0, float(art["quantite"] or 0.0), source, note="Ajout via tableau web")
            nouveaux.append(art)

        if manquants:
            return {
                "status": "ERREUR_CHAMPS_MANQUANTS",
                "manquants": manquants,
                "message": "Certaines lignes ont une quantité ou un prix d'achat unitaire manquant (non deviné).",
            }

        # Détection des alertes nouvellement déclenchées (rupture <= 0 ou seuil faible <= seuil_alerte)
        alertes_trans: List[str] = []
        for art in nouveaux:
            prev = existants_map.get(art["id"])
            q_new = float(art.get("quantite") or 0.0)
            seuil = float(art.get("seuil_alerte") if art.get("seuil_alerte") is not None else 3)
            q_old = float(prev.get("quantite") or 0.0) if prev else None
            if q_new <= 0 and (q_old is None or q_old > 0):
                alertes_trans.append(f"⚠️ Stock épuisé pour {art['produit']} (quantité à 0 {art.get('unite') or 'unité'}).")
            elif 0 < q_new <= seuil and (q_old is None or q_old > seuil or q_new < q_old):
                alertes_trans.append(f"⚠️ Stock faible pour {art['produit']} : reste {art['quantite']} {art.get('unite') or 'unité'}.")

        # Journaliser d'éventuelles suppressions
        nouveaux_ids = {a["id"] for a in nouveaux}
        for old_id, old_art in existants_map.items():
            if old_id not in nouveaux_ids:
                _ajouter_mouvement(historique, "SUPPRESSION", old_art, float(old_art.get("quantite") or 0.0), 0.0, source, note="Ligne retirée dans le tableau")

        meta["last_operation_type"] = op_type
        totaux = sauvegarder_catalogue_stock(clean_phone, nouveaux, historique, meta, update_ob_fn)
        return {"status": "OK", "articles": nouveaux, "totaux": totaux, "nb_ajoutes": len(nouveaux), "manquants": [], "ambiguites": [], "alertes": alertes_trans}

    # Mode batch conversationnel / ajout incrémental (WhatsApp écrit, vocal 50+ articles, ou import)
    enregistres: List[Dict[str, Any]] = []
    mis_a_jour: List[Dict[str, Any]] = []
    manquants: List[Dict[str, Any]] = []
    ambiguites: List[Dict[str, Any]] = []

    for idx, raw in enumerate(items or []):
        nom = str(raw.get("produit") or "").strip()
        if not nom:
            manquants.append({"index": idx + 1, "produit": "(sans nom)", "champs_manquants": ["produit"]})
            continue
        q = _parse_nombre(raw.get("quantite"))
        pa = _parse_nombre(raw.get("prix_achat_unitaire"))
        pv = _parse_nombre(raw.get("prix_vente_unitaire"))
        unite_raw = raw.get("unite")
        unite = normaliser_unite(unite_raw) if unite_raw else "unité"

        missing_fields = []
        if q is None or q <= 0:
            missing_fields.append("quantite")
        if pa is None or pa < 0:
            missing_fields.append("prix_achat_unitaire")
        if missing_fields:
            manquants.append({
                "index": idx + 1,
                "produit": nom,
                "quantite_detectee": q,
                "unite": unite,
                "prix_achat_detecte": pa,
                "prix_vente_detecte": pv,
                "champs_manquants": missing_fields,
            })
            continue

        match_art, candidats, raison = _trouver_correspondance_article(articles, nom, unite_raw)
        if raison in {"DOUBLON_EXACT", "PLUSIEURS_CANDIDATS"} or (raison == "UNITE_DIFFERENTE" and not confirmer_unite_differente):
            ambiguites.append({
                "produit": nom,
                "raison": raison,
                "unite_nouvelle": unite,
                "candidats": [
                    {
                        "id": c.get("id"),
                        "produit": c.get("produit"),
                        "quantite": c.get("quantite"),
                        "unite": c.get("unite"),
                        "prix_achat_unitaire": c.get("prix_achat_unitaire"),
                    }
                    for c in candidats
                ],
            })
            continue

        pv_clean = _clean_float_display(pv) if (pv is not None and pv > 0) else None
        portee_raw = str(raw.get("prix_achat_portee") or ("UNITAIRE" if replace_all else "NON_PRECISE")).upper().strip()
        if portee_raw not in {"UNITAIRE", "TOTAL", "NON_PRECISE"}:
            portee_raw = "NON_PRECISE"
        pa_unit_calc = float(pa) / float(q) if (portee_raw == "TOTAL" and float(q) > 0) else float(pa)
        pa_ambigue = bool((not replace_all) and float(q) > 1.0 and float(pa) > 0 and portee_raw == "NON_PRECISE")

        if match_art is not None:
            q_avant = float(match_art.get("quantite") or 0.0)
            pa_avant = float(match_art.get("prix_achat_unitaire") or 0.0)
            if op_type == "ENTREE":
                q_apres = q_avant + float(q)
                # Coût unitaire moyen pondéré (SYSCOHADA CUMP) lors d'une nouvelle entrée
                pa_final = ((q_avant * pa_avant) + (float(q) * pa_unit_calc)) / q_apres if q_apres > 0 else pa_unit_calc
                note_mvt = f"Réapprovisionnement +{q} {unite} à {_clean_float_display(pa_unit_calc)} F"
            else:
                q_apres = float(q)
                pa_final = pa_unit_calc
                note_mvt = f"Mise à jour inventaire initial ({q_avant} -> {q_apres} {unite})"

            match_art["quantite"] = _clean_float_display(q_apres)
            match_art["prix_achat_unitaire"] = _clean_float_display(pa_final)
            match_art["prix_achat_portee"] = portee_raw if (float(q) > 1.0 or portee_raw != "NON_PRECISE") else "UNITAIRE"
            match_art["prix_achat_ambigue"] = pa_ambigue
            if pa_ambigue:
                match_art["prix_achat_saisi_brut"] = _clean_float_display(pa)
            else:
                match_art.pop("prix_achat_saisi_brut", None)
            if pv_clean is not None:
                match_art["prix_vente_unitaire"] = pv_clean
            if raw.get("categorie"):
                match_art["categorie"] = str(raw["categorie"]).strip()
            if unite_raw:
                match_art["unite"] = unite
            if raw.get("mode_vente") and str(raw.get("mode_vente")).upper() in {"ENTIER", "DETAIL"}:
                match_art["mode_vente"] = str(raw.get("mode_vente")).upper()
            if raw.get("contenance_par_unite"):
                match_art["contenance_par_unite"] = _clean_float_display(_parse_nombre(raw.get("contenance_par_unite")))
            if raw.get("unite_detail"):
                match_art["unite_detail"] = normaliser_unite(raw.get("unite_detail"))
            if _parse_nombre(raw.get("prix_vente_detail")):
                match_art["prix_vente_detail"] = _clean_float_display(_parse_nombre(raw.get("prix_vente_detail")))
            if _parse_nombre(raw.get("quantite_base_detail")):
                match_art["quantite_base_detail"] = _clean_float_display(_parse_nombre(raw.get("quantite_base_detail")))
            if isinstance(raw.get("attributs_metier"), dict):
                match_art["attributs_metier"] = _normaliser_attributs_metier(
                    raw.get("attributs_metier"),
                    match_art.get("attributs_metier"),
                )
            match_art["type_dernier_ajout"] = op_type
            match_art["updated_at"] = _now_iso()
            _ajouter_mouvement(historique, op_type, match_art, q_avant, float(match_art["quantite"]), source, note=note_mvt)
            mis_a_jour.append({
                "id": match_art["id"],
                "produit": match_art["produit"],
                "quantite": match_art["quantite"],
                "unite": match_art["unite"],
                "prix_achat_unitaire": match_art["prix_achat_unitaire"],
                "prix_vente_unitaire": match_art["prix_vente_unitaire"],
                "mode": op_type,
            })
        else:
            mv_init = str(raw.get("mode_vente") or "").upper().strip()
            if mv_init not in {"ENTIER", "DETAIL"}:
                if raw.get("unite_detail") or _parse_nombre(raw.get("prix_vente_detail")):
                    mv_init = "DETAIL"
                elif pv_clean is not None and unite not in UNITES_FRACTIONNABLES:
                    mv_init = "ENTIER"
                else:
                    mv_init = "NON_PRECISE"
            art = {
                "id": f"stk_{uuid.uuid4().hex[:8]}",
                "produit": nom,
                "nom_normalise": _norm_texte(nom),
                "categorie": str(raw.get("categorie") or "").strip(),
                "quantite": _clean_float_display(q),
                "unite": unite,
                "conditionnement_detail": str(raw.get("conditionnement_detail") or "").strip(),
                "contenance_par_unite": _clean_float_display(_parse_nombre(raw.get("contenance_par_unite"))) if raw.get("contenance_par_unite") is not None else None,
                "unite_detail": normaliser_unite(raw.get("unite_detail")) if raw.get("unite_detail") else None,
                "mode_vente": mv_init,
                "prix_vente_detail": _clean_float_display(_parse_nombre(raw.get("prix_vente_detail"))) if _parse_nombre(raw.get("prix_vente_detail")) else None,
                "quantite_base_detail": _clean_float_display(_parse_nombre(raw.get("quantite_base_detail")) or 1.0),
                "prix_achat_unitaire": _clean_float_display(pa_unit_calc),
                "prix_achat_portee": portee_raw if (float(q) > 1.0 or portee_raw != "NON_PRECISE") else "UNITAIRE",
                "prix_achat_ambigue": pa_ambigue,
                "prix_achat_saisi_brut": _clean_float_display(pa) if pa_ambigue else None,
                "prix_vente_unitaire": pv_clean,
                "seuil_alerte": _clean_float_display(_parse_nombre(raw.get("seuil_alerte")) or 3),
                "attributs_metier": _normaliser_attributs_metier(raw.get("attributs_metier")),
                "type_dernier_ajout": op_type,
                "statut": "ACTIF",
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
            articles.append(art)
            _ajouter_mouvement(historique, op_type, art, 0.0, float(art["quantite"]), source, note=f"{op_type} via {source}")
            enregistres.append({
                "id": art["id"],
                "produit": art["produit"],
                "quantite": art["quantite"],
                "unite": art["unite"],
                "prix_achat_unitaire": art["prix_achat_unitaire"],
                "prix_vente_unitaire": art["prix_vente_unitaire"],
                "mode": op_type,
            })

    meta["last_operation_type"] = op_type
    totaux = sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)

    alertes_batch: List[str] = []
    for item_done in (enregistres + mis_a_jour):
        a_ref = next((x for x in articles if x.get("id") == item_done.get("id")), None)
        if not a_ref:
            continue
        q_cur = float(a_ref.get("quantite") or 0.0)
        seuil_cur = float(a_ref.get("seuil_alerte") if a_ref.get("seuil_alerte") is not None else 3)
        if q_cur <= 0:
            alertes_batch.append(f"⚠️ Stock épuisé pour {a_ref['produit']} (0 {a_ref.get('unite') or 'unité'}).")
        elif q_cur <= seuil_cur:
            alertes_batch.append(f"⚠️ Stock faible pour {a_ref['produit']} : reste {a_ref['quantite']} {a_ref.get('unite') or 'unité'}.")

    statut = "OK"
    if (manquants or ambiguites) and not (enregistres or mis_a_jour):
        statut = "PRECISION_REQUISE"
    elif manquants or ambiguites:
        statut = "PARTIEL_PRECISION_REQUISE"

    return {
        "status": statut,
        "operation_type": op_type,
        "enregistres": enregistres,
        "mis_a_jour": mis_a_jour,
        "alertes": alertes_batch,
        "manquants": manquants,
        "ambiguites": ambiguites,
        "totaux": totaux,
        "table_url": build_inventaire_stock_url(clean_phone),
    }


def corriger_ou_supprimer_article_stock(
    clean_phone: str,
    ob_state: Dict[str, Any],
    action: str,
    cible_produit: str,
    update_ob_fn: Callable[[str, str, Any], Any],
    nouveau_nom: Optional[str] = None,
    nouvelle_quantite: Any = None,
    nouveau_prix_achat: Any = None,
    nouveau_prix_vente: Any = None,
    effacer_prix_vente: bool = False,
    nouvelle_unite: Optional[str] = None,
    nouvelle_categorie: Optional[str] = None,
    source: str = "WHATSAPP_CORRECTION",
) -> Dict[str, Any]:
    """
    Retrouve un produit précis dans le catalogue et applique une correction ciblée
    ou le supprime, puis journalise le mouvement et met à jour les totaux.
    """
    articles, historique, meta = charger_catalogue_stock(ob_state)
    if not articles:
        return {"status": "CATALOGUE_VIDE", "message": "Aucun produit enregistré dans le catalogue."}

    match_art, candidats, raison = _trouver_correspondance_article(articles, cible_produit)
    if not match_art:
        return {
            "status": "AMBIGU_OU_INTROUVABLE" if candidats else "INTROUVABLE",
            "cible": cible_produit,
            "raison": raison,
            "candidats": [{"id": c["id"], "produit": c["produit"], "quantite": c["quantite"], "unite": c["unite"]} for c in candidats],
            "table_url": build_inventaire_stock_url(clean_phone),
        }

    act = str(action or "CORRIGER").upper()
    if act in {"SUPPRIMER", "DELETE", "RETIRER"}:
        q_avant = float(match_art.get("quantite") or 0.0)
        articles = [a for a in articles if a["id"] != match_art["id"]]
        _ajouter_mouvement(historique, "SUPPRESSION", match_art, q_avant, 0.0, source, note="Suppression demandée")
        totaux = sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
        return {
            "status": "OK_SUPPRIME",
            "produit_supprime": match_art["produit"],
            "totaux": totaux,
            "table_url": build_inventaire_stock_url(clean_phone),
        }

    q_avant = float(match_art.get("quantite") or 0.0)
    modifs: List[str] = []

    if nouveau_nom and str(nouveau_nom).strip():
        old_n = match_art["produit"]
        match_art["produit"] = str(nouveau_nom).strip()
        match_art["nom_normalise"] = _norm_texte(match_art["produit"])
        modifs.append(f"nom: {old_n} -> {match_art['produit']}")

    nq = _parse_nombre(nouvelle_quantite)
    if nq is not None and nq >= 0:
        match_art["quantite"] = _clean_float_display(nq)
        modifs.append(f"qté: {q_avant} -> {match_art['quantite']}")

    npa = _parse_nombre(nouveau_prix_achat)
    if npa is not None and npa >= 0:
        old_pa = match_art.get("prix_achat_unitaire")
        match_art["prix_achat_unitaire"] = _clean_float_display(npa)
        modifs.append(f"prix achat: {old_pa} -> {match_art['prix_achat_unitaire']} F")

    if effacer_prix_vente:
        match_art["prix_vente_unitaire"] = None
        modifs.append("prix vente retiré")
    else:
        npv = _parse_nombre(nouveau_prix_vente)
        if npv is not None and npv > 0:
            old_pv = match_art.get("prix_vente_unitaire")
            match_art["prix_vente_unitaire"] = _clean_float_display(npv)
            modifs.append(f"prix vente: {old_pv or 'non défini'} -> {match_art['prix_vente_unitaire']} F")

    if nouvelle_unite and str(nouvelle_unite).strip():
        match_art["unite"] = normaliser_unite(nouvelle_unite)
        modifs.append(f"unité: {match_art['unite']}")

    if nouvelle_categorie is not None and str(nouvelle_categorie).strip():
        match_art["categorie"] = str(nouvelle_categorie).strip()
        modifs.append(f"catégorie: {match_art['categorie']}")

    if not modifs:
        return {
            "status": "AUCUNE_MODIFICATION",
            "article": match_art,
            "message": "Aucune nouvelle valeur fournie pour corriger cette ligne.",
        }

    match_art["type_dernier_ajout"] = "CORRECTION"
    match_art["updated_at"] = _now_iso()
    _ajouter_mouvement(
        historique,
        "CORRECTION",
        match_art,
        q_avant,
        float(match_art.get("quantite") or 0.0),
        source,
        note="; ".join(modifs),
    )
    totaux = sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
    return {
        "status": "OK_CORRIGE",
        "article": match_art,
        "modifications": modifs,
        "totaux": totaux,
        "table_url": build_inventaire_stock_url(clean_phone),
    }


def _extraire_quantite_avant_mention(texte_norm: str, pos_debut: int, unite_art: str, default_qte: Optional[float] = None) -> Tuple[Optional[float], Optional[str]]:
    """
    Cherche un nombre + son unité éventuelle (g, kg, ml, litre, sac, carton, pièce...)
    juste avant le nom du produit, en évitant les montants financiers ('25000 fcfa', '14 000 f').
    """
    fenetre = texte_norm[max(0, pos_debut - 45):pos_debut].strip()
    if not fenetre:
        return default_qte, None
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*(sac|sacs|carton|cartons|bidon|bidons|bouteille|bouteilles|paquet|paquets|boite|boites|kg|kilo|kilos|g|gr|gramme|grammes|ml|millilitre|millilitres|cl|litre|litres|l|piece|pieces|morceau|morceaux|unite|unites|lot|lots|pack|packs|pot|pots|flacon|flacons|douzaine|douzaines)?\s*(?:de|d|du|des)?$",
        fenetre,
    )
    if not m:
        return default_qte, None
    q = _parse_nombre(m.group(1))
    if q is None or q <= 0 or q > 100000:
        return default_qte, None
    u_raw = m.group(2)
    return q, (normaliser_unite(u_raw) if u_raw else None)


def verifier_garde_fou_stock_vente(
    ob_state: Dict[str, Any],
    texte_ou_description: str = "",
    articles_vendus: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Garde-fou avant toute vente : vérifie si un article du catalogue est vendu au-delà du stock disponible
    ou dans une unité sans équivalence définie (ex: vente en kg sur un sac sans poids paramétré).
    """
    articles, _, _ = charger_catalogue_stock(ob_state)
    if not articles:
        return {"status": "OK"}

    items_a_verifier: List[Tuple[Dict[str, Any], float, Optional[str]]] = []
    if articles_vendus:
        for item in articles_vendus:
            nom = str(item.get("produit") or "").strip()
            if not nom:
                continue
            u_item = item.get("unite")
            art, _, _ = _trouver_correspondance_article(articles, nom, u_item)
            if not art:
                continue
            q_brut = _parse_nombre(item.get("quantite"))
            mnt_v = _parse_nombre(item.get("montant_vente_fcfa"))
            if (q_brut is None or q_brut <= 0) and mnt_v and mnt_v > 0 and art.get("prix_vente_detail"):
                q_brut = (float(mnt_v) / float(art["prix_vente_detail"])) * float(art.get("quantite_base_detail") or 1.0)
                u_item = art.get("unite_detail") or u_item or art.get("unite")
            if q_brut is None or q_brut <= 0:
                q_brut = 1.0
            items_a_verifier.append((art, float(q_brut), u_item))
    elif texte_ou_description:
        sans_prix = re.sub(r"\b\d[\d\s\.]*(?:fcfa|cfa|francs|fr|f)\b", " ", str(texte_ou_description), flags=re.IGNORECASE)
        texte_norm = _norm_texte(sans_prix)
        if texte_norm:
            tries = sorted(articles, key=lambda a: len(a.get("nom_normalise") or ""), reverse=True)
            for art in tries:
                a_norm = art.get("nom_normalise") or _norm_texte(art.get("produit"))
                toks = _tokens_produit(a_norm)
                if not toks:
                    continue
                pos_trouve = texte_norm.find(a_norm)
                if pos_trouve < 0:
                    alpha_toks = [t for t in toks if not t.isdigit() and t not in {"kg", "g", "gr", "litre", "l", "ml", "cl"}]
                    if alpha_toks and all(re.search(rf"\b{re.escape(t)}\b", texte_norm) for t in alpha_toks):
                        same_c = sum(1 for o in articles if all(at in _tokens_produit(o.get("nom_normalise") or "") for at in alpha_toks))
                        if same_c == 1:
                            m0 = re.search(rf"\b{re.escape(alpha_toks[0])}\b", texte_norm)
                            pos_trouve = m0.start() if m0 else 0
                if pos_trouve < 0:
                    continue
                q_brut, u_m = _extraire_quantite_avant_mention(texte_norm, pos_trouve, art.get("unite", "unité"), default_qte=None)
                if q_brut is not None:
                    items_a_verifier.append((art, float(q_brut), u_m))

    ok_info: Optional[Dict[str, Any]] = None
    for art, q_brut, u_v in items_a_verifier:
        delta_stk, eq_lbl, conv_ok = _convertir_quantite_vers_unite_stock(art, q_brut, u_v)
        if not conv_ok and u_v:
            return {
                "status": "UNITE_SANS_EQUIVALENCE",
                "produit": art.get("produit"),
                "unite_stock": art.get("unite") or "unité",
                "unite_vente": normaliser_unite(u_v),
                "quantite_vente": _clean_float_display(q_brut),
            }
        q_avant = float(art.get("quantite") or 0.0)
        if q_avant <= 0 or q_avant + 1e-6 < float(delta_stk):
            return {
                "status": "STOCK_INSUFFISANT",
                "produit": art.get("produit"),
                "disponible": _clean_float_display(q_avant),
                "demande": _clean_float_display(delta_stk),
                "unite": art.get("unite") or "unité",
                "eq_vente": eq_lbl,
                "eq_dispo": _formater_equivalent_stock(art),
            }
        if ok_info is None:
            ok_info = {
                "produit": art.get("produit"),
                "disponible": _clean_float_display(q_avant),
                "demande": _clean_float_display(delta_stk),
                "unite": art.get("unite") or "unité",
            }
    return {"status": "OK", **(ok_info or {})}


def deduire_stock_sur_vente_texte(
    clean_phone: str,
    ob_state: Dict[str, Any],
    texte_ou_description: str,
    update_ob_fn: Callable[[str, str, Any], Any],
    articles_vendus: Optional[List[Dict[str, Any]]] = None,
    source: str = "VENTE_AUTO",
) -> Dict[str, Any]:
    """
    Déduit automatiquement les quantités vendues du catalogue produits et met à jour valeur_stock_fcfa.
    Gère les ventes fractionnaires (ex: vendre 500 g ou 2 kg sur un sac de 25 kg, 250 ml sur un bidon 5 L).
    Priorité aux `articles_vendus` structurés si passés par l'agent Gemini ; sinon détection intelligente dans le texte.
    Ne bloque JAMAIS une vente si le produit n'existe pas dans le catalogue.
    """
    articles, historique, meta = charger_catalogue_stock(ob_state)
    if not articles:
        return {"status": "CATALOGUE_VIDE", "mouvements": []}

    mouvements_effectues: List[Dict[str, Any]] = []
    alertes: List[str] = []

    if articles_vendus:
        for item in articles_vendus:
            nom = str(item.get("produit") or "").strip()
            q_brut = _parse_nombre(item.get("quantite"))
            mnt_vente_item = _parse_nombre(item.get("montant_vente_fcfa"))
            u_item = item.get("unite")
            if not nom:
                continue
            art, _, raison = _trouver_correspondance_article(articles, nom, u_item)
            if not art:
                continue
            # Si vente exprimée uniquement par montant (ex: "500 F de riz" sans quantité), convertir via prix_vente_detail
            if (q_brut is None or q_brut <= 0) and mnt_vente_item and mnt_vente_item > 0 and art.get("prix_vente_detail"):
                pvd_a = float(art["prix_vente_detail"])
                qbd_a = float(art.get("quantite_base_detail") or 1.0)
                q_brut = (float(mnt_vente_item) / pvd_a) * qbd_a
                u_item = art.get("unite_detail") or u_item or art.get("unite")
            if q_brut is None or q_brut <= 0:
                q_brut = 1.0
            delta_stk, eq_lbl, conv_ok = _convertir_quantite_vers_unite_stock(art, q_brut, u_item)
            q_avant = float(art.get("quantite") or 0.0)
            q_apres = max(0.0, q_avant - float(delta_stk))
            art["quantite"] = _clean_float_display(q_apres)
            art["updated_at"] = _now_iso()
            note = f"Vente (-{eq_lbl})"
            if not conv_ok and u_item:
                alertes.append(f"⚠️ Unité '{u_item}' vendue pour {art['produit']} sans équivalence paramétrée par {art.get('unite')}.")
            if q_avant < delta_stk:
                note += f" [Stock insuffisant: avait {q_avant}]"
                alertes.append(f"⚠️ Stock épuisé pour {art['produit']} (il ne restait que {q_avant} {art.get('unite')}).")
            elif q_apres <= float(art.get("seuil_alerte") or 3):
                alertes.append(f"⚠️ Stock faible pour {art['produit']} : reste {art['quantite']} {art.get('unite')}.")
            _ajouter_mouvement(historique, "VENTE_SORTIE", art, q_avant, q_apres, source, note=note, montant_vente_fcfa=mnt_vente_item)
            eq_reste = _formater_equivalent_stock(art)
            mouvements_effectues.append({
                "produit": art["produit"],
                "quantite_vendue": _clean_float_display(delta_stk),
                "equivalence_vente": eq_lbl,
                "reste": art["quantite"],
                "reste_equivalent": eq_reste,
                "unite": art.get("unite", "unité"),
            })
    else:
        raw_t = str(texte_ou_description or "").strip()
        if not raw_t:
            return {"status": "RIEN_A_DEDUIRE", "mouvements": []}
        sans_prix = re.sub(r"\b\d[\d\s\.]*(?:fcfa|cfa|francs|fr|f)\b", " ", raw_t, flags=re.IGNORECASE)
        texte_norm = _norm_texte(sans_prix)
        if not texte_norm:
            return {"status": "RIEN_A_DEDUIRE", "mouvements": []}

        tries = sorted(articles, key=lambda a: len(a.get("nom_normalise") or ""), reverse=True)
        deja_matches_ids = set()

        for art in tries:
            if art["id"] in deja_matches_ids:
                continue
            a_norm = art.get("nom_normalise") or ""
            toks = _tokens_produit(a_norm)
            if not toks:
                continue

            pos_trouve = -1
            idx_full = texte_norm.find(a_norm)
            if idx_full >= 0:
                pos_trouve = idx_full
            else:
                alpha_toks = [t for t in toks if not t.isdigit() and t not in {"kg", "g", "gr", "litre", "l", "ml", "cl"}]
                if not alpha_toks:
                    continue
                if all(re.search(rf"\b{re.escape(t)}\b", texte_norm) for t in toks):
                    m0 = re.search(rf"\b{re.escape(alpha_toks[0])}\b", texte_norm)
                    pos_trouve = m0.start() if m0 else 0
                elif all(re.search(rf"\b{re.escape(t)}\b", texte_norm) for t in alpha_toks):
                    same_alpha_count = sum(
                        1 for other in articles
                        if all(at in _tokens_produit(other.get("nom_normalise") or "") for at in alpha_toks)
                    )
                    if same_alpha_count == 1:
                        m0 = re.search(rf"\b{re.escape(alpha_toks[0])}\b", texte_norm)
                        pos_trouve = m0.start() if m0 else 0
                elif len(alpha_toks) == 1 and len(alpha_toks[0]) >= 3 and re.search(rf"\b{re.escape(alpha_toks[0])}\b", texte_norm):
                    same_token_count = sum(1 for other in articles if alpha_toks[0] in _tokens_produit(other.get("nom_normalise") or ""))
                    if same_token_count == 1:
                        m0 = re.search(rf"\b{re.escape(alpha_toks[0])}\b", texte_norm)
                        pos_trouve = m0.start() if m0 else 0

            if pos_trouve < 0:
                continue

            q_brut, u_mentionnee = _extraire_quantite_avant_mention(texte_norm, pos_trouve, art.get("unite", "unité"), default_qte=None)
            if q_brut is None:
                # Tentative vente par montant sur le détail (ex: "500 F de riz" si prix_vente_detail renseigné)
                _t_raw_norm = _norm_texte(raw_t)
                _slice_end = pos_trouve if pos_trouve >= 0 else _t_raw_norm.find(a_norm.split()[0])
                m_mnt = (
                    re.search(r"(\d+(?:\.\d+)?)\s*(?:fcfa|cfa|francs|fr|f)\s*(?:de|d|du|des)?\s*$", _t_raw_norm[max(0, _slice_end - 35):_slice_end])
                    if _slice_end > 0 else None
                )
                if m_mnt and art.get("prix_vente_detail"):
                    mnt_v = _parse_nombre(m_mnt.group(1))
                    if mnt_v and mnt_v > 0:
                        q_brut = (float(mnt_v) / float(art["prix_vente_detail"])) * float(art.get("quantite_base_detail") or 1.0)
                        u_mentionnee = art.get("unite_detail") or art.get("unite")
                if q_brut is None:
                    continue

            deja_matches_ids.add(art["id"])
            delta_stk, eq_lbl, conv_ok = _convertir_quantite_vers_unite_stock(art, q_brut, u_mentionnee)
            q_avant = float(art.get("quantite") or 0.0)
            q_apres = max(0.0, q_avant - float(delta_stk))
            art["quantite"] = _clean_float_display(q_apres)
            art["updated_at"] = _now_iso()
            note = f"Vente auto (-{eq_lbl})"
            if not conv_ok and u_mentionnee:
                alertes.append(f"⚠️ Unité '{u_mentionnee}' vendue pour {art['produit']} sans équivalence définie.")
            if q_avant < delta_stk:
                alertes.append(f"⚠️ Stock épuisé pour {art['produit']} (avait {q_avant} {art.get('unite')}).")
            elif q_apres <= float(art.get("seuil_alerte") or 3):
                alertes.append(f"⚠️ Stock faible pour {art['produit']} : reste {art['quantite']} {art.get('unite')}.")
            _ajouter_mouvement(historique, "VENTE_SORTIE", art, q_avant, q_apres, source, note=note, montant_vente_fcfa=None)
            eq_reste = _formater_equivalent_stock(art)
            mouvements_effectues.append({
                "produit": art["produit"],
                "quantite_vendue": _clean_float_display(delta_stk),
                "equivalence_vente": eq_lbl,
                "reste": art["quantite"],
                "reste_equivalent": eq_reste,
                "unite": art.get("unite", "unité"),
            })

    if not mouvements_effectues:
        return {"status": "AUCUN_ARTICLE_DETECTE", "mouvements": []}

    totaux = sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
    return {
        "status": "OK_DEDUIT",
        "mouvements": mouvements_effectues,
        "alertes": alertes,
        "totaux": totaux,
    }


def incrementer_stock_sur_achat_texte(
    clean_phone: str,
    ob_state: Dict[str, Any],
    texte_ou_description: str,
    update_ob_fn: Callable[[str, str, Any], Any],
    articles_achetes: Optional[List[Dict[str, Any]]] = None,
    source: str = "ACHAT_AUTO",
) -> Dict[str, Any]:
    """
    Incrémente automatiquement les quantités du catalogue lors d'un achat / réapprovisionnement (601).
    """
    articles, historique, meta = charger_catalogue_stock(ob_state)
    if not articles:
        return {"status": "CATALOGUE_VIDE", "mouvements": []}

    mouvements_effectues: List[Dict[str, Any]] = []
    if articles_achetes:
        for item in articles_achetes:
            nom = str(item.get("produit") or "").strip()
            q_brut = _parse_nombre(item.get("quantite"))
            u_item = item.get("unite")
            if not nom or q_brut is None or q_brut <= 0:
                continue
            art, _, _ = _trouver_correspondance_article(articles, nom, u_item)
            if not art:
                continue
            delta_stk, eq_lbl, _ = _convertir_quantite_vers_unite_stock(art, q_brut, u_item)
            q_avant = float(art.get("quantite") or 0.0)
            q_apres = q_avant + float(delta_stk)
            art["quantite"] = _clean_float_display(q_apres)
            art["updated_at"] = _now_iso()
            _ajouter_mouvement(historique, "REAPPROVISIONNEMENT", art, q_avant, q_apres, source, note=f"Achat (+{eq_lbl})")
            mouvements_effectues.append({
                "produit": art["produit"],
                "quantite_ajoutee": _clean_float_display(delta_stk),
                "reste": art["quantite"],
                "unite": art.get("unite", "unité"),
            })
    else:
        raw_t = str(texte_ou_description or "").strip()
        if raw_t:
            _t_raw_norm = _norm_texte(raw_t)
            articles_tries = sorted(articles, key=lambda x: len(str(x.get("produit") or "")), reverse=True)
            deja_ids = set()
            for art in articles_tries:
                if art["id"] in deja_ids:
                    continue
                a_norm = _norm_texte(art.get("produit") or "")
                toks = _tokens_produit(a_norm)
                pos_trouve = _t_raw_norm.find(a_norm) if a_norm and a_norm in _t_raw_norm else -1
                if pos_trouve < 0 and toks and all(re.search(r"\b" + re.escape(tk) + r"\b", _t_raw_norm) for tk in toks):
                    pos_trouve = _t_raw_norm.find(toks[0])
                if pos_trouve < 0:
                    continue
                q_brut, u_ment = _extraire_quantite_avant_mention(_t_raw_norm, pos_trouve, art.get("unite") or "unité")
                if q_brut is None or q_brut <= 0:
                    continue
                deja_ids.add(art["id"])
                delta_stk, eq_lbl, _ = _convertir_quantite_vers_unite_stock(art, q_brut, u_ment)
                q_avant = float(art.get("quantite") or 0.0)
                q_apres = q_avant + float(delta_stk)
                art["quantite"] = _clean_float_display(q_apres)
                art["updated_at"] = _now_iso()
                _ajouter_mouvement(historique, "REAPPROVISIONNEMENT", art, q_avant, q_apres, source, note=f"Achat (+{eq_lbl})")
                mouvements_effectues.append({
                    "produit": art["produit"],
                    "quantite_ajoutee": _clean_float_display(delta_stk),
                    "reste": art["quantite"],
                    "unite": art.get("unite", "unité"),
                })

    if not mouvements_effectues:
        return {"status": "AUCUN_ARTICLE_DETECTE", "mouvements": []}

    totaux = sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
    return {
        "status": "OK_AJOUTE",
        "mouvements": mouvements_effectues,
        "totaux": totaux,
    }


def consulter_stock_catalogue(
    clean_phone: str,
    ob_state: Dict[str, Any],
    terme_filtre: str = "",
    include_historique: bool = True,
) -> Dict[str, Any]:
    """Répond aux questions sur les stocks : disponibilité produit, valeur globale, alertes, historique."""
    articles, historique, _ = charger_catalogue_stock(ob_state)
    totaux = calculer_totaux_catalogue(articles)
    filtre_norm = _norm_texte(terme_filtre)

    if filtre_norm:
        matches = [
            a for a in articles
            if filtre_norm in (a.get("nom_normalise") or "")
            or all(t in (a.get("nom_normalise") or "") for t in _tokens_produit(filtre_norm))
        ]
        if not matches:
            art_u, cands, _ = _trouver_correspondance_article(articles, terme_filtre)
            matches = [art_u] if art_u else cands
    else:
        matches = articles

    ruptures = [a for a in articles if float(a.get("quantite") or 0.0) <= 0]
    faibles = [
        a for a in articles
        if 0 < float(a.get("quantite") or 0.0) <= float(a.get("seuil_alerte") if a.get("seuil_alerte") is not None else 3)
    ]

    return {
        "totaux": totaux,
        "articles_correspondants": [
            {
                "id": a["id"],
                "produit": a["produit"],
                "categorie": a.get("categorie") or "",
                "quantite": a["quantite"],
                "unite": a.get("unite", "unité"),
                "mode_vente": a.get("mode_vente", "NON_PRECISE"),
                "equivalent_detail": _formater_equivalent_stock(a),
                "rentabilite_detail": calculer_rentabilite_detail(a) if a.get("mode_vente") == "DETAIL" else None,
                "prix_achat_unitaire": a["prix_achat_unitaire"],
                "prix_vente_unitaire": a.get("prix_vente_unitaire"),
                "valeur_achat_ligne": int(round(float(a["quantite"] or 0) * float(a["prix_achat_unitaire"] or 0))),
            }
            for a in matches[:80]
        ],
        "alertes_rupture": [a["produit"] for a in ruptures[:15]],
        "alertes_stock_faible": [f"{a['produit']} ({a['quantite']} {a.get('unite', 'u')})" for a in faibles[:15]],
        "historique_recent": historique[:20] if include_historique else [],
        "table_url": build_inventaire_stock_url(clean_phone),
    }


def formater_resume_stock_contexte(ob_state: Dict[str, Any], limite: int = 30) -> str:
    """Produit un résumé compact à injecter dans le contexte du LLM."""
    articles, _, _ = charger_catalogue_stock(ob_state)
    if not articles:
        return "Aucun article enregistré dans le catalogue stock."
    totaux = calculer_totaux_catalogue(articles)
    def _fmt_pv_ctx(a: Dict[str, Any]) -> str:
        parts = []
        if a.get("prix_vente_unitaire"):
            parts.append(f"vente {a['prix_vente_unitaire']} F")
        if a.get("prix_vente_detail"):
            qb = a.get("quantite_base_detail") or 1
            ud = a.get("unite_detail") or "détail"
            parts.append(f"détail {a['prix_vente_detail']} F/{qb} {ud}")
        return (" / " + " | ".join(parts)) if parts else ""
    lignes = [
        f"{a['produit']}: {a['quantite']} {a.get('unite', 'u')}"
        + (f" ({_formater_equivalent_stock(a)})" if _formater_equivalent_stock(a) else "")
        + f" @ achat {a['prix_achat_unitaire']} F"
        + _fmt_pv_ctx(a)
        for a in articles[:limite]
    ]
    if len(articles) > limite:
        lignes.append(f"... (+{len(articles) - limite} autres articles)")
    return (
        f"CATALOGUE STOCK : {totaux['nb_references']} ref(s), valeur achat totale = {totaux['valeur_achat_totale_fcfa']:,} FCFA"
        + (f", CA potentiel = {totaux['ca_potentiel_fcfa']:,} FCFA" if totaux.get("ca_potentiel_fcfa") else "")
        + f", ruptures={totaux['nb_rupture']}, faibles={totaux['nb_stock_faible']}.\n"
        + " | ".join(lignes)
    )


def _deviner_nature_et_exemples_produit(nom: str, unite: str) -> Dict[str, str]:
    """
    Adapte les exemples d'unités au type réel du produit :
    - Produits solides / poudre / grains (farine, riz, sucre...) -> gramme / kilo (JAMAIS litre).
    - Produits liquides (huile, lait liquide, jus, bidon, bouteille...) -> litre / millilitre.
    - Produits conditionnés en pièces (carton de savon, paquet de stylos...) -> pièce / unité.
    """
    nom_n = _norm_texte(nom)
    u_n = normaliser_unite(unite or "unité")

    mots_poids = (
        "farine", "riz", "sucre", "mil", "mais", "sorgho", "ble", "niebe", "haricot",
        "arachide", "couscous", "semoule", "manioc", "gari", "attieke", "cafe", "the",
        "sel", "poivre", "piment", "oignon", "pomme de terre", "poudre", "ciment",
        "charbon", "engrais", "macaroni", "spaghetti", "pates", "beurre", "cereale",
        "lait en poudre", "gloria en poudre", "vitalait poudre",
    )
    mots_liquides = (
        "huile", "eau", "lait", "jus", "boisson", "sirop", "essence", "gasoil", "gazoil",
        "carburant", "miel", "vinaigre", "javel", "shampoing", "parfum", "peinture",
        "solvant", "yaourt", "bissap", "bouye", "gingembre", "ditakh", "vin", "biere",
        "vinaigrette", "mayonnaise liquide",
    )

    est_poids_explicite = any(k in nom_n for k in mots_poids) or bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:kg|g|gr|kilo)\b", nom_n))
    est_liquide_explicite = any(k in nom_n for k in mots_liquides) or bool(re.search(r"\b\d+(?:[.,]\d+)?\s*(?:l|litre|ml|cl)\b", nom_n))

    if u_n in {"bidon", "bouteille", "flacon", "fut", "litre", "ml", "cl"} or (est_liquide_explicite and not est_poids_explicite):
        return {
            "nature": "LIQUIDE",
            "mode_ex": "au litre, demi-litre ou millilitre",
            "contenance_ex": "de litres ou millilitres",
            "unite_det_ex": "en litres, en demi-litres, au quart ou en millilitres",
            "prix_ex": "500 francs le quart de litre",
        }
    if u_n in {"sac", "kg", "g", "seau"} or est_poids_explicite:
        return {
            "nature": "POIDS_VRAC",
            "mode_ex": "au gramme ou au kilo",
            "contenance_ex": "de kilos ou grammes",
            "unite_det_ex": "en grammes, en kilos ou au pot",
            "prix_ex": "500 francs les 250 grammes",
        }
    return {
        "nature": "PIECES",
        "mode_ex": "à la pièce ou à l'unité",
        "contenance_ex": "de pièces ou unités",
        "unite_det_ex": "à la pièce, au sachet ou à la boîte",
        "prix_ex": "100 francs la pièce",
    }


def _texte_question_pour_item(q_item: Dict[str, Any], num: int, total: int) -> str:
    typ = q_item.get("type_question")
    nom = q_item.get("produit") or "ce produit"
    u = q_item.get("unite") or "unité"
    qte = q_item.get("quantite") or ""
    ex = _deviner_nature_et_exemples_produit(nom, u)

    if typ == "PRIX_ACHAT":
        return f"Question {num} sur {total} : Pour {nom} ({qte} {u}), quel est le prix d'achat d'un(e) seul(e) {u} (ou précisez si vous donnez le prix total du lot) ?"
    if typ == "PORTEE_PRIX_ACHAT":
        pa_s = _parse_nombre(q_item.get("prix_achat_saisi"))
        pa_fmt = f"{int(round(pa_s)):,}".replace(",", " ") if pa_s is not None else ""
        qte_fmt = _clean_float_display(qte) if qte else ""
        return (
            f"Question {num} sur {total} : Pour {nom} ({qte_fmt} {u}), les {pa_fmt} francs, "
            f"c'est le prix d'achat d'un seul {u}, ou le prix total pour les {qte_fmt} {u} ?"
        )
    if typ == "MODE_VENTE":
        return (
            f"Question {num} sur {total} : Pour {nom} ({qte} {u}), "
            f"est-ce que vous vendez le {u} en entier, ou vous puisez dessus au détail ({ex['mode_ex']}) ?"
        )
    if typ == "CONTENANCE":
        return (
            f"Question {num} sur {total} : Pour {nom}, combien {ex['contenance_ex']} contient un {u} ?"
        )
    if typ == "UNITE_DETAIL":
        return (
            f"Question {num} sur {total} : Quand vous puisez sur {nom}, dans quelle petite unité vendez-vous (par exemple {ex['unite_det_ex']}) ?"
        )
    if typ == "PRIX_DETAIL":
        u_det = q_item.get("unite_detail") or "petite unité"
        u_det_n = normaliser_unite(u_det)
        if u_det_n in {"litre", "ml", "cl"}:
            ex_p = "1 500 francs le litre ou 500 francs le quart de litre"
        elif u_det_n in {"g", "kg"}:
            ex_p = "500 francs les 250 grammes"
        else:
            ex_p = ex["prix_ex"]
        return (
            f"Question {num} sur {total} : À quel prix vendez-vous {nom} par {u_det} (ex. {ex_p}) ? Vous pouvez aussi dire pas encore."
        )
    return f"Question {num} sur {total} : Précisez pour {nom}."


def _questions_manquantes_article(art: Dict[str, Any]) -> List[Dict[str, Any]]:
    qs: List[Dict[str, Any]] = []
    u = normaliser_unite(art.get("unite") or "unité")
    q_val = _parse_nombre(art.get("quantite")) or 0.0
    if art.get("prix_achat_ambigue") and q_val > 1.0:
        qs.append({
            "type_question": "PORTEE_PRIX_ACHAT",
            "produit_id": art["id"],
            "produit": art["produit"],
            "quantite": art.get("quantite"),
            "unite": u,
            "prix_achat_saisi": art.get("prix_achat_saisi_brut") or art.get("prix_achat_unitaire"),
        })
    mv = art.get("mode_vente") or "NON_PRECISE"
    if mv == "NON_PRECISE" and u in UNITES_FRACTIONNABLES:
        qs.append({
            "type_question": "MODE_VENTE",
            "produit_id": art["id"],
            "produit": art["produit"],
            "quantite": art.get("quantite"),
            "unite": u,
        })
        return qs
    if mv == "DETAIL":
        cont_v, cont_u = _inferer_contenance(art)
        has_cont = bool(_parse_nombre(art.get("contenance_par_unite")) or cont_v)
        if not has_cont and u not in {"kg", "g", "litre", "ml", "cl"}:
            qs.append({
                "type_question": "CONTENANCE",
                "produit_id": art["id"],
                "produit": art["produit"],
                "quantite": art.get("quantite"),
                "unite": u,
            })
        if not art.get("unite_detail"):
            qs.append({
                "type_question": "UNITE_DETAIL",
                "produit_id": art["id"],
                "produit": art["produit"],
                "quantite": art.get("quantite"),
                "unite": u,
            })
        pv_det_num = _parse_nombre(art.get("prix_vente_detail"))
        if (pv_det_num is None or pv_det_num <= 0) and not art.get("skip_prix_detail"):
            qs.append({
                "type_question": "PRIX_DETAIL",
                "produit_id": art["id"],
                "produit": art["produit"],
                "quantite": art.get("quantite"),
                "unite": u,
                "unite_detail": art.get("unite_detail"),
            })
    return qs


def preparer_file_questions_stock(
    clean_phone: str,
    ob_state: Dict[str, Any],
    update_ob_fn: Callable[[str, str, Any], Any],
    article_ids_cibles: Optional[List[str]] = None,
    manquants: Optional[List[Dict[str, Any]]] = None,
    operation_type: str = "INITIAL",
) -> Optional[Dict[str, Any]]:
    """
    Construit la file ordonnée des questions (1 par 1) suite à une saisie stock,
    et enregistre l'état ATTENTE_PRET ('Combien de questions + Êtes-vous prêt ?').
    """
    articles, _, _ = charger_catalogue_stock(ob_state)
    cible_set = set(article_ids_cibles) if article_ids_cibles is not None else None
    questions: List[Dict[str, Any]] = []
    op_q = str(operation_type or "INITIAL").upper().strip()

    for m in (manquants or []):
        if "prix_achat_unitaire" in (m.get("champs_manquants") or []):
            u_m = normaliser_unite(m.get("unite") or "unité")
            questions.append({
                "type_question": "PRIX_ACHAT",
                "produit": m.get("produit"),
                "quantite": m.get("quantite_detectee"),
                "unite": u_m,
                "prix_vente_detecte": m.get("prix_vente_detecte"),
                "operation_type": op_q,
            })
            if u_m in UNITES_FRACTIONNABLES and not m.get("prix_vente_detecte"):
                questions.append({
                    "type_question": "MODE_VENTE",
                    "produit": m.get("produit"),
                    "quantite": m.get("quantite_detectee"),
                    "unite": u_m,
                    "operation_type": op_q,
                    "_from_manquant": True,
                })

    for a in articles:
        if cible_set is not None and a["id"] not in cible_set:
            continue
        questions.extend(_questions_manquantes_article(a))

    questions = _filtrer_et_reconcilier_questions(questions, articles)

    if not questions:
        update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, None)
        return None

    import time as _t_stk
    state_q = {
        "status": "ATTENTE_PRET",
        "questions": questions,
        "index": 0,
        "total": len(questions),
        "ts": _t_stk.time(),
    }
    update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, state_q)
    return state_q


def _trouver_article_pour_question(q_item: Dict[str, Any], articles: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    pid = q_item.get("produit_id")
    if pid:
        a = next((x for x in articles if x.get("id") == pid), None)
        if a is not None:
            return a
    p_nom = str(q_item.get("produit") or "").strip()
    if p_nom:
        a_m, _, _ = _trouver_correspondance_article(articles, p_nom, q_item.get("unite"))
        if a_m is not None:
            return a_m
        p_norm = _norm_texte(p_nom)
        for x in articles:
            if _norm_texte(x.get("produit") or "") == p_norm:
                return x
    return None


def _est_question_deja_satisfaite(q_item: Dict[str, Any], articles: List[Dict[str, Any]]) -> bool:
    """Vérifie si une question en file est déjà résolue dans le catalogue réel."""
    art = _trouver_article_pour_question(q_item, articles)
    if art is None:
        return False
    typ = q_item.get("type_question")
    u = normaliser_unite(art.get("unite") or q_item.get("unite") or "unité")
    mv = (art.get("mode_vente") or "NON_PRECISE").upper()
    if typ == "PRIX_ACHAT":
        pa = _parse_nombre(art.get("prix_achat_unitaire"))
        return pa is not None and pa > 0
    if typ == "PORTEE_PRIX_ACHAT":
        return not bool(art.get("prix_achat_ambigue"))
    if typ == "MODE_VENTE":
        return mv in {"ENTIER", "DETAIL"} or (u not in UNITES_FRACTIONNABLES)
    if typ == "CONTENANCE":
        if mv == "ENTIER" or u in {"kg", "g", "litre", "ml", "cl"}:
            return True
        cont_v, _ = _inferer_contenance(art)
        return bool(_parse_nombre(art.get("contenance_par_unite")) or cont_v)
    if typ == "UNITE_DETAIL":
        return mv == "ENTIER" or bool(art.get("unite_detail"))
    if typ == "PRIX_DETAIL":
        pv_det_num = _parse_nombre(art.get("prix_vente_detail"))
        return mv == "ENTIER" or (pv_det_num is not None and pv_det_num > 0) or bool(art.get("skip_prix_detail"))
    return False


def _filtrer_et_reconcilier_questions(questions: List[Dict[str, Any]], articles: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Supprime les questions déjà satisfaites et les doublons tout en conservant l'ordre."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for q in (questions or []):
        if _est_question_deja_satisfaite(q, articles):
            continue
        art = _trouver_article_pour_question(q, articles)
        if art is not None and not q.get("produit_id"):
            q = dict(q)
            q["produit_id"] = art.get("id")
        key = (q.get("produit_id") or _norm_texte(q.get("produit") or ""), q.get("type_question"))
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


def traiter_reponse_question_stock(
    clean_phone: str,
    ob_state: Dict[str, Any],
    update_ob_fn: Callable[[str, str, Any], Any],
    action: str = "REPONDRE",
    mode_vente: Optional[str] = None,
    contenance_par_unite: Any = None,
    unite_detail: Optional[str] = None,
    prix_achat_unitaire: Any = None,
    prix_vente_unitaire: Any = None,
    prix_vente_detail: Any = None,
    quantite_base_detail: Any = None,
    prix_achat_portee: Optional[str] = None,
    pas_encore_prix: bool = False,
) -> Dict[str, Any]:
    """
    Gère le dialogue séquentiel 1 question par message/note vocale :
    - PRET : démarre et renvoie uniquement la question 1/N.
    - ANNULER : clôt proprement la file d'attente.
    - REPONDRE : applique la réponse sur la question courante, insère d'éventuelles
      sous-questions de détail, et renvoie la PROCHAINE question unique (ou fin + bilan).
    """
    pq = ob_state.get(KEY_STOCK_QUESTIONS)
    if not isinstance(pq, dict) or not pq.get("questions"):
        return {"status": "AUCUNE_QUESTION", "message": "Aucune question en attente sur le stock."}

    act = str(action or "REPONDRE").upper().strip()
    questions = list(pq.get("questions") or [])
    idx = int(pq.get("index") or 0)

    if act == "ANNULER":
        update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, None)
        return {"status": "ANNULE", "questions_restantes": 0}

    articles, historique, meta = charger_catalogue_stock(ob_state)

    # Réconcilier immédiatement les questions restantes [idx:] avec les réponses déjà enregistrées dans le catalogue !
    prefix_done = questions[:idx]
    rest_clean = _filtrer_et_reconcilier_questions(questions[idx:], articles)
    if len(rest_clean) != len(questions[idx:]):
        questions = prefix_done + rest_clean
        pq["questions"] = questions
        pq["total"] = len(questions)
        if idx >= len(questions):
            update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, None)
            return {
                "status": "TERMINE",
                "total": len(questions),
                "questions_restantes": 0,
                "restantes_apres_courante": 0,
            }
        update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, pq)

    def _resumer_restantes(q_list: List[Dict[str, Any]], start_idx: int) -> List[str]:
        return [
            f"{q.get('produit')} ({q.get('type_question')})"
            for q in q_list[start_idx:]
        ]

    if act == "STATUT":
        if idx >= len(questions):
            return {"status": "TERMINE", "questions_restantes": 0, "total": len(questions)}
        return {
            "status": "QUESTION_SUIVANTE",
            "numero": idx + 1,
            "total": len(questions),
            "questions_restantes": len(questions) - idx,
            "restantes_apres_courante": max(0, len(questions) - (idx + 1)),
            "liste_restante": _resumer_restantes(questions, idx),
            "question_texte": _texte_question_pour_item(questions[idx], idx + 1, len(questions)),
            "question": questions[idx],
        }

    if act == "PRET" or pq.get("status") == "ATTENTE_PRET":
        if act == "PRET" or (mode_vente is None and contenance_par_unite is None and not unite_detail and prix_achat_unitaire is None and prix_vente_detail is None and not prix_achat_portee and not pas_encore_prix):
            pq["status"] = "EN_COURS"
            pq["index"] = idx
            pq["total"] = len(questions)
            update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, pq)
            return {
                "status": "QUESTION_SUIVANTE",
                "numero": idx + 1,
                "total": len(questions),
                "questions_restantes": len(questions) - idx,
                "restantes_apres_courante": max(0, len(questions) - (idx + 1)),
                "liste_restante": _resumer_restantes(questions, idx),
                "question_texte": _texte_question_pour_item(questions[idx], idx + 1, len(questions)),
                "question": questions[idx],
            }

    if idx >= len(questions):
        update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, None)
        return {"status": "TERMINE", "questions_restantes": 0, "restantes_apres_courante": 0}

    q_cur = questions[idx]
    typ = q_cur.get("type_question")
    art = _trouver_article_pour_question(q_cur, articles)

    sous_questions: List[Dict[str, Any]] = []
    if typ == "PORTEE_PRIX_ACHAT" and art is not None:
        p_choice = str(prix_achat_portee or "").upper().strip()
        if p_choice not in {"UNITAIRE", "TOTAL"}:
            return {
                "status": "PRECISION_REQUISE",
                "question_texte": f"Précisez si ce prix correspond à 1 {art.get('unite') or 'unité'} (unitaire) ou au prix total de tout le lot.",
            }
        brut = _parse_nombre(q_cur.get("prix_achat_saisi") or art.get("prix_achat_saisi_brut") or art.get("prix_achat_unitaire")) or 0.0
        q_art = float(art.get("quantite") or 1.0)
        if p_choice == "TOTAL" and q_art > 0:
            pa_corr = _clean_float_display(brut / q_art)
            art["prix_achat_unitaire"] = pa_corr
            _ajouter_mouvement(historique, "CORRECTION", art, q_art, q_art, "WHATSAPP_QUESTION", note=f"Prix d'achat total {int(round(brut))} F -> {pa_corr} F / {art.get('unite') or 'u'}")
        art["prix_achat_portee"] = p_choice
        art["prix_achat_ambigue"] = False
        art.pop("prix_achat_saisi_brut", None)
        art["updated_at"] = _now_iso()
        sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
        sous_questions = _questions_manquantes_article(art)
    elif typ == "PRIX_ACHAT":
        pa_new = _parse_nombre(prix_achat_unitaire)
        if pa_new is None or pa_new < 0:
            return {
                "status": "PRECISION_REQUISE",
                "question_texte": f"Il me faut le prix d'achat exact en FCFA pour {q_cur.get('produit')}.",
            }
        p_choice = str(prix_achat_portee or "UNITAIRE").upper().strip()
        if p_choice not in {"UNITAIRE", "TOTAL", "NON_PRECISE"}:
            p_choice = "UNITAIRE"
        res_p = ajouter_ou_maj_articles_stock(
            clean_phone, ob_state,
            [{
                "produit": q_cur.get("produit"),
                "quantite": q_cur.get("quantite") or 1,
                "unite": q_cur.get("unite") or "unité",
                "prix_achat_unitaire": pa_new,
                "prix_achat_portee": p_choice,
                "prix_vente_unitaire": q_cur.get("prix_vente_detecte"),
                "mode_vente": mode_vente or "NON_PRECISE",
            }],
            operation_type=str(q_cur.get("operation_type") or "INITIAL").upper(), source="WHATSAPP_QUESTION", update_ob_fn=update_ob_fn,
        )
        cands_p = (res_p.get("enregistres") or []) + (res_p.get("mis_a_jour") or [])
        if cands_p:
            articles_after, _, _ = charger_catalogue_stock(ob_state)
            art_created = next((x for x in articles_after if x.get("id") == cands_p[0]["id"]), None)
            if not art_created:
                art_created = {
                    "id": cands_p[0]["id"],
                    "produit": cands_p[0]["produit"],
                    "quantite": cands_p[0]["quantite"],
                    "unite": cands_p[0]["unite"],
                    "mode_vente": mode_vente or ("ENTIER" if q_cur.get("prix_vente_detecte") and normaliser_unite(cands_p[0]["unite"]) not in UNITES_FRACTIONNABLES else "NON_PRECISE"),
                }
            articles = articles_after
            art = art_created
            sous_questions = _questions_manquantes_article(art_created)
    elif art is not None:
        old_u_det = normaliser_unite(art.get("unite_detail")) if art.get("unite_detail") else None
        mv_in = str(mode_vente or "").upper().strip()
        c_val = _parse_nombre(contenance_par_unite)
        new_u_det = normaliser_unite(unite_detail) if (unite_detail and str(unite_detail).strip()) else None
        if mv_in in {"ENTIER", "DETAIL"}:
            art["mode_vente"] = mv_in
        elif new_u_det or (c_val and c_val > 0):
            # Si le commerçant précise une unité de détail (ex. "je vends par litre") sans que le LLM passe mode_vente="DETAIL"
            art["mode_vente"] = "DETAIL"
        if c_val and c_val > 0:
            art["contenance_par_unite"] = _clean_float_display(c_val)
        if new_u_det:
            art["unite_detail"] = new_u_det
        pv_ent = _parse_nombre(prix_vente_unitaire)
        if pv_ent is not None and pv_ent > 0:
            art["prix_vente_unitaire"] = _clean_float_display(pv_ent)
        pv_det = _parse_nombre(prix_vente_detail)
        if pv_det is not None and pv_det > 0:
            art["prix_vente_detail"] = _clean_float_display(pv_det)
        elif (
            art.get("mode_vente") == "DETAIL"
            and (mv_in == "DETAIL" or (new_u_det and new_u_det != old_u_det) or typ in {"MODE_VENTE", "UNITE_DETAIL", "CONTENANCE"})
            and not pas_encore_prix
        ):
            # Toujours demander explicitement le prix au détail si l'utilisateur vient d'indiquer une vente au détail sans préciser le prix de cette petite unité
            art.pop("skip_prix_detail", None)
            if mv_in == "DETAIL" or (new_u_det and new_u_det != old_u_det):
                art["prix_vente_detail"] = None
        qbd = _parse_nombre(quantite_base_detail)
        if qbd is not None and qbd > 0:
            art["quantite_base_detail"] = _clean_float_display(qbd)
        if pas_encore_prix:
            art["skip_prix_detail"] = True
        art["updated_at"] = _now_iso()
        sauvegarder_catalogue_stock(clean_phone, articles, historique, meta, update_ob_fn)
        sous_questions = _questions_manquantes_article(art)

    # Recalcul exact des questions restantes (prune doublons et questions déjà satisfaites)
    next_idx = idx + 1
    if art is not None:
        cible_pid = art.get("id")
        cible_pnorm = _norm_texte(art.get("produit") or q_cur.get("produit") or "")
        queue_apres = [
            q for q in questions[next_idx:]
            if not (
                (cible_pid and q.get("produit_id") == cible_pid)
                or (not q.get("produit_id") and cible_pnorm and _norm_texte(q.get("produit") or "") == cible_pnorm)
            )
        ]
        questions = questions[:next_idx] + _filtrer_et_reconcilier_questions(list(sous_questions) + queue_apres, articles)
    else:
        questions = questions[:next_idx] + _filtrer_et_reconcilier_questions(questions[next_idx:], articles)

    if next_idx < len(questions):
        pq["status"] = "EN_COURS"
        pq["questions"] = questions
        pq["index"] = next_idx
        pq["total"] = len(questions)
        update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, pq)
        restantes_incl = len(questions) - next_idx
        restantes_apres = max(0, len(questions) - (next_idx + 1))
        return {
            "status": "QUESTION_SUIVANTE",
            "numero": next_idx + 1,
            "total": len(questions),
            "questions_restantes": restantes_incl,
            "restantes_apres_courante": restantes_apres,
            "liste_restante": _resumer_restantes(questions, next_idx),
            "question_texte": _texte_question_pour_item(questions[next_idx], next_idx + 1, len(questions)),
            "question": questions[next_idx],
            "rentabilite_precedente": calculer_rentabilite_detail(art) if (art and art.get("mode_vente") == "DETAIL") else None,
        }

    update_ob_fn(clean_phone, KEY_STOCK_QUESTIONS, None)
    return {
        "status": "TERMINE",
        "total": len(questions),
        "questions_restantes": 0,
        "restantes_apres_courante": 0,
        "rentabilite_derniere": calculer_rentabilite_detail(art) if (art and art.get("mode_vente") == "DETAIL") else None,
    }


def _calculer_ca_instant_t(txs_rows: Optional[List[Dict[str, Any]]], annee: int) -> int:
    """Calcule le Chiffre d'Affaires réel encaissé/facturé à l'instant t pour l'année donnée."""
    yr_prefix = f"{annee}-"
    ca_tot = 0
    for t in (txs_rows or []):
        dt_s = str(t.get("date_operation") or t.get("created_at") or "").strip()
        if dt_s and not dt_s.startswith(yr_prefix):
            continue
        flux = str(t.get("type_flux") or "").upper()
        cpt = str(t.get("compte_syscohada") or "")
        src = str(t.get("source_paiement") or "").upper()
        est_pro = t.get("est_professionnel", True)
        if isinstance(est_pro, int):
            est_pro = bool(est_pro)
        if not est_pro:
            continue
        if src in ("CREDIT", "A_CREDIT", "CARNET", "PATRIMOINE", "INVENTAIRE", "APUREMENT_OD"):
            continue
        if cpt.startswith(("585", "521", "571", "104", "108")):
            continue
        if cpt.startswith("7") or (flux == "ENTREE" and not cpt.startswith(("1", "2", "3", "4", "5", "6"))):
            ca_tot += int(round(float(t.get("montant_fcfa") or 0)))
    return ca_tot


def calculer_fiche_inventaire_annuel(
    ob_state: Dict[str, Any],
    txs_rows: Optional[List[Dict[str, Any]]] = None,
    annee: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Construit la Fiche d'Inventaire Annuel à l'instant t (à n'importe quel moment de l'année).
    Colonnes : Réf/Code, Désignation, Unité, Stock Initial, Total Achats (Entrées),
    Total Ventes (Sorties), Stock Final, Prix d'achat unitaire, Valeur du stock restant,
    CA produit vendu, Bénéfice sur produit vendu.
    """
    now_dk = datetime.now()
    yr = int(annee or now_dk.year)
    yr_prefix = f"{yr}-"
    date_arrete_fr = now_dk.strftime("%d/%m/%Y")
    heure_arrete = now_dk.strftime("%H:%M")

    articles, historique, _ = charger_catalogue_stock(ob_state)

    # Indexer les mouvements de l'année par produit_id et par nom normalisé
    mvt_by_pid: Dict[str, List[Dict[str, Any]]] = {}
    mvt_by_nom: Dict[str, List[Dict[str, Any]]] = {}
    for h in (historique or []):
        dt_h = str(h.get("date") or "").strip()
        if dt_h and not dt_h.startswith(yr_prefix):
            continue
        pid_h = str(h.get("produit_id") or "").strip()
        nom_h = _norm_texte(h.get("produit") or "")
        if pid_h:
            mvt_by_pid.setdefault(pid_h, []).append(h)
        if nom_h:
            mvt_by_nom.setdefault(nom_h, []).append(h)

    lignes: List[Dict[str, Any]] = []
    tot_stock_init = 0.0
    tot_achats = 0.0
    tot_ventes = 0.0
    tot_stock_final = 0.0
    tot_valeur_restante = 0
    tot_ca_produits = 0
    tot_benefice_produits = 0

    for idx, art in enumerate(articles, start=1):
        code = f"PRD-{idx:02d}"
        pid = str(art.get("id") or "").strip()
        nom = str(art.get("produit") or f"Article {idx}").strip()
        unite = str(art.get("unite") or "unité").strip()
        stock_final = float(art.get("quantite") or 0.0)
        pa_u = float(art.get("prix_achat_unitaire") or 0.0)
        pv_u = _parse_nombre(art.get("prix_vente_unitaire"))
        if (pv_u is None or pv_u <= 0) and art.get("mode_vente") == "DETAIL" and art.get("prix_vente_detail"):
            cont_v, _ = _inferer_contenance(art)
            if cont_v and cont_v > 0:
                pv_u = float(art["prix_vente_detail"]) * float(cont_v) / float(art.get("quantite_base_detail") or 1.0)

        mvts = mvt_by_pid.get(pid) or mvt_by_nom.get(_norm_texte(nom)) or []
        q_init_mvt = 0.0
        has_init_mvt = False
        q_achats = 0.0
        q_ventes = 0.0
        ca_mvt = 0.0
        has_ca_mvt = False

        for m in mvts:
            tm = str(m.get("type_mouvement") or "").upper().strip()
            qd = float(m.get("quantite_delta") or 0.0)
            if tm in ("ENTREE", "ACHAT", "REAPPROVISIONNEMENT"):
                if qd > 0:
                    q_achats += qd
            elif tm in ("VENTE_SORTIE", "SORTIE", "VENTE"):
                q_v_m = abs(qd)
                q_ventes += q_v_m
                mv_ca = _parse_nombre(m.get("montant_vente_fcfa"))
                if mv_ca is not None and mv_ca > 0:
                    ca_mvt += float(mv_ca)
                    has_ca_mvt = True
                elif pv_u and pv_u > 0:
                    ca_mvt += q_v_m * float(pv_u)
                    has_ca_mvt = True

        # Garantir l'identité comptable exacte : Stock Final = Stock Initial + Achats - Ventes
        # (évite de cumuler les ré-enregistrements répétés de type INITIAL dans l'historique)
        stock_initial = max(0.0, stock_final - q_achats + q_ventes)

        valeur_restante = int(round(stock_final * pa_u))
        if has_ca_mvt:
            ca_prod = int(round(ca_mvt))
        elif q_ventes > 0 and pv_u and pv_u > 0:
            ca_prod = int(round(q_ventes * float(pv_u)))
        else:
            ca_prod = 0

        cout_vendu = int(round(q_ventes * pa_u))
        benef_prod = (ca_prod - cout_vendu) if ca_prod > 0 else 0

        tot_stock_init += stock_initial
        tot_achats += q_achats
        tot_ventes += q_ventes
        tot_stock_final += stock_final
        tot_valeur_restante += valeur_restante
        tot_ca_produits += ca_prod
        tot_benefice_produits += benef_prod

        lignes.append({
            "code": code,
            "produit_id": pid,
            "produit": nom,
            "unite": unite,
            "stock_initial": _clean_float_display(stock_initial),
            "total_achats": _clean_float_display(q_achats),
            "total_ventes": _clean_float_display(q_ventes),
            "stock_final": _clean_float_display(stock_final),
            "prix_achat_unitaire": int(round(pa_u)),
            "valeur_stock_restant": valeur_restante,
            "ca_produit_vendu": ca_prod,
            "benefice_produit_vendu": benef_prod,
        })

    ca_instant_t = _calculer_ca_instant_t(txs_rows, yr)
    return {
        "annee": yr,
        "date_arrete_fr": date_arrete_fr,
        "heure_arrete": heure_arrete,
        "titre": f"Inventaire à ce jour de l'année {yr} — Arrêté au {date_arrete_fr}",
        "sous_titre": f"Situation arrêtée le {date_arrete_fr} à {heure_arrete} (à l'instant t)",
        "nb_references": len(lignes),
        "lignes": lignes,
        "totaux": {
            "stock_initial": _clean_float_display(tot_stock_init),
            "total_achats": _clean_float_display(tot_achats),
            "total_ventes": _clean_float_display(tot_ventes),
            "stock_final": _clean_float_display(tot_stock_final),
            "valeur_stock_restant_fcfa": tot_valeur_restante,
            "ca_produits_fcfa": tot_ca_produits,
            "benefice_produits_fcfa": tot_benefice_produits,
            "ca_instant_t_fcfa": ca_instant_t,
        },
    }
