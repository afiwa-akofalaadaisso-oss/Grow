"""
Module Piliers 3 & 7 — Créances Clients (411/416), Dettes Fournisseurs (401),
Avances & Acomptes (4091 / 4191 / 421) — SYSCOHADA Révisé SMT & DGID Sénégal.

Implémente :
  1. Séparation Actif / Passif sans compensation (Article 34 AUDCIF) :
       Actif  : 4091 (Avances versées fourn.) • 411 (Clients) • 416 (Clients douteux > 90j) • 421 (Avances personnel)
       Passif : 4191 (Avances reçues clients) • 401 (Fournisseurs)
  2. Cycle complet Avance client (4191 -> Livraison -> Facture 701/411 -> Apurement) avec TVA CGU vs Réel Sénégal.
  3. Paiement par tranches & Matching automatique Wave/OM <-> Créance 411 (zéro double comptage CA 701).
  4. Balance âgée (0-30j, 31-60j, 61-90j, >90j), reclassement auto 416 (>90j) & revue dépréciation 491 (>180j).
  5. Avances sur salaire (421) : déduction & apurement automatique sur paie mensuelle (661) + alerte plafond.
  6. 6 verrous anti-fraude : créances fictives 411 (>200k sans BL / >40% CA trimestriel), dissimulation CA en 4191 (>60j),
     double comptage encaissement 411, dettes fictives 401 (>120j / sans NINEA), avances 421 non apurées, créances irrécouvrables.
"""
import re
import unicodedata
from datetime import date, datetime
from typing import Any, Dict, List, Optional


SEUIL_CREANCE_411_BL_FCFA = 200_000
SEUIL_DETTE_401_NINEA_FCFA = 200_000
SEUIL_CONCENTRATION_411_PCT = 40.0
DELAI_DOUTEUX_416_JOURS = 90
DELAI_DEPRECIATION_491_JOURS = 180
DELAI_AVANCE_4191_ALERTE_JOURS = 60
DELAI_DETTE_401_ALERTE_JOURS = 120
TAUX_TVA_SENEGAL = 0.18


