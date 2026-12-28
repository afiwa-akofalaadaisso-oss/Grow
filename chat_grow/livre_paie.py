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
    deduire_avances_auto: bool = False,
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

    apurement_421_info = None
    mnt_sortie_treso = mnt
    if typ == "SALAIRE" and deduire_avances_auto:
        av_ouvertes = sum(
            int(v.get("montant_fcfa") or 0)
            for v in versements
            if v.get("employe_id") == emp["id"] and v.get("mois") == mois_cible and v.get("type_op") == "AVANCE"
        )
        if av_ouvertes > 0:
            from tiers_antifraude import calculer_et_apurer_avances_salaire_421
            apurement_421_info = calculer_et_apurer_avances_salaire_421(mnt, av_ouvertes)
            mnt_sortie_treso = apurement_421_info["net_a_payer_tresorerie"]
            # S'assurer que le salaire_base reflète le brut si supérieur
            if mnt > int(emp.get("salaire_base") or 0):
                emp["salaire_base"] = mnt

    tx_id = None
    if ent_id and save_tx_fn:
        try:
            tx_res = save_tx_fn({
                "entreprise_id": ent_id,
                "date_operation": now.strftime("%Y-%m-%d"),
                "libelle": lib_tx if not apurement_421_info else f"{lib_tx} (Net après déduction avance 421 de {apurement_421_info['avance_apuree_421']} F)",
                "compte_syscohada": cpt,
                "type_flux": "SORTIE",
                "est_professionnel": True,
                "montant_fcfa": mnt_sortie_treso,
                "source_paiement": src_p,
                "statut_validation": "VALIDE_PME",
            })
            if apurement_421_info and apurement_421_info["avance_apuree_421"] > 0:
                av_ap = apurement_421_info["avance_apuree_421"]
                # Apurement comptable 421 -> 661 (non-cash OD pour solder 421 à 0 F et constater le brut 661 complet)
                save_tx_fn({
                    "entreprise_id": ent_id,
                    "date_operation": now.strftime("%Y-%m-%d"),
                    "libelle": f"Apurement avance salaire 421 ({emp['nom']})",
                    "compte_syscohada": "421",
                    "type_flux": "ENTREE",
                    "est_professionnel": True,
                    "montant_fcfa": av_ap,
                    "source_paiement": "APUREMENT_OD",
                    "statut_validation": "VALIDE_PME",
                })
                save_tx_fn({
                    "entreprise_id": ent_id,
                    "date_operation": now.strftime("%Y-%m-%d"),
                    "libelle": f"Imputation brute paie sur avance 421 ({emp['nom']})",
                    "compte_syscohada": "661",
                    "type_flux": "SORTIE",
                    "est_professionnel": True,
                    "montant_fcfa": av_ap,
                    "source_paiement": "APUREMENT_OD",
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
        "montant_fcfa": mnt_sortie_treso,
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
        "apurement_421": apurement_421_info,
    }


def rectifier_ou_annuler_versement_paie(
    sp,
    clean_phone: str,
    *,
    tx_id: Optional[str] = None,
    employe_nom: Optional[str] = None,
    type_correction: str = "ANNULER",
    nouveau_montant_fcfa: int = 0,
    nouveau_mode_paiement: str = "",
) -> Optional[Dict[str, Any]]:
    """Corrige ou annule un versement (avance 421 / salaire 661) dans le Livre de Paie en cascade avec le journal."""
    clean_p = re.sub(r"\D", "", str(clean_phone or ""))
    lp = charger_livre_paie(sp, clean_p)
    employes = list(lp.get("employes") or [])
    versements = list(lp.get("versements") or [])
    if not versements:
        return None

    target_idx = None
    if tx_id:
        for i, v in enumerate(versements):
            if str(v.get("tx_id") or "") == str(tx_id):
                target_idx = i
                break
    if target_idx is None and employe_nom:
        q = employe_nom.strip().lower()
        for i, v in enumerate(versements):
            en = str(v.get("employe_nom") or "").strip().lower()
            if q and (q in en or en in q):
                target_idx = i
                break
    if target_idx is None:
        return None

    v_cur = dict(versements[target_idx])
    old_mnt = int(v_cur.get("montant_fcfa") or 0)
    old_src = str(v_cur.get("source_paiement") or "ESPECES")
    typ_c = str(type_correction or "ANNULER").upper().strip()

    if typ_c == "ANNULER":
        versements.pop(target_idx)
        sauvegarder_livre_paie(sp, clean_p, employes, versements)
        return {
            "action": "ANNULER",
            "tx_id": v_cur.get("tx_id"),
            "message": f"Versement paie annulé ({v_cur.get('employe_nom')} — {_fmt_dot(old_mnt)} FCFA)",
        }

    changed = False
    if nouveau_montant_fcfa and int(nouveau_montant_fcfa) > 0:
        v_cur["montant_fcfa"] = int(nouveau_montant_fcfa)
        changed = True
    if nouveau_mode_paiement:
        v_cur["source_paiement"] = str(nouveau_mode_paiement).upper()
        changed = True
    if not changed:
        return None
    versements[target_idx] = v_cur
    sauvegarder_livre_paie(sp, clean_p, employes, versements)
    return {
        "action": "MODIFIER",
        "tx_id": v_cur.get("tx_id"),
        "message": (
            f"Versement paie corrigé ({v_cur.get('employe_nom')} : "
            f"{_fmt_dot(old_mnt)} F ({old_src}) → {_fmt_dot(v_cur['montant_fcfa'])} F ({v_cur['source_paiement']}))"
        ),
    }


def _calc_cotisations_recap_senegal(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    from charges_paie_senegal import calculer_bulletin_paie_senegal
    tot_661 = tot_422 = tot_431 = tot_447 = tot_664 = 0
    for r in rows:
        b = calculer_bulletin_paie_senegal(int(r.get("salaire_base") or 0), int(r.get("total_avances") or 0))
        tot_661 += b["salaire_brut_661"]
        tot_422 += b["net_a_payer_422"]
        tot_431 += b["compte_431_ipres_css"]
        tot_447 += b["compte_447_tresor_vrs_cfce"]
        tot_664 += b["charges_patronales_664"]
    return {
        "brut_661": tot_661,
        "net_a_payer_422": tot_422,
        "ipres_css_431": tot_431,
        "tresor_vrs_cfce_447": tot_447,
        "charges_patronales_664": tot_664,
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
        "cotisations_senegal": _calc_cotisations_recap_senegal(emp_rows),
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


# ==============================================================================
# ÉTAT SOCIAL IPRES / CSS (SÉNÉGAL — AIDE À LA DÉCLARATION UNIQUE SOCIALE DUS)
# ==============================================================================

PLAFOND_IPRES_RG_MENSUEL = 432000  # Plafond mensuel IPRES Régime Général Sénégal (FCFA)
PLAFOND_CSS_MENSUEL = 63000        # Plafond mensuel CSS (PF + AT) Sénégal (FCFA)


def calculer_etat_social_ipres_css(
    pme: dict,
    livre_paie: Dict[str, Any],
    txs: Optional[List[dict]] = None,
    mois: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Calcule l'État Social IPRES / CSS du mois (effectifs, salaires bruts 661, avances 421,
    cotisations IPRES RG 14% [8,4% emp + 5,6% sal] et CSS [PF 7% + AT 1% indicatif]).
    """
    mois_c = mois or datetime.now().strftime("%Y-%m")
    employes = list((livre_paie or {}).get("employes") or [])
    versements = list((livre_paie or {}).get("versements") or [])
    recap = calculer_recap_paie_mois(employes, versements, mois_c)

    lignes = []
    tot_brut = 0
    tot_avances = 0
    tot_net_verse = 0
    tot_ipres_emp = 0
    tot_ipres_sal = 0
    tot_css_pf = 0
    tot_css_at = 0

    for e in recap.get("employes") or []:
        brut = max(int(e.get("salaire_base") or 0), int(e.get("total_verse") or 0))
        base_ipres = min(brut, PLAFOND_IPRES_RG_MENSUEL)
        base_css = min(brut, PLAFOND_CSS_MENSUEL)

        ipres_emp = int(round(base_ipres * 0.084))   # 8,4 % Employeur
        ipres_sal = int(round(base_ipres * 0.056))   # 5,6 % Salarié
        css_pf = int(round(base_css * 0.07))         # 7,0 % Prestations Familiales (Employeur)
        css_at = int(round(base_css * 0.01))         # 1,0 % Accident du Travail (taux tertiaire/commerce)

        tot_brut += brut
        tot_avances += int(e.get("total_avances") or 0)
        tot_net_verse += int(e.get("total_verse") or 0)
        tot_ipres_emp += ipres_emp
        tot_ipres_sal += ipres_sal
        tot_css_pf += css_pf
        tot_css_at += css_at

        lignes.append({
            "nom": e.get("nom") or "Salarié",
            "poste": e.get("poste") or "Personnel",
            "salaire_brut": brut,
            "avances_421": int(e.get("total_avances") or 0),
            "total_verse": int(e.get("total_verse") or 0),
            "assiette_ipres": base_ipres,
            "ipres_employeur": ipres_emp,
            "ipres_salarie": ipres_sal,
            "ipres_total": ipres_emp + ipres_sal,
            "assiette_css": base_css,
            "css_pf": css_pf,
            "css_at": css_at,
            "css_total": css_pf + css_at,
            "total_cotisations": ipres_emp + ipres_sal + css_pf + css_at,
        })

    # Remonter les écritures journal 661 (salaires) pour rapprochement comptable
    ecritures_661 = []
    tot_journal_661 = 0
    for t in (txs or []):
        cpt = str(t.get("compte_syscohada") or "").strip()
        if cpt.startswith("661"):
            d_s = str(t.get("date_operation") or t.get("created_at") or "")[:10]
            mnt = int(round(float(t.get("montant_fcfa") or 0)))
            tot_journal_661 += mnt
            ecritures_661.append({
                "date": d_s,
                "libelle": str(t.get("libelle") or "Salaire"),
                "compte": cpt,
                "montant": mnt,
            })

    ob = (pme or {}).get("donnees_onboarding") or {}
    if not isinstance(ob, dict):
        ob = {}
    return {
        "mois": mois_c,
        "nom_entreprise": (pme or {}).get("nom_entreprise") or (livre_paie or {}).get("nom_entreprise") or "Entreprise PME",
        "ninea": str((pme or {}).get("ninea") or ob.get("ninea") or "En cours").strip(),
        "rccm": str((pme or {}).get("rccm") or ob.get("registre_commerce") or "Non renseigné").strip(),
        "adresse": str((pme or {}).get("adresse") or "Dakar, Sénégal").strip(),
        "effectif": len(lignes),
        "lignes": lignes,
        "ecritures_661": ecritures_661,
        "totaux": {
            "brut": tot_brut,
            "avances_421": tot_avances,
            "net_verse": tot_net_verse,
            "ipres_employeur": tot_ipres_emp,
            "ipres_salarie": tot_ipres_sal,
            "ipres_total": tot_ipres_emp + tot_ipres_sal,
            "css_pf": tot_css_pf,
            "css_at": tot_css_at,
            "css_total": tot_css_pf + tot_css_at,
            "total_cotisations": tot_ipres_emp + tot_ipres_sal + tot_css_pf + tot_css_at,
            "journal_661": tot_journal_661,
        },
    }


def generer_pdf_etat_social_ipres_css(
    pme: dict,
    livre_paie: Dict[str, Any],
    txs: Optional[List[dict]] = None,
    mois: Optional[str] = None,
) -> str:
    """Génère le PDF officiel État Social IPRES / CSS (Sénégal) prêt pour dépôt DUS."""
    from xml.sax.saxutils import escape as _xml_esc
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

    etat = calculer_etat_social_ipres_css(pme, livre_paie, txs=txs, mois=mois)
    static_docs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "documents")
    os.makedirs(static_docs, exist_ok=True)
    safe_tel = re.sub(r"\D", "", str((pme or {}).get("telephone_whatsapp") or ""))[-9:] or "pme"
    out_path = os.path.join(static_docs, f"etat_social_ipres_css_{safe_tel}_{etat['mois']}.pdf")

    doc = SimpleDocTemplate(out_path, pagesize=landscape(A4), leftMargin=1.3 * cm, rightMargin=1.3 * cm, topMargin=1.3 * cm, bottomMargin=1.3 * cm)
    styles = getSampleStyleSheet()
    st_t = ParagraphStyle("ST", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    st_s = ParagraphStyle("SS", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=10)
    st_h2 = ParagraphStyle("SH2", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#168078"), spaceBefore=10, spaceAfter=6)
    st_note = ParagraphStyle("SN", parent=styles["Normal"], fontSize=8.5, leading=12.5, textColor=colors.HexColor("#475569"))

    tot = etat["totaux"]
    story = [
        Paragraph(f"GROWTH — ÉTAT SOCIAL IPRES / CSS (PRÉPARATION DUS — {etat['mois']})", st_t),
        Paragraph(
            f"Entreprise : <b>{_xml_esc(etat['nom_entreprise'])}</b>  |  NINEA : {_xml_esc(etat['ninea'])}  |  "
            f"RCCM : {_xml_esc(etat['rccm'])}  |  Effectif déclaré : <b>{etat['effectif']}</b> salarié(s)  |  "
            f"Édité le {datetime.now().strftime('%d/%m/%Y à %H:%M')}",
            st_s,
        ),
    ]

    # Cartouche synthèse cotisations
    t_kpi = Table([
        ["Masse Salariale Brute (661)", "IPRES Régime Général (14%)", "CSS (PF 7% + AT 1%)", "TOTAL COTISATIONS DUS"],
        [
            f"{_fmt_dot(tot['brut'])} FCFA",
            f"{_fmt_dot(tot['ipres_total'])} FCFA",
            f"{_fmt_dot(tot['css_total'])} FCFA",
            f"{_fmt_dot(tot['total_cotisations'])} FCFA",
        ],
    ], colWidths=[6.7 * cm, 6.7 * cm, 6.7 * cm, 6.9 * cm])
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#168078")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f0fdfa")),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("FONTSIZE", (0, 1), (-1, 1), 11.5),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(t_kpi)

    story.append(Paragraph("1. État Nominatif des Salariés &amp; Cotisations Sociales (Plafonds : IPRES 432.000 F / CSS 63.000 F)", st_h2))
    rows = [[
        "Salarié", "Poste", "Brut (661)", "Avances (421)",
        "IPRES Emp (8,4%)", "IPRES Sal (5,6%)", "CSS PF (7%)", "CSS AT (1%)", "Total DUS",
    ]]
    for ln in etat["lignes"]:
        rows.append([
            ln["nom"][:24],
            ln["poste"][:20],
            f"{_fmt_dot(ln['salaire_brut'])} F",
            f"{_fmt_dot(ln['avances_421'])} F",
            f"{_fmt_dot(ln['ipres_employeur'])} F",
            f"{_fmt_dot(ln['ipres_salarie'])} F",
            f"{_fmt_dot(ln['css_pf'])} F",
            f"{_fmt_dot(ln['css_at'])} F",
            f"{_fmt_dot(ln['total_cotisations'])} F",
        ])
    if len(rows) == 1:
        rows.append(["Aucun salarié déclaré ce mois", "-", "0 F", "0 F", "0 F", "0 F", "0 F", "0 F", "0 F"])
    rows.append([
        "TOTAL",
        f"{etat['effectif']} salarié(s)",
        f"{_fmt_dot(tot['brut'])} F",
        f"{_fmt_dot(tot['avances_421'])} F",
        f"{_fmt_dot(tot['ipres_employeur'])} F",
        f"{_fmt_dot(tot['ipres_salarie'])} F",
        f"{_fmt_dot(tot['css_pf'])} F",
        f"{_fmt_dot(tot['css_at'])} F",
        f"{_fmt_dot(tot['total_cotisations'])} F",
    ])

    t_main = Table(rows, colWidths=[3.8 * cm, 3.2 * cm, 2.8 * cm, 2.7 * cm, 3.0 * cm, 3.0 * cm, 2.8 * cm, 2.6 * cm, 3.1 * cm])
    t_main.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.2),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_main)

    # Rapprochement écritures 661 du Journal
    if etat["ecritures_661"]:
        story.append(Paragraph(f"2. Rapprochement Journal Comptable — Compte 661 ({_fmt_dot(tot['journal_661'])} FCFA)", st_h2))
        r661 = [["Date", "Libellé écriture (Journal)", "Compte", "Montant (FCFA)"]]
        for ec in etat["ecritures_661"][:20]:
            r661.append([ec["date"], ec["libelle"][:65], ec["compte"], f"{_fmt_dot(ec['montant'])} FCFA"])
        t661 = Table(r661, colWidths=[3.2 * cm, 15.8 * cm, 3.0 * cm, 5.0 * cm])
        t661.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8.2),
            ("ALIGN", (3, 1), (3, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(t661)

    story.append(Spacer(1, 10))
    story.append(Paragraph(
        "<b>Note réglementaire Sénégal (DUS / e-CSS-IPRES) :</b> Calcul estimatif basé sur le Régime Général IPRES (14% : 8,4% employeur + 5,6% salarié, plafond 432.000 FCFA/mois) "
        "et la CSS (Prestations Familiales 7% + Accident du Travail 1% taux de base tertiaire/commerce, plafond 63.000 FCFA/mois). "
        "Le taux AT (1%, 3% ou 5%) et le régime Cadre IPRES (6%, plafond 1.296.000 FCFA) sont à ajuster selon la catégorie de l'entreprise lors de la déclaration officielle.",
        st_note,
    ))
    doc.build(story)
    return out_path


def generer_csv_etat_social_ipres_css(
    pme: dict,
    livre_paie: Dict[str, Any],
    txs: Optional[List[dict]] = None,
    mois: Optional[str] = None,
) -> str:
    """Génère le fichier Excel/CSV (UTF-8 BOM, séparateur ';') de l'État Social IPRES / CSS."""
    import csv
    import io

    etat = calculer_etat_social_ipres_css(pme, livre_paie, txs=txs, mois=mois)
    buf = io.StringIO()
    buf.write("\ufeff")
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    def _safe_csv(v):
        if isinstance(v, str) and (v.startswith(("\t", "\r", "\n")) or v.lstrip().startswith(("=", "+", "-", "@"))):
            return "'" + v
        return v

    w.writerow([_safe_csv(x) for x in ("Entreprise", etat["nom_entreprise"], "NINEA", etat["ninea"], "Mois", etat["mois"])])
    w.writerow([])
    w.writerow([
        "Salarie",
        "Poste",
        "Salaire_Brut_661_FCFA",
        "Avances_421_FCFA",
        "Net_Verse_FCFA",
        "Assiette_IPRES_FCFA",
        "IPRES_Employeur_8_4pct",
        "IPRES_Salarie_5_6pct",
        "IPRES_Total_14pct",
        "Assiette_CSS_FCFA",
        "CSS_PF_7pct",
        "CSS_AT_1pct",
        "CSS_Total",
        "Total_Cotisations_DUS_FCFA",
    ])
    for ln in etat["lignes"]:
        w.writerow([_safe_csv(x) for x in (
            ln["nom"],
            ln["poste"],
            ln["salaire_brut"],
            ln["avances_421"],
            ln["total_verse"],
            ln["assiette_ipres"],
            ln["ipres_employeur"],
            ln["ipres_salarie"],
            ln["ipres_total"],
            ln["assiette_css"],
            ln["css_pf"],
            ln["css_at"],
            ln["css_total"],
            ln["total_cotisations"],
        )])
    tot = etat["totaux"]
    w.writerow([
        "TOTAL",
        f"{etat['effectif']} salarie(s)",
        tot["brut"],
        tot["avances_421"],
        tot["net_verse"],
        "",
        tot["ipres_employeur"],
        tot["ipres_salarie"],
        tot["ipres_total"],
        "",
        tot["css_pf"],
        tot["css_at"],
        tot["css_total"],
        tot["total_cotisations"],
    ])
    return buf.getvalue()

