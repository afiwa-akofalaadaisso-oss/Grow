"""Référentiel réglementaire versionné & moteur de contrôles déterministes AMADOU-IA (Sénégal / OHADA)."""
from typing import Any, Dict, List


REFERENTIEL_VERSION = "2026.1"

SEUILS_SMT_AUDCIF_ART13 = {
    "NEGOCE": 60_000_000,
    "ARTISANAT": 40_000_000,
    "SERVICES": 30_000_000,
}

REFERENTIEL_TEXTES: List[Dict[str, Any]] = [
    {
        "code": "SYSCOHADA_AUDCIF_2017",
        "domaine": "Comptabilité",
        "reference": "AUDCIF révisé (Acte uniforme relatif au droit comptable et à l'information financière)",
        "version": "2017 (en vigueur 01/01/2018)",
        "regle": "Organisation comptable, plan de comptes SYSCOHADA (classes 1 à 8) et présentation des états financiers.",
        "source": "https://justice.sec.gouv.sn/wp-content/uploads/textes-reglements/OHADA/Acte-uniforme-relatif-droit-comptable-information-financiere-JAN-2017-JO.pdf",
    },
    {
        "code": "AUDCIF_ART13_28_SMT",
        "domaine": "Système Minimal de Trésorerie (SMT)",
        "reference": "AUDCIF, articles 13 et 28",
        "version": "2017 (contrôle automatique v1)",
        "regle": "Éligibilité SMT contrôlée par CA annuel : ≤ 60 M FCFA (négoce), ≤ 40 M FCFA (artisanat), ≤ 30 M FCFA (services).",
        "source": "https://justice.sec.gouv.sn/wp-content/uploads/textes-reglements/OHADA/Acte-uniforme-relatif-droit-comptable-information-financiere-JAN-2017-JO.pdf#page=25",
    },
    {
        "code": "CGI_SN_ART143_145_CGU",
        "domaine": "Fiscalité (CGU)",
        "reference": "Code général des impôts du Sénégal, articles 143 à 145",
        "version": "CGI_SN_2026_v1",
        "regle": "CA de référence du 01/01 au 31/12 (exercice N) pour imposition en N+1. Échéance 28 fév ; 2 acomptes (1/3) du 1er–15 mars et 1er–15 mai si CGU > 100 000 FCFA (art. 144), sinon paiement en une fois (art. 145).",
        "source": "https://www.lexenegal.sn/code/code-general-impots?node=Livre+premier+-+IMPOTS+DIRECTS+ET+TAXES+ASSIMILEES",
    },
    {
        "code": "DGID_SENTAX",
        "domaine": "Télédéclaration & Télépaiement",
        "reference": "Portail DGID SENTAX",
        "version": "DGID 2026",
        "regle": "Préparation et suivi des déclarations fiscales. Les identifiants SENTAX restent personnels et la transmission relève du contribuable.",
        "source": "https://www.dgid.sn/sentax",
    },
    {
        "code": "DGID_SEN_ETAFI",
        "domaine": "Dépôt des États Financiers",
        "reference": "Portail DGID SEN-ETAFI (Guide contribuable)",
        "version": "SEN-ETAFI 2026",
        "regle": "Production du Bilan, Compte de résultat, Flux/TAFIRE, Notes annexes et Balance comptable selon le système applicable.",
        "source": "https://sen-etafi.dgid.sn/assets/guide/sen-etafi_guide%20d%27utilisation_contribuable.pdf#page=19",
    },
    {
        "code": "LOI_2008_12_CDP_ART37",
        "domaine": "Protection des données & Conservation",
        "reference": "Loi sénégalaise n° 2008-12 (CDP) & Loi transactions électroniques art. 37",
        "version": "2008 / Conservation 10 ans",
        "regle": "Isolation stricte des données par PME, traçabilité immuable des opérations (avant/après) et conservation électronique 10 ans.",
        "source": "https://www.cdp.sn/legislation/textes-reglementaires",
    },
]


def classifier_categorie_activite_audcif(secteur: str) -> str:
    s = str(secteur or "").lower()
    if any(k in s for k in ("artisan", "menuis", "coutur", "boulanger", "coiff", "mecani", "atelier", "fabri")):
        return "ARTISANAT"
    if any(k in s for k in ("service", "conseil", "logiciel", "transport", "restaur", "hotel", "informat", "agence", "autoengine")):
        return "SERVICES"
    return "NEGOCE"


