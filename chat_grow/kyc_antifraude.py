"""
Module Anti-Fraude & KYC Identité Gérant (Pilier 1 — SYSCOHADA Growth)
Couvre les 6 procédures anti-fraude :
  1. Validation stricte du type de pièce & détection anti-montage (Photoshop/Canva)
  2. Détection automatique « Société déguisée en Entreprise Individuelle » (RCCM -B-, SARL/SAS...)
  3. Contrôle croisé multi-pièces (NINEA <-> RCCM <-> Attestation de capital)
  4. Anti-doublon & unicité cryptographique inter-comptes (SHA-256, NINEA, RCCM, CNI)
  5. KYC biométrique du gérant sur WhatsApp : CNI/Passeport + Selfie en direct (liveness + Face Match + Name Match)
  6. Verrouillage comptable du capital Société tant que l'attestation probante n'est pas certifiée
"""
import os
import re
import json
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


FORMES_SOCIETES = ("SUARL", "SARL", "SASU", "SAS", "SA", "SNC", "SCS", "SCI", "GIE")
STOPWORDS_NOMS = {
    "ets", "etablissement", "etablissements", "ste", "societe", "entreprise", "individuelle",
    "sarl", "sas", "sasu", "suarl", "sa", "snc", "scs", "gie", "commerce", "general",
    "services", "service", "distribution", "groupe", "group", "m", "mme", "monsieur", "madame",
    "de", "du", "des", "la", "le", "les", "et", "a", "au", "aux", "senegal", "dakar",
}


def normaliser_texte_identite(txt: Optional[str]) -> str:
    """Supprime accents, ponctuation et espaces superflus pour comparer proprement noms/identifiants."""
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-zA-Z0-9\s]", " ", s).lower()
    return re.sub(r"\s+", " ", s).strip()


def _tokens_significatifs(txt: Optional[str]) -> set:
    norm = normaliser_texte_identite(txt)
    return {t for t in norm.split() if len(t) >= 2 and t not in STOPWORDS_NOMS}


def normaliser_identifiant_alphanum(val: Optional[str]) -> str:
    s = re.sub(r"[^A-Z0-9]", "", str(val or "").upper())
    if s in ("", "NONE", "NULL", "NONIDENTIFIE", "NONRENSEIGNE", "ENCOURS"):
        return ""
    return s


def _nettoyer_ocr_boilerplate_societes(ocr_up: str) -> str:
    """Supprime les mentions institutionnelles contenant 'SA' (ex: APIX '...GRANDS TRAVAUX SA') avant détection de forme sociale."""
    if not ocr_up:
        return ""
    cleaned = re.sub(
        r"AGENCE\s+POUR\s+LA\s+PROMOTION\s+DE\s+L['’]?INVESTISSEMENT\s+ET\s+DES\s+GRANDS\s+TRAVAUX\s+S\.?A\.?",
        " ",
        ocr_up,
    )
    cleaned = re.sub(r"\bAPIX[\s\-]*S\.?A\.?\b", " ", cleaned)
    return cleaned


def detecter_societe_deguisee(
    statut_choisi: str,
    rccm: Optional[str] = None,
    forme_juridique: Optional[str] = None,
    texte_ocr: str = "",
) -> Dict[str, Any]:
    """
    Procédure 2 : Détecte une Société (SARL/SAS/SUARL/SA ou RCCM '-B-')
    qui tenterait de passer par le parcours 'Entreprise Individuelle' pour esquiver l'attestation de capital.
    """
    statut_up = str(statut_choisi or "EI").upper().strip()
    rccm_up = str(rccm or "").upper().strip()
    forme_up = str(forme_juridique or "").upper().strip()
    ocr_up = str(texte_ocr or "").upper()
    ocr_clean = _nettoyer_ocr_boilerplate_societes(ocr_up)

    is_rccm_b = bool(re.search(r"(?:^|[\s\-\.])20\d{2}[\s\-\.]?B[\s\-\.]?\d{2,}", rccm_up)) or ("-B-" in rccm_up)
    if not is_rccm_b and ocr_clean:
        is_rccm_b = bool(re.search(r"\bSN[\s\-\.]?[A-Z]{2,4}[\s\-\.]?20\d{2}[\s\-\.]?B[\s\-\.]?\d{2,8}\b", ocr_clean))

    is_rccm_a = bool(re.search(r"(?:^|[\s\-\.])20\d{2}[\s\-\.]?A[\s\-\.]?\d{2,}", rccm_up)) or ("-A-" in rccm_up)
    if not is_rccm_a and ocr_clean:
        is_rccm_a = bool(re.search(r"\bSN[\s\-\.]?[A-Z]{2,4}[\s\-\.]?20\d{2}[\s\-\.]?A[\s\-\.]?\d{2,8}\b", ocr_clean))

    est_ei_explicite = ("ENTREPRISE INDIVIDUELLE" in forme_up) or ("PERSONNE PHYSIQUE" in forme_up)

    forme_detectee = None
    # Règle OHADA absolue : un RCCM '-A-' (sans '-B-') est juridiquement une Personne Physique (EI).
    # Les formulaires officiels RCCM/APIX impriment souvent des cases non cochées "SARL / SUARL / SAS / GIE" :
    # ne JAMAIS les prendre pour une société déguisée lorsque le RCCM est '-A-' ou que le régime est explicitement EI !
    for f in FORMES_SOCIETES:
        # Sur forme_juridique explicite (hors mention Entreprise Individuelle et hors RCCM -A- seul)
        if not est_ei_explicite and not (is_rccm_a and not is_rccm_b) and re.search(rf"\b{f}\b", forme_up):
            forme_detectee = f
            break
        # Sur le texte OCR brut : uniquement si ce n'est PAS un RCCM -A- seul ni une EI explicite
        if (is_rccm_a and not is_rccm_b) or (est_ei_explicite and not is_rccm_b):
            continue
        if f == "SA":
            if re.search(r"(?:SOCI[EÉ]T[EÉ]\s+ANONYME|(?:R[EÉ]GIME|FORME)\s+JURIDIQUE\s*[:\-]?\s*S\.?A\.?\b)", ocr_clean):
                forme_detectee = "SA"
                break
        elif re.search(rf"\b{f}\b", ocr_clean):
            forme_detectee = f
            break

    est_personne_morale = is_rccm_b or bool(forme_detectee)
    if statut_up == "EI" and est_personne_morale:
        motifs = []
        if is_rccm_b:
            motifs.append(f"RCCM de personne morale ('-B-') détecté ({rccm_up or 'dans OCR'})")
        if forme_detectee:
            motifs.append(f"Forme sociale '{forme_detectee}' détectée")
        return {
            "societe_deguisee": True,
            "statut_reel": "SOCIETE",
            "forme_detectee": forme_detectee or "Société",
            "motif": " ; ".join(motifs),
        }
    return {
        "societe_deguisee": False,
        "statut_reel": "SOCIETE" if (statut_up == "SOCIETE" or est_personne_morale) else "EI",
        "forme_detectee": forme_detectee or (forme_juridique or None),
        "motif": "",
    }


