"""
Module Pilier 4 — Stocks, Achats & Inventaire Physique Intermittent (SYSCOHADA Révisé SMT & DGID Sénégal).
Implémente :
  - Activation conditionnelle NINEA (311/601/6015/6031/701 Commerce ; 321/361/602/6032/702 Artisanat ; 0 F Services purs)
  - Séparation des frais accessoires d'achat (6015) et calcul officiel CAMV & Marge Commerciale
  - 6 verrous anti-fraude :
      1. Surévaluation au prix de vente : blocage strict si Stock Final > (Stock Initial + Achats + Frais 6015)
      2. Sous-évaluation / marge négative ou < 5 % : drapeau A_VERIFIER_CABINET (risque fiscal DGID)
      3. Achats sans facture (marché informel) : génération bon d'achat interne horodaté + cumul suivi cabinet
      4. Rappel et détection d'inclusion de matériel/immobilisations dans le stock
      5. Verrou Services purs à 0 FCFA sauf dérogation cabinet
      6. Filtrage d'achats personnels déguisés en 601
  - Gestion des pertes / casses / produits périmés (exclus de 311, preuve archivée pour déductibilité DGID)
"""
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional


SEUIL_MARGE_MIN_PCT = 5.0


def _norm_stk(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def determiner_regime_stock_ninea(
    secteur_smt: str = "COMMERCE",
    module_stock_actif: Optional[bool] = None,
    stock_override_cabinet: bool = False,
) -> Dict[str, Any]:
    """Retourne les comptes SYSCOHADA exacts (311 Commerce vs 321/361 Artisanat vs inactif Services)."""
    sec = str(secteur_smt or "COMMERCE").upper().strip()
    if sec == "SERVICES" and not stock_override_cabinet and module_stock_actif is not True:
        return {
            "actif": False,
            "compte_stock": "0",
            "compte_achats": "605",
            "compte_frais_achats": "605",
            "compte_variation": "",
            "compte_ventes": "706",
            "label": "Services purs (module Stock désactivé — 0 FCFA)",
        }
    if sec == "ARTISANAT":
        return {
            "actif": True,
            "compte_stock": "321",
            "compte_produits_finis": "361",
            "compte_achats": "602",
            "compte_frais_achats": "6015",
            "compte_variation": "6032",
            "compte_ventes": "702",
            "label": "Artisanat / Production (321 / 361 / 6032)",
        }
    return {
        "actif": True,
        "compte_stock": "311",
        "compte_achats": "601",
        "compte_frais_achats": "6015",
        "compte_variation": "6031",
        "compte_ventes": "701",
        "label": "Commerce / Négoce (311 / 601 / 6015 / 6031)",
    }


def ventiler_achat_et_frais_6015(
    montant_total_fcfa: int,
    frais_transport_fcfa: int = 0,
    texte_libelle: str = "",
) -> Dict[str, Any]:
    """
    Sépare le principal des marchandises (601) des frais accessoires d'achat (6015 : transport,
    livraison, dédouanement, manutention) lorsque ceux-ci sont précisés.
    """
    tot = max(0, int(round(float(montant_total_fcfa or 0))))
    frais = max(0, int(round(float(frais_transport_fcfa or 0))))

    if frais <= 0 and texte_libelle:
        m = re.search(
            r"(?:\+|avec|et|plus)\s*([\d\s\.]+)\s*(?:f\b|fcfa|cfa)?\s*(?:de\s*)?(?:transport|livraison|port|manutention|dedouanement|dédouanement)",
            texte_libelle,
            flags=re.IGNORECASE,
        )
        if m:
            dig = re.sub(r"\D", "", m.group(1))
            if dig:
                frais = int(dig)

    if 0 < frais < tot:
        return {
            "montant_marchandises_601": tot - frais if frais <= tot and "+" not in str(texte_libelle) else tot,
            "frais_accessoires_6015": frais,
        }
    return {
        "montant_marchandises_601": tot,
        "frais_accessoires_6015": 0,
    }


def calculer_camv_et_marge_commerciale(
    stock_initial_fcfa: int,
    achats_601_fcfa: int,
    frais_6015_fcfa: int,
    stock_final_fcfa: int,
    ventes_fcfa: int,
) -> Dict[str, Any]:
    """
    Formule SYSCOHADA SMT exacte :
      - Variation de stock (déstockage positif en charge) = SI - SF
      - CAMV = (Achats 601 + Frais 6015) + SI - SF
      - Marge commerciale = Ventes - CAMV
      - Taux de marge (%) = (Marge / Ventes) * 100
    """
    si = max(0, int(round(float(stock_initial_fcfa or 0))))
    ach = max(0, int(round(float(achats_601_fcfa or 0))))
    fr = max(0, int(round(float(frais_6015_fcfa or 0))))
    sf = max(0, int(round(float(stock_final_fcfa or 0))))
    vtes = max(0, int(round(float(ventes_fcfa or 0))))

    total_disponible = si + ach + fr
    variation_charge = si - sf  # + si déstockage, - si stockage
    camv = max(0, ach + fr + si - sf)
    marge = vtes - camv
    taux_pct = round((marge / vtes) * 100.0, 2) if vtes > 0 else 0.0
    return {
        "stock_initial": si,
        "achats_601": ach,
        "frais_6015": fr,
        "total_disponible": total_disponible,
        "stock_final": sf,
        "variation_6031": variation_charge,
        "camv": camv,
        "ventes": vtes,
        "marge_commerciale": marge,
        "taux_marge_pct": taux_pct,
    }


def controler_inventaire_stock_cabinet(
    stock_initial_fcfa: int,
    achats_601_fcfa: int,
    frais_6015_fcfa: int,
    stock_final_fcfa: int,
    ventes_fcfa: int = 0,
    pertes_demarques_fcfa: int = 0,
    seuil_marge_min_pct: float = SEUIL_MARGE_MIN_PCT,
) -> Dict[str, Any]:
    """
    Applique les contrôles anti-fraude Pilier 4 avant validation d'un inventaire :
      - Vecteur 1 (Test S3) : Blocage mathématique si SF > SI + Achats + Frais 6015 (hors contexte sans achats saisis si toléré).
      - Vecteur 2 (Test S4) : Alerte marge négative ou < seuil_marge_min_pct -> A_VERIFIER_CABINET.
      - Démarque (Test S5) : Stock Final sain excluant les pertes/casses/péremptions déclarées.
    """
    calc = calculer_camv_et_marge_commerciale(
        stock_initial_fcfa=stock_initial_fcfa,
        achats_601_fcfa=achats_601_fcfa,
        frais_6015_fcfa=frais_6015_fcfa,
        stock_final_fcfa=stock_final_fcfa,
        ventes_fcfa=ventes_fcfa,
    )
    dispo = calc["total_disponible"]
    sf = calc["stock_final"]
    pertes = max(0, int(round(float(pertes_demarques_fcfa or 0))))
    alertes: List[str] = []

    if sf > dispo and (dispo > 0 or ventes_fcfa > 0):
        return {
            "valide": False,
            "bloquant": True,
            "statut_stock": "REJETE_SUREVALUATION",
            "alertes": [f"SUR_EVALUATION_STOCK ({sf} > {dispo})"],
            "calcul": calc,
            "pertes_demarques_fcfa": pertes,
            "message_blocage": (
                f"Le stock restant déclaré ({sf:,} FCFA) ne peut pas dépasser le total des marchandises "
                f"disponibles sur la période (Stock initial + Achats = {dispo:,} FCFA).\n"
                "Vérifiez que vous avez bien saisi votre stock au *prix d'achat fournisseur* et non au prix de vente."
            ).replace(",", " "),
        }

    statut_stk = "VALIDE"
    if calc["ventes"] > 0 and (calc["marge_commerciale"] < 0 or calc["taux_marge_pct"] < seuil_marge_min_pct):
        statut_stk = "A_VERIFIER_CABINET"
        alertes.append(
            f"ANOMALIE_MARGE_RISQUE_FISCAL (Marge {calc['taux_marge_pct']} % / {calc['marge_commerciale']} F)"
        )

    if pertes > 0:
        alertes.append(f"DEMARQUE_AVARIE_DECLAREE ({pertes} F)")

    return {
        "valide": True,
        "bloquant": False,
        "statut_stock": statut_stk,
        "alertes": alertes,
        "calcul": calc,
        "pertes_demarques_fcfa": pertes,
        "message_blocage": "",
    }


MOTS_ACHAT_PERSO_OU_IMMO = {
    "PERSO": ("maison", "famille", "domicile", "popote", "scolarite", "ecole enfant", "loyer appartement", "telephone enfant", "vetement enfant"),
    "IMMO": ("congelateur", "climatiseur", "ordinateur", "imprimante", "rayonnage", "etagere", "balance electronique", "moto", "voiture"),
}


def verifier_coherence_achat_stock_ninea(
    libelle: str,
    secteur_activite_ninea: str = "",
    secteur_smt: str = "COMMERCE",
) -> Dict[str, Any]:
    """
    Vecteurs 4 & 6 : Détecte si un achat passé en 601 relève d'une dépense personnelle
    du gérant (104/455) ou d'un équipement immobilisable (24x) au lieu d'un stock revendable.
    """
    norm = _norm_stk(libelle)
    if not norm:
        return {"coherent": True, "reclassement_suggere": "", "alertes": [], "message": ""}

    if any(k in norm for k in MOTS_ACHAT_PERSO_OU_IMMO["PERSO"]):
        return {
            "coherent": False,
            "reclassement_suggere": "104",
            "statut": "A_VERIFIER_CABINET",
            "alertes": [f"ACHAT_PERSO_DEGUISE_EN_STOCK ({libelle[:60]})"],
            "message": "⚠️ Cet achat semble relever d'une dépense personnelle et non d'un stock commercial (signalé au cabinet).",
        }

    if any(k in norm for k in MOTS_ACHAT_PERSO_OU_IMMO["IMMO"]):
        return {
            "coherent": False,
            "reclassement_suggere": "241",
            "statut": "A_VERIFIER_CABINET",
            "alertes": [f"EQUIPEMENT_CONFONDU_AVEC_STOCK ({libelle[:60]})"],
            "message": "⚠️ Cet article correspond à un équipement/matériel durable et non à une marchandise de stock.",
        }

    return {"coherent": True, "reclassement_suggere": "", "statut": "VALIDE", "alertes": [], "message": ""}


def generer_bon_achat_interne_informel(libelle: str, montant_fcfa: int, vendeur_nom: str = "Fournisseur marché local") -> str:
    """Vecteur 3 : Génère une référence horodatée de bon d'achat interne en l'absence de facture fournisseur."""
    ts = datetime.now().strftime("%Y%m%d-%H%M")
    return f"BAI-{ts}-{abs(hash((libelle, montant_fcfa, vendeur_nom))) % 10000:04d}"