def controler_eligibilite_smt(secteur: str, ca_annuel_fcfa: int) -> Dict[str, Any]:
    """Contrôle strict d'éligibilité au SMT selon AUDCIF art. 13 (60M négoce / 40M artisanat / 30M services)."""
    cat = classifier_categorie_activite_audcif(secteur)
    seuil = SEUILS_SMT_AUDCIF_ART13[cat]
    ca = int(ca_annuel_fcfa or 0)
    eligible = ca <= seuil
    return {
        "categorie_audcif": cat,
        "seuil_smt_fcfa": seuil,
        "ca_annuel_fcfa": ca,
        "eligible_smt": eligible,
        "systeme_recommande": "SMT" if eligible else "NORMAL",
        "regle_code": "AUDCIF_ART13_28_SMT",
        "message": (
            f"Éligible SMT ({cat} : CA {ca:,} FCFA ≤ seuil {seuil:,} FCFA)".replace(",", " ")
            if eligible
            else f"Dépassement seuil SMT ({cat} : CA {ca:,} FCFA > {seuil:,} FCFA) → Système Normal requis".replace(",", " ")
        ),
    }


def regle_syscohada_pour_compte(compte: str, type_flux: str) -> Dict[str, str]:
    c = str(compte or "").strip()
    flux = str(type_flux or "").upper()
    if c.startswith("70"):
        return {"classement": "Vente / Recette d'exploitation (701)", "regle": "SYSCOHADA_AUDCIF_2017 (Compte 701)"}
    if c == "601":
        return {"classement": "Achat de marchandises (601)", "regle": "SYSCOHADA_AUDCIF_2017 (Compte 601)"}
    if c == "631":
        return {"classement": "Frais bancaires & marchands (631)", "regle": "SYSCOHADA_AUDCIF_2017 (Compte 631)"}
    if c == "661":
        return {"classement": "Rémunérations personnel (661)", "regle": "SYSCOHADA_AUDCIF_2017 (Compte 661)"}
    if c.startswith("6"):
        return {"classement": f"Charge d'exploitation ({c})", "regle": "SYSCOHADA_AUDCIF_2017 (Classe 6)"}
    if c.startswith("2"):
        return {"classement": f"Immobilisation ({c})", "regle": "SYSCOHADA_AUDCIF_2017 (Classe 2)"}
    if c == "585":
        return {"classement": "Virement interne de trésorerie (585)", "regle": "SYSCOHADA_AUDCIF_2017 (Compte 585)"}
    return {"classement": f"Opération {flux} ({c or 'N/A'})", "regle": "AUDCIF_ART13_28_SMT"}


def executer_controles_conformite(
    ent_ident: Dict[str, Any],
    txs_yr: List[Dict[str, Any]],
    cgu_impot_du: int,
    eligibilite_smt: Dict[str, Any],
) -> Dict[str, Any]:
    """Détecte doublons, pièces justificatives manquantes, infos fiscales manquantes et anomalies."""
    alertes: List[Dict[str, str]] = []
    seen_tx = {}
    doublons = 0
    sans_justif = 0

    for t in (txs_yr or []):
        dt = str(t.get("date_operation") or t.get("created_at") or "")[:10]
        mnt = int(round(float(t.get("montant_fcfa") or 0)))
        lib = str(t.get("libelle") or "").strip().lower()
        key = (dt, mnt, lib)
        if key in seen_tx and mnt > 0:
            doublons += 1
        else:
            seen_tx[key] = True
        if not t.get("justificatif_url"):
            sans_justif += 1

    if not ent_ident.get("ninea"):
        alertes.append({"niveau": "HAUTE", "code": "MISSING_NINEA", "message": "NINEA non renseigné pour l'identification DGID."})
    if not ent_ident.get("centre_fiscal") or "À confirmer" in str(ent_ident.get("centre_fiscal")):
        alertes.append({"niveau": "MOYENNE", "code": "MISSING_CENTRE", "message": "Centre fiscal DGID de rattachement à confirmer."})
    if str(ent_ident.get("regime_fiscal") or "").upper() == "CGU" and int(cgu_impot_du or 0) <= 0:
        alertes.append({"niveau": "MOYENNE", "code": "MISSING_AVIS_CGU", "message": "Montant officiel CGU (avis d'imposition) non saisi — ne pas estimer depuis le CA."})
    if not eligibilite_smt.get("eligible_smt"):
        alertes.append({"niveau": "HAUTE", "code": "SEUIL_SMT_DEPASSE", "message": eligibilite_smt.get("message", "")})
    if doublons > 0:
        alertes.append({"niveau": "MOYENNE", "code": "DOUBLONS_DETECTES", "message": f"{doublons} opération(s) potentiellement en doublon détectée(s)."})
    if sans_justif > 0:
        alertes.append({"niveau": "INFO", "code": "PIECES_MANQUANTES", "message": f"{sans_justif} opération(s) sans pièce justificative jointe sur {len(txs_yr or [])}."})

    return {
        "nb_operations": len(txs_yr or []),
        "doublons_potentiels": doublons,
        "pieces_manquantes": sans_justif,
        "alertes": alertes,
        "statut_global": "ALERTE" if any(a["niveau"] == "HAUTE" for a in alertes) else ("A_VERIFIER" if alertes else "CONFORME"),
    }