def _norm_tr_t(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def _parse_date_iso(val: Any) -> Optional[date]:
    s = str(val or "").strip()[:10]
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            return datetime.strptime(s, "%Y-%m-%d").date()
        except Exception:
            return None
    if len(s) == 10 and s[2] == "/" and s[5] == "/":
        try:
            return datetime.strptime(s, "%d/%m/%Y").date()
        except Exception:
            return None
    return None


def calculer_tva_tiers_selon_regime(
    montant_ttc_fcfa: int,
    assujetti_tva: bool = False,
    nature: str = "LIVRAISON_BIENS",
    etape: str = "LIVRAISON",
) -> Dict[str, Any]:
    """
    CGI Sénégal :
      - CGU (non assujetti TVA) : TTC = HT, TVA = 0 FCFA.
      - Régime Réel :
          * Prestation de services : TVA (4432) exigible dès l'acompte (etape='ACOMPTE').
          * Livraison de biens : TVA (4431) exigible à la livraison (0 sur acompte pur).
    """
    ttc = max(0, int(round(float(montant_ttc_fcfa or 0))))
    if not assujetti_tva:
        return {"assujetti_tva": False, "montant_ttc": ttc, "montant_ht": ttc, "tva_fcfa": 0, "compte_tva": "", "exigible": False}

    nat = str(nature or "LIVRAISON_BIENS").upper()
    etp = str(etape or "LIVRAISON").upper()
    exigible = (nat == "PRESTATION_SERVICES") or (etp in ("LIVRAISON", "FACTURE_FINALE"))
    if not exigible:
        return {"assujetti_tva": True, "montant_ttc": ttc, "montant_ht": ttc, "tva_fcfa": 0, "compte_tva": "", "exigible": False}

    ht = int(round(ttc / (1.0 + TAUX_TVA_SENEGAL)))
    tva = max(0, ttc - ht)
    cpt_tva = "4432" if nat == "PRESTATION_SERVICES" else "4431"
    return {"assujetti_tva": True, "montant_ttc": ttc, "montant_ht": ht, "tva_fcfa": tva, "compte_tva": cpt_tva, "exigible": True}


def basculer_avance_client_4191_en_vente_701(
    avance_fcfa: int,
    montant_total_vente_fcfa: int,
    solde_encaisse_fcfa: int = 0,
    assujetti_tva: bool = False,
    nature: str = "LIVRAISON_BIENS",
) -> Dict[str, Any]:
    """
    Règle d'or #1 (Cycle complet Avance 4191 -> Livraison -> Vente 701 & Apurement 411/4191).
      Exemple T-TIERS 1 (CGU) :
        - Avance reçue = 100 000 F (4191) -> CA 701 = 0 F.
        - Livraison totale = 250 000 F + solde encaissé = 150 000 F :
            -> CA 701 = 250 000 F, 4191 = 0 F (apuré), 411 = 0 F, Trésorerie totale = +250 000 F.
    """
    av = max(0, int(round(float(avance_fcfa or 0))))
    tot = max(0, int(round(float(montant_total_vente_fcfa or 0))))
    solde_paye = max(0, int(round(float(solde_encaisse_fcfa or 0))))
    tva_info = calculer_tva_tiers_selon_regime(tot, assujetti_tva=assujetti_tva, nature=nature, etape="LIVRAISON")

    compte_vente = "706" if str(nature or "").upper() == "PRESTATION_SERVICES" else "701"
    ca_ht = tva_info["montant_ht"]
    reste_du_411 = max(0, tot - av - solde_paye)
    return {
        "etape": "LIVRAISON_ET_APUREMENT",
        "compte_vente": compte_vente,
        "ca_ht_7xx": ca_ht,
        "tva_443": tva_info["tva_fcfa"],
        "montant_total_ttc": tot,
        "avance_apuree_4191": av,
        "solde_4191_apres": 0,
        "solde_encaisse": solde_paye,
        "total_tresorerie": av + solde_paye,
        "reste_creance_411": reste_du_411,
        "ecritures_syscohada": [
            {"debit": "411", "credit": compte_vente, "montant": ca_ht, "libelle": "Constatation vente définitive à livraison"},
            {"debit": "4191", "credit": "411", "montant": av, "libelle": "Apurement avance client 4191 sur facture finale"},
        ] + ([{"debit": "5212/571", "credit": "411", "montant": solde_paye, "libelle": "Encaissement solde client"}] if solde_paye > 0 else []),
    }


def rechercher_correspondance_client_reglement_411(
    fiches_dettes_creances: List[Dict[str, Any]],
    nom_ou_libelle: str = "",
    telephone: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Vecteur anti-fraude #3 : Évite la double comptabilisation CA 701 lors du règlement
    d'une créance client 411 (Wave / OM / Espèces).
    """
    norm_txt = _norm_tr_t(nom_ou_libelle)
    tel_clean = re.sub(r"\D", "", str(telephone or ""))
    tel_tail = tel_clean[-9:] if len(tel_clean) >= 8 else ""

    for f in (fiches_dettes_creances or []):
        if str(f.get("type") or "").upper() != "CREANCE_CLIENT":
            continue
        if str(f.get("statut") or "").upper() == "SOLDE":
            continue
        reste = int(round(float(f.get("montant_restant_fcfa") or 0)))
        if reste <= 0:
            continue
        tiers_n = _norm_tr_t(f.get("tiers_nom"))
        notes_n = _norm_tr_t(str(f.get("notes") or ""))
        if tel_tail and (tel_tail in re.sub(r"\D", "", notes_n) or tel_tail in re.sub(r"\D", "", tiers_n)):
            return f
        if tiers_n and len(tiers_n) >= 3:
            toks = [w for w in re.split(r"\W+", tiers_n) if len(w) >= 3]
            if tiers_n in norm_txt or (toks and all(w in norm_txt for w in toks)):
                return f
    return None


def controler_creation_creance_411_et_dette_401(
    type_op: str,
    tiers_nom: str,
    montant_fcfa: int,
    telephone: str = "",
    has_preuve: bool = False,
    ninea_fournisseur: str = "",
    ca_trimestre_fcfa: int = 0,
    encours_411_total_fcfa: int = 0,
) -> Dict[str, Any]:
    """
    Vecteurs anti-fraude #1 & #4 :
      - Créance 411 > 200 000 F sans bon de livraison / identité complète -> alerte banque & cabinet.
      - Encours 411 > 40 % du CA trimestriel -> alerte concentration / risque CA fictif.
      - Dette 401 > 200 000 F sans facture + NINEA fournisseur -> alerte charge fictive.
    """
    typ = str(type_op or "CREANCE_CLIENT").upper()
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    alertes: List[str] = []

    if typ == "CREANCE_CLIENT":
        if mnt > SEUIL_CREANCE_411_BL_FCFA and (not has_preuve or len(str(tiers_nom or "").strip()) < 3):
            alertes.append("CREANCE_411_SANS_BON_LIVRAISON")
        if ca_trimestre_fcfa > 0 and (encours_411_total_fcfa + mnt) > (SEUIL_CONCENTRATION_411_PCT / 100.0) * ca_trimestre_fcfa:
            alertes.append("ALERTE_BANQUE_CONCENTRATION_411_GT_40PCT")
    else:
        if mnt > SEUIL_DETTE_401_NINEA_FCFA and (not has_preuve or not str(ninea_fournisseur or "").strip()):
            alertes.append("DETTE_401_SANS_FACTURE_NINEA")

    statut_conf = "A_VERIFIER_CABINET" if alertes else "VALIDE"
    return {"statut_conformite": statut_conf, "alertes": alertes, "a_justificatif_requis": bool(alertes)}


def calculer_et_apurer_avances_salaire_421(
    salaire_brut_fcfa: int,
    avances_421_ouvertes_fcfa: int,
) -> Dict[str, Any]:
    """
    T-TIERS 5 & Vecteur #5 :
    Déduit automatiquement les avances sur salaire (421) lors du paiement de la paie (661).
      Exemple : Avance 421 = 50 000 F + Salaire mensuel = 180 000 F
        -> 421 apuré de 50 000 F (reste 0 F), sortie nette de paie = 130 000 F, charge totale 661 = 180 000 F.
    """
    brut = max(0, int(round(float(salaire_brut_fcfa or 0))))
    av = max(0, int(round(float(avances_421_ouvertes_fcfa or 0))))
    apure = min(brut, av)
    net_treso = max(0, brut - apure)
    reliquat_421 = max(0, av - apure)
    return {
        "salaire_brut_661": brut,
        "avance_421_initiale": av,
        "avance_apuree_421": apure,
        "solde_421_apres": reliquat_421,
        "net_a_payer_tresorerie": net_treso,
        "alerte_plafond_421": av > brut,
    }


def calculer_etats_tiers_et_balance_agee(
    dettes_creances: List[Dict[str, Any]],
    transactions: Optional[List[Dict[str, Any]]] = None,
    ref_date: Optional[date] = None,
    avances_commandes: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Calcule sans compensation (Article 34 AUDCIF) :
      - Actif Circulant Tiers : 411 sain, 416 douteux (>90j), 4091 avances versées, 421 avances personnel
      - Passif Circulant Tiers : 401 fournisseurs, 4191 avances reçues clients
      - Balance Âgée Clients & Fournisseurs (0-30j, 31-60j, 61-90j, >90j)
      - Reclassement auto 416 (>90j) & revue dépréciation 491 (>180j)
      - Alerte avances clients 4191 ouvertes > 60 jours (Risque Cut-off / Minoration CA)
      - Alerte dettes fournisseurs 401 > 120 jours
    """
    today_d = ref_date or datetime.now().date()
    clients_411_sains = 0
    clients_douteux_416 = 0
    depreciation_491_suggeree = 0
    fournisseurs_401 = 0
    avances_clients_4191 = 0
    avances_fournisseurs_4091 = 0
    avances_personnel_421 = 0

    balance_agee_clients = {"0_30": 0, "31_60": 0, "61_90": 0, "gt_90": 0}
    balance_agee_fournisseurs = {"0_30": 0, "31_60": 0, "61_90": 0, "gt_90": 0}
    fiches_douteuses_416: List[Dict[str, Any]] = []
    dettes_anciennes_120j: List[Dict[str, Any]] = []
    avances_anciennes_60j: List[Dict[str, Any]] = []
    alertes: List[str] = []

    def _bucket_age(jours: int) -> str:
        if jours <= 30:
            return "0_30"
        if jours <= 60:
            return "31_60"
        if jours <= 90:
            return "61_90"
        return "gt_90"

    for row in (dettes_creances or []):
        statut = str(row.get("statut") or "").upper()
        if statut == "SOLDE":
            continue
        reste = max(0, int(round(float(row.get("montant_restant_fcfa") or 0))))
        if reste <= 0:
            continue
        typ = str(row.get("type") or "CREANCE_CLIENT").upper()
        ref_d = _parse_date_iso(row.get("date_echeance")) or _parse_date_iso(row.get("created_at")) or today_d
        retard_jours = max(0, (today_d - ref_d).days)
        bucket = _bucket_age(retard_jours)

        if "DETTE" in typ or "FOURN" in typ:
            fournisseurs_401 += reste
            balance_agee_fournisseurs[bucket] += reste
            if retard_jours > DELAI_DETTE_401_ALERTE_JOURS:
                dettes_anciennes_120j.append({
                    "id": row.get("id"),
                    "tiers_nom": row.get("tiers_nom") or "Fournisseur",
                    "montant_fcfa": reste,
                    "retard_jours": retard_jours,
                })
        else:
            balance_agee_clients[bucket] += reste
            if retard_jours > DELAI_DOUTEUX_416_JOURS or statut in ("DOUTEUX", "CLIENT_DOUTEUX_416"):
                clients_douteux_416 += reste
                besoin_491 = retard_jours >= DELAI_DEPRECIATION_491_JOURS
                if besoin_491:
                    depreciation_491_suggeree += reste
                fiches_douteuses_416.append({
                    "id": row.get("id"),
                    "tiers_nom": row.get("tiers_nom") or "Client",
                    "montant_fcfa": reste,
                    "retard_jours": retard_jours,
                    "compte_reclasse": "416",
                    "revue_provision_491": besoin_491 or True,
                })
            else:
                clients_411_sains += reste

    # Analyser les transactions 4091 / 4191 / 421 si pas de registre dédié ou en complément
    for tx in (transactions or []):
        src = str(tx.get("source_paiement") or "").upper()
        if src in ("PATRIMOINE", "INVENTAIRE"):
            continue
        cpt = str(tx.get("compte_syscohada") or "").strip()
        mnt = max(0, int(round(float(tx.get("montant_fcfa") or 0))))
        if mnt <= 0:
            continue
        flux = str(tx.get("type_flux") or "").upper()
        if cpt.startswith("419"):
            if flux == "ENTREE":
                avances_clients_4191 += mnt
                dt_tx = _parse_date_iso(tx.get("date_operation") or tx.get("created_at"))
                if dt_tx and (today_d - dt_tx).days > DELAI_AVANCE_4191_ALERTE_JOURS and not avances_commandes:
                    avances_anciennes_60j.append({
                        "client": tx.get("libelle") or "Client",
                        "montant_fcfa": mnt,
                        "age_jours": (today_d - dt_tx).days,
                        "badge": "Risque Cut-off / Minoration CA",
                    })
            else:
                avances_clients_4191 = max(0, avances_clients_4191 - mnt)
        elif cpt.startswith("409"):
            if flux == "SORTIE":
                avances_fournisseurs_4091 += mnt
            else:
                avances_fournisseurs_4091 = max(0, avances_fournisseurs_4091 - mnt)
        elif cpt.startswith("421"):
            if flux == "SORTIE":
                avances_personnel_421 += mnt
            else:
                avances_personnel_421 = max(0, avances_personnel_421 - mnt)

    for av in (avances_commandes or []):
        if str(av.get("statut") or "EN_ATTENTE_LIVRAISON").upper() != "EN_ATTENTE_LIVRAISON":
            continue
        dt_av = _parse_date_iso(av.get("date") or av.get("created_at")) or today_d
        age_j = max(0, (today_d - dt_av).days)
        if age_j > DELAI_AVANCE_4191_ALERTE_JOURS:
            avances_anciennes_60j.append({
                "id": av.get("id"),
                "client": av.get("client") or "Client",
                "montant_fcfa": int(round(float(av.get("montant_avance_fcfa") or 0))),
                "age_jours": age_j,
                "badge": "Risque Cut-off / Minoration CA",
            })

    if fiches_douteuses_416:
        alertes.append("CLIENTS_DOUTEUX_416_RECLASSEMENT")
    if avances_anciennes_60j:
        alertes.append("AVANCES_4191_GT_60J_RISQUE_CUTOFF")
    if dettes_anciennes_120j:
        alertes.append("DETTES_401_GT_120J")
    if avances_personnel_421 > 0:
        alertes.append("AVANCES_421_NON_APUREES")

    return {
        "actif_circulant": {
            "creances_411_saines": clients_411_sains,
            "clients_douteux_416": clients_douteux_416,
            "total_clients_brut": clients_411_sains + clients_douteux_416,
            "avances_fournisseurs_4091": avances_fournisseurs_4091,
            "avances_personnel_421": avances_personnel_421,
        },
        "passif_circulant": {
            "dettes_fournisseurs_401": fournisseurs_401,
            "avances_clients_4191": avances_clients_4191,
        },
        "depreciation_491_proposee": depreciation_491_suggeree,
        "balance_agee_clients": balance_agee_clients,
        "balance_agee_fournisseurs": balance_agee_fournisseurs,
        "fiches_douteuses_416": fiches_douteuses_416,
        "avances_anciennes_60j": avances_anciennes_60j,
        "dettes_anciennes_120j": dettes_anciennes_120j,
        "cut_off_fin_exercice": {
            "avances_clients_4191_a_reporter": avances_clients_4191,
            "avances_fournisseurs_4091_a_reporter": avances_fournisseurs_4091,
        },
        "alertes": alertes,
    }
