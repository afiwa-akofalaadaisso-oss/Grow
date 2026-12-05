"""
Module Pilier 5 — Immobilisations, Patrimoine de Départ & Amortissements (SYSCOHADA Révisé SMT).
Implémente :
  - Table officielle DGID Sénégal (`DGID_DEPRECIATION_RATES` / `dgid_depreciation_rates`) :
      213 (Logiciels & Sites durables 33,33-50%), 2442 (Info 33,33%), 245 (Transport 20-25%),
      241 (Matériel/Outillage 10-20%), 2441 (Matériel bureau 10-20%), 2444 (Mobilier 10%),
      234 (Agencements 10-20%), 231 (Bâtiments 5%), 22 (Terrains 0%), 275 (Dépôts/Cautions 0%).
  - Réforme SYSCOHADA Révisé :
      * Frais d'établissement / constitution (greffe RCCM, APIX/BCE, notaire, enregistrement)
        supprimés de la classe 2 -> charges immédiates 6324 / 6325 / 646 (0 % amortissement).
      * Abonnements SaaS / Cloud locatifs -> redevances 634 (jamais immobilisés en 213).
  - Seuil 100 000 FCFA paramétrable : Charge immédiate 605 (< seuil) vs Classe 2 (>= seuil).
  - 6 verrous anti-fraude + prorata temporis exact (jours / 365) + cession 812 / 822.
"""
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional


SEUIL_IMMOBILISATION_FCFA = 100_000
SEUIL_PATRIMOINE_SANS_PREUVE_FCFA = 500_000

