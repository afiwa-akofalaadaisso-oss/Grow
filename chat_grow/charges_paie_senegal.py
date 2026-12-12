"""
Module Pilier 6 — Autres Charges d'Exploitation, Paie Sénégal (VRS / IPRES / CSS / CFCE)
& Conformité Fiscale (CGI Sénégal & SYSCOHADA Révisé SMT).

Implémente :
  1. Calculateur officiel de Paie Sénégal (Brut 661, Net 422, Retenues IPRES 5,6 % / VRS-IR-TRIMF 447,
     Apurement avances 421, Charges patronales 664 : IPRES 8,4 % + CSS 7 % PF + 1 % AT + CFCE 3 %).
  2. Contrôles normatifs & 6 verrous anti-fraude :
       - P6-1 (Vecteur #2) : Verrou Statut EI vs Société — salaire dirigeant EI bloqué en 661 -> basculé en 104
       - P6-2 : Cycle Paie complet Brut 661 / Avances 421 / Organismes 431 & 447 / Net 422
       - P6-3 (Vecteur #1) : Filtrage dépenses personnelles (supermarché, école, Canal+, loisirs) -> 104 / 455
       - P6-4 (Vecteur #4) : Isolation amendes, contraventions & pénalités en 647/658 (Non déductible CGI)
       - P6-5 (Vecteur #5) : Contrôle croisé Carburant / Entretien (6053/624) <-> Véhicule inscrit en 245 / 622
       - Vecteur #6 : Contrôle NINEA prestataire sur factures 632/624/612/637 > 50 000 FCFA
       - Vecteur #3 : Alerte salariés permanents sans CNI / immatriculation IPRES-CSS (> 3 mois)
       - Règle #4 : Calcul & alerte Retenue à la source BRS 5 % (loyers 622 / honoraires 632 / 637)
  3. Synthèse analytique Pilier 6 (Cascade VA -> EBE -> Résultat d'exploitation -> Réintégrations fiscales).
"""
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional


PLAFOND_IPRES_RG_MENSUEL = 432_000
PLAFOND_CSS_PF_MENSUEL = 63_000
SEUIL_PRESTATION_NINEA_FCFA = 50_000
TAUX_BRS_SENEGAL = 0.05

MOTS_PERSO_EXPLOIT_FILTRE = (
    "canal+", "canal plus", "frais scolaires", "ecole enfant", "école enfant",
    "scolarite", "scolarité", "fournitures scolaires", "auchan", "carrefour",
    "casino supermarche", "citydia", "courses menageres", "courses ménagères",
    "popote", "pharmacie famille", "sortie famille", "loisir", "restaurant famille",
    "loyer personnel", "loyer perso", "loyer maison", "loyer domicile", "loyer famille",
    "facture personnelle", "facture perso",
)

MOTS_AMENDES_NON_DEDUCTIBLES = (
    "amende", "contravention", "penalite", "pénalité", "majoration fiscale",
    "majoration retard", "pv routier", "proces-verbal", "procès-verbal", "infraction",
)

MOTS_SALAIRE_DIRIGEANT = (
    "mon salaire", "mon propre salaire", "salaire du patron", "salaire patron",
    "salaire gerant", "salaire gérant", "ma remuneration", "ma rémunération",
    "me payer un salaire", "je me paie", "je me paye",
)

MOTS_CARBURANT_OU_GARAGE = (
    "carburant", "essence", "gasoil", "diesel", "station service", "station-service",
    "totalenergies", "shell", "ola energy", "el ton", "elton", "vidange", "pneu",
    "mecanicien", "mécanicien", "garage automobile", "reparation vehicule", "réparation véhicule",
    "reparation voiture", "moto livraison",
)