def valider_piece_officielle_stricte(
    type_attendu: str,
    infos_5: Optional[Dict[str, Any]] = None,
    vis_data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Procédure 1 : Validation stricte du type de pièce et détection anti-montage (Photoshop/Canva).
    Ne tolère aucun fallback aveugle sur une image quelconque (Wave, photo floue, facture, page blanche).
    """
    infos = infos_5 or {}
    vis = vis_data or {}
    tp_vis = str(vis.get("type_document") or "").upper()
    ocr_txt = str(infos.get("texte_ocr") or vis.get("texte_integral_ocr") or "")
    ocr_low = ocr_txt.lower()

    if tp_vis in ("CAPTURE_SOLDE_APP", "RELEVE_TABLEAU_WAVE_OM", "NOTIFICATION_PUSH", "MATERIEL_IMMOBILISATION", "STOCK_MARCHANDISES"):
        return {
            "valide": False,
            "statut_piece": "REJETE",
            "motif_rejet": (
                "Cette image ressemble à une capture Wave/OM ou à une photo d'opération courante, "
                "pas à un document officiel d'immatriculation."
            ),
            "alertes": ["PIECE_HORS_SUJET"],
        }

    score_auth = vis.get("score_authenticite")
    try:
        score_auth = int(score_auth) if score_auth is not None else 85
    except Exception:
        score_auth = 75
    indices_montage = bool(vis.get("indices_montage_suspect"))

    if type_attendu == "ATTESTATION_CAPITAL":
        est_att = bool(infos.get("is_attestation_capital") or vis.get("is_attestation_capital"))
        if not est_att:
            return {
                "valide": False,
                "statut_piece": "REJETE",
                "motif_rejet": (
                    "Ce document ne correspond pas à une attestation de dépôt / blocage de capital "
                    "ou DNSV délivrée par une banque, un notaire ou l'APIX/BCE."
                ),
                "alertes": ["PAS_UNE_ATTESTATION_CAPITAL"],
            }
        has_cachet = vis.get("has_cachet_tampon")
        has_sig = vis.get("has_signature")
        emetteur = str(vis.get("emetteur_officiel") or "").strip()
        alertes: List[str] = []
        if indices_montage:
            alertes.append("INDICE_MONTAGE_ATTESTATION")
        if has_cachet is False:
            alertes.append("ATTESTATION_SANS_CACHET")
        if has_sig is False:
            alertes.append("ATTESTATION_SANS_SIGNATURE")
        if score_auth < 70:
            alertes.append(f"SCORE_AUTHENTICITE_FAIBLE_{score_auth}")
        if not emetteur and not any(k in ocr_low for k in ["banque", "bank", "notaire", "me ", "maitre", "maître", "apix", "bce", "uba", "cba", "sgbs", "bhs", "boa", "ecobank", "bicis", "coris", "orabank"]):
            alertes.append("EMETTEUR_OFFICIEL_NON_IDENTIFIE")

        if alertes:
            return {
                "valide": True,
                "statut_piece": "A_VERIFIER_CABINET",
                "motif_rejet": None,
                "alertes": alertes,
            }
        return {"valide": True, "statut_piece": "VALIDE", "motif_rejet": None, "alertes": []}

    # type_attendu == "NINEA_RCCM" (ou document d'État d'onboarding pouvant contenir NINEA, RCCM ou Attestation)
    est_ninea_ou_rccm = bool(
        infos.get("is_ninea_document")
        or infos.get("is_attestation_capital")
        or infos.get("ninea")
        or infos.get("rccm")
        or vis.get("is_ninea_document")
        or tp_vis == "NINEA_RCCM"
    )
    if not est_ninea_ou_rccm:
        return {
            "valide": False,
            "statut_piece": "REJETE",
            "motif_rejet": (
                "Je ne reconnais pas de document officiel NINEA, RCCM ni d'attestation de capital sur cette photo "
                "(image floue, facture ou hors-sujet). Merci d'envoyer une photo nette ou le PDF original."
            ),
            "alertes": ["DOCUMENT_ETAT_NON_RECONNU"],
        }

    alertes_doc: List[str] = []
    if indices_montage or score_auth < 60:
        alertes_doc.append("INDICE_MONTAGE_DOCUMENT_ETAT")
    if infos.get("is_attestation_capital"):
        att_res = valider_piece_officielle_stricte("ATTESTATION_CAPITAL", infos_5=infos, vis_data=vis)
        if not att_res["valide"]:
            return att_res
        alertes_doc.extend(att_res["alertes"])

    statut_p = "A_VERIFIER_CABINET" if alertes_doc else "VALIDE"
    return {"valide": True, "statut_piece": statut_p, "motif_rejet": None, "alertes": alertes_doc}


def controler_coherence_inter_pieces(
    docs_acc: Optional[Dict[str, Any]],
    nouvelle_infos: Optional[Dict[str, Any]],
    capital_rccm_reference: int = 0,
) -> Dict[str, Any]:
    """
    Procédure 3 : Contrôle croisé entre pièces soumises (NINEA <-> RCCM <-> Attestation).
    Détecte le panachage Entreprise A + Entreprise B et les écarts de capital.
    """
    acc = docs_acc or {}
    new = nouvelle_infos or {}
    alertes: List[str] = []
    bloquant = False

    old_nin = normaliser_identifiant_alphanum(acc.get("ninea"))
    new_nin = normaliser_identifiant_alphanum(new.get("ninea"))
    if old_nin and new_nin and old_nin != new_nin:
        bloquant = True
        alertes.append(f"CONFLIT_NINEA_INTER_PIECES ({acc.get('ninea')} vs {new.get('ninea')})")

    old_rc = normaliser_identifiant_alphanum(acc.get("rccm") or acc.get("registre_commerce"))
    new_rc = normaliser_identifiant_alphanum(new.get("rccm") or new.get("registre_commerce"))
    if old_rc and new_rc and old_rc != new_rc:
        bloquant = True
        alertes.append(f"CONFLIT_RCCM_INTER_PIECES ({acc.get('rccm')} vs {new.get('rccm')})")

    # Comparaison des noms / titulaires entre documents
    old_noms = [acc.get("nom_commercial"), acc.get("titulaire_ou_dirigeant")]
    new_noms = [new.get("nom_commercial"), new.get("titulaire_ou_dirigeant")]
    old_toks = set()
    for n in old_noms:
        old_toks |= _tokens_significatifs(n)
    new_toks = set()
    for n in new_noms:
        new_toks |= _tokens_significatifs(n)
    if old_toks and new_toks and not (old_toks & new_toks):
        alertes.append(
            f"INCOHERENCE_NOM_INTER_PIECES ({acc.get('nom_commercial') or acc.get('titulaire_ou_dirigeant')} "
            f"vs {new.get('nom_commercial') or new.get('titulaire_ou_dirigeant')})"
        )

    # Comparaison du capital si une référence RCCM existait déjà et une attestation arrive avec un montant différent
    cap_ref = int(capital_rccm_reference or acc.get("capital_social_fcfa") or 0)
    cap_new = int(new.get("capital_social_fcfa") or 0)
    if new.get("is_attestation_capital") and cap_ref > 0 and cap_new > 0:
        ecart = abs(cap_new - cap_ref)
        if ecart > max(1000, int(0.05 * cap_ref)):
            alertes.append(f"ECART_CAPITAL_RCCM_VS_ATTESTATION (RCCM: {cap_ref} F vs Attestation: {cap_new} F)")

    return {
        "coherent": len(alertes) == 0,
        "bloquant": bloquant,
        "a_verifier_cabinet": len(alertes) > 0,
        "alertes": alertes,
    }


def normaliser_date_naissance(val: Optional[str]) -> Optional[str]:
    """Normalise une date de naissance (JJ/MM/AAAA, JJ-MM-AAAA, AAAA-MM-JJ) vers AAAA-MM-JJ."""
    if not val:
        return None
    s = str(val).strip()
    m_dmy = re.search(r"\b(\d{2})[\/\-\.](\d{2})[\/\-\.](\d{4})\b", s)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if 1900 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    m_ymd = re.search(r"\b(\d{4})[\/\-\.](\d{2})[\/\-\.](\d{2})\b", s)
    if m_ymd:
        y, m, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        if 1900 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{m:02d}-{d:02d}"
    return None


def verifier_correspondance_nom_gerant(
    nom_cni: Optional[str],
    titulaire_rccm: Optional[str] = None,
    nom_commercial: Optional[str] = None,
    date_naissance_cni: Optional[str] = None,
    date_naissance_rccm: Optional[str] = None,
) -> Dict[str, Any]:
    """Compare le nom (et la date de naissance si disponible) entre la CNI et le RCCM / NINEA."""
    toks_cni = _tokens_significatifs(nom_cni)
    toks_rccm = _tokens_significatifs(titulaire_rccm)
    toks_comm = _tokens_significatifs(nom_commercial)

    dn_cni = normaliser_date_naissance(date_naissance_cni)
    dn_rccm = normaliser_date_naissance(date_naissance_rccm)

    if not toks_cni:
        return {"match": False, "statut": "NOM_CNI_ILLISIBLE", "score": 0.0}

    # Contrôle anti-homonyme : si les deux dates de naissance sont connues et diffèrent -> alerte bloquante cabinet
    if dn_cni and dn_rccm and dn_cni != dn_rccm:
        return {
            "match": False,
            "statut": "ECART_DATE_NAISSANCE_CNI_VS_RCCM",
            "score": 0.0,
            "date_naissance_match": False,
            "detail_date": f"{dn_cni} vs {dn_rccm}",
        }

    dn_ok = bool(dn_cni and dn_rccm and dn_cni == dn_rccm)

    if toks_rccm:
        inter = toks_cni & toks_rccm
        score = len(inter) / max(1, min(len(toks_cni), len(toks_rccm)))
        if len(inter) >= 2 or score >= 0.6:
            return {
                "match": True,
                "statut": "CONCORDANT_NOM_ET_NAISSANCE" if dn_ok else "CONCORDANT",
                "score": round(score, 2),
                "date_naissance_match": dn_ok if (dn_cni and dn_rccm) else None,
            }
        return {"match": False, "statut": "ECART_NOM_CNI_VS_RCCM", "score": round(score, 2)}

    if toks_comm:
        inter_c = toks_cni & toks_comm
        if len(inter_c) >= 1:
            return {
                "match": True,
                "statut": "CONCORDANT_NOM_ET_NAISSANCE" if dn_ok else "CONCORDANT_NOM_COMMERCIAL",
                "score": 0.8,
                "date_naissance_match": dn_ok if (dn_cni and dn_rccm) else None,
            }
        # Si l'entreprise a un nom commercial sans nom de gérant sur l'OCR du NINEA, le cabinet vérifie
        return {
            "match": True,
            "statut": "CONCORDANT_DATE_NAISSANCE_MANDAT_CABINET" if dn_ok else "A_VERIFIER_MANDAT_CABINET",
            "score": 0.6 if dn_ok else 0.5,
            "date_naissance_match": dn_ok if (dn_cni and dn_rccm) else None,
        }

    return {
        "match": True,
        "statut": "CONCORDANT_DATE_NAISSANCE" if dn_ok else "NON_COMPARABLE",
        "score": 0.7 if dn_ok else 0.5,
        "date_naissance_match": dn_ok if (dn_cni and dn_rccm) else None,
    }


def verifier_coherence_cni_recto_verso(
    recto: Optional[Dict[str, Any]],
    verso: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Vérifie que le recto et le verso d'une CNI appartiennent bien à la même personne/carte."""
    r = recto or {}
    v = verso or {}
    nom_r = r.get("nom_complet")
    nom_v = v.get("nom_complet")
    num_r = normaliser_identifiant_alphanum(r.get("numero_cni"))
    num_v = normaliser_identifiant_alphanum(v.get("numero_cni"))

    if num_r and num_v and num_r != num_v and num_r not in num_v and num_v not in num_r:
        # Sur certaines CNI CEDEAO/Togo, le verso porte un numéro de carte / MRZ différent du NIN : vérifier d'abord le nom
        if nom_r and nom_v:
            tr = _tokens_significatifs(nom_r)
            tv = _tokens_significatifs(nom_v)
            if tr and tv and not (tr & tv):
                return {
                    "coherence_ok": False,
                    "alerte": f"CNI_RECTO_VERSO_INCOHERENT ({nom_r} vs {nom_v})",
                }
        return {"coherence_ok": True, "alerte": None}

    if nom_r and nom_v:
        tr = _tokens_significatifs(nom_r)
        tv = _tokens_significatifs(nom_v)
        if tr and tv:
            inter = tr & tv
            if len(inter) == 0:
                return {
                    "coherence_ok": False,
                    "alerte": f"CNI_RECTO_VERSO_INCOHERENT ({nom_r} vs {nom_v})",
                }
    dn_r = normaliser_date_naissance(r.get("date_naissance"))
    dn_v = normaliser_date_naissance(v.get("date_naissance"))
    if dn_r and dn_v and dn_r != dn_v:
        return {
            "coherence_ok": False,
            "alerte": f"CNI_RECTO_VERSO_DATE_NAISSANCE_INCOHERENTE ({dn_r} vs {dn_v})",
        }
    return {"coherence_ok": True, "alerte": None}


def extraire_infos_cni_texte(texte: str) -> Dict[str, Any]:
    """Fallback regex local sur OCR CNI CEDEAO / Passeport (recto & verso)."""
    t = str(texte or "").strip()
    out: Dict[str, Any] = {
        "est_piece_identite": False,
        "type_piece_identite": None,
        "face_piece": "RECTO",
        "nom_complet": None,
        "numero_cni": None,
        "date_naissance": None,
        "date_expiration": None,
        "est_expiree": False,
    }
    if not t:
        return out
    t_low = t.lower()
    has_mrz = bool(re.search(r"[A-Z0-9]{2,}<{2,}[A-Z0-9<]+", t))
    if any(k in t_low for k in [
        "carte d'identite", "carte d'identité", "carte nationale", "cedeao", "ecowas",
        "passeport", "passport", "republique du senegal", "république du sénégal",
        "republique togolaise", "nin", "verso"
    ]) or has_mrz:
        out["est_piece_identite"] = True
        if "passeport" in t_low or "passport" in t_low:
            out["type_piece_identite"] = "PASSEPORT"
            out["face_piece"] = "PASSEPORT"
        else:
            out["type_piece_identite"] = "CNI"
            out["face_piece"] = "VERSO" if (has_mrz or "verso" in t_low or "face arriere" in t_low or "face arrière" in t_low) and "nom:" not in t_low else "RECTO"

    m_num = re.search(r"\b(?:NIN|N°\s*CNI|CNI|ID|PASSEPORT)\s*[:\-]?\s*([A-Z0-9]{7,20})\b", t, re.IGNORECASE)
    if not m_num:
        m_num = re.search(r"\b(\d{13,17})\b", t)
    if m_num:
        out["numero_cni"] = m_num.group(1).strip().upper()
        out["est_piece_identite"] = True

    m_nom = re.search(r"(?:pr[ée]noms?\s*(?:et\s*nom)?|nom\s*complet)\s*[:\-]\s*([A-ZÀ-Ÿa-zà-ÿ\s\-\'’]{3,60})", t, re.IGNORECASE)
    if m_nom:
        out["nom_complet"] = re.sub(r"\s+", " ", m_nom.group(1)).strip().title()
    else:
        m_n = re.search(r"\bnom\s*[:\-]\s*([A-ZÀ-Ÿa-zà-ÿ\-\'’]{2,30})", t, re.IGNORECASE)
        m_p = re.search(r"\bpr[ée]noms?\s*[:\-]\s*([A-ZÀ-Ÿa-zà-ÿ\s\-\'’]{2,40})", t, re.IGNORECASE)
        if m_n and m_p:
            out["nom_complet"] = f"{m_p.group(1).strip()} {m_n.group(1).strip()}".title()

    m_dn = re.search(
        r"(?:n[ée]\(?e?\)?\s*(?:le)?|date\s*(?:et\s*lieu\s*)?(?:de\s*)?naissance|birth)\s*[:\-]?\s*(\d{2}[\/\-\.]\d{2}[\/\-\.]\d{4}|\d{4}[\/\-\.]\d{2}[\/\-\.]\d{2})",
        t,
        re.IGNORECASE,
    )
    if m_dn:
        out["date_naissance"] = normaliser_date_naissance(m_dn.group(1))

    m_exp = re.search(r"(?:expir|validit[ée]|date\s*d'expiration)[^\d]{0,12}(\d{2}[\/\-]\d{2}[\/\-]\d{4})", t, re.IGNORECASE)
    if m_exp:
        d_str = m_exp.group(1).replace("-", "/")
        out["date_expiration"] = d_str
        try:
            dt_e = datetime.strptime(d_str, "%d/%m/%Y")
            if dt_e.date() < datetime.now().date():
                out["est_expiree"] = True
        except Exception:
            pass
    return out


async def analyser_kyc_identite_gemini(
    media_bytes: Optional[bytes],
    mime_type: str = "image/jpeg",
    mode: str = "CNI",
    cni_bytes: Optional[bytes] = None,
    cni_mime: Optional[str] = None,
    nom_attendu: Optional[str] = None,
    texte_fallback: str = "",
) -> Dict[str, Any]:
    """
    Analyse multimodale KYC pour :
    - mode='CNI' : validation CNI / Passeport + extraction nom, numéro, expiration, indices montage.
    - mode='SELFIE' : vivacité (photo prise en direct WhatsApp vs photo d'écran) + Face Match avec la CNI.
    """
    loc = extraire_infos_cni_texte(texte_fallback)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or not media_bytes:
        if mode == "CNI":
            return {
                "est_piece_identite": bool(loc.get("est_piece_identite")),
                "type_piece_identite": loc.get("type_piece_identite") or "CNI",
                "face_piece": loc.get("face_piece") or "RECTO",
                "nom_complet": loc.get("nom_complet"),
                "numero_cni": loc.get("numero_cni"),
                "date_naissance": loc.get("date_naissance"),
                "date_expiration": loc.get("date_expiration"),
                "est_expiree": bool(loc.get("est_expiree")),
                "visage_lisible": True,
                "indices_montage_suspect": False,
                "score_authenticite": 75 if loc.get("est_piece_identite") else 0,
                "texte_ocr": texte_fallback,
            }
        return {
            "est_photo_en_direct": False,
            "visage_detecte": False,
            "visage_match_cni": False,
            "score_ressemblance": 0,
            "indices_fraude_visuelle": True,
            "motif": "Analyse biométrique indisponible sans clé Vision ou image.",
        }

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        parts = [types.Part.from_bytes(data=media_bytes, mime_type=mime_type or "image/jpeg")]

        if mode == "CNI":
            prompt = (
                "Tu es expert KYC bancaire au Sénégal / UEMOA / CEDEAO.\n"
                "Analyse cette image et détermine s'il s'agit d'une vraie pièce d'identité (CNI recto, CNI verso ou Passeport).\n"
                "Indique impérativement face_piece :\n"
                "- 'RECTO' si c'est uniquement la face avant d'une CNI (avec photo du visage, nom, prénom, numéro),\n"
                "- 'VERSO' si c'est uniquement la face arrière d'une CNI (avec bande MRZ 'I<...', QR code, code-barres, adresse ou signature autorité ; dans ce cas il n'y a pas de photo du visage, mets visage_lisible=true),\n"
                "- 'RECTO_VERSO' si les DEUX faces (avant avec photo du visage ET arrière avec MRZ/code-barres) sont visibles ensemble sur la même image ou le même document,\n"
                "- 'PASSEPORT' si c'est la page photo d'un passeport.\n"
                f"Nom indicatif attendu (RCCM) : {nom_attendu or 'Non précisé'}\n\n"
                "Réponds UNIQUEMENT en JSON strict :\n"
                "{\n"
                '  "est_piece_identite": true ou false,\n'
                '  "type_piece_identite": "CNI" ou "PASSEPORT" ou "AUTRE",\n'
                '  "face_piece": "RECTO" ou "VERSO" ou "RECTO_VERSO" ou "PASSEPORT",\n'
                '  "nom_complet": "Prénom(s) et Nom exacts lus sur la pièce (ou dans la MRZ), ou null",\n'
                '  "numero_cni": "Numéro NIN / CNI / Passeport lu, ou null",\n'
                '  "date_naissance": "JJ/MM/AAAA (date de naissance lue sur la pièce) ou null",\n'
                '  "lieu_naissance": "Ville/Pays de naissance si visible, ou null",\n'
                '  "date_expiration": "JJ/MM/AAAA ou null",\n'
                '  "est_expiree": false,\n'
                '  "visage_lisible": true si la photo du titulaire est nette et visible (ou true si face_piece=VERSO),\n'
                '  "indices_montage_suspect": true si retouche, écran d\'ordinateur, texte collé ou document factice,\n'
                '  "score_authenticite": 0 a 100,\n'
                '  "texte_integral_ocr": "Texte lu sur la pièce"\n'
                "}"
            )
        else:
            if cni_bytes:
                parts.append(types.Part.from_bytes(data=cni_bytes, mime_type=cni_mime or "image/jpeg"))
                consigne_cmp = "Image 1 = selfie pris en direct dans WhatsApp. Image 2 = pièce d'identité (CNI/Passeport) du gérant."
            else:
                consigne_cmp = "Image 1 = selfie pris en direct dans WhatsApp."
            prompt = (
                "Tu es expert KYC anti-usurpation et vérification faciale bancaire TRÈS STRICT.\n"
                f"{consigne_cmp}\n"
                f"Identité attendue : {nom_attendu or 'Dirigeant'}\n\n"
                "Vérifie STRICTEMENT les 4 points suivants (tolérance ZÉRO sur les visages cachés) :\n"
                "1. L'image 1 est-elle une vraie photo prise en direct d'une personne réelle (et NON la photo d'un écran, d'un portrait imprimé ou d'un avatar) ?\n"
                "2. Le visage entier (les DEUX yeux, le nez ET la bouche) est-il 100 % dégagé et clairement visible ? "
                "Si une main, des doigts, un masque, des lunettes noires, un foulard ou un objet cache même partiellement le visage, tu DOIS mettre visage_entierement_degage=false, visage_match_cni=false et score_ressemblance=0 !\n"
                "3. Un visage humain net est-il bien visible de face sur l'image 1 ?\n"
                "4. Si l'image 2 (CNI/Passeport) est fournie ET que le visage est 100 % dégagé, la personne du selfie correspond-elle bien au visage figurant sur la pièce d'identité ?\n\n"
                "Réponds UNIQUEMENT en JSON strict :\n"
                "{\n"
                '  "est_photo_en_direct": true ou false,\n'
                '  "visage_detecte": true ou false,\n'
                '  "visage_entierement_degage": true ou false,\n'
                '  "visage_match_cni": true ou false,\n'
                '  "score_ressemblance": 0 a 100,\n'
                '  "indices_fraude_visuelle": true si photo d\'écran/papier/montage/visage caché détecté,\n'
                '  "motif": "Explication courte"\n'
                "}"
            )

        res = None
        _models_kyc = (
            ("gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash")
            if mode == "SELFIE"
            else ("gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash")
        )
        for _m in _models_kyc:
            try:
                res = client.models.generate_content(model=_m, contents=parts + [prompt])
                if res and getattr(res, "text", None):
                    break
            except Exception:
                pass
        if res and getattr(res, "text", None):
            m = re.search(r"\{.*\}", res.text.strip(), re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                if mode == "CNI":
                    ocr_all = str(parsed.get("texte_integral_ocr") or "")
                    loc2 = extraire_infos_cni_texte(ocr_all)
                    if not parsed.get("numero_cni") and loc2.get("numero_cni"):
                        parsed["numero_cni"] = loc2["numero_cni"]
                    if not parsed.get("nom_complet") and loc2.get("nom_complet"):
                        parsed["nom_complet"] = loc2["nom_complet"]
                    if parsed.get("date_naissance"):
                        parsed["date_naissance"] = normaliser_date_naissance(parsed.get("date_naissance")) or parsed.get("date_naissance")
                    elif loc2.get("date_naissance"):
                        parsed["date_naissance"] = loc2["date_naissance"]
                    if parsed.get("est_expiree") is False and loc2.get("est_expiree"):
                        parsed["est_expiree"] = True
                return parsed
    except Exception as e:
        print(f"Erreur KYC Vision ({mode}) : {e}")

    return {"error": True, **loc}


def evaluer_verrou_capital_societe(
    onboarding_state: Optional[Dict[str, Any]],
    entreprise_row: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """
    Procédure 6 : Interdit toute modification orale / par texte libre du capital
    d'une Société tant que son attestation de dépôt n'est pas certifiée (JUSTIFIE).
    """
    ob = onboarding_state or {}
    ent = entreprise_row or {}
    statut_j = str(ent.get("statut_juridique") or ob.get("statut_juridique") or "").upper()
    forme_j = str(ent.get("forme_juridique") or ob.get("forme_juridique") or "").upper()
    cap_st = str(ent.get("capital_statut") or ob.get("capital_statut") or "").upper()

    est_soc = statut_j == "SOCIETE" or any(re.search(rf"\b{f}\b", forme_j) for f in FORMES_SOCIETES)
    if est_soc and cap_st != "JUSTIFIE":
        msg = (
            "🔒 Modification du capital verrouillée par conformité SYSCOHADA\n\n"
            "Pour une Société, le capital officiel au Bilan (Compte 101) ne peut pas être modifié sur simple déclaration écrite ou orale.\n"
            "Il reste à 0 FCFA tant que vous n'avez pas envoyé ici la photo ou le PDF de votre attestation de dépôt de capital / DNSV "
            "(banque, notaire ou APIX/BCE)."
        )
        return True, msg
    return False, ""


def auditer_regularite_dossier_avec_kyc(
    entreprise: Optional[Dict[str, Any]] = None,
    onboarding: Optional[Dict[str, Any]] = None,
    documents_officiels: Optional[List[Dict[str, Any]]] = None,
    doublon_check: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Parcourt l'ensemble des documents et métadonnées du dossier (NINEA, RCCM, Attestation de capital,
    CNI Gérant, Selfie WhatsApp) pour vérifier que tout est réglo et cohérent de bout en bout.
    """
    ent = entreprise or {}
    ob = onboarding or {}
    docs_acc = dict(ob.get("docs_etat_recus") or {})
    docs_list = list(documents_officiels or [])
    types_archives = {str(d.get("type_piece") or "").upper() for d in docs_list}

    ninea = ent.get("ninea") or ob.get("ninea") or docs_acc.get("ninea")
    rccm = ent.get("registre_commerce") or ent.get("rccm") or ob.get("registre_commerce") or docs_acc.get("rccm")
    forme_j = ent.get("forme_juridique") or ob.get("forme_juridique") or docs_acc.get("forme_juridique")
    statut_j = str(ent.get("statut_juridique") or ob.get("statut_juridique") or "EI").upper()
    nom_ent = ent.get("nom_entreprise") or ob.get("nom_entreprise")
    titulaire_rccm = docs_acc.get("titulaire_ou_dirigeant")

    nom_cni = ent.get("gerant_nom_cni") or ob.get("gerant_nom_cni")
    num_cni = ent.get("gerant_cni_numero") or ob.get("gerant_cni_numero")
    date_naiss_cni = ent.get("gerant_date_naissance_cni") or ob.get("gerant_date_naissance_cni")
    date_naiss_rccm = docs_acc.get("date_naissance_dirigeant") or ob.get("date_naissance_dirigeant")
    cni_url = ent.get("gerant_cni_url") or ob.get("gerant_cni_url")
    selfie_url = ent.get("gerant_selfie_url") or ob.get("gerant_selfie_url")
    kyc_st = str(ent.get("gerant_kyc_statut") or ob.get("gerant_kyc_statut") or "NON_VERIFIE").upper()
    cap_st = str(ent.get("capital_statut") or ob.get("capital_statut") or "NON_JUSTIFIE").upper()
    att_url = ent.get("attestation_capital_url") or ob.get("attestation_capital_url")
    fraude_st = str(ent.get("fraude_statut") or ob.get("fraude_statut") or "PROPRE").upper()
    alertes_ex = list(ent.get("fraude_alertes") or ob.get("fraude_alertes") or [])

    controles: List[Dict[str, str]] = []
    anomalies: List[str] = list(alertes_ex)
    points = 0
    total_points = 5

    # 1. CNI / Passeport du gérant
    has_cni = bool(cni_url or ("CNI_GERANT" in types_archives))
    if has_cni and num_cni:
        controles.append({"controle": "CNI / Passeport Gérant", "statut": "OK", "detail": f"{nom_cni or 'Titulaire'} ({num_cni})"})
        points += 1
    else:
        controles.append({"controle": "CNI / Passeport Gérant", "statut": "MANQUANT", "detail": "Pièce d'identité requise"})

    # 2. Selfie en direct WhatsApp & Face Match
    has_selfie = bool(selfie_url or ("SELFIE_GERANT" in types_archives))
    if has_selfie and kyc_st == "VALIDE":
        controles.append({"controle": "Selfie WhatsApp & Face Match", "statut": "OK", "detail": "Visage vérifié contre CNI"})
        points += 1
    elif has_selfie:
        controles.append({"controle": "Selfie WhatsApp & Face Match", "statut": "A_VERIFIER", "detail": f"Statut KYC : {kyc_st}"})
    else:
        controles.append({"controle": "Selfie WhatsApp & Face Match", "statut": "MANQUANT", "detail": "Photo en direct non fournie"})

    # 3. Correspondance Nom + Date de naissance CNI <-> RCCM / NINEA
    nm_res = (
        verifier_correspondance_nom_gerant(
            nom_cni,
            titulaire_rccm=titulaire_rccm,
            nom_commercial=nom_ent,
            date_naissance_cni=date_naiss_cni,
            date_naissance_rccm=date_naiss_rccm,
        )
        if nom_cni
        else {"match": False, "statut": "MANQUANT"}
    )
    if nom_cni and nm_res.get("match"):
        det_nm = nm_res.get("statut")
        if nm_res.get("date_naissance_match") is True:
            det_nm = f"{det_nm} (Nom & Date de naissance concordants)"
        controles.append({"controle": "Cohérence CNI ↔ RCCM/NINEA", "statut": "OK", "detail": det_nm})
        points += 1
    elif nom_cni:
        det_bad = f"{nm_res.get('statut')} ({nm_res.get('detail_date')})" if nm_res.get("detail_date") else nm_res.get("statut")
        controles.append({"controle": "Cohérence CNI ↔ RCCM/NINEA", "statut": "ALERTE", "detail": det_bad})
        msg_nm = (
            f"ECART_DATE_NAISSANCE_CNI_VS_RCCM ({nm_res.get('detail_date')})"
            if nm_res.get("statut") == "ECART_DATE_NAISSANCE_CNI_VS_RCCM"
            else f"ECART_NOM_CNI_DOSSIER ({nom_cni} vs {titulaire_rccm or nom_ent})"
        )
        if msg_nm not in anomalies:
            anomalies.append(msg_nm)
    else:
        controles.append({"controle": "Cohérence CNI ↔ RCCM/NINEA", "statut": "INCOMPLET", "detail": "CNI non encore analysée"})

    # 4. NINEA / RCCM & Statut EI vs Société
    has_ninea = bool(normaliser_identifiant_alphanum(ninea))
    has_rccm = bool(normaliser_identifiant_alphanum(rccm))
    deg = detecter_societe_deguisee(statut_j, rccm=rccm, forme_juridique=forme_j)
    if (has_ninea or has_rccm) and not deg.get("societe_deguisee"):
        controles.append({"controle": "Pièces État (NINEA / RCCM)", "statut": "OK", "detail": f"NINEA: {ninea or '—'} | RCCM: {rccm or '—'}"})
        points += 1
    elif deg.get("societe_deguisee"):
        controles.append({"controle": "Pièces État (NINEA / RCCM)", "statut": "ALERTE", "detail": deg.get("motif")})
        if deg.get("motif") not in anomalies:
            anomalies.append(deg.get("motif"))
    else:
        controles.append({"controle": "Pièces État (NINEA / RCCM)", "statut": "MANQUANT", "detail": "NINEA/RCCM en attente"})

    # 5. Attestation dépôt de capital (si Société) & Anti-doublon global
    dbl_hit = bool((doublon_check or {}).get("est_doublon")) or (fraude_st == "ALERTE_DOUBLON")
    if dbl_hit:
        for al_d in ((doublon_check or {}).get("alertes") or []):
            if al_d not in anomalies:
                anomalies.append(al_d)
    est_soc = (statut_j == "SOCIETE") or (deg.get("statut_reel") == "SOCIETE")
    if dbl_hit:
        controles.append({"controle": "Capital & Unicité documents", "statut": "ALERTE", "detail": "Doublon NINEA/RCCM/CNI/SHA-256 détecté"})
    elif est_soc and cap_st == "LIBERATION_PARTIELLE":
        controles.append({"controle": "Capital & Unicité documents", "statut": "OK", "detail": "Libération partielle ventilée 1013 / 1011 / 109 par le cabinet"})
        points += 1
    elif est_soc and not (att_url or ("ATTESTATION_CAPITAL" in types_archives) or cap_st == "JUSTIFIE"):
        controles.append({"controle": "Attestation Dépôt Capital", "statut": "MANQUANT", "detail": "Obligatoire pour Société (capital=0 F)"})
    elif est_soc and cap_st in ("A_VERIFIER_CABINET", "REJETE"):
        controles.append({"controle": "Attestation Dépôt Capital", "statut": "ALERTE", "detail": f"Statut : {cap_st}"})
    else:
        controles.append({"controle": "Capital & Unicité documents", "statut": "OK", "detail": f"Statut capital : {cap_st}"})
        points += 1

    if dbl_hit or fraude_st == "ALERTE_FRAUDE" or kyc_st == "REJETE" or cap_st == "REJETE":
        verdict = "ALERTE_FRAUDE"
    elif anomalies or kyc_st == "A_VERIFIER_CABINET" or cap_st == "A_VERIFIER_CABINET":
        verdict = "A_VERIFIER_CABINET"
    elif points == total_points:
        verdict = "REGLO"
    else:
        verdict = "INCOMPLET"

    score_pct = int(round((points / total_points) * 100))
    if verdict == "ALERTE_FRAUDE":
        score_pct = min(score_pct, 35)
    elif verdict == "A_VERIFIER_CABINET":
        score_pct = min(score_pct, 75)

    resume = (
        f"Audit croisé CNI/Selfie/Documents : {verdict} ({score_pct}% • {points}/{total_points} contrôles conformes)"
        + (f" — Anomalies : {'; '.join(anomalies)}" if anomalies else "")
    )
    return {
        "verdict": verdict,
        "est_reglo": verdict == "REGLO",
        "score_regularite": score_pct,
        "controles": controles,
        "anomalies": anomalies,
        "resume_lisible": resume,
    }


def _classer_page_par_texte_pdf(txt_page: str) -> Optional[str]:
    """Heuristique déterministe quand le PDF contient une couche texte exploitable."""
    norm = normaliser_texte_identite(txt_page)
    if len(norm) < 25:
        return None
    if any(k in norm for k in ("attestation de depot", "attestation de blocage", "capital bloque", "compte bloque", "notaire", "dnsv", "declaration notariee de souscription")):
        return "ATTESTATION_CAPITAL"
    if any(k in norm for k in ("avis d immatriculation", "ansd", "n i n e a")) and "formulaire d accuse" not in norm and "formulaire de demande" not in norm:
        return "NINEA"
    if any(k in norm for k in ("registre de commerce", "rccm", "formulaire d accuse", "formulaire de demande", "greffier", "rccm 2010")):
        return "RCCM"
    if any(k in norm for k in ("passeport", "passport", "carte nationale d identite", "cedeao")):
        return "CNI_PASSEPORT"
    if any(k in norm for k in ("certificat de residence", "quittance", "facture senelec", "facture sde")):
        return "AUTRE"
    return None


def _extraire_vignette_page_pdf(page: Any, fitz_page: Any = None, max_px: int = 900) -> Optional[bytes]:
    """Extrait une vignette JPEG légère d'une page PDF (via PyMuPDF si présent, sinon pypdf+Pillow)."""
    import io
    if fitz_page is not None:
        try:
            pix = fitz_page.get_pixmap(dpi=110)
            from PIL import Image
            im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
            im.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=75)
            return buf.getvalue()
        except Exception:
            pass
    try:
        from PIL import Image
        imgs = sorted(getattr(page, "images", []) or [], key=lambda im: len(getattr(im, "data", b"") or b""), reverse=True)
        if not imgs:
            return None
        im = Image.open(io.BytesIO(imgs[0].data)).convert("RGB")
        im.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=75)
        return buf.getvalue()
    except Exception:
        return None


def decouper_et_classer_pdf_etat(
    pdf_bytes: bytes,
    gemini_api_key: Optional[str] = None,
    page_labels_override: Optional[List[Dict[str, Any]]] = None,
    max_pages: int = 15,
) -> Dict[str, Any]:
    """
    Analyse un PDF multi-pages envoyé par une PME (souvent un scan groupé NINEA + RCCM + annexes),
    classe chaque page ('NINEA', 'RCCM', 'ATTESTATION_CAPITAL', 'CNI_PASSEPORT', 'AUTRE'),
    applique la rotation éventuelle, et génère des PDFs distincts par pièce officielle.
    """
    import io
    try:
        import pypdf
    except Exception:
        return {"est_multi_page": False, "nb_pages": 0, "pieces": {}, "pages": []}

    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    except Exception:
        return {"est_multi_page": False, "nb_pages": 0, "pieces": {}, "pages": []}

    nb_pages = len(reader.pages)
    if nb_pages <= 1:
        return {"est_multi_page": False, "nb_pages": nb_pages, "pieces": {}, "pages": []}

    nb_analyse = min(nb_pages, max_pages)
    fitz_doc = None
    try:
        import fitz  # PyMuPDF optionnel
        fitz_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        fitz_doc = None

    pages_meta: List[Dict[str, Any]] = []
    if page_labels_override:
        for item in page_labels_override:
            p_num = int(item.get("page") or 0)
            if 1 <= p_num <= nb_analyse:
                pages_meta.append({
                    "page": p_num,
                    "type": str(item.get("type") or "AUTRE").upper(),
                    "rotation_horaire": int(item.get("rotation_horaire") or 0) % 360,
                })
    else:
        # 1. Essayer classification texte déterministe sur chaque page
        unresolved_indices: List[int] = []
        vignettes: Dict[int, bytes] = {}
        for idx in range(nb_analyse):
            p_obj = reader.pages[idx]
            try:
                txt_p = p_obj.extract_text() or ""
            except Exception:
                txt_p = ""
            cls_txt = _classer_page_par_texte_pdf(txt_p)
            if cls_txt:
                pages_meta.append({"page": idx + 1, "type": cls_txt, "rotation_horaire": 0})
            else:
                unresolved_indices.append(idx)
                f_page = fitz_doc[idx] if (fitz_doc is not None and idx < len(fitz_doc)) else None
                vig = _extraire_vignette_page_pdf(p_obj, fitz_page=f_page)
                if vig:
                    vignettes[idx + 1] = vig

        # 2. Appel Gemini Vision unique sur les pages scannées non résolues par texte
        api_k = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        if unresolved_indices and vignettes and api_k:
            try:
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=api_k)
                contents: List[Any] = [
                    "Tu es un archiviste documentaire d'entreprise au Sénégal (APIX / BCE / Tribunal de Commerce).\n"
                    "Analyse chaque page numérotée ci-dessous et classe-la dans UNE SEULE catégorie exacte :\n"
                    "- 'NINEA' : Avis d'immatriculation ANSD / attribution N.I.N.E.A.\n"
                    "- 'RCCM' : Extrait ou formulaire Registre du Commerce (RCCM 2010 PE1/P0/P1/M0, Accusé d'enregistrement, Statuts).\n"
                    "- 'ATTESTATION_CAPITAL' : Attestation bancaire de dépôt/blocage de capital ou DNSV notariée.\n"
                    "- 'CNI_PASSEPORT' : Carte d'identité ou Passeport du dirigeant.\n"
                    "- 'AUTRE' : Certificat de résidence, bail, ou autre document annexe.\n"
                    "Indique aussi 'rotation_horaire' (0, 90, 180 ou 270) = rotation dans le sens des aiguilles d'une montre pour remettre le texte droit à la verticale.\n"
                    "Réponds UNIQUEMENT en JSON valide : {\"pages\": [{\"page\": 1, \"type\": \"NINEA\", \"rotation_horaire\": 0}]}"
                ]
                for idx in unresolved_indices:
                    p_num = idx + 1
                    vig = vignettes.get(p_num)
                    if vig:
                        contents.append(f"--- PAGE {p_num} ---")
                        contents.append(types.Part.from_bytes(data=vig, mime_type="image/jpeg"))

                res = None
                for m_name in ("gemini-3.1-flash-lite", "gemini-3.5-flash"):
                    try:
                        res = client.models.generate_content(model=m_name, contents=contents)
                        if res and getattr(res, "text", None):
                            break
                    except Exception:
                        continue
                if res and getattr(res, "text", None):
                    m = re.search(r"\{.*\}", res.text.strip(), re.DOTALL)
                    if m:
                        parsed = json.loads(m.group(0))
                        by_p = {int(x.get("page") or 0): x for x in (parsed.get("pages") or []) if isinstance(x, dict)}
                        for idx in unresolved_indices:
                            p_num = idx + 1
                            info_p = by_p.get(p_num) or {}
                            tp_p = str(info_p.get("type") or "AUTRE").upper()
                            if tp_p not in ("NINEA", "RCCM", "ATTESTATION_CAPITAL", "CNI_PASSEPORT", "AUTRE"):
                                tp_p = "AUTRE"
                            rot = int(info_p.get("rotation_horaire") or 0)
                            rot = rot if rot in (0, 90, 180, 270) else 0
                            pages_meta.append({"page": p_num, "type": tp_p, "rotation_horaire": rot})
            except Exception as e_cls:
                print(f"Info classification pages PDF Gemini: {e_cls}")

    if fitz_doc is not None:
        try:
            fitz_doc.close()
        except Exception:
            pass

    pages_meta.sort(key=lambda x: x["page"])
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for pm in pages_meta:
        tp = pm.get("type") or "AUTRE"
        if tp in ("NINEA", "RCCM", "ATTESTATION_CAPITAL"):
            grouped.setdefault(tp, []).append(pm)

    pieces_pdf: Dict[str, bytes] = {}
    for tp, items in grouped.items():
        if not items:
            continue
        writer = pypdf.PdfWriter()
        for pm in items:
            page_obj = reader.pages[pm["page"] - 1]
            rot = int(pm.get("rotation_horaire") or 0) % 360
            if rot in (90, 180, 270):
                try:
                    page_obj.rotate(rot)
                except Exception:
                    pass
            writer.add_page(page_obj)
        out_buf = io.BytesIO()
        writer.write(out_buf)
        pieces_pdf[tp] = out_buf.getvalue()

    return {
        "est_multi_page": True,
        "nb_pages": nb_pages,
        "pieces": pieces_pdf,
        "pages": pages_meta,
    }


