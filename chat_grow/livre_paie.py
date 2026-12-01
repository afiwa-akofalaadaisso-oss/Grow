# -*- coding: utf-8 -*-
"""
Growth — Moteur Officiel Livre de Paie & Avances Salariés (SYSCOHADA Comptes 421 & 661).
- Persistance Supabase (entreprises.donnees_onboarding['livre_paie']) + miroir JSON local.
- Chaque avance (421) ou paiement de salaire (661) est IMMEDIATEMENT inscrit au Journal comptable (table transactions).
- Générateur PDF officiel ReportLab du Livre de Paie mensuel.
"""
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

LOCAL_PAIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "livre_paie_store.json")


def _fmt_dot(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return "0"


def _load_local_store() -> Dict[str, Any]:
    if os.path.exists(LOCAL_PAIE_FILE):
        try:
            with open(LOCAL_PAIE_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    return d
        except Exception:
            pass
    return {}


def _save_local_store(store: Dict[str, Any]) -> None:
    try:
        with open(LOCAL_PAIE_FILE, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[PAIE] Info sauvegarde locale : {e}")


def charger_livre_paie(sp, clean_phone: str) -> Dict[str, Any]:
    """Charge le livre de paie complet (employes + versements) depuis Supabase (fallback local)."""
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    data = {"employes": [], "versements": []}

    if sp and clean_p:
        try:
            res = sp.table("entreprises").select("id,nom_entreprise,donnees_onboarding").eq("telephone_whatsapp", clean_p).limit(1).execute()
            if res.data:
                ob = res.data[0].get("donnees_onboarding") or {}
                if isinstance(ob, dict) and isinstance(ob.get("livre_paie"), dict):
                    lp = ob["livre_paie"]
                    return {
                        "employes": list(lp.get("employes") or []),
                        "versements": list(lp.get("versements") or []),
                        "nom_entreprise": res.data[0].get("nom_entreprise") or "Votre Entreprise",
                        "entreprise_id": res.data[0].get("id"),
                    }
                data["nom_entreprise"] = res.data[0].get("nom_entreprise") or "Votre Entreprise"
                data["entreprise_id"] = res.data[0].get("id")
        except Exception as e_sp:
            print(f"[PAIE] Info lecture Supabase : {e_sp}")

    loc = _load_local_store().get(clean_p)
    if isinstance(loc, dict):
        data["employes"] = list(loc.get("employes") or [])
        data["versements"] = list(loc.get("versements") or [])
    return data


def sauvegarder_livre_paie(sp, clean_phone: str, employes: List[dict], versements: List[dict]) -> None:
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    payload = {"employes": employes, "versements": versements[:500]}

    loc = _load_local_store()
    loc[clean_p] = payload
    _save_local_store(loc)

    if sp and clean_p:
        try:
            res = sp.table("entreprises").select("id,donnees_onboarding").eq("telephone_whatsapp", clean_p).limit(1).execute()
            if res.data:
                ent = res.data[0]
                ob = ent.get("donnees_onboarding") or {}
                if not isinstance(ob, dict):
                    ob = {}
                ob["livre_paie"] = payload
                sp.table("entreprises").update({"donnees_onboarding": ob}).eq("id", ent["id"]).execute()
        except Exception as e_sp:
            print(f"[PAIE] Info sauvegarde Supabase : {e_sp}")


def ajouter_employe_paie(sp, clean_phone: str, nom: str, salaire_base: int, poste: str = "Commis / Vendeur") -> Dict[str, Any]:
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    lp = charger_livre_paie(sp, clean_p)
    employes = list(lp.get("employes") or [])
    versements = list(lp.get("versements") or [])

    nom_clean = (nom or "").strip().title()
    sal_int = max(0, int(salaire_base or 0))
    poste_clean = (poste or "Commis / Vendeur").strip()

    # Mettre à jour si déjà existant par nom
    for e in employes:
        if e.get("nom", "").strip().lower() == nom_clean.lower():
            if sal_int > 0:
                e["salaire_base"] = sal_int
            if poste_clean:
                e["poste"] = poste_clean
            sauvegarder_livre_paie(sp, clean_p, employes, versements)
            return e

    emp = {
        "id": f"emp_{uuid.uuid4().hex[:8]}",
        "nom": nom_clean,
        "poste": poste_clean,
        "salaire_base": sal_int,
        "created_at": datetime.now().isoformat(),
    }
    employes.append(emp)
    sauvegarder_livre_paie(sp, clean_p, employes, versements)
    return emp


def enregistrer_versement_paie(
    sp,
    clean_phone: str,
    *,
    employe_id: Optional[str] = None,
    employe_nom: Optional[str] = None,
    salaire_base_si_nouveau: int = 0,
    montant_fcfa: int = 0,
    type_op: str = "AVANCE",  # "AVANCE" (421) | "SALAIRE" (661)
    source_paiement: str = "ESPECES",
    mois: Optional[str] = None,
    save_tx_fn=None,
    invalidate_cache_fn=None,
) -> Dict[str, Any]:
    """
    Enregistre une avance (Compte 421) ou un paiement de salaire (Compte 661) dans le Livre de Paie
    ET inscrit immédiatement l'écriture dans le Journal comptable (table transactions).
    """
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    lp = charger_livre_paie(sp, clean_p)
    employes = list(lp.get("employes") or [])
    versements = list(lp.get("versements") or [])
    ent_id = lp.get("entreprise_id")

    mnt = max(0, int(montant_fcfa or 0))
    if mnt <= 0:
        return {"error": "Le montant doit être supérieur à 0 FCFA."}

    emp = None
    if employe_id:
        emp = next((e for e in employes if e.get("id") == employe_id), None)
    if emp is None and employe_nom:
        emp = next((e for e in employes if e.get("nom", "").strip().lower() == employe_nom.strip().lower()), None)
    if emp is None:
        if not employe_nom:
            return {"error": "Veuillez sélectionner ou indiquer un employé."}
        emp = {
            "id": f"emp_{uuid.uuid4().hex[:8]}",
            "nom": employe_nom.strip().title(),
            "poste": "Commis / Personnel",
            "salaire_base": max(mnt, int(salaire_base_si_nouveau or 0)),
            "created_at": datetime.now().isoformat(),
        }
        employes.append(emp)

    now = datetime.now()
    mois_cible = mois or now.strftime("%Y-%m")
    typ = "SALAIRE" if str(type_op or "").upper() in ["SALAIRE", "COMPLET", "SOLDE", "PAIEMENT_COMPLET"] else "AVANCE"
    src_p = str(source_paiement or "ESPECES").upper()
    cpt = "661" if typ == "SALAIRE" else "421"
    lib_tx = (
        f"Paiement salaire ({mois_cible}) - {emp['nom']}"
        if typ == "SALAIRE"
        else f"Avance sur salaire ({mois_cible}) - {emp['nom']}"
    )

    tx_id = None
    if ent_id and save_tx_fn:
        try:
            tx_res = save_tx_fn({
                "entreprise_id": ent_id,
                "date_operation": now.strftime("%Y-%m-%d"),
                "libelle": lib_tx,
                "compte_syscohada": cpt,
                "type_flux": "SORTIE",
                "est_professionnel": True,
                "montant_fcfa": mnt,
                "source_paiement": src_p,
                "statut_validation": "VALIDE_PME",
            })
            tx_id = (tx_res or {}).get("id")
            if invalidate_cache_fn:
                invalidate_cache_fn(entreprise_id=ent_id)
        except Exception as e_tx:
            print(f"[PAIE] Info écriture journal : {e_tx}")

    vers = {
        "id": f"vers_{uuid.uuid4().hex[:8]}",
        "employe_id": emp["id"],
        "employe_nom": emp["nom"],
        "mois": mois_cible,
        "date": now.strftime("%Y-%m-%d"),
        "heure": now.strftime("%H:%M"),
        "type_op": typ,
        "montant_fcfa": mnt,
        "source_paiement": src_p,
        "compte_syscohada": cpt,
        "tx_id": tx_id,
        "created_at": now.isoformat(),
    }
    versements.insert(0, vers)
    sauvegarder_livre_paie(sp, clean_p, employes, versements)

    recap = calculer_recap_paie_mois(employes, versements, mois_cible)
    emp_rec = next((r for r in recap["employes"] if r["id"] == emp["id"]), {})
    return {
        "status": "ok",
        "versement": vers,
        "employe": emp_rec,
        "recap": recap,
        "journal_inscrit": bool(tx_id),
    }


def calculer_recap_paie_mois(employes: List[dict], versements: List[dict], mois: Optional[str] = None) -> Dict[str, Any]:
    mois_c = mois or datetime.now().strftime("%Y-%m")
    vers_mois = [v for v in (versements or []) if str(v.get("mois") or str(v.get("date") or "")[:7]) == mois_c]

    emp_rows = []
    tot_base = 0
    tot_avances = 0
    tot_salaires_payes = 0
    tot_verse = 0
    tot_reste = 0

    for e in (employes or []):
        eid = e.get("id")
        base = int(e.get("salaire_base") or 0)
        e_vers = [v for v in vers_mois if v.get("employe_id") == eid or (not v.get("employe_id") and v.get("employe_nom", "").lower() == e.get("nom", "").lower())]
        avances = sum(int(v.get("montant_fcfa") or 0) for v in e_vers if v.get("type_op") != "SALAIRE")
        sal_p = sum(int(v.get("montant_fcfa") or 0) for v in e_vers if v.get("type_op") == "SALAIRE")
        total_v = avances + sal_p
        reste = max(0, base - total_v)
        tot_base += base
        tot_avances += avances
        tot_salaires_payes += sal_p
        tot_verse += total_v
        tot_reste += reste
        emp_rows.append({
            "id": eid,
            "nom": e.get("nom") or "Employé",
            "poste": e.get("poste") or "Commis / Vendeur",
            "salaire_base": base,
            "total_avances": avances,
            "total_salaires_payes": sal_p,
            "total_verse": total_v,
            "reste_a_payer": reste,
            "statut": "SOLDE" if (base > 0 and reste == 0) else "EN_COURS",
            "nb_versements": len(e_vers),
        })

    return {
        "mois": mois_c,
        "employes": emp_rows,
        "versements_mois": vers_mois,
        "total_masse_salariale": tot_base,
        "total_avances": tot_avances,
        "total_salaires_payes": tot_salaires_payes,
        "total_verse": tot_verse,
        "total_reste": tot_reste,
    }


def generer_pdf_livre_paie(nom_entreprise: str, clean_phone: str, recap: Dict[str, Any]) -> str:
    """Génère le PDF officiel du Livre de Paie du mois via ReportLab."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    static_docs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "documents")
    os.makedirs(static_docs, exist_ok=True)
    safe_tel = re.sub(r"\D", "", str(clean_phone or ""))[-9:] or "pme"
    mois = recap.get("mois") or datetime.now().strftime("%Y-%m")
    out_path = os.path.join(static_docs, f"livre_paie_{safe_tel}_{mois}.pdf")

    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm)
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle("TitleP", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    sub_st = ParagraphStyle("SubP", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#475569"), spaceAfter=12)
    h2_st = ParagraphStyle("H2P", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#168078"), spaceBefore=12, spaceAfter=6)

    story = [
        Paragraph(f"GROWTH — LIVRE DE PAIE &amp; AVANCES ({mois})", title_st),
        Paragraph(f"Entreprise : <b>{nom_entreprise}</b>  |  Edité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}  |  Comptes SYSCOHADA 421 &amp; 661", sub_st),
    ]

    # Tableau synthèse employés
    story.append(Paragraph("1. Situation du Personnel pour le Mois", h2_st))
    rows_emp = [["Employé", "Poste", "Salaire Base", "Déjà Versé", "Reste à Payer", "Statut"]]
    for e in (recap.get("employes") or []):
        rows_emp.append([
            e["nom"],
            e["poste"],
            f"{_fmt_dot(e['salaire_base'])} F",
            f"{_fmt_dot(e['total_verse'])} F",
            f"{_fmt_dot(e['reste_a_payer'])} F",
            "Soldé" if e["statut"] == "SOLDE" else "En cours",
        ])
    if len(rows_emp) == 1:
        rows_emp.append(["Aucun employé enregistré", "-", "0 F", "0 F", "0 F", "-"])
    rows_emp.append([
        "TOTAL",
        f"{len(recap.get('employes') or [])} salarié(s)",
        f"{_fmt_dot(recap.get('total_masse_salariale', 0))} F",
        f"{_fmt_dot(recap.get('total_verse', 0))} F",
        f"{_fmt_dot(recap.get('total_reste', 0))} F",
        "",
    ])

    t1 = Table(rows_emp, colWidths=[3.8 * cm, 3.2 * cm, 2.8 * cm, 2.8 * cm, 2.8 * cm, 2.2 * cm])
    t1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#168078")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("ALIGN", (2, 1), (4, -1), "RIGHT"),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t1)

    # Historique des versements du mois
    vers_list = recap.get("versements_mois") or []
    if vers_list:
        story.append(Spacer(1, 10))
        story.append(Paragraph("2. Détail des Avances (421) &amp; Salaires (661) inscrits au Journal", h2_st))
        rows_v = [["Date", "Employé", "Type", "Compte", "Canal", "Montant"]]
        for v in vers_list:
            rows_v.append([
                v.get("date", ""),
                v.get("employe_nom", ""),
                "Salaire complet" if v.get("type_op") == "SALAIRE" else "Avance",
                v.get("compte_syscohada", "421"),
                v.get("source_paiement", "ESPECES"),
                f"{_fmt_dot(v.get('montant_fcfa', 0))} FCFA",
            ])
        t2 = Table(rows_v, colWidths=[2.5 * cm, 4.2 * cm, 3.0 * cm, 1.8 * cm, 2.8 * cm, 3.3 * cm])
        t2.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("ALIGN", (5, 1), (5, -1), "RIGHT"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t2)

    doc.build(story)
    return out_path