def _norm_p6(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def calculer_bulletin_paie_senegal(
    salaire_brut_fcfa: int,
    avance_421_fcfa: int = 0,
    est_cadre: bool = False,
    taux_at_css_pct: float = 1.0,
) -> Dict[str, Any]:
    """
    Calcule le bulletin mensuel conforme Code du Travail & CGI Sénégal :
      - 661 : Salaire brut
      - Retenues salariales : IPRES RG (5,6 % plafonné 432k), VRS/IR+TRIMF (progressif simplifié DGID)
      - 421 : Déduction avance sur salaire
      - 422 : Net à payer au salarié
      - 664 : Charges patronales (IPRES 8,4 % [+ 2,4 % cadre], CSS 7 % PF + AT %, CFCE 3 %)
      - 431 : Total IPRES + CSS dû aux organismes sociaux
      - 447 : Retenue fiscale VRS/IR + CFCE due au Trésor (DGID)
    """
    brut = max(0, int(round(float(salaire_brut_fcfa or 0))))
    av = max(0, min(brut, int(round(float(avance_421_fcfa or 0)))))
    assiette_ipres_rg = min(brut, PLAFOND_IPRES_RG_MENSUEL)
    assiette_css = min(brut, PLAFOND_CSS_PF_MENSUEL)

    ipres_sal = int(round(assiette_ipres_rg * 0.056))
    ipres_cadre_sal = int(round(min(brut, 1_296_000) * 0.024)) if est_cadre else 0

    # Barème simplifié IR + TRIMF Sénégal (exonéré IR sous ~63 000 F/mois + TRIMF minimal)
    trimf = 900 if brut >= 50_000 else 0
    if brut <= 63_000:
        ir_mensuel = 0
    elif brut <= 150_000:
        ir_mensuel = int(round((brut - 63_000) * 0.12))
    elif brut <= 400_000:
        ir_mensuel = int(round((150_000 - 63_000) * 0.12 + (brut - 150_000) * 0.20))
    else:
        ir_mensuel = int(round((150_000 - 63_000) * 0.12 + 250_000 * 0.20 + (brut - 400_000) * 0.30))

    retenue_fiscale_447 = ir_mensuel + trimf
    retenues_salariales = ipres_sal + ipres_cadre_sal + retenue_fiscale_447
    net_avant_avance = max(0, brut - retenues_salariales)
    net_a_payer_422 = max(0, net_avant_avance - av)

    # Charges patronales (664)
    ipres_pat = int(round(assiette_ipres_rg * 0.084))
    ipres_cadre_pat = int(round(min(brut, 1_296_000) * 0.036)) if est_cadre else 0
    css_pf_pat = int(round(assiette_css * 0.07))
    css_at_pat = int(round(assiette_css * (max(1.0, float(taux_at_css_pct)) / 100.0)))
    cfce_pat = int(round(brut * 0.03))
    charges_patronales_664 = ipres_pat + ipres_cadre_pat + css_pf_pat + css_at_pat + cfce_pat

    total_organismes_431 = ipres_sal + ipres_cadre_sal + ipres_pat + ipres_cadre_pat + css_pf_pat + css_at_pat
    total_tresor_447 = retenue_fiscale_447 + cfce_pat

    return {
        "salaire_brut_661": brut,
        "ipres_salariale": ipres_sal + ipres_cadre_sal,
        "retenue_fiscale_vrs_ir_trimf": retenue_fiscale_447,
        "avance_apuree_421": av,
        "net_avant_avance": net_avant_avance,
        "net_a_payer_422": net_a_payer_422,
        "charges_patronales_664": charges_patronales_664,
        "detail_patronal": {
            "ipres_patronal": ipres_pat + ipres_cadre_pat,
            "css_pf": css_pf_pat,
            "css_at": css_at_pat,
            "cfce": cfce_pat,
        },
        "compte_431_ipres_css": total_organismes_431,
        "compte_447_tresor_vrs_cfce": total_tresor_447,
        "cout_total_employeur": brut + charges_patronales_664,
    }


def _entreprise_a_vehicule_pro(
    immobilisations_registre: Optional[List[Dict[str, Any]]] = None,
    transactions: Optional[List[Dict[str, Any]]] = None,
) -> bool:
    for it in (immobilisations_registre or []):
        cpt = str(it.get("compte") or it.get("compte_syscohada") or "")
        des = _norm_p6(it.get("designation"))
        if cpt.startswith("245") or any(w in des for w in ("voiture", "camion", "vehicule", "utilitaire", "moto", "tricycle", "pickup")):
            return True
    for tx in (transactions or []):
        cpt = str(tx.get("compte_syscohada") or "")
        lib = _norm_p6(tx.get("libelle"))
        if cpt.startswith("245"):
            return True
        if cpt.startswith("622") and any(w in lib for w in ("location vehicule", "location voiture", "location camion")):
            return True
    return False


def controler_conformite_charge_pilier6(
    libelle: str,
    compte_syscohada: str,
    montant_fcfa: int,
    statut_juridique: str = "EI",
    secteur_smt: str = "COMMERCE",
    ninea_prestataire: str = "",
    immobilisations_registre: Optional[List[Dict[str, Any]]] = None,
    transactions: Optional[List[Dict[str, Any]]] = None,
    assujetti_tva_ou_reel: bool = False,
) -> Dict[str, Any]:
    """
    Applique les 6 verrous anti-fraude & contrôles DGID Sénégal du Pilier 6 :
      1. Dépense personnelle en charge pro (hors restauration si supermarché) -> bascule 104 / 455
      2. Salaire de l'exploitant individuel en 661 -> bloqué en 661 et reclassé 104
      3. Amendes / contraventions / pénalités -> 647 avec drapeau non déductible fiscalement
      4. Carburant / garage (6053/624) sans véhicule 245 / location -> A_VERIFIER_CABINET
      5. Prestation 632/624/612/637 > 50 000 F sans NINEA prestataire -> Risque réintégration CGI
      6. Alerte retenue BRS 5 % (447) sur loyer (622) / honoraires (632/637)
    """
    norm = _norm_p6(libelle)
    cpt = str(compte_syscohada or "605").strip()
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    st_j = str(statut_juridique or "EI").upper().strip()
    is_societe = st_j in ("SOCIETE", "SARL", "SAS", "SA", "SUARL", "SNC")
    is_resto = any(k in _norm_p6(secteur_smt) for k in ("restaur", "traiteur", "hotel", "boulanger", "aliment"))
    alertes: List[str] = []
    notes_wh: List[str] = []
    reclasse = False
    non_deductible = False
    brs_5pct_447 = 0
    statut_val = "VALIDE_PME"

    # 1. Salaire fictif de l'exploitant individuel (P6-1)
    if (cpt.startswith("661") or "salaire" in norm) and any(k in norm for k in MOTS_SALAIRE_DIRIGEANT) and not is_societe:
        cpt = "104"
        reclasse = True
        alertes.append("SALAIRE_EXPLOITANT_EI_RECLASSE_104")
        notes_wh.append(
            "⚖️ *En Entreprise Individuelle (EI)*, l'exploitant ne peut pas se verser de salaire déductible en *661*. "
            "Cette somme est automatiquement enregistrée dans votre *Compte de l'exploitant (104)*."
        )
        return {
            "compte_retenu": cpt,
            "est_professionnel": False,
            "reclasse": True,
            "non_deductible_fiscal": False,
            "brs_5pct_447": 0,
            "statut_validation": "VALIDE_PME",
            "alertes": alertes,
            "message_whatsapp": "\n".join(notes_wh),
        }

    # 2. Filtrage dépenses personnelles déguisées en charges d'exploitation (P6-3)
    perso_hit = any(k in norm for k in MOTS_PERSO_EXPLOIT_FILTRE)
    if perso_hit and not (is_resto and any(k in norm for k in ("auchan", "carrefour", "citydia"))):
        cpt = "455" if is_societe else "104"
        reclasse = True
        alertes.append("DEPENSE_PERSO_RECLASSEE_" + cpt)
        notes_wh.append(
            f"🚫 *Dépense personnelle détectée* : impossible de l'imputer en charge d'exploitation. "
            f"Reclassée automatiquement en *Compte {cpt}* ({'Associé' if is_societe else 'Exploitant'})."
        )
        return {
            "compte_retenu": cpt,
            "est_professionnel": False,
            "reclasse": True,
            "non_deductible_fiscal": False,
            "brs_5pct_447": 0,
            "statut_validation": "A_VERIFIER_CABINET" if is_societe else "VALIDE_PME",
            "alertes": alertes,
            "message_whatsapp": "\n".join(notes_wh),
        }

    # 3. Amendes & Pénalités non déductibles (P6-4)
    if cpt.startswith("647") or any(k in norm for k in MOTS_AMENDES_NON_DEDUCTIBLES):
        cpt = "647"
        non_deductible = True
        statut_val = "A_VERIFIER_CABINET"
        alertes.append("CHARGE_NON_DEDUCTIBLE_AMENDE_647")
        notes_wh.append(
            "⚖️ *Amende / Pénalité (Compte 647)* : enregistrée avec le drapeau *« Non déductible fiscalement — À réintégrer »* pour votre cabinet."
        )

    # 4. Carburant / Garage sans véhicule enregistré au Pilier 5 (P6-5)
    elif (cpt.startswith(("6053", "624")) or any(k in norm for k in MOTS_CARBURANT_OU_GARAGE)) and any(k in norm for k in MOTS_CARBURANT_OU_GARAGE):
        if not _entreprise_a_vehicule_pro(immobilisations_registre, transactions):
            statut_val = "A_VERIFIER_CABINET"
            alertes.append("CARBURANT_OU_GARAGE_SANS_VEHICULE_245")
            notes_wh.append(
                "⚠️ *Cohérence Véhicule (Pilier 5 ↔ Pilier 6) :* aucun véhicule n'est inscrit dans vos équipements (245) ou locations. "
                "Ce frais est marqué *« À vérifier par le cabinet »* — pensez à ajouter votre véhicule si vous l'utilisez pour l'activité."
            )

    # 5. Facture de prestation > 50 000 F sans NINEA prestataire (Vecteur #6)
    if cpt.startswith(("632", "624", "612", "637")) and mnt > SEUIL_PRESTATION_NINEA_FCFA and not str(ninea_prestataire or "").strip():
        statut_val = "A_VERIFIER_CABINET"
        alertes.append("PRESTATION_SANS_NINEA_RISQUE_CGI")
        notes_wh.append(
            "🔎 *Vigilance CGI Sénégal :* facture de prestation > 50 000 FCFA sans NINEA prestataire détecté (risque de réintégration fiscale signalé au cabinet)."
        )

    # 6. Alerte retenue BRS 5 % (447) sur loyers (622) / honoraires (632 / 637)
    if (cpt.startswith("622") or cpt.startswith("632") or cpt.startswith("637")) and (is_societe or assujetti_tva_ou_reel):
        brs_5pct_447 = int(round(mnt * TAUX_BRS_SENEGAL))
        alertes.append("ALERTE_RETENUE_BRS_5PCT_447")
        notes_wh.append(
            f"📌 *Rappel Retenue à la Source 5 % (BRS / 447) :* {brs_5pct_447:,} FCFA à vérifier avec votre cabinet.".replace(",", " ")
        )

    return {
        "compte_retenu": cpt,
        "est_professionnel": True,
        "reclasse": reclasse,
        "non_deductible_fiscal": non_deductible,
        "brs_5pct_447": brs_5pct_447,
        "statut_validation": statut_val,
        "alertes": alertes,
        "message_whatsapp": "\n".join(notes_wh),
    }


def verifier_conformite_effectifs_ipres(
    employes: List[Dict[str, Any]],
    numero_employeur_ipres_css: str = "",
    mois_activite_paie: int = 1,
) -> Dict[str, Any]:
    """Vecteur #3 : Vérifie que chaque salarié permanent a une fiche complète (CNI) et un N° IPRES/CSS après 3 mois."""
    incomplets = [
        e.get("nom") or "Salarié"
        for e in (employes or [])
        if not str(e.get("cni") or e.get("numero_cni") or "").strip()
    ]
    alertes: List[str] = []
    if incomplets:
        alertes.append("SALARIES_SANS_CNI")
    if (employes or []) and mois_activite_paie > 3 and not str(numero_employeur_ipres_css or "").strip():
        alertes.append("RISQUE_REDRESSEMENT_SOCIAL_IPRES_CSS")
    return {"alertes": alertes, "salaries_sans_cni": incomplets, "conforme": len(alertes) == 0}


def generer_etats_charges_paie_pilier6(
    transactions: List[Dict[str, Any]],
    employes: Optional[List[Dict[str, Any]]] = None,
    dotations_681: int = 0,
    numero_employeur_ipres: str = "",
    etats_tiers: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Produit l'état Pilier 6 pour le Cabinet & les exports :
      - Cascade Compte de Résultat (CA à l'instant t hors avances & acomptes, intégrant créances/dettes/charges)
      - Charges non déductibles à réintégrer (647 amendes, etc.)
      - Cumul BRS 5 % (447) à déclarer
      - Alertes conformité sociale (IPRES/CSS)
    """
    ventes = 0
    avances_tx = 0
    achats_consommes_et_var = 0
    var_603 = 0
    frais_gen_605_638 = 0
    impots_641 = 0
    non_deductibles: List[Dict[str, Any]] = []
    salaires_661 = 0
    charges_soc_664 = 0
    brs_5pct_total = 0

    for tx in (transactions or []):
        src = str(tx.get("source_paiement") or "").upper()
        if src in ("PATRIMOINE", "INVENTAIRE"):
            continue
        cpt = str(tx.get("compte_syscohada") or "").strip()
        mnt = max(0, int(round(float(tx.get("montant_fcfa") or 0))))
        if mnt <= 0:
            continue
        flux = str(tx.get("type_flux") or "").upper()
        lib = str(tx.get("libelle") or "")
        norm = _norm_p6(lib)

        # Exclure avances & acomptes clients (4191) du Chiffre d'affaires
        if cpt.startswith(("419", "409")) or any(k in norm for k in ("avance recue", "avance client", "acompte client", "acompte recu")):
            if flux == "ENTREE":
                avances_tx += mnt
            continue

        if cpt.startswith(("701", "702", "706", "707")) or (cpt.startswith("7") and not cpt.startswith("758")):
            ventes += mnt if flux == "ENTREE" else -mnt
        elif cpt.startswith(("601", "602")):
            achats_consommes_et_var += mnt
        elif cpt.startswith("603"):
            var_603 += mnt if flux == "ENTREE" else -mnt
        elif cpt.startswith("647") or any(k in norm for k in MOTS_AMENDES_NON_DEDUCTIBLES):
            non_deductibles.append({"libelle": lib, "compte": "647", "montant_fcfa": mnt, "motif": "Amende / Pénalité CGI"})
            impots_641 += mnt
        elif cpt.startswith("64"):
            impots_641 += mnt
        elif cpt.startswith("661"):
            salaires_661 += mnt
        elif cpt.startswith("664"):
            charges_soc_664 += mnt
        elif cpt.startswith("6") and not cpt.startswith("681"):
            frais_gen_605_638 += mnt
            if cpt.startswith(("622", "632", "637")):
                brs_5pct_total += int(round(mnt * TAUX_BRS_SENEGAL))

    tiers_d = etats_tiers if isinstance(etats_tiers, dict) else {}
    creances_411 = int((tiers_d.get("actif_circulant") or {}).get("total_clients_brut") or 0)
    avances_4191 = int((tiers_d.get("passif_circulant") or {}).get("avances_clients_4191") or 0) or avances_tx
    dettes_401 = int((tiers_d.get("passif_circulant") or {}).get("dettes_fournisseurs_401") or 0)

    # CA à l'instant t : ventes encaissées (hors avances 4191) + créances clients (411)
    ca_instant_t = max(0, ventes + creances_411)
    total_charges_exploit = (achats_consommes_et_var - var_603) + frais_gen_605_638 + impots_641 + salaires_661 + charges_soc_664 + int(round(float(dotations_681 or 0)))

    marge_commerciale = ca_instant_t - (achats_consommes_et_var - var_603)
    valeur_ajoutee = marge_commerciale - frais_gen_605_638
    ebe = valeur_ajoutee - impots_641 - (salaires_661 + charges_soc_664)
    resultat_exploitation = ebe - int(round(float(dotations_681 or 0)))
    resultat_net_instant_t = resultat_exploitation - dettes_401

    total_non_ded = sum(x["montant_fcfa"] for x in non_deductibles)
    eff_chk = verifier_conformite_effectifs_ipres(employes or [], numero_employeur_ipres_css=numero_employeur_ipres)

    return {
        "cascade_resultat": {
            "chiffre_affaires": ca_instant_t,
            "ventes_encaissees": ventes,
            "creances_clients_411": creances_411,
            "avances_acomptes_exclus_4191": avances_4191,
            "dettes_fournisseurs_401": dettes_401,
            "total_charges_exploitation": total_charges_exploit,
            "marge_commerciale": marge_commerciale,
            "valeur_ajoutee": valeur_ajoutee,
            "ebe": ebe,
            "dotations_681": int(round(float(dotations_681 or 0))),
            "resultat_exploitation": resultat_exploitation,
            "resultat_net_instant_t": resultat_net_instant_t,
        },
        "charges_non_deductibles": non_deductibles,
        "total_a_reintegrer_fiscal": total_non_ded,
        "brs_5pct_447_estime": brs_5pct_total,
        "conformite_sociale": eff_chk,
    }