SERVICE_CLIENT_TEL = "78 195 40 86"
CANAUX_COUVERTS_GROWTH = ("WAVE_BUSINESS", "ORANGE_MONEY_BUSINESS", "ESPECES")


def evaluer_eligibilite_canaux_score(
    statut_juridique: str,
    has_ninea: bool,
    has_rccm: bool,
    has_attestation_capital: bool,
    secteur_info: Optional[Dict[str, Any]],
    canaux_selectionnes: Optional[List[str]],
    nom_entreprise: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Nouvelle Étape 3 & 4 — Calcul du score d'éligibilité en % après CNI/Selfie selon les canaux d'encaissement :
      - Sans NINEA/RCCM ou secteur exclu -> 0 % (Non éligible).
      - Aucun des 3 canaux couverts (Wave Business, Orange Money Business, Espèces) -> 0 % (Non éligible).
      - Uniquement parmi les 3 canaux couverts -> 100 % (ou 90 % si Société sans attestation).
      - Avec un canal hors périmètre (AUTRE : banque, chèques, TPE, Free Money...) ->
        score réduit proportionnellement (80 %, ou 75 % si Société sans attestation) + réserve explicite.
    """
    st_j = str(statut_juridique or "EI").upper()
    sec = secteur_info or {}
    nom = (nom_entreprise or "votre entreprise").strip()

    if not has_ninea or not has_rccm:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_SANS_PAPIERS",
            "canaux_couverts": [],
            "a_autre_canal": False,
            "message": (
                f"Votre dossier n'est pas encore éligible (0 %) : NINEA et RCCM officiels requis. "
                f"Contactez notre service client au +221 {SERVICE_CLIENT_TEL}."
            ),
        }

    if sec and not sec.get("eligible_secteur", True):
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_SECTEUR_EXCLU",
            "canaux_couverts": [],
            "a_autre_canal": False,
            "message": (
                f"Activité détectée ({sec.get('activite_detectee') or 'secteur réglementé'}) hors champ SYSCOHADA SMT (0 %). "
                f"Contactez notre service client au +221 {SERVICE_CLIENT_TEL}."
            ),
        }

    raw_c = [str(c or "").upper().strip() for c in (canaux_selectionnes or []) if str(c or "").strip()]
    couverts = [c for c in CANAUX_COUVERTS_GROWTH if c in raw_c]
    a_autre = "AUTRE" in raw_c

    if not couverts:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_CANAUX",
            "canaux_couverts": [],
            "a_autre_canal": a_autre,
            "message": (
                f"Éligibilité : *0 %* — Growth prend uniquement en charge les encaissements via "
                "*Wave Business*, *Orange Money Business* et *Espèces*.\n\n"
                f"Pour toute assistance ou orientation vers un cabinet partenaire, contactez notre service client au *+221 {SERVICE_CLIENT_TEL}*."
            ),
        }

    societe_sans_att = (st_j == "SOCIETE" and not has_attestation_capital)
    if a_autre:
        score = 75 if societe_sans_att else 80
        reserve_autre = (
            "\n\n⚠️ *Transparence sur votre périmètre :* Nous prenons uniquement en charge les flux "
            "*Wave Business*, *Orange Money Business* et *Espèces* ; vos autres canaux "
            "(virements bancaires, chèques, TPE, Free Money…) ne seront pas comptabilisés automatiquement."
        )
    else:
        score = 90 if societe_sans_att else 100
        reserve_autre = ""

    note_att = (
        "\n• *Capital Société (en attente d'attestation)* : maintenu à 0 FCFA au Bilan jusqu'à réception (-10 %)."
        if societe_sans_att
        else ""
    )

    msg = (
        f"🎉 *Verdict d'éligibilité pour {nom} : {score} % éligible !*\n\n"
        f"• *Canaux pris en charge :* {', '.join(c.replace('_', ' ').title() for c in couverts)}"
        f"{note_att}{reserve_autre}"
    )
    return {
        "eligible": True,
        "score_pct": score,
        "code": "ELIGIBLE_AVEC_RESERVE_CANAL" if a_autre else ("ELIGIBLE_90_SANS_ATTESTATION" if societe_sans_att else "ELIGIBLE_100"),
        "canaux_couverts": couverts,
        "a_autre_canal": a_autre,
        "message": msg,
    }


def check_smt_threshold(
    ca_wave_mois_fcfa: Any = 0,
    ca_om_valide_mois_fcfa: Any = 0,
    ca_especes_mois_fcfa: Any = 0,
    secteur_info: Optional[Dict[str, Any]] = None,
    nom_entreprise: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Contrôle différé du plafond SYSCOHADA SMT (lors de la reconstitution ou dès le 1er relevé PDF du dimanche) :
      CA Annuel Estimé = (CA Wave Mois Dernier + CA OM Validé Mois Dernier + Espèces Mois Dernier) * 12
      - > 100 % du plafond (60M Commerce / 40M Artisanat / 30M Services) :
        SORTIE_REGIME_REEL_NORMAL + message exact de sortie aimable et chiffré.
      - >= 85 % du plafond : ARBITRAGE_CABINET_85_PCT (A_VERIFIER_CABINET).
      - < 85 % : CONFORME_SMT.
    """
    def _to_int(v: Any) -> int:
        try:
            return max(0, int(round(float(v or 0))))
        except Exception:
            return 0

    ca_w = _to_int(ca_wave_mois_fcfa)
    ca_om = _to_int(ca_om_valide_mois_fcfa)
    ca_esp = _to_int(ca_especes_mois_fcfa)
    total_mois = ca_w + ca_om + ca_esp
    ca_annuel = total_mois * 12

    sec = secteur_info or {}
    plafond = int(sec.get("plafond_annuel_fcfa") or 60_000_000)
    if plafond <= 0:
        plafond = 60_000_000
    plafond_millions = round(plafond / 1_000_000)
    ratio_pct = round((ca_annuel / plafond) * 100.0, 1) if plafond > 0 else 0.0

    def _f(n: int) -> str:
        return f"{int(n):,}".replace(",", " ")

    if ca_annuel > plafond:
        msg_sortie = (
            f"Félicitations pour le dynamisme de votre activité ! D'après vos relevés du mois dernier "
            f"({_f(total_mois)} FCFA sur Wave Business, Orange Money et Espèces), votre chiffre d'affaires annuel estimé atteint "
            f"{_f(ca_annuel)} FCFA, ce qui dépasse le plafond légal de {plafond_millions} millions FCFA du Système Minimal de Trésorerie "
            f"(SYSCOHADA SMT) pour votre secteur.\n\n"
            "Votre entreprise relève désormais du *Régime Réel Normal*, qui exige une comptabilité complète suivie directement par un expert-comptable.\n\n"
            "Pour vous garantir une conformité totale auprès de la DGID, Growth ne peut pas poursuivre la tenue de vos comptes. "
            "Nous avons préparé votre récapitulatif et pouvons vous mettre en relation avec l'un de nos cabinets partenaires ONECCA à Dakar "
            f"(ou contactez notre équipe au *+221 {SERVICE_CLIENT_TEL}*)."
        )
        return {
            "depasse_plafond": True,
            "alerte_85_pct": True,
            "statut": "SORTIE_REGIME_REEL_NORMAL",
            "total_mois_fcfa": total_mois,
            "ca_wave_mois_fcfa": ca_w,
            "ca_om_mois_fcfa": ca_om,
            "ca_especes_mois_fcfa": ca_esp,
            "ca_annuel_estime_fcfa": ca_annuel,
            "plafond_smt_fcfa": plafond,
            "ratio_pct": ratio_pct,
            "message": msg_sortie,
        }

    if ratio_pct >= 85.0:
        return {
            "depasse_plafond": False,
            "alerte_85_pct": True,
            "statut": "ARBITRAGE_CABINET_85_PCT",
            "total_mois_fcfa": total_mois,
            "ca_wave_mois_fcfa": ca_w,
            "ca_om_mois_fcfa": ca_om,
            "ca_especes_mois_fcfa": ca_esp,
            "ca_annuel_estime_fcfa": ca_annuel,
            "plafond_smt_fcfa": plafond,
            "ratio_pct": ratio_pct,
            "message": (
                f"⚠️ Votre CA annuel projeté ({_f(ca_annuel)} FCFA) atteint {ratio_pct} % du plafond SMT "
                f"({_f(plafond)} FCFA). Dossier signalé en arbitrage cabinet pour anticiper un éventuel passage au Régime Réel."
            ),
        }

    return {
        "depasse_plafond": False,
        "alerte_85_pct": False,
        "statut": "CONFORME_SMT",
        "total_mois_fcfa": total_mois,
        "ca_wave_mois_fcfa": ca_w,
        "ca_om_mois_fcfa": ca_om,
        "ca_especes_mois_fcfa": ca_esp,
        "ca_annuel_estime_fcfa": ca_annuel,
        "plafond_smt_fcfa": plafond,
        "ratio_pct": ratio_pct,
        "message": "",
    }