DGID_DEPRECIATION_RATES: Dict[str, Dict[str, Any]] = {
    "213": {
        "categorie": "Logiciels & Sites internet durables",
        "compte": "213",
        "compte_amort": "2813",
        "compte_dotation": "6812",
        "duree_ans_min": 2,
        "duree_ans_max": 3,
        "duree_ans_defaut": 2,
        "taux_min_pct": 33.33,
        "taux_max_pct": 50.0,
        "taux_defaut_pct": 50.0,
        "taux_options": [50.0, 33.33],
        "amortissable": True,
        "regle_dgid": "50 % par défaut (2 ans) pour logiciels standards ; 33,33 % (3 ans) pour progiciels lourds. Hors abonnements SaaS en 634.",
    },
    "2442": {
        "categorie": "Matériel informatique",
        "compte": "2442",
        "compte_amort": "2844",
        "compte_dotation": "6813",
        "duree_ans_min": 3,
        "duree_ans_max": 3,
        "duree_ans_defaut": 3,
        "taux_min_pct": 33.33,
        "taux_max_pct": 33.33,
        "taux_defaut_pct": 33.33,
        "taux_options": [33.33],
        "amortissable": True,
        "regle_dgid": "Taux standard DGID 33,33 % (3 ans) sur PC, serveurs, TPV, imprimantes, smartphones pro.",
    },
    "245": {
        "categorie": "Matériel de transport",
        "compte": "245",
        "compte_amort": "2845",
        "compte_dotation": "6813",
        "duree_ans_min": 4,
        "duree_ans_max": 5,
        "duree_ans_defaut": 5,
        "taux_min_pct": 20.0,
        "taux_max_pct": 25.0,
        "taux_defaut_pct": 20.0,
        "taux_options": [20.0, 25.0],
        "amortissable": True,
        "regle_dgid": "25 % (4 ans) pour utilitaires/livraison intensifs ; 20 % (5 ans) pour véhicules légers (plafond fiscal tourisme).",
    },
    "241": {
        "categorie": "Matériel et outillage industriel / artisanal",
        "compte": "241",
        "compte_amort": "2841",
        "compte_dotation": "6813",
        "duree_ans_min": 5,
        "duree_ans_max": 10,
        "duree_ans_defaut": 5,
        "taux_min_pct": 10.0,
        "taux_max_pct": 20.0,
        "taux_defaut_pct": 20.0,
        "taux_options": [20.0, 10.0],
        "amortissable": True,
        "regle_dgid": "20 % (5 ans) petit outillage et forte usure ; 10 % (10 ans) machines lourdes.",
    },
    "2441": {
        "categorie": "Matériel de bureau",
        "compte": "2441",
        "compte_amort": "2844",
        "compte_dotation": "6813",
        "duree_ans_min": 5,
        "duree_ans_max": 10,
        "duree_ans_defaut": 5,
        "taux_min_pct": 10.0,
        "taux_max_pct": 20.0,
        "taux_defaut_pct": 20.0,
        "taux_options": [20.0, 10.0],
        "amortissable": True,
        "regle_dgid": "20 % (5 ans) climatiseurs/photocopieurs/petits appareils ; 10 % (10 ans) matériel lourd / coffre-fort.",
    },
    "2444": {
        "categorie": "Mobilier de bureau & de magasin",
        "compte": "2444",
        "compte_amort": "2844",
        "compte_dotation": "6813",
        "duree_ans_min": 10,
        "duree_ans_max": 10,
        "duree_ans_defaut": 10,
        "taux_min_pct": 10.0,
        "taux_max_pct": 10.0,
        "taux_defaut_pct": 10.0,
        "taux_options": [10.0],
        "amortissable": True,
        "regle_dgid": "Taux standard DGID 10 % (10 ans) pour bureaux, chaises, comptoirs, rayonnages et armoires.",
    },
    "234": {
        "categorie": "Agencements & Installations",
        "compte": "234",
        "compte_amort": "2834",
        "compte_dotation": "6813",
        "duree_ans_min": 5,
        "duree_ans_max": 10,
        "duree_ans_defaut": 10,
        "taux_min_pct": 10.0,
        "taux_max_pct": 20.0,
        "taux_defaut_pct": 10.0,
        "taux_options": [10.0, 20.0],
        "amortissable": True,
        "regle_dgid": "10 % (10 ans) par défaut ou aligné sur la durée du bail si inférieure (jusqu'à 20 % / 5 ans).",
    },
    "231": {
        "categorie": "Bâtiments commerciaux / industriels (hors terrain)",
        "compte": "231",
        "compte_amort": "2831",
        "compte_dotation": "6813",
        "duree_ans_min": 20,
        "duree_ans_max": 20,
        "duree_ans_defaut": 20,
        "taux_min_pct": 5.0,
        "taux_max_pct": 5.0,
        "taux_defaut_pct": 5.0,
        "taux_options": [5.0],
        "amortissable": True,
        "regle_dgid": "5 % (20 ans) sur la construction uniquement (terrain en 22 jamais amortissable).",
    },
    "22": {
        "categorie": "Terrains",
        "compte": "22",
        "compte_amort": "-",
        "compte_dotation": "-",
        "duree_ans_min": 0,
        "duree_ans_max": 0,
        "duree_ans_defaut": 0,
        "taux_min_pct": 0.0,
        "taux_max_pct": 0.0,
        "taux_defaut_pct": 0.0,
        "taux_options": [0.0],
        "amortissable": False,
        "regle_dgid": "0 % — Terrain jamais amortissable en SYSCOHADA / DGID.",
    },
    "275": {
        "categorie": "Dépôts & Cautionnements",
        "compte": "275",
        "compte_amort": "-",
        "compte_dotation": "-",
        "duree_ans_min": 0,
        "duree_ans_max": 0,
        "duree_ans_defaut": 0,
        "taux_min_pct": 0.0,
        "taux_max_pct": 0.0,
        "taux_defaut_pct": 0.0,
        "taux_options": [0.0],
        "amortissable": False,
        "regle_dgid": "0 % — Immobilisation financière non amortissable (caution loyer, SENELEC, SEN'EAU).",
    },
}

dgid_depreciation_rates = DGID_DEPRECIATION_RATES

MOTS_FRAIS_ETABLISSEMENT = (
    "frais d'etablissement", "frais etablissement", "frais de constitution",
    "frais constitution", "frais de creation", "greffe", "rccm", "apix", "bce",
    "statuts", "notaire", "honoraires constitution", "honoraire constitution",
    "frais d'acte", "publication legale", "annonce legale", "immatriculation",
    "droits d'enregistrement", "droit d'enregistrement", "timbre constitution",
)

MOTS_SAAS_REDEVANCE_634 = (
    "saas", "abonnement logiciel", "abonnement saas", "abonnement cloud",
    "whatsapp api", "microsoft 365", "office 365", "google workspace",
    "redevance logiciel", "redevance licence", "licence mensuelle",
    "licence annuelle", "canva pro", "chatgpt", "adobe creative cloud",
)


