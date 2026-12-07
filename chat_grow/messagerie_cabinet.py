# -*- coding: utf-8 -*-
"""
Growth — Moteur de Messagerie Cabinet (Style Gmail) connecté en direct à WhatsApp & Supabase.
- Centralise les demandes de Bilan & Visa Cabinet, les relances pièces manquantes et les échanges directs PME <-> Cabinet.
- Stockage résilient : fichier JSON local + persistance Supabase (entreprises.donnees_onboarding['cabinet_messages']).
"""
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

MSG_STORE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cabinet_messages.json")


def _load_local_messages() -> List[Dict[str, Any]]:
    if os.path.exists(MSG_STORE_FILE):
        try:
            with open(MSG_STORE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception:
            pass
    return []


def _save_local_messages(msgs: List[Dict[str, Any]]) -> None:
    try:
        with open(MSG_STORE_FILE, "w", encoding="utf-8") as f:
            json.dump(msgs[:400], f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[MESSAGERIE] Info sauvegarde locale : {e}")


def _sync_message_to_supabase(sp, clean_phone: str, msg: Dict[str, Any]) -> None:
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
        cur_list = list(ob.get("cabinet_messages") or [])
        cur_list = [m for m in cur_list if m.get("id") != msg.get("id")]
        cur_list.insert(0, msg)
        ob["cabinet_messages"] = cur_list[:80]
        sp.table("entreprises").update({"donnees_onboarding": ob}).eq("id", ent["id"]).execute()
    except Exception as e:
        print(f"[MESSAGERIE] Info sync Supabase : {e}")


def enregistrer_message_cabinet(
    sp,
    *,
    dossier: str,  # "inbox" | "sent" | "drafts"
    pme_nom: str,
    pme_phone: str,
    objet: str,
    corps: str,
    libelle: str = "Message PME",
    expediteur: Optional[str] = None,
    piece_jointe: Optional[str] = None,
    visa_demande_id: Optional[str] = None,
    statut_visa: Optional[str] = None,
    lu: bool = False,
    msg_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Ajoute ou met à jour un message dans la messagerie du Portail Cabinet."""
    clean_p = re.sub(r"\D", "", str(pme_phone or ""))
    now = datetime.now()
    mid = msg_id or f"msg_{int(now.timestamp())}_{uuid.uuid4().hex[:6]}"
    msg = {
        "id": mid,
        "dossier": dossier,
        "expediteur": expediteur or (pme_nom if dossier == "inbox" else "Cabinet Comptable"),
        "pme_nom": pme_nom or "Entreprise PME",
        "pme_phone": clean_p,
        "objet": objet or "(Sans objet)",
        "corps": corps or "",
        "extrait": re.sub(r"\s+", " ", (corps or "").strip())[:140],
        "libelle": libelle or "Message PME",
        "piece_jointe": piece_jointe or "",
        "visa_demande_id": visa_demande_id or "",
        "statut_visa": statut_visa or "",
        "lu": bool(lu or dossier == "sent"),
        "suivi": False,
        "supprime": False,
        "heure_aff": now.strftime("%H:%M"),
        "date_aff": now.strftime("%d/%m/%Y à %H:%M"),
        "created_at": now.isoformat(),
    }

    msgs = _load_local_messages()
    msgs = [m for m in msgs if m.get("id") != mid]
    msgs.insert(0, msg)
    _save_local_messages(msgs)
    _sync_message_to_supabase(sp, clean_p, msg)
    return msg


def lister_messages_cabinet(sp, demandes_visa: Optional[List[dict]] = None) -> List[Dict[str, Any]]:
    """Fusionne les messages Supabase + local + demandes de visa en attente pour la Boîte de réception."""
    by_id: Dict[str, Dict[str, Any]] = {}

    # 1. Messages persistés dans Supabase (survit aux redéploiements Render)
    if sp:
        try:
            ents = sp.table("entreprises").select("id,nom_entreprise,telephone_whatsapp,donnees_onboarding").execute().data or []
            for e in ents:
                ob = e.get("donnees_onboarding") or {}
                if isinstance(ob, dict) and isinstance(ob.get("cabinet_messages"), list):
                    for m in ob["cabinet_messages"]:
                        if isinstance(m, dict) and m.get("id"):
                            by_id[m["id"]] = m
        except Exception as e_sp:
            print(f"[MESSAGERIE] Info lecture Supabase : {e_sp}")

    # 2. Complément local
    for m in _load_local_messages():
        if isinstance(m, dict) and m.get("id"):
            if m["id"] not in by_id:
                by_id[m["id"]] = m

    # 3. Hydrater automatiquement toute demande de visa existante non encore présente
    existing_visa_ids = {m.get("visa_demande_id") for m in by_id.values() if m.get("visa_demande_id")}
    for d in (demandes_visa or []):
        did = d.get("id")
        if did and did not in existing_visa_ids:
            pme_n = d.get("nom_entreprise") or "Entreprise PME"
            doc_l = d.get("libelle_document") or "Bilan SYSCOHADA SMT"
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", pme_n).strip("_") or "PME"
            date_d = d.get("date_demande") or datetime.now().strftime("%d/%m/%Y à %H:%M")
            heure_part = date_d.split("à")[-1].strip() if "à" in date_d else date_d[:10]
            mid = f"visa_mail_{did}"
            tel_clean_d = re.sub(r"\D", "", str(d.get("telephone") or ""))
            by_id[mid] = {
                "id": mid,
                "dossier": "inbox",
                "expediteur": pme_n,
                "pme_nom": pme_n,
                "pme_phone": tel_clean_d,
                "objet": f"Demande de {doc_l}",
                "corps": (
                    f"Bonjour,\n\n"
                    f"L'entreprise {pme_n} (+{tel_clean_d}) sollicite le contrôle "
                    f"et l'apposition du visa officiel sur son {doc_l}.\n\n"
                    f"• Motif : {d.get('motif') or 'Dossier bancaire et conformité SYSCOHADA'}\n"
                    f"• Date de la demande : {date_d}\n"
                    f"• Statut actuel : {d.get('statut') or 'EN_ATTENTE'}\n\n"
                    "Vous pouvez approuver ce dossier directement ci-dessous pour expédier le PDF certifié sur son WhatsApp."
                ),
                "extrait": f"Sollicite le contrôle et le visa officiel sur son {doc_l} — {d.get('motif') or 'Dossier bancaire'}.",
                "libelle": "Demande de Bilan",
                "piece_jointe": f"Bilan_SYSCOHADA_{slug}.pdf",
                "visa_demande_id": did,
                "statut_visa": d.get("statut") or "EN_ATTENTE",
                "lu": d.get("statut") == "APPROUVE",
                "suivi": d.get("statut") == "EN_ATTENTE",
                "supprime": False,
                "heure_aff": heure_part,
                "date_aff": date_d,
                "created_at": datetime.now().isoformat(),
            }

    # Synchroniser le statut_visa si une demande a évolué
    visa_status_map = {d.get("id"): d.get("statut") for d in (demandes_visa or []) if d.get("id")}
    res_list = []
    for m in by_id.values():
        if m.get("supprime"):
            continue
        vid = m.get("visa_demande_id")
        if vid and vid in visa_status_map:
            m["statut_visa"] = visa_status_map[vid]
        res_list.append(m)

    res_list.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return res_list


def maj_etat_message_cabinet(sp, msg_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Met à jour lu / suivi / supprime sur un message existant (local + Supabase)."""
    msgs = _load_local_messages()
    target = None
    for m in msgs:
        if m.get("id") == msg_id:
            target = m
            break

    # Chercher aussi dans Supabase si non présent en local (ex: après redéploiement Render)
    if target is None and sp:
        try:
            ents = sp.table("entreprises").select("id,telephone_whatsapp,donnees_onboarding").execute().data or []
            for e in ents:
                ob = e.get("donnees_onboarding") or {}
                for m in (ob.get("cabinet_messages") or []):
                    if isinstance(m, dict) and m.get("id") == msg_id:
                        target = dict(m)
                        msgs.insert(0, target)
                        break
                if target:
                    break
        except Exception:
            pass

    if target is None:
        return None

    for k in ("lu", "suivi", "supprime", "libelle", "statut_visa"):
        if k in updates:
            target[k] = updates[k]

    _save_local_messages(msgs)
    if target.get("pme_phone"):
        _sync_message_to_supabase(sp, target["pme_phone"], target)
    return target
