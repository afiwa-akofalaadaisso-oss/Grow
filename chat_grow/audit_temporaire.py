# -*- coding: utf-8 -*-
"""
Growth — Gestionnaire d'Accès d'Audit Temporaire (DGID / Contrôle Fiscal / Banque)
- Liens temporaires protégés par code PIN à 6 chiffres (48h ou 7 jours), lecture seule, révocables.
- Persistance résiliente dans Supabase (entreprises.donnees_onboarding['audit_links']) + miroir local JSON.
- Générateur officiel d'Export FEC (Fichier des Écritures Comptables SYSCOHADA / DGID, séparateur ';', UTF-8 BOM).
"""
import csv
import hashlib
import io
import json
import os
import re
import secrets
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

LOCAL_AUDIT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_links_store.json")
_AUDIT_REVOKE_LOCK = threading.Lock()


def _load_local_links() -> List[Dict[str, Any]]:
    if os.path.exists(LOCAL_AUDIT_FILE):
        try:
            with open(LOCAL_AUDIT_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception:
            pass
    return []


def _save_local_links(links: List[Dict[str, Any]]) -> None:
    try:
        with open(LOCAL_AUDIT_FILE, "w", encoding="utf-8") as f:
            json.dump(links[:200], f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[AUDIT_LINK] Info sauvegarde locale : {e}")


def _sync_links_to_supabase(sp, clean_phone: str, link_obj: Dict[str, Any]) -> None:
    if not sp or not clean_phone:
        return
    try:
        res = sp.table("entreprises").select("id,donnees_onboarding").eq("telephone_whatsapp", clean_phone).limit(1).execute()
        if not res.data:
            return
        ent = res.data[0]
        ob = ent.get("donnees_onboarding") or {}
        if not isinstance(ob, dict):
            ob = {}
        cur = [x for x in (ob.get("audit_links") or []) if isinstance(x, dict) and x.get("token") != link_obj.get("token")]
        cur.insert(0, link_obj)
        ob["audit_links"] = cur[:30]
        sp.table("entreprises").update({"donnees_onboarding": ob}).eq("id", ent["id"]).execute()
    except Exception as e:
        print(f"[AUDIT_LINK] Info sync Supabase : {e}")


def _est_expire(link_obj: Dict[str, Any]) -> bool:
    exp = str(link_obj.get("expires_at") or "")
    if not exp:
        return True
    try:
        return datetime.now() > datetime.fromisoformat(exp)
    except Exception:
        return True


def creer_lien_audit_temporaire(
    sp,
    *,
    pme_phone: str,
    pme_nom: str,
    cabinet_nom: str = "Cabinet Comptable Partenaire",
    cabinet_email: str = "",
    destinataire: str = "DGID — Contrôle Fiscal",
    duree_heures: int = 48,
    honoraires_fcfa: int = 0,
    motif: str = "Communication de pièces comptables (Art. 24 SYSCOHADA)",
) -> Dict[str, Any]:
    """Crée un lien d'audit lecture seule protégé par code PIN 6 chiffres (48h ou 7j)."""
    clean_p = re.sub(r"\D", "", str(pme_phone or ""))
    duree_h = 168 if int(duree_heures or 48) >= 120 else 48
    now = datetime.now()
    exp = now + timedelta(hours=duree_h)
    link_id = f"aud_{secrets.token_hex(12)}"
    token = secrets.token_urlsafe(18)
    pin = f"{secrets.randbelow(900000) + 100000}"  # 6 chiffres (100000-999999)

    link_obj = {
        "link_id": link_id,
        "token": token,
        "pin": pin,
        "pme_phone": clean_p,
        "pme_nom": pme_nom or "Entreprise PME",
        "cabinet_nom": cabinet_nom or "Cabinet Comptable Partenaire",
        "cabinet_email": str(cabinet_email or "").strip().lower(),
        "destinataire": destinataire or "DGID — Contrôle Fiscal",
        "motif": motif or "Contrôle & Audit Comptable",
        "duree_heures": duree_h,
        "duree_label": "7 jours" if duree_h >= 120 else "48 heures",
        "honoraires_fcfa": int(honoraires_fcfa or 0),
        "created_at": now.isoformat(),
        "created_fr": now.strftime("%d/%m/%Y à %H:%M"),
        "expires_at": exp.isoformat(),
        "expires_fr": exp.strftime("%d/%m/%Y à %H:%M"),
        "revoque": False,
        "consultations": 0,
        "last_access_fr": "",
    }

    links = [x for x in _load_local_links() if x.get("token") != token]
    links.insert(0, link_obj)
    _save_local_links(links)
    _sync_links_to_supabase(sp, clean_p, link_obj)
    return link_obj


def lister_liens_audit(sp, pme_phone: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retourne les liens d'audit temporaires (filtrés par PME si pme_phone fourni)."""
    clean_p = re.sub(r"\D", "", str(pme_phone or ""))
    by_tok: Dict[str, Dict[str, Any]] = {}

    if sp:
        try:
            q = sp.table("entreprises").select("id,telephone_whatsapp,donnees_onboarding")
            if clean_p:
                q = q.eq("telephone_whatsapp", clean_p)
            ents = q.execute().data or []
            for e in ents:
                ob = e.get("donnees_onboarding") or {}
                for lk in (ob.get("audit_links") or []):
                    if isinstance(lk, dict) and lk.get("token"):
                        by_tok[lk["token"]] = dict(lk)
        except Exception as e:
            print(f"[AUDIT_LINK] Info lecture Supabase : {e}")

    for lk in _load_local_links():
        if isinstance(lk, dict) and lk.get("token"):
            if clean_p and re.sub(r"\D", "", str(lk.get("pme_phone") or "")) != clean_p:
                continue
            by_tok.setdefault(lk["token"], dict(lk))

    res = []
    for lk in by_tok.values():
        lk["expire"] = _est_expire(lk)
        lk["actif"] = (not lk.get("revoque")) and (not lk["expire"])
        res.append(lk)
    res.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return res


def _compute_link_id(link_obj: Dict[str, Any]) -> str:
    """Retourne un identifiant opaque stable sans exposer le token brut."""
    existing = str(link_obj.get("link_id") or "").strip()
    if existing:
        return existing
    tok = str(link_obj.get("token") or "")
    return f"aud_{hashlib.sha256(tok.encode('utf-8')).hexdigest()[:24]}" if tok else ""


def sanitiser_lien_audit_pour_liste(link_obj: Dict[str, Any]) -> Dict[str, Any]:
    """Supprime pin, token et url avant toute réponse de liste ou de révocation."""
    return {
        "link_id": _compute_link_id(link_obj),
        "pme_phone": link_obj.get("pme_phone") or "",
        "pme_nom": link_obj.get("pme_nom") or "Entreprise PME",
        "cabinet_nom": link_obj.get("cabinet_nom") or "Cabinet Comptable Partenaire",
        "cabinet_email": link_obj.get("cabinet_email") or "",
        "destinataire": link_obj.get("destinataire") or "Audit",
        "motif": link_obj.get("motif") or "",
        "duree_heures": link_obj.get("duree_heures") or 48,
        "duree_label": link_obj.get("duree_label") or "48 heures",
        "honoraires_fcfa": int(link_obj.get("honoraires_fcfa") or 0),
        "created_at": link_obj.get("created_at") or "",
        "created_fr": link_obj.get("created_fr") or "",
        "expires_at": link_obj.get("expires_at") or "",
        "expires_fr": link_obj.get("expires_fr") or "",
        "revoque": bool(link_obj.get("revoque")),
        "expire": bool(link_obj.get("expire", _est_expire(link_obj))),
        "actif": bool(link_obj.get("actif", (not link_obj.get("revoque")) and (not _est_expire(link_obj)))),
        "consultations": int(link_obj.get("consultations") or 0),
        "last_access_fr": link_obj.get("last_access_fr") or "",
    }


def trouver_lien_audit(sp, token: str) -> Optional[Dict[str, Any]]:
    """Recherche un lien d'audit par son token (Supabase puis local)."""
    tok = str(token or "").strip()
    if not tok:
        return None
    for lk in lister_liens_audit(sp):
        if lk.get("token") == tok:
            return lk
    return None


def trouver_lien_audit_par_id(sp, link_id: str) -> Optional[Dict[str, Any]]:
    """Recherche un lien d'audit par son identifiant opaque link_id."""
    lid = str(link_id or "").strip()
    if not lid:
        return None
    for lk in lister_liens_audit(sp):
        if _compute_link_id(lk) == lid:
            return lk
    return None


def revoquer_lien_audit(sp, token: str = "", *, link_id: str = "") -> Optional[Dict[str, Any]]:
    """Révoque immédiatement un lien d'audit temporaire (par link_id ou token, thread-safe)."""
    with _AUDIT_REVOKE_LOCK:
        lk = trouver_lien_audit_par_id(sp, link_id) if link_id else trouver_lien_audit(sp, token)
        if not lk:
            return None
        lk["link_id"] = _compute_link_id(lk)
        lk["revoque"] = True
        lk["actif"] = False
        links = [x for x in _load_local_links() if x.get("token") != lk["token"]]
        links.insert(0, lk)
        _save_local_links(links)
        _sync_links_to_supabase(sp, lk.get("pme_phone") or "", lk)
        return lk


def verifier_pin_audit(sp, token: str, pin: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Vérifie le token, son expiration, sa révocation et le PIN à 6 chiffres."""
    lk = trouver_lien_audit(sp, token)
    if not lk:
        return False, "Lien d'audit introuvable.", None
    if lk.get("revoque"):
        return False, "Cet accès temporaire a été révoqué par le cabinet comptable.", lk
    if _est_expire(lk):
        return False, f"Cet accès temporaire a expiré le {lk.get('expires_fr') or ''}.", lk
    clean_pin = re.sub(r"\D", "", str(pin or ""))
    if not clean_pin or clean_pin != str(lk.get("pin") or ""):
        return False, "Code PIN incorrect. Veuillez vérifier le code à 6 chiffres fourni.", lk

    # Incrémenter compteur de consultation
    lk["consultations"] = int(lk.get("consultations") or 0) + 1
    lk["last_access_fr"] = datetime.now().strftime("%d/%m/%Y à %H:%M")
    links = [x for x in _load_local_links() if x.get("token") != lk["token"]]
    links.insert(0, lk)
    _save_local_links(links)
    _sync_links_to_supabase(sp, lk.get("pme_phone") or "", lk)
    return True, "OK", lk


def generer_fec_csv(pme: dict, txs: List[dict], preuves_by_tx: Dict[str, dict]) -> str:
    """
    Génère un Fichier des Écritures Comptables (FEC) conforme SYSCOHADA SMT / DGID
    au format CSV UTF-8 (séparateur ';') avec partie double (Compte charge/produit vs Compte Trésorerie 571/521)
    et empreinte SHA-256 des pièces justificatives.
    """
    buf = io.StringIO()
    buf.write("\ufeff")  # BOM UTF-8 pour ouverture directe sans problème d'accents dans Excel
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow([
        "JournalCode",
        "JournalLib",
        "EcritureNum",
        "EcritureDate",
        "CompteNum",
        "CompteLib",
        "PieceRef",
        "PieceDate",
        "EcritureLib",
        "Debit",
        "Credit",
        "Canal",
        "StatutArt24",
        "HashSHA256",
    ])

    sorted_txs = sorted(
        txs or [],
        key=lambda t: str(t.get("date_operation") or t.get("created_at") or ""),
    )

    for idx, t in enumerate(sorted_txs, start=1):
        d_raw = str(t.get("date_operation") or t.get("created_at") or "")[:10]
        d_fec = d_raw.replace("-", "") if len(d_raw) == 10 else datetime.now().strftime("%Y%m%d")
        mnt = int(round(float(t.get("montant_fcfa") or 0)))
        flux = str(t.get("type_flux") or "ENTREE").upper()
        cpt = str(t.get("compte_syscohada") or ("701" if flux == "ENTREE" else "601")).strip()
        lib = re.sub(r"[\r\n;]+", " ", str(t.get("libelle") or "Opération")).strip()
        canal = str(t.get("canal_paiement") or "ESPECES").upper()
        statut = str(t.get("statut_validation") or "EN_ATTENTE")
        ec_num = f"SMT-{d_fec[:4]}-{idx:05d}"

        # Compte de trésorerie contrepartie
        if "WAVE" in canal or "ORANGE" in canal or "OM" in canal or "MAX" in canal:
            cpt_treso, lib_treso, j_code, j_lib = "5212", f"Mobile Money ({canal})", "MM", "Journal Mobile Money"
        elif "BANQUE" in canal or "VIREMENT" in canal:
            cpt_treso, lib_treso, j_code, j_lib = "5211", "Banque Locale", "BQ", "Journal Banque"
        else:
            cpt_treso, lib_treso, j_code, j_lib = "5711", "Caisse Espèces", "CA", "Journal Caisse"

        pr = preuves_by_tx.get(str(t.get("id") or "")) or {}
        sha = str(pr.get("hash_sha256") or "")
        if not sha:
            sha = hashlib.sha256(f"{ec_num}|{d_fec}|{cpt}|{mnt}|{lib}".encode("utf-8")).hexdigest()[:16]
        piece_ref = f"PJ-{idx:05d}" if pr.get("url_fichier") else f"DEC-{idx:05d}"

        # Ligne 1 (Compte métier) + Ligne 2 (Contrepartie trésorerie) => Partie double équilibrée
        def _safe_csv(v):
            if isinstance(v, str) and (v.startswith(("\t", "\r", "\n")) or v.lstrip().startswith(("=", "+", "-", "@"))):
                return "'" + v
            return v

        if flux == "ENTREE":
            writer.writerow([_safe_csv(x) for x in (j_code, j_lib, ec_num, d_fec, cpt_treso, lib_treso, piece_ref, d_fec, lib, mnt, 0, canal, statut, sha)])
            writer.writerow([_safe_csv(x) for x in (j_code, j_lib, ec_num, d_fec, cpt, f"Compte SYSCOHADA {cpt}", piece_ref, d_fec, lib, 0, mnt, canal, statut, sha)])
        else:
            writer.writerow([_safe_csv(x) for x in (j_code, j_lib, ec_num, d_fec, cpt, f"Compte SYSCOHADA {cpt}", piece_ref, d_fec, lib, mnt, 0, canal, statut, sha)])
            writer.writerow([_safe_csv(x) for x in (j_code, j_lib, ec_num, d_fec, cpt_treso, lib_treso, piece_ref, d_fec, lib, 0, mnt, canal, statut, sha)])

    return buf.getvalue()