def _norm_immo(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def determiner_fiche_compte_immo(designation: str, compte_hint: str = "") -> Dict[str, Any]:
    """
    Détermine le compte Actif SYSCOHADA (213/231/234/241/2441/2442/2444/245/275/22),
    le compte d'amortissement (28xx), le compte de dotation (6812/6813),
    la durée d'usage standard, le taux linéaire DGID (%) et les options DGID.
    Applique la réforme SYSCOHADA Révisé :
      - Frais d'établissement -> charges immédiates 6324 / 6325 / 646 (jamais 213)
      - Abonnements SaaS / Cloud locatifs -> charge 634 (jamais 213)
    """
    low = _norm_immo(designation)
    cpt = re.sub(r"\D", "", str(compte_hint or ""))[:4]

    # 0A. Réforme SYSCOHADA Révisé : Frais d'établissement interdits en Classe 2 -> 6324 / 6325 / 646
    if cpt.startswith(("201", "6324", "6325", "646")) or any(k in low for k in MOTS_FRAIS_ETABLISSEMENT):
        if cpt.startswith("646") or any(k in low for k in ("enregistrement", "timbre")):
            cpt_f = "646"
            lbl_f = "Droits d'enregistrement et de timbre (charge SYSCOHADA Révisé)"
        elif cpt.startswith("6324") or any(k in low for k in ("notaire", "avocat", "honoraire", "statuts")):
            cpt_f = "6324"
            lbl_f = "Honoraires de constitution (charge SYSCOHADA Révisé)"
        else:
            cpt_f = "6325"
            lbl_f = "Frais d'actes / Greffe / APIX-BCE (charge SYSCOHADA Révisé)"
        return {
            "compte": cpt_f,
            "compte_amort": "-",
            "compte_dotation": "-",
            "duree_ans": 0,
            "taux_pct": 0.0,
            "taux_options": [0.0],
            "amortissable": False,
            "est_immobilisable": False,
            "reclasse_en_charge": True,
            "categorie_label": lbl_f,
        }

    # 0B. Abonnements SaaS & redevances périodiques -> 634 (jamais 213)
    if cpt.startswith("634") or any(k in low for k in MOTS_SAAS_REDEVANCE_634):
        return {
            "compte": "634",
            "compte_amort": "-",
            "compte_dotation": "-",
            "duree_ans": 0,
            "taux_pct": 0.0,
            "taux_options": [0.0],
            "amortissable": False,
            "est_immobilisable": False,
            "reclasse_en_charge": True,
            "categorie_label": "Redevances logiciels / Abonnement SaaS (634)",
        }

    if cpt.startswith("275") or any(k in low for k in ("caution", "cautionnement", "depot de garantie", "garantie loyer", "avance loyer bloqu")):
        ref = DGID_DEPRECIATION_RATES["275"]
        return {
            "compte": "275",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 0,
            "taux_pct": 0.0,
            "taux_options": list(ref["taux_options"]),
            "amortissable": False,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("22") or any(k in low for k in ("terrain", "parcelle", "titre foncier", "bail terrain")):
        ref = DGID_DEPRECIATION_RATES["22"]
        return {
            "compte": "22",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 0,
            "taux_pct": 0.0,
            "taux_options": list(ref["taux_options"]),
            "amortissable": False,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("231") or any(k in low for k in ("batiment", "bâtiment", "entrepot", "hangar", "local commercial acquis", "immeuble", "construction boutique")):
        ref = DGID_DEPRECIATION_RATES["231"]
        return {
            "compte": "231",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 20,
            "taux_pct": 5.0,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("213") or cpt.startswith("21") or any(k in low for k in ("logiciel", "progiciel", "erp", "licence logicielle", "site web", "site internet", "application")):
        ref = DGID_DEPRECIATION_RATES["213"]
        est_lourd = any(k in low for k in ("erp", "progiciel", "sur mesure", "integre"))
        dur_v = 3 if est_lourd else 2
        taux_v = 33.33 if est_lourd else 50.0
        return {
            "compte": "213",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": dur_v,
            "taux_pct": taux_v,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("245") or any(k in low for k in ("voiture", "camion", "vehicule", "moto", "jakarta", "tricycle", "triporteur", "pickup", "utilitaire", "fourgon")):
        ref = DGID_DEPRECIATION_RATES["245"]
        est_utilitaire = any(k in low for k in ("moto", "jakarta", "tricycle", "triporteur", "camion", "utilitaire", "fourgon", "pickup", "livraison"))
        dur_v = 4 if est_utilitaire else 5
        taux_v = 25.0 if est_utilitaire else 20.0
        return {
            "compte": "245",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": dur_v,
            "taux_pct": taux_v,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("2442") or any(k in low for k in ("ordinateur", "laptop", "macbook", "pc ", "imprimante", "scanner", "tpv", "terminal point de vente", "caisse enregistreuse", "tablette", "serveur", "onduleur", "smartphone")):
        ref = DGID_DEPRECIATION_RATES["2442"]
        return {
            "compte": "2442",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 3,
            "taux_pct": 33.33,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("234") or any(k in low for k in ("amenagement", "agencement", "installation", "etagere murale", "carrelage", "vitrine fixe", "climatisation centrale", "enseigne lumineuse", "cablage")):
        ref = DGID_DEPRECIATION_RATES["234"]
        return {
            "compte": "234",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 10,
            "taux_pct": 10.0,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith("2441") or any(k in low for k in ("photocopieur", "climatiseur", "split", "coffre-fort", "coffre fort", "telephone fixe", "destructeur de documents", "badgeuse")):
        ref = DGID_DEPRECIATION_RATES["2441"]
        est_lourd = any(k in low for k in ("coffre", "photocopieur industriel"))
        dur_v = 10 if est_lourd else 5
        taux_v = 10.0 if est_lourd else 20.0
        return {
            "compte": "2441",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": dur_v,
            "taux_pct": taux_v,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    if cpt.startswith(("2444", "244")) or any(k in low for k in ("bureau", "chaise", "fauteuil", "table", "armoire", "comptoir", "rayonnage", "mobilier")):
        ref = DGID_DEPRECIATION_RATES["2444"]
        return {
            "compte": "2444",
            "compte_amort": ref["compte_amort"],
            "compte_dotation": ref["compte_dotation"],
            "duree_ans": 10,
            "taux_pct": 10.0,
            "taux_options": list(ref["taux_options"]),
            "amortissable": True,
            "est_immobilisable": True,
            "categorie_label": ref["categorie"],
        }

    cpt_def = cpt[:4] if cpt.startswith(("2441", "2442", "2444")) else (cpt[:3] if cpt.startswith("2") and len(cpt) >= 3 else "241")
    ref_def = DGID_DEPRECIATION_RATES.get(cpt_def, DGID_DEPRECIATION_RATES["241"])
    return {
        "compte": ref_def["compte"],
        "compte_amort": ref_def["compte_amort"],
        "compte_dotation": ref_def["compte_dotation"],
        "duree_ans": int(ref_def["duree_ans_defaut"] or 5),
        "taux_pct": float(ref_def["taux_defaut_pct"] or 20.0),
        "taux_options": list(ref_def["taux_options"]),
        "amortissable": bool(ref_def["amortissable"]),
        "est_immobilisable": True,
        "categorie_label": ref_def["categorie"],
    }


def determiner_contrepartie_patrimoine_initial(
    statut_juridique: str = "EI",
    a_facture_societe: bool = False,
    est_reprise_bilan_anterieur: bool = False,
) -> Dict[str, Any]:
    """
    Règle OHADA stricte sur la contrepartie au Passif du patrimoine de départ :
      - Entreprise Individuelle (EI) : Crédit du Compte de l'exploitant (104), jamais 101.
      - Société (SARL/SAS/SA...) : INTERDICTION de créditer le Capital social (101).
        * Reprise de bilan antérieur => Report à nouveau (11)
        * Facture au nom de la société payée par le gérant => Compte courant d'associé (455)
        * Aucune facture au nom de la société => À vérifier / rejet hors actif certifié (acte d'apport ou cession requis).
    """
    st = str(statut_juridique or "EI").upper().strip()
    if st != "SOCIETE":
        return {
            "contrepartie_compte": "104",
            "contrepartie_label": "Compte de l'exploitant (104)",
            "autorise_actif": True,
            "statut_initial": "PROVISOIRE",
            "motif": "",
        }
    if est_reprise_bilan_anterieur:
        return {
            "contrepartie_compte": "11",
            "contrepartie_label": "Report à nouveau / Reprise bilan antérieur (11)",
            "autorise_actif": True,
            "statut_initial": "PROVISOIRE",
            "motif": "",
        }
    if a_facture_societe:
        return {
            "contrepartie_compte": "455",
            "contrepartie_label": "Compte courant d'associé (455)",
            "autorise_actif": True,
            "statut_initial": "PROVISOIRE",
            "motif": "",
        }
    return {
        "contrepartie_compte": "ATTENTE_ACTE_APPORT",
        "contrepartie_label": "En attente d'acte d'apport ou facture au nom de la société (interdit en 101)",
        "autorise_actif": False,
        "statut_initial": "A_VERIFIER_CABINET",
        "motif": (
            "En Société (SARL/SAS), il est interdit d'augmenter le Capital (101) avec un bien préexistant sans acte d'apport/cession : "
            "fournissez une facture au nom de la société (contrepartie 455) ou une reprise de bilan antérieur (11)."
        ),
    }


def evaluer_seuil_immobilisation(
    designation: str,
    montant_fcfa: int,
    compte_hint: str = "",
    seuil_fcfa: int = SEUIL_IMMOBILISATION_FCFA,
) -> Dict[str, Any]:
    """
    Seuil de signification paramétrable par le cabinet comptable (le SYSCOHADA ne fixe aucun seuil en FCFA,
    seulement le critère de durée > 1 an ; défaut cabinet = 100 000 FCFA, configurable à 0 / 50 000 / 100 000 F) :
      - < seuil_fcfa (et seuil_fcfa > 0, hors 275) => pré-classé en charge 605 (Petit matériel).
      - >= seuil_fcfa => pré-classé en Classe 2 selon taux DGID Sénégal.
    """
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    seuil_val = max(0, int(round(float(seuil_fcfa if seuil_fcfa is not None else SEUIL_IMMOBILISATION_FCFA))))
    fiche = determiner_fiche_compte_immo(designation, compte_hint=compte_hint)
    if fiche.get("est_immobilisable") is False:
        return {
            "est_immobilisable": False,
            "compte_retenu": fiche["compte"],
            "reclasse_en_charge": True,
            "seuil_applique": seuil_val,
            "fiche": fiche,
            "motif": (
                f"Réforme SYSCOHADA Révisé : « {designation} » relève des charges d'exploitation "
                f"(Compte {fiche['compte']} — {fiche['categorie_label']}) et ne peut pas être immobilisé ni amorti."
            ),
        }

    if fiche["compte"] in ("275", "22"):
        return {"est_immobilisable": True, "compte_retenu": fiche["compte"], "reclasse_en_charge": False, "seuil_applique": seuil_val, "fiche": fiche, "motif": ""}

    if seuil_val > 0 and 0 < mnt < seuil_val:
        return {
            "est_immobilisable": False,
            "compte_retenu": "605",
            "reclasse_en_charge": True,
            "seuil_applique": seuil_val,
            "fiche": fiche,
            "motif": (
                f"Montant ({mnt:,} FCFA < seuil cabinet {seuil_val:,} FCFA) : pré-classé en charge "
                "d'exploitation (Compte 605 — Petit matériel), ajustable par votre cabinet."
            ).replace(",", " "),
        }
    return {
        "est_immobilisable": mnt >= seuil_val if mnt > 0 else False,
        "compte_retenu": fiche["compte"],
        "reclasse_en_charge": False,
        "seuil_applique": seuil_val,
        "fiche": fiche,
        "motif": "",
    }


def valider_document_immobilisation(
    texte_ocr: str = "",
    montant_fcfa: int = 0,
    has_preuve: bool = True,
    origine: str = "ACQUISITION",
    vis_data: Optional[dict] = None,
) -> Dict[str, Any]:
    """
    Vecteurs 1 & 4 du protocole anti-fraude Pilier 5 :
      - Rejette tout Devis / Proforma / Estimation (jamais comptabilisé en actif).
      - Signale les montages IA / captures suspectes.
      - Marque A_VERIFIER_CABINET tout bien de départ > 500 000 FCFA déclaré sans facture/photo.
    """
    norm = _norm_immo(texte_ocr)
    alertes: List[str] = []
    mots_proforma = ("proforma", "pro-forma", "pro forma", "devis", "estimation tarifaire", "offre de prix")
    if any(k in norm for k in mots_proforma):
        return {
            "valide": False,
            "statut_conformite": "REJETE",
            "motif_rejet": (
                "Document non recevable en comptabilité : il s'agit d'un DEVIS ou d'une FACTURE PROFORMA. "
                "Envoyez la facture définitive acquittée (avec date, fournisseur et cachet) pour l'inscrire à l'actif."
            ),
            "alertes": ["REJET_DEVIS_PROFORMA"],
        }

    vd = vis_data or {}
    if vd.get("est_devis_ou_proforma"):
        return {
            "valide": False,
            "statut_conformite": "REJETE",
            "motif_rejet": (
                "Document rejeté : un devis ou une facture proforma ne justifie pas un achat réel. "
                "Merci d'envoyer la facture définitive acquittée."
            ),
            "alertes": ["REJET_DEVIS_PROFORMA"],
        }

    if vd.get("est_montage_suspect"):
        alertes.append(f"IMAGE_IMMO_SUSPECTE ({vd.get('motif') or 'retouche détectée'})")

    mnt = max(0, int(round(float(montant_fcfa or 0))))
    statut = "VALIDE"
    if str(origine).upper() == "ONBOARDING" and not has_preuve and mnt > SEUIL_PATRIMOINE_SANS_PREUVE_FCFA:
        statut = "A_VERIFIER_CABINET"
        alertes.append("PATRIMOINE_SANS_PREUVE_SUP_500K")

    if alertes and statut == "VALIDE":
        statut = "A_VERIFIER_CABINET"

    return {"valide": True, "statut_conformite": statut, "motif_rejet": "", "alertes": alertes}


BIENS_PERSONNELS_EXCLUS = (
    "television de salon", "tv salon", "lit double", "canape salon", "matelas familial",
    "console ps5", "playstation", "xbox", "bijou personnel", "voiture familiale", "lave linge maison",
)

REGLES_INCOMPATIBILITE_SECTEUR = (
    # Activités purement tertiaires / conseil / informatique / juridiques
    (("juridique", "avocat", "notaire", "conseil", "consulting", "audit", "comptab", "informatique", "logiciel", "intelligence artificielle", "automatisation"),
     ("petrin", "four boulangerie", "chambre froide", "tracteur", "moissonneuse", "betonniere", "machine a coudre industrielle", "elevage", "pont elevateur")),
    # Coiffure / esthétique
    (("coiffure", "esthetique", "beaute", "salon de coiffure"),
     ("tracteur", "betonniere", "petrin", "pelleteuse", "chariot elevateur")),
)


def verifier_coherence_materiel_secteur(
    designation: str,
    secteur_activite_ninea: str = "",
    secteur_smt: str = "",
) -> Dict[str, Any]:
    """
    Vecteur 2 : Détecte les biens strictement personnels ou incompatibles avec l'activité NINEA
    (ex: pétrin de boulangerie déclaré par un cabinet de conseil juridique -> A_VERIFIER_CABINET).
    """
    des_n = _norm_immo(designation)
    sec_n = _norm_immo(f"{secteur_activite_ninea} {secteur_smt}")
    if not des_n:
        return {"coherent": True, "statut": "VALIDE", "alertes": []}

    for kw_p in BIENS_PERSONNELS_EXCLUS:
        if kw_p in des_n:
            return {
                "coherent": False,
                "statut": "A_VERIFIER_CABINET",
                "alertes": [f"BIEN_PERSONNEL_SUSPECT ({designation})"],
                "message": (
                    f"⚠️ Le bien « {designation} » semble relever d'un usage personnel plutôt que professionnel. "
                    "Il est mis en attente de validation par votre cabinet comptable."
                ),
            }

    for kws_sec, kws_mat_incomp in REGLES_INCOMPATIBILITE_SECTEUR:
        if any(ks in sec_n for ks in kws_sec) and any(km in des_n for km in kws_mat_incomp):
            return {
                "coherent": False,
                "statut": "A_VERIFIER_CABINET",
                "alertes": [f"INCOHERENCE_MATERIEL_SECTEUR ({designation} vs {secteur_activite_ninea or secteur_smt})"],
                "message": (
                    f"⚠️ Vigilance sectorielle : « {designation} » ne correspond pas habituellement à votre activité "
                    f"« {secteur_activite_ninea or secteur_smt} ». L'immobilisation est transmise au cabinet pour vérification."
                ),
            }

    return {"coherent": True, "statut": "VALIDE", "alertes": []}


def reconcilier_flux_et_immobilisation(
    transactions: List[dict],
    montant_fcfa: int,
    date_operation: Optional[str] = None,
    jours_tolerance: int = 7,
) -> Optional[dict]:
    """
    Vecteur 3 (Test I5) : Évite le double comptage entre un paiement Wave/OM/Caisse déjà saisi
    en charge (601/605/471) et la facture d'immobilisation reçue ensuite.
    Retourne la transaction à reclasser en Classe 2 si correspondance exacte (<= 1 %, ± 7 jours).
    """
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    if mnt <= 0 or not transactions:
        return None
    try:
        dt_ref = datetime.strptime((date_operation or datetime.now().strftime("%Y-%m-%d"))[:10], "%Y-%m-%d").date()
    except Exception:
        dt_ref = datetime.now().date()

    tol = max(500, int(round(mnt * 0.01)))
    for tx in transactions:
        if not isinstance(tx, dict):
            continue
        if str(tx.get("type_flux") or "").upper() != "SORTIE":
            continue
        cpt_t = str(tx.get("compte_syscohada") or "").strip()
        if cpt_t.startswith("2"):
            continue
        src_t = str(tx.get("source_paiement") or "").upper()
        if src_t in ("PATRIMOINE", "INVENTAIRE", "CREDIT", "A_CREDIT", "CARNET"):
            continue
        mnt_t = int(round(float(tx.get("montant_fcfa") or 0)))
        if abs(mnt_t - mnt) > tol:
            continue
        dt_t_str = str(tx.get("date_operation") or tx.get("created_at") or "")[:10]
        if dt_t_str:
            try:
                dt_t = datetime.strptime(dt_t_str, "%Y-%m-%d").date()
                if abs((dt_ref - dt_t).days) > jours_tolerance:
                    continue
            except Exception:
                pass
        return tx
    return None


def rechercher_doublon_facture_immo(
    clean_phone: str,
    sha256_hash: str = "",
    ninea_fournisseur: str = "",
    numero_facture: str = "",
    montant_fcfa: int = 0,
    all_entreprises: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """
    Vecteur 5 : Détecte si la même facture d'immobilisation (SHA-256 ou couple NINEA fournisseur + N° facture + montant)
    a déjà été utilisée sur une autre PME.
    """
    phone_c = re.sub(r"\D", "", str(clean_phone or ""))
    nf_norm = re.sub(r"[^A-Z0-9]", "", str(ninea_fournisseur or "").upper())
    num_norm = re.sub(r"[^A-Z0-9]", "", str(numero_facture or "").upper())
    mnt = int(round(float(montant_fcfa or 0)))

    for ent in (all_entreprises or []):
        tel_e = re.sub(r"\D", "", str(ent.get("telephone_whatsapp") or ""))
        if tel_e and phone_c and (tel_e == phone_c or (len(phone_c) >= 9 and tel_e.endswith(phone_c[-9:]))):
            continue
        ob_e = ent.get("donnees_onboarding") if isinstance(ent.get("donnees_onboarding"), dict) else {}
        for item in (ob_e.get("immobilisations_registre") or []):
            if not isinstance(item, dict):
                continue
            if sha256_hash and item.get("sha256_hash") == sha256_hash:
                return {"est_doublon": True, "alertes": ["DOUBLON_FACTURE_IMMO_SHA256"], "motif": "Facture déjà enregistrée sur un autre compte."}
            it_nf = re.sub(r"[^A-Z0-9]", "", str(item.get("ninea_fournisseur") or "").upper())
            it_num = re.sub(r"[^A-Z0-9]", "", str(item.get("numero_facture") or "").upper())
            it_mnt = int(round(float(item.get("valeur_achat_fcfa") or 0)))
            if nf_norm and num_norm and mnt > 0 and it_nf == nf_norm and it_num == num_norm and it_mnt == mnt:
                return {
                    "est_doublon": True,
                    "alertes": [f"DOUBLON_FACTURE_IMMO_REF ({ninea_fournisseur} / {numero_facture})"],
                    "motif": f"Facture N° {numero_facture} du fournisseur {ninea_fournisseur} déjà enregistrée sur un autre compte.",
                }
    return {"est_doublon": False, "alertes": [], "motif": ""}


def calculer_cession_immobilisation(
    fiche_immo: dict,
    prix_cession_fcfa: int = 0,
    date_cession: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Règle 4 (Cession / Mise au rebut) :
      Sort la valeur brute (24x), calcule les amortissements cumulés jusqu'à la cession (284x),
      et détermine la Plus-Value (822) ou Moins-Value (812) de cession.
    """
    brut = max(0, int(round(float((fiche_immo or {}).get("valeur_achat_fcfa") or 0))))
    dur = max(0, int((fiche_immo or {}).get("duree_ans") or 5))
    taux = float((fiche_immo or {}).get("taux_pct") or (100.0 / dur if dur > 0 else 0.0))
    amortissable = bool((fiche_immo or {}).get("amortissable", str((fiche_immo or {}).get("compte") or "") != "275"))
    dt_acq_s = str((fiche_immo or {}).get("date_acquisition") or datetime.now().strftime("%Y-%m-%d"))[:10]
    dt_ces_s = str(date_cession or datetime.now().strftime("%Y-%m-%d"))[:10]
    try:
        dt_acq = datetime.strptime(dt_acq_s, "%Y-%m-%d").date()
        dt_ces = datetime.strptime(dt_ces_s, "%Y-%m-%d").date()
    except Exception:
        dt_acq = datetime.now().date()
        dt_ces = dt_acq

    if not amortissable or brut <= 0 or taux <= 0:
        amort_cum = 0
    else:
        jours = max(0, (dt_ces - dt_acq).days + 1)
        amort_cum = min(brut, int(round(brut * (taux / 100.0) * (jours / 365.0))))

    vnc = max(0, brut - amort_cum)
    prix_c = max(0, int(round(float(prix_cession_fcfa or 0))))
    resultat = prix_c - vnc
    return {
        "valeur_brute": brut,
        "amortissements_cumules": amort_cum,
        "vnc_cession": vnc,
        "prix_cession": prix_c,
        "plus_value_822": resultat if resultat > 0 else 0,
        "moins_value_812": abs(resultat) if resultat < 0 else 0,
        "compte_resultat_cession": "822" if resultat >= 0 else "812",
    }


def controler_travaux_amenagement_234(
    designation: str = "",
    montant_fcfa: int = 0,
    has_bail_dgid: bool = False,
    has_factures_materiaux: bool = False,
    has_factures_artisans: bool = False,
    documents_officiels: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """
    Contrôle critique des travaux d'aménagement / agencement (Compte 234) :
      1. Contrat de bail commercial enregistré à la DGID au nom de l'entreprise obligatoire
         (sinon risque fiscal de rejet pour rénovation d'un local personnel ou familial).
      2. Double justification exigée : factures/reçus des matériaux (quincaillerie)
         ET des artisans / entrepreneurs (maçon, électricien, menuisier aluminium...).
    """
    bail_trouve = bool(has_bail_dgid)
    if not bail_trouve and documents_officiels:
        for d in documents_officiels:
            if not isinstance(d, dict):
                continue
            tp = str(d.get("type_piece") or d.get("categorie") or "").upper()
            txt_d = _norm_immo(f"{tp} {d.get('nom_fichier') or ''} {d.get('metadata_ocr') or ''}")
            if "bail" in txt_d or "titre foncier" in txt_d or "location commerciale" in txt_d:
                bail_trouve = True
                break

    alertes: List[str] = []
    manquants: List[str] = []
    if not bail_trouve:
        alertes.append("TRAVAUX_234_SANS_BAIL_DGID")
        manquants.append(
            "le *contrat de bail commercial enregistré à la DGID au nom de l'entreprise* "
            "(indispensable pour prouver qu'il ne s'agit pas d'un local personnel ou familial)"
        )
    if not (has_factures_materiaux and has_factures_artisans):
        alertes.append("TRAVAUX_234_JUSTIFS_MATERIAUX_ARTISANS_REQUIS")
        if not has_factures_materiaux and not has_factures_artisans:
            manquants.append(
                "les *factures/reçus des matériaux (quincaillerie)* ainsi que ceux de la *main-d'œuvre (maçon, électricien, menuisier aluminium...)*"
            )
        elif not has_factures_materiaux:
            manquants.append("les *factures/reçus des matériaux (quincaillerie)*")
        else:
            manquants.append("les *reçus/factures des artisans ou entrepreneurs* (maçon, électricien, menuisier...)")

    if not alertes:
        return {
            "conforme": True,
            "statut_conformite": "PROVISOIRE",
            "has_bail_dgid": True,
            "alertes": [],
            "message_whatsapp": "",
        }

    des_lbl = designation or "Travaux d'aménagement"
    mnt_i = max(0, int(round(float(montant_fcfa or 0))))
    mnt_txt = f" ({mnt_i:,} FCFA)".replace(",", " ") if mnt_i > 0 else ""
    details_manq = "\n• ".join(manquants)
    msg = (
        f"🏗️ *Contrôle Cabinet sur travaux d'aménagement (234){mnt_txt} — « {des_lbl} » :*\n"
        "Votre sortie de trésorerie est bien enregistrée, mais pour que votre cabinet comptable valide l'amortissement de ces travaux auprès de la DGID, envoyez ici :\n"
        f"• {details_manq}."
    )
    return {
        "conforme": False,
        "statut_conformite": "A_VERIFIER_CABINET",
        "has_bail_dgid": bail_trouve,
        "alertes": alertes,
        "message_whatsapp": msg,
    }
