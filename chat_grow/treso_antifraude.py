"""
Module Piliers 2 & 8 — Trésorerie Numérique (Wave / Orange Money), Caisse Espèces & Virements Internes
Référentiel : SYSCOHADA Révisé (SMT) & Doctrine Fiscale DGID Sénégal.

Implémente les 5 règles d'or cabinet & les 6 verrous anti-fraude :
  1. Séparation stricte des canaux : 5211 Banque (J-BQ), 5212 Wave Business (J-WAVE),
     5213 Orange Money (J-OM), 571 Caisse Espèces (J-CAISSE), 585 Virements internes (J-OD),
     6318 Frais & Commissions opérateurs.
  2. Interdiction absolue d'une Caisse Négative (571 < 0) : blocage strict de toute dépense cash
     supérieure au solde disponible en caisse.
  3. Comptabilisation au Brut + isolation automatique des frais opérateurs en 6318.
  4. Neutralisation stricte des Virements Internes (585) et détection des « Dépôts chez agent »
     (jamais comptabilisés en Chiffre d'Affaires 701).
  5. Contrôle fiscal DGID Sénégal des dépenses espèces > 100 000 FCFA sans facture probante.
  6. Distinction 104 (EI) vs 455 (Société SARL/SAS) avec alerte juridique ABS si 455 débiteur.
  7. Brouillard de Caisse & PV de Billetage (571 théorique vs compté -> 658 manquant / 758 excédent).
  8. Validation authenticité SMS / ID transaction Mobile Money (Wave / Orange Money).
"""
import re
import unicodedata
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional


SEUIL_ESPECES_DGID_FCFA = 100_000

PLAN_COMPTES_TRESO = {
    "5211": {"compte": "5211", "journal": "J-BQ", "label": "Banque classique"},
    "5212": {"compte": "5212", "journal": "J-WAVE", "label": "Wave Business / Mobile Money Wave"},
    "5213": {"compte": "5213", "journal": "J-OM", "label": "Orange Money Marchand / Pro"},
    "571": {"compte": "571", "journal": "J-CAISSE", "label": "Caisse Espèces Physique"},
    "585": {"compte": "585", "journal": "J-OD", "label": "Virements internes (Compte pivot)"},
    "6318": {"compte": "6318", "journal": "J-OD", "label": "Frais & Commissions Mobile Money / Bancaires"},
}

MOTS_DEPOT_AGENT_OU_TRANSFERT = (
    "depot chez agent",
    "dépôt chez agent",
    "depot agent",
    "depot cash wave",
    "depot especes wave",
    "dépôt espèces wave",
    "depot caisse vers wave",
    "versement caisse wave",
    "versement banque",
    "depot banque",
    "dépôt banque",
    "retrait wave vers caisse",
    "retrait chez agent",
    "alimentation caisse",
    "transfert interne",
    "virement interne",
    "sweep",
    "balayage",
)

MOTS_DEPENSES_PERSO_ABS = (
    "frais scolaires",
    "ecole enfant",
    "école enfant",
    "scolarite",
    "scolarité",
    "popote",
    "famille",
    "familial",
    "familiale",
    "restaurant familial",
    "besoin personnel",
    "besoins personnels",
    "usage personnel",
    "proche",
    "epouse",
    "épouse",
    "mari",
    "maison",
)


def _norm_tr(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def determiner_compte_et_journal_treso(source_paiement: str = "", libelle: str = "") -> Dict[str, str]:
    """Associe chaque flux à son compte SYSCOHADA SMT exact et son journal auxiliaire."""
    src = str(source_paiement or "").upper().strip()
    lib = _norm_tr(libelle)
    if src in ("ESPECES", "CASH", "CAISSE"):
        return {"compte": "571", "journal": "J-CAISSE", "canal": "caisse", "label": "Caisse Espèces (571)"}
    if "ORANGE" in src or src in ("OM", "ORANGE_MONEY", "ORANGE_BUSINESS"):
        return {"compte": "5213", "journal": "J-OM", "canal": "orange", "label": "Orange Money (5213)"}
    if "WAVE" in src:
        return {"compte": "5212", "journal": "J-WAVE", "canal": "wave", "label": "Wave Business (5212)"}
    if any(k in src for k in ("BANQ", "CBAO", "BDK", "BOA", "ECOBANK", "SGBS", "BICIS")):
        return {"compte": "5211", "journal": "J-BQ", "canal": "banque", "label": "Banque (5211)"}
    if "orange money" in lib or "max it" in lib:
        return {"compte": "5213", "journal": "J-OM", "canal": "orange", "label": "Orange Money (5213)"}
    if "wave" in lib:
        return {"compte": "5212", "journal": "J-WAVE", "canal": "wave", "label": "Wave Business (5212)"}
    if "banque" in lib or "virement bancaire" in lib:
        return {"compte": "5211", "journal": "J-BQ", "canal": "banque", "label": "Banque (5211)"}
    return {"compte": "571", "journal": "J-CAISSE", "canal": "caisse", "label": "Caisse Espèces (571)"}


def _est_source_cash(source_paiement: str) -> bool:
    src = str(source_paiement or "").upper().strip()
    return src in ("ESPECES", "CASH", "CAISSE", "")


def _detecter_dest_virement(src_upper: str, raw_lib_norm: str) -> str:
    if "caisse" in raw_lib_norm or "especes" in raw_lib_norm or "cash" in raw_lib_norm:
        if "vers caisse" in raw_lib_norm or "pour caisse" in raw_lib_norm or "alimentation caisse" in raw_lib_norm or not _est_source_cash(src_upper):
            return "caisse"
    if "banque" in raw_lib_norm or "cbao" in raw_lib_norm or "bdk" in raw_lib_norm or "boa" in raw_lib_norm:
        return "banque"
    if "orange" in raw_lib_norm or " om" in raw_lib_norm or "max it" in raw_lib_norm:
        return "orange"
    if "wave" in raw_lib_norm:
        return "wave"
    if _est_source_cash(src_upper):
        return "wave"
    return "caisse"


def calculer_soldes_canaux_smt(
    transactions: List[Dict[str, Any]],
    soldes_initiaux: Optional[Dict[str, int]] = None,
    custom_channels: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Calcule la position de trésorerie exacte par poche (5211 Banque, 5212 Wave, 5213 OM, 571 Caisse + canaux personnalisés),
    le solde de neutralisation 585, le cumul des frais 6318, le compte courant associé 455,
    et les alertes fiscales/juridiques (571 < 0 historique, 455 débiteur ABS, cash > 100k sans preuve).
    """
    init = soldes_initiaux or {}
    poches = {
        "banque": int(init.get("banque") or 0),
        "wave": int(init.get("wave") or 0),
        "orange": int(init.get("orange") or 0),
        "caisse": int(init.get("caisse") or 0),
    }
    custom_poches: Dict[str, int] = {}
    custom_labels: Dict[str, str] = {}
    if isinstance(custom_channels, dict):
        for ck, cv in custom_channels.items():
            c_key = re.sub(r"[^a-z0-9_]", "_", str(ck or "").lower()).strip("_")
            if not c_key:
                continue
            if isinstance(cv, dict):
                custom_labels[c_key] = str(cv.get("label") or c_key.replace("_", " ").title()).strip()
                custom_poches[c_key] = int(round(float(cv.get("solde_initial") or 0)))
            else:
                custom_labels[c_key] = c_key.replace("_", " ").title()
                custom_poches[c_key] = int(round(float(cv or 0)))
    solde_585_transit = 0
    frais_6318 = 0
    apports_455 = 0
    retraits_455 = 0
    prelevements_104 = 0
    ecarts_658 = 0
    ecarts_758 = 0
    total_virements_585 = 0
    encaissements_clients = 0
    cash_gt_100k_sans_preuve: List[Dict[str, Any]] = []
    virements_585_details: List[Dict[str, Any]] = []

    for tx in (transactions or []):
        src = str(tx.get("source_paiement") or "ESPECES").upper().strip()
        if src in ("CREDIT", "A_CREDIT", "CARNET", "PATRIMOINE", "INVENTAIRE", "APUREMENT_OD", "CAISSE_EXTERIEURE"):
            continue
        mnt = max(0, int(round(float(tx.get("montant_fcfa") or 0))))
        if mnt <= 0:
            continue
        cpt = str(tx.get("compte_syscohada") or "").strip()
        flux = str(tx.get("type_flux") or "SORTIE").upper().strip()
        raw_lib = _norm_tr(tx.get("libelle"))
        statut = str(tx.get("statut_validation") or "").upper().strip()
        info_c = determiner_compte_et_journal_treso(src, raw_lib)
        poche = info_c["canal"]
        custom_key = ""
        if src not in ("ESPECES", "CASH", "CAISSE", "CAISSE_EXTERIEURE") and poche == "caisse":
            cand_k = re.sub(r"[^a-z0-9_]", "_", src.lower().replace("custom_", "")).strip("_")
            if cand_k and (cand_k in custom_poches or src.startswith("CUSTOM_")):
                custom_key = cand_k
                if custom_key not in custom_poches:
                    custom_poches[custom_key] = 0
                    custom_labels[custom_key] = cand_k.replace("_", " ").title()

        is_585 = cpt.startswith("585") or flux == "VIREMENT_INTERNE" or any(
            k in raw_lib for k in ("sweep", "virement interne", "transfert interne", "depot agent", "depot chez agent")
        )
        if is_585:
            if flux == "SORTIE" or flux == "VIREMENT_INTERNE":
                total_virements_585 += mnt
                dest_p = _detecter_dest_virement(src, raw_lib)
                poches[poche] -= mnt
                if statut == "EN_ATTENTE_BOUCLAGE_585":
                    solde_585_transit += mnt
                else:
                    poches[dest_p] += mnt
                virements_585_details.append({
                    "montant": mnt,
                    "source": poche,
                    "destination": dest_p,
                    "en_suspens": statut == "EN_ATTENTE_BOUCLAGE_585",
                    "libelle": tx.get("libelle") or "Virement interne 585",
                })
            elif flux == "ENTREE":
                poches[poche] += mnt
                solde_585_transit = max(0, solde_585_transit - mnt)
            continue

        # Flux standard d'encaissement ou décaissement
        if flux == "ENTREE":
            if custom_key:
                custom_poches[custom_key] += mnt
            else:
                poches[poche] += mnt
            if cpt.startswith(("70", "411", "419")):
                encaissements_clients += mnt
        else:
            if custom_key:
                custom_poches[custom_key] -= mnt
            else:
                poches[poche] -= mnt

        if cpt.startswith("631"):
            frais_6318 += mnt
        elif cpt.startswith("455"):
            if flux == "ENTREE":
                apports_455 += mnt
            else:
                retraits_455 += mnt
        elif cpt.startswith("104") or cpt.startswith("108"):
            if flux == "ENTREE":
                prelevements_104 -= mnt
            else:
                prelevements_104 += mnt
        elif cpt.startswith("658"):
            ecarts_658 += mnt
        elif cpt.startswith("758"):
            ecarts_758 += mnt

        has_preuve = bool(tx.get("justificatif_url") or tx.get("preuve")) or statut in ("VALIDE_COMPTABLE",)
        # Dépenses cash > 100 000 F sans facture (sauf ventes 7xx, virements 585 et prélèvements 104/455)
        if (
            _est_source_cash(src)
            and flux == "SORTIE"
            and mnt > SEUIL_ESPECES_DGID_FCFA
            and not cpt.startswith(("7", "585", "104", "455"))
            and (statut in ("EN_ATTENTE_PREUVE", "EN_ATTENTE_JUSTIFICATIF", "A_VERIFIER_CABINET") or not tx.get("justificatif_url"))
        ):
            cash_gt_100k_sans_preuve.append({
                "id": tx.get("id"),
                "libelle": tx.get("libelle") or "Dépense espèces",
                "montant_fcfa": mnt,
                "date": tx.get("date_operation") or "",
            })

    solde_455_net = apports_455 - retraits_455
    total_custom = sum(custom_poches.values())
    total_treso = poches["banque"] + poches["wave"] + poches["orange"] + poches["caisse"] + total_custom
    custom_list = [
        {"key": ck, "label": custom_labels.get(ck, ck.title()), "solde": custom_poches[ck]}
        for ck in custom_poches
    ]
    alertes: List[str] = []
    if poches["caisse"] < 0:
        alertes.append("CAISSE_571_NEGATIF")
    if solde_585_transit != 0:
        alertes.append("VIREMENT_585_EN_SUSPENS")
    if solde_455_net < 0:
        alertes.append("COMPTE_COURANT_455_DEBITEUR_ABS")
    if cash_gt_100k_sans_preuve:
        alertes.append("DEPENSES_ESPECES_100K_SANS_FACTURE_DGID")
    alerte_cavalerie_585 = bool(total_virements_585 > 0 and encaissements_clients > 0 and total_virements_585 > (0.5 * encaissements_clients))
    ratio_cavalerie = round((total_virements_585 / encaissements_clients) * 100.0, 1) if encaissements_clients > 0 else (100.0 if total_virements_585 > 0 else 0.0)
    if alerte_cavalerie_585:
        alertes.append("CAVALERIE_585_MOUVEMENTS_CIRCULAIRES")

    return {
        "banque_5211": poches["banque"],
        "wave_5212": poches["wave"],
        "orange_5213": poches["orange"],
        "caisse_571": poches["caisse"],
        "custom_channels": custom_list,
        "total_tresorerie": total_treso,
        "solde_585_transit": solde_585_transit,
        "total_virements_585": total_virements_585,
        "encaissements_clients": encaissements_clients,
        "ratio_cavalerie_585_pct": ratio_cavalerie,
        "alerte_cavalerie_585": alerte_cavalerie_585,
        "frais_6318_total": frais_6318,
        "apports_455": apports_455,
        "retraits_455": retraits_455,
        "solde_455_net": solde_455_net,
        "alerte_abs_455": solde_455_net < 0,
        "prelevements_104_net": prelevements_104,
        "ecarts_658": ecarts_658,
        "ecarts_758": ecarts_758,
        "depenses_cash_100k_sans_facture": cash_gt_100k_sans_preuve,
        "virements_585": virements_585_details,
        "alertes": alertes,
    }


def controler_solde_caisse_non_negatif(
    solde_caisse_571: int,
    montant_sortie_fcfa: int,
    source_paiement: str = "ESPECES",
    type_flux: str = "SORTIE",
    langue: str = "fr",
) -> Dict[str, Any]:
    """
    Règle d'or #1 SYSCOHADA / DGID Sénégal :
    Une caisse espèces (571) ne peut JAMAIS être créditrice (< 0 FCFA).
    """
    solde_c = int(round(float(solde_caisse_571 or 0)))
    mnt = max(0, int(round(float(montant_sortie_fcfa or 0))))
    flux = str(type_flux or "SORTIE").upper().strip()
    if not _est_source_cash(source_paiement) or flux == "ENTREE" or mnt <= 0:
        return {"valide": True, "bloquant": False, "solde_caisse_571": solde_c}

    if mnt > max(0, solde_c):
        manque = mnt - max(0, solde_c)
        fmt_solde = f"{solde_c:,}".replace(",", " ")
        fmt_mnt = f"{mnt:,}".replace(",", " ")
        fmt_manque = f"{manque:,}".replace(",", " ")
        if langue == "wo":
            msg = (
                f"🚫 *Caisse espèces (571) bloqué — solde négatif interdit !*\n\n"
                f"• Xaalis bi nekk ci sa caisse leegi : *{fmt_solde} FCFA*\n"
                f"• Li nga bëgg génne : *{fmt_mnt} FCFA*\n\n"
                f"Dafa dess *{fmt_manque} FCFA*. Bindal njëkk ventes yi ci caisse walla sa apport personnel (104/455) bala ngay génne xaliss bi."
            )
        else:
            msg = (
                f"🚫 *Sortie en espèces bloquée : une caisse (571) ne peut pas devenir négative !*\n\n"
                f"• Solde actuel en Caisse (571) : *{fmt_solde} FCFA*\n"
                f"• Montant demandé en sortie : *{fmt_mnt} FCFA*\n"
                f"• Manquant constaté : *{fmt_manque} FCFA*\n\n"
                "👉 *Comment régulariser avant de réessayer :*\n"
                "1️⃣ Enregistrez les ventes espèces oubliées (*« Vente cash ... »*),\n"
                "2️⃣ Ou déclarez un apport de trésorerie du gérant/associé (*« Apport caisse ... »*)."
            )
        return {
            "valide": False,
            "bloquant": True,
            "code": "CAISSE_NEGATIF_BLOQUE",
            "solde_caisse_571": solde_c,
            "manque_fcfa": manque,
            "message_blocage": msg,
        }
    return {"valide": True, "bloquant": False, "solde_caisse_571": solde_c}


def ventiler_flux_mobile_money_avec_frais_631(
    montant_fcfa: int,
    frais_fcfa: int = 0,
    sens: str = "ENTREE",
    net_indique: bool = False,
    operateur: str = "WAVE",
) -> Dict[str, Any]:
    """
    Règle d'or #2 : Comptabilisation au Brut + Frais opérateurs isolés en 6318.
      - ENTREE brut 200 000 F avec 2 000 F de frais -> 701 = 200 000 F, 6318 = 2 000 F, Net 521x = 198 000 F.
      - SORTIE fournisseur 50 000 F + 500 F frais -> 601/401 = 50 000 F, 6318 = 500 F, Décaissement 521x = 50 500 F.
    """
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    frais = max(0, int(round(float(frais_fcfa or 0))))
    direction = str(sens or "ENTREE").upper().strip()
    c_info = determiner_compte_et_journal_treso(operateur)

    if direction == "ENTREE":
        brut_ca = (mnt + frais) if net_indique else mnt
        net_recu = mnt if net_indique else max(0, mnt - frais)
        return {
            "sens": "ENTREE",
            "compte_treso": c_info["compte"],
            "journal": c_info["journal"],
            "montant_principal": brut_ca,
            "frais_6318": frais,
            "net_tresorerie": net_recu,
        }

    return {
        "sens": "SORTIE",
        "compte_treso": c_info["compte"],
        "journal": c_info["journal"],
        "montant_principal": mnt,
        "frais_6318": frais,
        "net_tresorerie": -(mnt + frais),
    }


def detecter_virement_interne_585_et_depot_agent(texte: str, source_hint: str = "") -> Dict[str, Any]:
    """
    Vecteur anti-fraude #4 : Détecte un dépôt chez agent Wave/OM, un retrait vers caisse
    ou un transfert entre poches pour forcer le compte 585 (jamais 701 Chiffre d'Affaires).
    """
    norm = _norm_tr(texte)
    est_585 = any(k in norm for k in MOTS_DEPOT_AGENT_OU_TRANSFERT)
    if not est_585:
        return {"est_virement_585": False}

    src = str(source_hint or "").upper().strip()
    if any(k in norm for k in ("depot chez agent", "depot agent", "depot cash wave", "caisse vers wave", "versement caisse wave")):
        src_p = "ESPECES"
        dest_p = "ORANGE_MONEY" if ("orange" in norm or " om" in norm) else "WAVE_BUSINESS"
    elif "retrait" in norm and ("caisse" in norm or "agent" in norm or "wave" in norm or "orange" in norm):
        src_p = "ORANGE_MONEY" if ("orange" in norm or " om" in norm) else "WAVE_BUSINESS"
        dest_p = "ESPECES"
    elif "banque" in norm and not "par banque" in norm:
        src_p = src or "ESPECES"
        dest_p = "BANQUE" if _est_source_cash(src_p) else "ESPECES"
    else:
        src_p = src or "ESPECES"
        dest_p = "ESPECES" if not _est_source_cash(src_p) else ("ORANGE_MONEY" if "orange" in norm else "WAVE_BUSINESS")

    return {
        "est_virement_585": True,
        "compte_syscohada": "585",
        "type_flux": "VIREMENT_INTERNE",
        "source_paiement": src_p,
        "dest_paiement": dest_p,
        "libelle": f"Virement interne 585 ({src_p} -> {dest_p})",
    }


def valider_authenticite_preuve_mobile_money(
    texte_ou_ocr: str,
    operateur: str = "",
    reference_externe: str = "",
    montant_fcfa: int = 0,
) -> Dict[str, Any]:
    """
    Vecteur anti-fraude #1 : Vérifie la cohérence de la référence et de l'en-tête SMS/capture Wave/OM.
    """
    txt = str(texte_ou_ocr or "")
    norm = _norm_tr(txt)
    ref = str(reference_externe or "").strip()

    has_official_id = bool(
        re.search(r"\b(?:T[A-Z0-9]{6,}|WV[-_]?[A-Z0-9]{4,}|W-[A-Z0-9]{4,}|CI\d{6,}(?:\.\d+)?|PP\d{6,}(?:\.\d+)?|MP\d{6,}(?:\.\d+)?|TXN[-_A-Z0-9]{5,})\b", f"{txt} {ref}", re.IGNORECASE)
    )
    has_fraud_cues = any(k in norm for k in ("faux sms", "montage", "capture modifiee", "photoshop", "ecran modifie"))
    looks_like_sms = any(k in norm for k in ("vous avez recu", "vous avez envoye", "nouveau solde", "wave", "orange money"))

    if has_fraud_cues or (looks_like_sms and montant_fcfa >= 25_000 and not has_official_id and not ref):
        return {
            "authentique": False,
            "suspect": True,
            "code": "FAKE_OR_UNVERIFIED_MM_REF",
            "statut_validation": "A_VERIFIER_CABINET",
            "message": (
                "⚠️ *Vigilance Sécurité Wave/OM :* identifiant officiel de transaction manquant ou structure SMS suspecte. "
                "Vérifiez votre solde réel dans l'application Wave/Orange Money avant de livrer."
            ),
        }
    return {"authentique": True, "suspect": False, "code": "OK", "statut_validation": "VALIDE_PME", "message": ""}


def controler_prelevement_perso_et_abs(
    statut_juridique: str,
    libelle: str,
    montant_sortie_fcfa: int,
    solde_455_net_actuel: int = 0,
) -> Dict[str, Any]:
    """
    Vecteur anti-fraude #5 :
      - Entreprise Individuelle -> Compte 104 (Exploitant)
      - Société (SARL / SAS / SA) -> Compte 455 (Associé), jamais en charge 6xx.
        Si solde_455_net devient négatif (< 0), alerte juridique ABS (Abus de Biens Sociaux) côté cabinet & WhatsApp.
    """
    st_j = str(statut_juridique or "EI").upper().strip()
    mnt = max(0, int(round(float(montant_sortie_fcfa or 0))))
    is_societe = st_j in ("SOCIETE", "SARL", "SAS", "SA", "SUARL", "SNC")
    if not is_societe:
        return {
            "compte_syscohada": "104",
            "est_societe": False,
            "alerte_abs": False,
            "statut_validation": "VALIDE_PME",
            "message_whatsapp": "",
            "alerte_cabinet": "",
        }

    nouveau_455 = int(round(float(solde_455_net_actuel or 0))) - mnt
    is_abs = nouveau_455 < 0
    return {
        "compte_syscohada": "455",
        "est_societe": True,
        "nouveau_solde_455": nouveau_455,
        "alerte_abs": is_abs,
        "statut_validation": "A_VERIFIER_CABINET" if is_abs else "VALIDE_PME",
        "alerte_cabinet": "COMPTE_COURANT_455_DEBITEUR_ABS" if is_abs else "",
        "message_whatsapp": (
            f"\n🚨 *Alerte Juridique Société (Compte 455 débiteur à {nouveau_455:,} FCFA) :* ".replace(",", " ")
            + "en SARL/SAS, vos prélèvements personnels dépassent vos apports en compte courant d'associé (risque d'Abus de Biens Sociaux signalé au cabinet)."
            if is_abs
            else ""
        ),
    }


def controler_depense_especes_dgid(
    montant_fcfa: int,
    source_paiement: str,
    has_preuve: bool = False,
    type_flux: str = "SORTIE",
) -> Dict[str, Any]:
    """
    Règle d'or #4 (CGI Sénégal) :
    Décaissement espèces > 100 000 FCFA sans pièce probante -> drapeau DGID cabinet.
    """
    mnt = max(0, int(round(float(montant_fcfa or 0))))
    flux = str(type_flux or "SORTIE").upper().strip()
    if _est_source_cash(source_paiement) and flux == "SORTIE" and mnt > SEUIL_ESPECES_DGID_FCFA and not has_preuve:
        return {
            "risque_dgid": True,
            "code": "RISQUE_REINTEGRATION_DGID_ESPECES",
            "avertissement_whatsapp": (
                f"\n⚖️ *Vigilance fiscale DGID Sénégal :* un paiement en espèces supérieur à *{SEUIL_ESPECES_DGID_FCFA:,} FCFA* ".replace(",", " ")
                + "sans facture normalisée (NINEA fournisseur) risque une réintégration fiscale. Envoyez la photo du reçu !"
            ),
            "alerte_cabinet": "Justificatif manquant — Risque fiscal DGID (> 100 000 FCFA espèces)",
        }
    return {"risque_dgid": False, "code": "OK", "avertissement_whatsapp": "", "alerte_cabinet": ""}


def calculer_et_controler_billetage_caisse(
    solde_theorique_571: int,
    especes_comptees_fcfa: int,
    qualification_ecart: str = "",
) -> Dict[str, Any]:
    """
    Règle d'or #5 & Vecteur anti-fraude #6 :
    PV d'inventaire physique de caisse (billetage).
      - ecart == 0 : Caisse 571 conforme.
      - ecart < 0  : Manquant de caisse -> compte 658 (Charges diverses).
      - ecart > 0  : Excédent non justifié -> blocage clôture jusqu'à qualification
                     (701 vente omise, 104/455 apport dirigeant, ou 758 excédent de caisse).
    """
    th = int(round(float(solde_theorique_571 or 0)))
    reel = max(0, int(round(float(especes_comptees_fcfa or 0))))
    ecart = reel - th
    qual = str(qualification_ecart or "").upper().strip()

    if ecart == 0:
        return {
            "conforme": True,
            "bloquant_cloture": False,
            "statut": "CONFORME",
            "solde_theorique_571": th,
            "especes_comptees_fcfa": reel,
            "ecart_fcfa": 0,
            "compte_regularisation": "",
            "message": f"✅ PV de Caisse conforme : solde physique = solde théorique ({reel:,} FCFA).".replace(",", " "),
        }

    if ecart < 0:
        manq = abs(ecart)
        return {
            "conforme": False,
            "bloquant_cloture": False,
            "statut": "MANQUANT_658",
            "solde_theorique_571": th,
            "especes_comptees_fcfa": reel,
            "ecart_fcfa": ecart,
            "montant_regularisation": manq,
            "compte_regularisation": "658",
            "message": (
                f"⚠️ *Manquant de caisse constaté : -{manq:,} FCFA* ".replace(",", " ")
                + "(Théorique vs compté) -> régularisation en *Compte 658 (Charges diverses)*."
            ),
        }

    # Excédent de caisse (réel > théorique)
    if qual in ("701", "104", "455", "758"):
        return {
            "conforme": True,
            "bloquant_cloture": False,
            "statut": f"EXCEDENT_QUALIFIE_{qual}",
            "solde_theorique_571": th,
            "especes_comptees_fcfa": reel,
            "ecart_fcfa": ecart,
            "montant_regularisation": ecart,
            "compte_regularisation": qual,
            "message": f"✅ Excédent de caisse (+{ecart:,} FCFA) régularisé en compte *{qual}*.".replace(",", " "),
        }

    return {
        "conforme": False,
        "bloquant_cloture": True,
        "statut": "ECART_EXCEDENT_A_QUALIFIER",
        "solde_theorique_571": th,
        "especes_comptees_fcfa": reel,
        "ecart_fcfa": ecart,
        "montant_regularisation": ecart,
        "compte_regularisation": "",
        "message": (
            f"🔒 *Clôture caisse bloquée — Excédent inexpliqué de +{ecart:,} FCFA !*\n".replace(",", " ")
            + "La caisse contient plus d'espèces que le journal 571. Qualifiez cet écart avant clôture :\n"
            "• *701* : Ventes espèces non saisies\n"
            "• *104 / 455* : Apport personnel du dirigeant\n"
            "• *758* : Excédent de caisse signalé au cabinet"
        ),
    }


EDITEURS_PDF_SUSPECTS = (
    "ilovepdf", "canva", "photoshop", "smallpdf", "sejda", "pdf2go",
    "foxit phantom", "gimp", "microsoft word", "libreoffice", "acrobat",
)


def controler_integrite_pdf_releve(
    media_bytes: Optional[bytes] = None,
    metadata_dict: Optional[Dict[str, Any]] = None,
    solde_ouverture: Optional[int] = None,
    solde_cloture: Optional[int] = None,
    total_entrees: int = 0,
    total_sorties: int = 0,
    total_frais: int = 0,
    tolerance_fcfa: int = 10,
) -> Dict[str, Any]:
    """
    Vecteur anti-fraude avancé #1 : Contrôle d'intégrité d'un relevé PDF Wave/OM.
      1. Inspection métadonnées PDF (/Producer, /Creator) pour repérer les éditeurs tiers.
      2. Cohérence arithmétique : Solde ouverture + Entrées - Sorties - Frais == Solde clôture.
    """
    meta = dict(metadata_dict or {})
    if media_bytes and not meta:
        try:
            import io
            from pypdf import PdfReader
            rd = PdfReader(io.BytesIO(media_bytes))
            raw_m = rd.metadata or {}
            meta = {str(k).lstrip("/"): str(v or "") for k, v in raw_m.items()}
        except Exception:
            pass

    meta_blob = _norm_tr(" ".join(str(v) for v in meta.values()))
    editeurs_trouves = [ed for ed in EDITEURS_PDF_SUSPECTS if ed in meta_blob]
    alertes: List[str] = []
    if editeurs_trouves:
        alertes.append(f"PDF_METADONNEES_MODIFIEES ({', '.join(editeurs_trouves)})")

    ecart_arith = 0
    if solde_ouverture is not None and solde_cloture is not None:
        so = int(round(float(solde_ouverture)))
        sc = int(round(float(solde_cloture)))
        attendu = so + int(total_entrees or 0) - int(total_sorties or 0) - int(total_frais or 0)
        ecart_arith = sc - attendu
        if abs(ecart_arith) > tolerance_fcfa:
            alertes.append(f"PDF_INCOHERENCE_ARITHMETIQUE ({ecart_arith:+d} FCFA)")

    if alertes:
        return {
            "valide": False,
            "bloquant": True,
            "statut": "REJETE_SUSPICION_FRAUDE_PDF",
            "alertes": alertes,
            "editeurs_suspects": editeurs_trouves,
            "ecart_arithmetique_fcfa": ecart_arith,
            "message_rejet": (
                "🚫 *Relevé PDF rejeté pour anomalie d'intégrité :*\n"
                "Ce fichier présente une incohérence arithmétique entre les opérations et le solde final "
                "ou une trace de modification par un éditeur PDF tiers.\n"
                "Merci d'exporter directement le PDF original non retouché depuis votre portail Wave Business / Orange Money."
            ),
        }
    return {
        "valide": True,
        "bloquant": False,
        "statut": "VALIDE",
        "alertes": [],
        "editeurs_suspects": [],
        "ecart_arithmetique_fcfa": 0,
        "message_rejet": "",
    }


def controler_continuite_releves_hebdo(
    solde_ouverture_semaine_n: Optional[int],
    dernier_solde_cloture_connu: Optional[int],
    operateur: str = "WAVE_BUSINESS",
    tolerance_fcfa: int = 5,
) -> Dict[str, Any]:
    """
    Vecteur anti-fraude avancé #2 : Contrôle de continuité des relevés hebdomadaires (Trou de semaine).
    Vérifie que Solde d'ouverture Semaine N == Solde de clôture Semaine N-1.
    """
    if solde_ouverture_semaine_n is None or dernier_solde_cloture_connu is None:
        return {"continuite_ok": True, "statut": "VALIDE", "ecart_fcfa": 0, "alertes": [], "message": ""}
    ouv = int(round(float(solde_ouverture_semaine_n)))
    clot_prev = int(round(float(dernier_solde_cloture_connu)))
    ecart = ouv - clot_prev
    if abs(ecart) > tolerance_fcfa:
        return {
            "continuite_ok": False,
            "statut": "RUPTURE_PISTE_AUDIT",
            "ecart_fcfa": ecart,
            "alertes": [f"RUPTURE_CONTINUITE_RELEVE_{operateur} ({ecart:+d} F)"],
            "message": (
                f"⚠️ *Rupture de piste d'audit détectée sur votre relevé {operateur} :*\n"
                f"• Clôture du relevé précédent : *{_fmt_tr(clot_prev)} FCFA*\n"
                f"• Ouverture de ce relevé : *{_fmt_tr(ouv)} FCFA* (écart : *{ecart:+d} FCFA*).\n\n"
                "👉 Il manque probablement un relevé hebdomadaire intermédiaire. "
                "Merci d'envoyer le relevé manquant pour conserver votre certification cabinet/banque."
            ),
        }
    return {"continuite_ok": True, "statut": "VALIDE", "ecart_fcfa": 0, "alertes": [], "message": ""}


def _fmt_tr(v: int) -> str:
    return f"{int(v):,}".replace(",", " ")


def auditer_anomalies_avancees_smt(
    transactions: List[Dict[str, Any]],
    capital_social_fcfa: int = 0,
) -> Dict[str, Any]:
    """
    Regroupe les vecteurs anti-fraude avancés #4, #5 et #6 sur l'historique des transactions :
      - #4 : Pic anormal de ventes espèces (mois > 3x moyenne des 3 mois précédents sans hausse achats/numérique)
      - #5 : Fractionnement d'achats cash < 100 000 F cumulant > 100 000 F sur 24h/7j sans facture
      - #6 : Caisse négative masquée par apports cash répétés en 104 / 455 (Origine des fonds LAB/DGID)
    """
    from collections import defaultdict

    ventes_cash_mois: Dict[str, int] = defaultdict(int)
    ventes_num_mois: Dict[str, int] = defaultdict(int)
    achats_601_mois: Dict[str, int] = defaultdict(int)
    ca_total = 0

    cash_lots: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    apports_cash_104_455: List[Dict[str, Any]] = []

    for tx in (transactions or []):
        src = str(tx.get("source_paiement") or "ESPECES").upper().strip()
        if src in ("CREDIT", "A_CREDIT", "CARNET", "PATRIMOINE", "INVENTAIRE", "APUREMENT_OD", "CAISSE_EXTERIEURE"):
            continue
        cpt = str(tx.get("compte_syscohada") or "").strip()
        flux = str(tx.get("type_flux") or "SORTIE").upper().strip()
        mnt = max(0, int(round(float(tx.get("montant_fcfa") or 0))))
        if mnt <= 0:
            continue
        dt_str = str(tx.get("date_operation") or tx.get("created_at") or "")[:10]
        mois = dt_str[:7] if len(dt_str) >= 7 else "INCONNU"
        is_cash = _est_source_cash(src)

        if flux == "ENTREE" and cpt.startswith(("701", "702", "706", "707")):
            ca_total += mnt
            if is_cash:
                ventes_cash_mois[mois] += mnt
            else:
                ventes_num_mois[mois] += mnt
        elif flux == "SORTIE" and cpt.startswith(("601", "602")):
            achats_601_mois[mois] += mnt

        # #5 Fractionnement d'achats cash < 100 000 F sans justificatif
        has_preuve = bool(tx.get("justificatif_url") or tx.get("preuve"))
        if is_cash and flux == "SORTIE" and mnt < SEUIL_ESPECES_DGID_FCFA and not cpt.startswith(("585", "104", "455")) and not has_preuve:
            lib_n = re.sub(r"\d+", "", _norm_tr(tx.get("libelle") or "achat"))
            toks_f = [
                w for w in lib_n.split()
                if len(w) >= 3 and w not in {"achat", "achats", "paiement", "paye", "facture", "recu", "especes", "espece", "cash", "chez", "pour"}
            ]
            key_f = " ".join(toks_f[:2]) or "fournisseur_divers"
            cash_lots[key_f].append({"date": dt_str, "montant": mnt, "libelle": tx.get("libelle") or ""})

        # #6 Apports personnels cash répétés (104 / 455 en ENTREE espèces)
        if is_cash and flux == "ENTREE" and cpt.startswith(("104", "455", "108")):
            apports_cash_104_455.append({"date": dt_str, "montant": mnt, "compte": cpt})

    alertes: List[str] = []
    details: Dict[str, Any] = {
        "pics_ventes_especes": [],
        "fractionnements_cash": [],
        "apports_cash_suspects": {},
    }

    # Analyse #4 : Pic ventes espèces fin d'année / mois > 3x moyenne 3 mois précédents
    mois_tries = sorted(m for m in ventes_cash_mois.keys() if m != "INCONNU")
    for idx in range(1, len(mois_tries)):
        m_cur = mois_tries[idx]
        prev_ms = mois_tries[max(0, idx - 3):idx]
        avg_cash_prev = sum(ventes_cash_mois[pm] for pm in prev_ms) / len(prev_ms)
        avg_ach_prev = sum(achats_601_mois[pm] for pm in prev_ms) / len(prev_ms)
        if avg_cash_prev > 0 and ventes_cash_mois[m_cur] > (3.0 * avg_cash_prev) and ventes_cash_mois[m_cur] > 500_000:
            hausse_achats = (avg_ach_prev > 0 and achats_601_mois[m_cur] > 2.0 * avg_ach_prev)
            if not hausse_achats:
                alertes.append(f"PIC_VENTES_ESPECES_ANORMAL_{m_cur}")
                details["pics_ventes_especes"].append({
                    "mois": m_cur,
                    "ventes_cash": ventes_cash_mois[m_cur],
                    "moyenne_3_mois_prec": int(round(avg_cash_prev)),
                })

    # Analyse #5 : Fractionnement sur fenêtre glissante 7 jours > 100 000 F
    for key_f, ops in cash_lots.items():
        if len(ops) < 2:
            continue
        dated_ops = []
        for o in ops:
            try:
                dt_o = datetime.strptime(o["date"], "%Y-%m-%d").date() if o["date"] else datetime.now().date()
            except Exception:
                dt_o = datetime.now().date()
            dated_ops.append((dt_o, o["montant"]))
        dated_ops.sort(key=lambda x: x[0])
        for i in range(len(dated_ops)):
            win_sum = sum(m for d, m in dated_ops if timedelta(0) <= (d - dated_ops[i][0]) <= timedelta(days=7))
            if win_sum > SEUIL_ESPECES_DGID_FCFA:
                alertes.append("FRACTIONNEMENT_ACHATS_CASH_DGID")
                details["fractionnements_cash"].append({"groupe": key_f, "cumul_7j_fcfa": win_sum})
                break

    # Analyse #6 : Apports cash répétés masquant une caisse négative (LAB / DGID)
    tot_apports = sum(x["montant"] for x in apports_cash_104_455)
    seuil_lab = max(500_000, int(round(0.5 * max(ca_total, int(capital_social_fcfa or 0)))))
    if len(apports_cash_104_455) >= 2 and tot_apports > seuil_lab:
        alertes.append("APPORTS_CASH_REPETES_ORIGINE_FONDS")
        details["apports_cash_suspects"] = {
            "nb_apports": len(apports_cash_104_455),
            "total_fcfa": tot_apports,
            "seuil_reference_fcfa": seuil_lab,
            "motif": "Origine des fonds à justifier (Lutte anti-blanchiment / DGID)",
        }

    return {"alertes": list(dict.fromkeys(alertes)), "details": details}


def extraire_date_creation_rccm(texte_ocr: Optional[str], rccm: Optional[str] = None) -> Dict[str, Any]:
    """
    Extrait la date officielle de création / d'immatriculation de l'entreprise
    depuis le texte OCR du RCCM/NINEA ou, à défaut, l'année du numéro RCCM (ex: SN-DKR-2024-B-1234).
    Retourne {'date_iso': 'YYYY-MM-DD' | None, 'annee': int | None, 'precision': 'EXACTE' | 'ANNEE_RCCM' | None}.
    """
    txt = str(texte_ocr or "")
    pats = [
        r"(?:date\s*(?:de\s*)?(?:cr[ée]ation|d['’]immatriculation|immatriculation|d[ée]but\s*d['’]activit[ée])|immatricul[ée]e?\s*le|cr[ée][ée]e?\s*le)\s*[:\-]?\s*(\d{2})[/\-\.](\d{2})[/\-\.](\d{4})",
        r"(?:date\s*(?:de\s*)?(?:cr[ée]ation|d['’]immatriculation)|immatricul[ée]e?\s*le)\s*[:\-]?\s*(\d{4})[/\-\.](\d{2})[/\-\.](\d{2})",
    ]
    for idx, pat in enumerate(pats):
        m = re.search(pat, txt, re.IGNORECASE)
        if m:
            if idx == 0:
                d_s, m_s, y_s = m.group(1), m.group(2), m.group(3)
            else:
                y_s, m_s, d_s = m.group(1), m.group(2), m.group(3)
            try:
                yi, mi, di = int(y_s), int(m_s), int(d_s)
                if 1960 <= yi <= 2099 and 1 <= mi <= 12 and 1 <= di <= 31:
                    return {"date_iso": f"{yi:04d}-{mi:02d}-{di:02d}", "annee": yi, "precision": "EXACTE"}
            except Exception:
                pass

    rc_s = str(rccm or "").upper()
    m_rc_y = re.search(r"SN[\s\-\.]?[A-Z]{2,4}[\s\-\.]?(20\d{2})[\s\-\.]?[A-Z]", rc_s)
    if not m_rc_y and txt:
        m_rc_y = re.search(r"SN[\s\-\.]?[A-Z]{2,4}[\s\-\.]?(20\d{2})[\s\-\.]?[A-Z]", txt.upper())
    if m_rc_y:
        yr_rc = int(m_rc_y.group(1))
        return {"date_iso": f"{yr_rc:04d}-01-01", "annee": yr_rc, "precision": "ANNEE_RCCM"}

    return {"date_iso": None, "annee": None, "precision": None}


def _normaliser_date_iso_court(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    if not s:
        return None
    m1 = re.match(r"^(\d{4})[/\-\.](\d{2})[/\-\.](\d{2})", s)
    if m1:
        return f"{m1.group(1)}-{m1.group(2)}-{m1.group(3)}"
    m2 = re.match(r"^(\d{2})[/\-\.](\d{2})[/\-\.](\d{4})", s)
    if m2:
        return f"{m2.group(3)}-{m2.group(2)}-{m2.group(1)}"
    return None


def controler_depart_releve_post_rccm(
    date_creation_rccm: Optional[str],
    date_debut_releve: Optional[str],
    solde_ouverture_releve_fcfa: Any = 0,
) -> Dict[str, Any]:
    """
    Contrôle le décalage pratique entre la naissance juridique (RCCM APIX/BCE)
    et l'ouverture réelle du compte Wave Business / OM :
      - Si le premier relevé démarre après le RCCM avec un solde d'ouverture == 0 FCFA :
        TOLERE_OUVERTURE_ZERO (aucun historique antérieur caché, zéro faux blocage).
      - Si le premier relevé démarre après le RCCM avec un solde d'ouverture > 0 FCFA :
        RELEVES_ANTERIEURS_REQUIS (piste d'audit incomplète entre la création RCCM et ce relevé).
    """
    dt_rccm = _normaliser_date_iso_court(date_creation_rccm)
    dt_deb = _normaliser_date_iso_court(date_debut_releve)
    try:
        solde_ouv = int(round(float(solde_ouverture_releve_fcfa or 0)))
    except Exception:
        solde_ouv = 0

    if not dt_rccm or not dt_deb or dt_deb <= dt_rccm:
        return {
            "statut": "CONFORME",
            "bloque": False,
            "date_creation_rccm": dt_rccm,
            "date_debut_releve": dt_deb,
            "solde_ouverture_fcfa": solde_ouv,
            "message": "",
        }

    if solde_ouv <= 0:
        return {
            "statut": "TOLERE_OUVERTURE_ZERO",
            "bloque": False,
            "date_creation_rccm": dt_rccm,
            "date_debut_releve": dt_deb,
            "solde_ouverture_fcfa": solde_ouv,
            "message": (
                f"Compte ouvert après le RCCM ({dt_rccm} -> {dt_deb}) avec un solde d'ouverture de 0 FCFA : "
                "aucun historique antérieur caché (toléré sans blocage)."
            ),
        }

    return {
        "statut": "RELEVES_ANTERIEURS_REQUIS",
        "bloque": True,
        "date_creation_rccm": dt_rccm,
        "date_debut_releve": dt_deb,
        "solde_ouverture_fcfa": solde_ouv,
        "message": (
            f"Votre premier relevé démarre le {dt_deb} (après votre RCCM du {dt_rccm}) avec un solde déjà positif "
            f"de {solde_ouv:,} FCFA. Pour préserver la piste d'audit OHADA, envoyez également les relevés entre "
            f"le {dt_rccm} et le {dt_deb}."
        ).replace(",", " "),
    }


_MOTS_ACTES_FORMATION = (
    "machine", "equipement", "équipement", "materiel", "matériel",
    "caution", "bail", "loyer", "notaire", "apix", "bce", "rccm",
    "enseigne", "travaux", "amenagement", "aménagement", "frigo",
    "congelateur", "congélateur", "caisse enregistreuse", "ordinateur",
)


def calculer_etats_multi_exercices_ohada(
    transactions: List[Dict[str, Any]],
    annee_courante: Optional[int] = None,
    date_creation_rccm: Optional[str] = None,
    statut_juridique: str = "EI",
    solde_wave_date_rccm: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Découpe strictement les flux par année civile (1er janvier -> 31 décembre, OHADA AUDCIF)
    et applique la troncature stricte pré-RCCM (OHADA AUSCGIE & DGID Sénégal) :
      - Toutes les opérations antérieures à la date d'immatriculation RCCM (< date_creation_rccm)
        sont exclues du Compte de Résultat (0 FCFA de CA 7xx, 0 FCFA de charges 6xx),
        conservées en annexe dossier bancaire (ancienneté Wave) et inspectées pour d'éventuels
        « actes accomplis pour la société en formation ».
      - Le solde disponible à la date RCCM initialise la trésorerie avec contrepartie 104 (EI) ou 455 (Société).
      - Chaque exercice clos antérieur (< annee_courante) bascule en Report à nouveau (121 / 129).
    """
    from collections import defaultdict

    yr_cur = int(annee_courante or datetime.now().year)
    dt_rccm_iso = _normaliser_date_iso_court(date_creation_rccm)
    statut_u = str(statut_juridique or "EI").upper()
    contrepartie_pre_rccm = "455" if statut_u == "SOCIETE" else "104"

    par_annee: Dict[int, Dict[str, int]] = defaultdict(
        lambda: {"chiffre_affaires": 0, "charges_exploitation": 0, "virements_585": 0, "perso_104_455": 0, "nb_tx": 0}
    )
    pre_rccm_txs: List[Dict[str, Any]] = []
    actes_en_formation: List[Dict[str, Any]] = []
    entrees_pre_rccm = 0
    sorties_pre_rccm = 0

    for tx in (transactions or []):
        if not isinstance(tx, dict):
            continue
        src = str(tx.get("source_paiement") or "ESPECES").upper().strip()
        if src in ("PATRIMOINE", "INVENTAIRE", "APUREMENT_OD"):
            continue
        dt_raw = str(tx.get("date_operation") or tx.get("created_at") or "").strip()
        dt_norm = _normaliser_date_iso_court(dt_raw)
        m_yr = re.match(r"^(\d{4})-\d{2}-\d{2}", dt_norm or dt_raw)
        if not m_yr:
            m_fr = re.match(r"^\d{2}/\d{2}/(\d{4})", dt_raw)
            yr_tx = int(m_fr.group(1)) if m_fr else yr_cur
        else:
            yr_tx = int(m_yr.group(1))

        mnt = max(0, int(round(float(tx.get("montant_fcfa") or 0))))
        if mnt <= 0:
            continue
        cpt = str(tx.get("compte_syscohada") or "").strip()
        flux = str(tx.get("type_flux") or "SORTIE").upper().strip()
        lib_tx = str(tx.get("libelle") or "")

        # Troncature stricte pré-RCCM : avant la naissance juridique de l'entreprise, aucune écriture 7xx/6xx !
        if dt_rccm_iso and dt_norm and dt_norm < dt_rccm_iso:
            pre_rccm_txs.append({
                "date": dt_norm,
                "libelle": lib_tx,
                "type_flux": flux,
                "montant_fcfa": mnt,
            })
            if flux == "ENTREE":
                entrees_pre_rccm += mnt
            else:
                sorties_pre_rccm += mnt
                lib_l = lib_tx.lower()
                if any(k in lib_l for k in _MOTS_ACTES_FORMATION):
                    actes_en_formation.append({
                        "date": dt_norm,
                        "libelle": lib_tx,
                        "montant_fcfa": mnt,
                        "motif_ohada": "Acte potentiellement accompli pour la société en formation (à voter/valider par le cabinet)",
                    })
            continue

        bucket = par_annee[yr_tx]
        bucket["nb_tx"] += 1
        if cpt.startswith("585") or flux == "VIREMENT_INTERNE":
            bucket["virements_585"] += mnt
        elif cpt.startswith(("104", "108", "455")):
            bucket["perso_104_455"] += mnt
        elif cpt.startswith("7") and not cpt.startswith("758"):
            bucket["chiffre_affaires"] += mnt if flux == "ENTREE" else -mnt
        elif cpt.startswith("6") and not cpt.startswith("681"):
            bucket["charges_exploitation"] += mnt

    exercices_clos: List[Dict[str, Any]] = []
    report_cumule_12 = 0
    for yr in sorted(y for y in par_annee.keys() if y < yr_cur):
        row_y = par_annee[yr]
        res_net = row_y["chiffre_affaires"] - row_y["charges_exploitation"]
        report_cumule_12 += res_net
        exercices_clos.append({
            "annee": yr,
            "periode": f"01/01/{yr} - 31/12/{yr}",
            "chiffre_affaires": row_y["chiffre_affaires"],
            "charges_exploitation": row_y["charges_exploitation"],
            "resultat_net": res_net,
            "compte_report_a_nouveau": "121" if res_net >= 0 else "129",
            "nb_tx": row_y["nb_tx"],
        })

    cur_row = par_annee.get(yr_cur, {"chiffre_affaires": 0, "charges_exploitation": 0, "virements_585": 0, "perso_104_455": 0, "nb_tx": 0})
    res_cur = cur_row["chiffre_affaires"] - cur_row["charges_exploitation"]
    solde_rccm_calc = (
        max(0, int(solde_wave_date_rccm))
        if solde_wave_date_rccm is not None
        else max(0, entrees_pre_rccm - sorties_pre_rccm)
    )
    return {
        "annee_courante": yr_cur,
        "date_creation_rccm": dt_rccm_iso,
        "exercices_clos": exercices_clos,
        "report_a_nouveau_12_cumule": report_cumule_12,
        "compte_report_12_global": "121" if report_cumule_12 >= 0 else "129",
        "exercice_en_cours": {
            "annee": yr_cur,
            "periode": f"01/01/{yr_cur} - Aujourd'hui",
            "chiffre_affaires": cur_row["chiffre_affaires"],
            "charges_exploitation": cur_row["charges_exploitation"],
            "resultat_provisoire": res_cur,
            "nb_tx": cur_row["nb_tx"],
        },
        "nb_exercices_detectes": len(exercices_clos) + (1 if cur_row["nb_tx"] > 0 or not exercices_clos else 0),
        "troncature_pre_rccm": {
            "a_historique_pre_rccm": len(pre_rccm_txs) > 0,
            "nb_tx_pre_rccm_exclues": len(pre_rccm_txs),
            "total_entrees_pre_rccm_fcfa": entrees_pre_rccm,
            "total_sorties_pre_rccm_fcfa": sorties_pre_rccm,
            "solde_ouverture_date_rccm_fcfa": solde_rccm_calc if pre_rccm_txs else 0,
            "contrepartie_solde_rccm": contrepartie_pre_rccm,
            "actes_societe_en_formation": actes_en_formation,
            "annexe_bancaire_conservee": len(pre_rccm_txs) > 0,
        },
    }


FILIGRANE_PROVISOIRE_ONECCA = "ÉTAT DE GESTION PROVISOIRE — NON CERTIFIÉ PAR UN EXPERT-COMPTABLE"
FILIGRANE_CERTIFIE_ONECCA = "ÉTATS FINANCIERS CERTIFIÉS ONECCA"


def executer_precloture_conservatoire_jprov(
    transactions: List[Dict[str, Any]],
    annee_courante: Optional[int] = None,
    exercices_certifies: Optional[List[int]] = None,
    date_creation_rccm: Optional[str] = None,
    statut_juridique: str = "EI",
    dotations_681_par_annee: Optional[Dict[int, int]] = None,
    stock_inventorie_par_annee: Optional[Dict[int, int]] = None,
) -> Dict[str, Any]:
    """
    Décision #11 — Pré-clôture conservatoire en arrière-plan (J-PROV) & Rattrapage Multi-Années Cabinet (2 à 4 ans).
    Applique strictement les 4 verrous ONECCA / OHADA :
      1. Statut légal strict : PROVISOIRE_NON_CERTIFIE_ONECCA (filigrane obligatoire) tant que le cabinet n'a pas visé.
      2. Journal d'inventaire séparé J-PROV : isole simulations 681, stock 6031/311 (ou STOCK_NON_INVENTORIE) et report 12.
      3. Réserve de compétence ONECCA : 0 provision 491 et 0 impôt 89 générés automatiquement ; alertes classées sur 4 ans DGID.
      4. Coupure chronologique automatique au 01/01 (00h01) : année écoulée figée en lecture seule, nouvelle année à 0 F de CA/charges.
    """
    yr_cur = int(annee_courante or datetime.now().year)
    cert_set = {int(y) for y in (exercices_certifies or []) if str(y).isdigit()}
    dot_map = {int(k): int(v or 0) for k, v in (dotations_681_par_annee or {}).items()}
    stk_map = {int(k): int(v) for k, v in (stock_inventorie_par_annee or {}).items() if v is not None}

    me = calculer_etats_multi_exercices_ohada(
        transactions,
        annee_courante=yr_cur,
        date_creation_rccm=date_creation_rccm,
        statut_juridique=statut_juridique,
    )

    # Alertes fiscales classées par année civile (droit de reprise DGID 4 ans)
    alertes_fiscales_par_annee: Dict[int, List[str]] = {}
    for tx in (transactions or []):
        if not isinstance(tx, dict):
            continue
        dt_n = _normaliser_date_iso_court(tx.get("date_operation") or tx.get("created_at"))
        yr_t = int(dt_n[:4]) if dt_n else yr_cur
        if yr_t < yr_cur - 4:
            continue
        lib_u = str(tx.get("libelle") or "").upper()
        cpt_t = str(tx.get("compte_syscohada") or "").strip()
        st_v = str(tx.get("statut_validation") or "").upper()
        if "SANS NINEA" in lib_u or "FACTURE_SANS_NINEA_FOURNISSEUR" in st_v:
            alertes_fiscales_par_annee.setdefault(yr_t, []).append("Facture > 50k sans NINEA fournisseur")
        if cpt_t.startswith("647"):
            alertes_fiscales_par_annee.setdefault(yr_t, []).append("Amende / Pénalité 647 non déductible")

    exercices_jprov: List[Dict[str, Any]] = []
    ecritures_jprov: List[Dict[str, Any]] = []
    nb_provisoires = 0
    nb_certifies = 0

    for ex in me.get("exercices_clos") or []:
        yr = int(ex["annee"])
        est_certifie = yr in cert_set
        if est_certifie:
            nb_certifies += 1
        else:
            nb_provisoires += 1
        statut_legal = "CERTIFIE_ONECCA" if est_certifie else "PROVISOIRE_NON_CERTIFIE_ONECCA"
        filigrane = FILIGRANE_CERTIFIE_ONECCA if est_certifie else FILIGRANE_PROVISOIRE_ONECCA

        dot_681 = max(0, dot_map.get(yr, 0))
        stock_decl = stk_map.get(yr)
        stock_statut = "INVENTORIE" if stock_decl is not None else "STOCK_NON_INVENTORIE"

        res_net_brut = int(ex.get("resultat_net") or 0)
        res_apres_simu = res_net_brut - dot_681
        cpt_12 = "121" if res_apres_simu >= 0 else "129"

        # Écritures isolées dans le journal J-PROV (jamais dans J-WAVE / J-CAISSE / J-OM)
        ecritures_jprov.append({
            "journal": "J-PROV",
            "date": f"{yr}-12-31",
            "annee": yr,
            "compte": cpt_12,
            "libelle": f"Report à nouveau provisoire exercice {yr} ({'créditeur' if cpt_12 == '121' else 'débiteur'})",
            "montant_fcfa": abs(res_apres_simu),
            "statut_legal": statut_legal,
        })
        if dot_681 > 0:
            ecritures_jprov.append({
                "journal": "J-PROV",
                "date": f"{yr}-12-31",
                "annee": yr,
                "compte": "6813",
                "contrepartie": "284",
                "libelle": f"Simulation dotation amortissement DGID {yr} (modifiable cabinet)",
                "montant_fcfa": dot_681,
                "statut_legal": statut_legal,
            })
        if stock_decl is not None:
            ecritures_jprov.append({
                "journal": "J-PROV",
                "date": f"{yr}-12-31",
                "annee": yr,
                "compte": "311",
                "contrepartie": "6031",
                "libelle": f"Constatation Stock Final provisoire {yr}",
                "montant_fcfa": max(0, int(stock_decl)),
                "statut_legal": statut_legal,
            })

        exercices_jprov.append({
            "annee": yr,
            "periode": f"01/01/{yr} - 31/12/{yr}",
            "date_coupure_auto": f"{yr + 1}-01-01T00:01:00",
            "lecture_seule": True,
            "cloture_provisoire_pme": not est_certifie,
            "statut_legal": statut_legal,
            "filigrane": filigrane,
            "chiffre_affaires": int(ex.get("chiffre_affaires") or 0),
            "charges_exploitation": int(ex.get("charges_exploitation") or 0),
            "dotation_681_simulee": dot_681,
            "resultat_provisoire": res_apres_simu,
            "compte_report_12": cpt_12,
            "statut_stock": stock_statut,
            "provisions_491_auto": 0,
            "impot_societes_89_auto": 0,
            "alertes_fiscales_dgid": list(dict.fromkeys(alertes_fiscales_par_annee.get(yr) or [])),
        })

    ex_cur = me.get("exercice_en_cours") or {}
    return {
        "annee_courante": yr_cur,
        "journal_inventaire": "J-PROV",
        "droit_reprise_dgid_ans": 4,
        "provisions_491_auto": 0,
        "impot_societes_89_auto": 0,
        "statut_global": (
            "CERTIFIE_ONECCA"
            if (exercices_jprov and nb_provisoires == 0)
            else "PROVISOIRE_NON_CERTIFIE_ONECCA"
        ),
        "filigrane_global": (
            FILIGRANE_CERTIFIE_ONECCA
            if (exercices_jprov and nb_provisoires == 0)
            else FILIGRANE_PROVISOIRE_ONECCA
        ),
        "nb_exercices_provisoires": nb_provisoires,
        "nb_exercices_certifies": nb_certifies,
        "exercices_clos_jprov": exercices_jprov,
        "ecritures_j_prov": ecritures_jprov,
        "exercice_en_cours": {
            "annee": yr_cur,
            "coupure_01_01_appliquee": True,
            "chiffre_affaires": int(ex_cur.get("chiffre_affaires") or 0),
            "charges_exploitation": int(ex_cur.get("charges_exploitation") or 0),
            "filigrane": FILIGRANE_PROVISOIRE_ONECCA,
        },
        "report_a_nouveau_12_cumule": int(me.get("report_a_nouveau_12_cumule") or 0),
    }


_RE_NUM_BRUT_SENEGAL = re.compile(r"^(?:\+?221[\s\-\.]?)?(?:77|78|76|70|75)[\s\-\.]?\d{3}[\s\-\.]?\d{2}[\s\-\.]?\d{2}$")


def _est_numero_brut_senegal(expediteur: Optional[str]) -> bool:
    """Retourne True si l'expéditeur OM Max it est un numéro brut (77/78/76/70/75...) sans nom de répertoire."""
    s = str(expediteur or "").strip()
    if not s:
        return False
    # Si des lettres sont présentes (hors 'tel' / préfixe neutre), c'est un nom enregistré dans les contacts
    if re.search(r"[A-Za-zÀ-ÿ]", s):
        return False
    return bool(_RE_NUM_BRUT_SENEGAL.match(s))


def parse_om_releve_pdf(
    transactions_brutes: List[Dict[str, Any]],
    date_debut_attendue: Optional[str] = None,
    date_fin_attendue: Optional[str] = None,
    est_prestation_services: bool = False,
) -> Dict[str, Any]:
    """
    Spécification Backend IA — Traitement complet d'Orange Money Business (Max it, compte 5213 / J-OM) :
      1. Contrôle des dates du PDF vs période demandée (Date RCCM -> Aujourd'hui ou Lundi -> Dimanche).
      2. Exclusion totale des Débits (sorties d'argent ignorées car Max it partage l'historique personnel) :
         extrait uniquement Transfert reçu / Paiement marchand reçu.
      3. Tri intelligent :
         - Règle A (Numéro brut 77/78/76/70... sans nom) -> classé auto en vente client 701/706 (5213 Net + 6318 frais).
         - Règle B (Nom enregistré dans les contacts, ex: 'Grd Frere', 'Pape Client') -> regroupé en 1 seule question WhatsApp.
    """
    cpt_vente = "706" if est_prestation_services else "701"
    dt_deb_att = _normaliser_date_iso_court(date_debut_attendue)
    dt_fin_att = _normaliser_date_iso_court(date_fin_attendue)

    dates_lues: List[str] = []
    nb_debits_ignores = 0
    ventes_auto: List[Dict[str, Any]] = []
    contacts_nommes: List[Dict[str, Any]] = []

    for tx in (transactions_brutes or []):
        if not isinstance(tx, dict):
            continue
        dt_n = _normaliser_date_iso_court(tx.get("date") or tx.get("date_operation"))
        if dt_n:
            dates_lues.append(dt_n)

        flux = str(tx.get("type_flux") or "").upper().strip()
        lib_raw = str(tx.get("libelle") or "").strip()
        lib_l = lib_raw.lower()
        mnt_raw = float(tx.get("montant_fcfa") or 0)
        frais_i = max(0, int(round(float(tx.get("frais_fcfa") or 0))))

        # Exclusion totale des débits / sorties
        est_debit = (
            flux == "SORTIE"
            or mnt_raw < 0
            or any(k in lib_l for k in ("transfert envoyé", "transfert envoye", "envoi", "paiement facture", "achat crédit", "achat credit", "retrait"))
        )
        if est_debit:
            nb_debits_ignores += 1
            continue

        mnt_brut = abs(int(round(mnt_raw)))
        if mnt_brut <= 0:
            continue
        mnt_net = max(0, mnt_brut - frais_i)

        expediteur = str(tx.get("tiers") or tx.get("expediteur") or "").strip()
        if not expediteur:
            # Tenter d'extraire le numéro ou nom après "de " / "from " dans le libellé
            m_exp = re.search(r"(?:re[çc]u\s+de|from|de)\s+([^\(\n,;]{2,45})", lib_raw, re.IGNORECASE)
            if m_exp:
                expediteur = m_exp.group(1).strip()

        item_norm = {
            "date": dt_n or datetime.now().strftime("%Y-%m-%d"),
            "expediteur": expediteur or "Client OM",
            "libelle": lib_raw or f"Transfert reçu Orange Money ({expediteur or 'Client'})",
            "montant_brut_fcfa": mnt_brut,
            "frais_6318_fcfa": frais_i,
            "montant_net_5213_fcfa": mnt_net,
            "compte_syscohada": cpt_vente,
            "journal": "J-OM",
            "source_paiement": "ORANGE_BUSINESS",
            "reference": str(tx.get("reference") or "").strip(),
        }

        if _est_numero_brut_senegal(expediteur):
            item_norm["classification"] = "CLIENT_NUMERO_BRUT_AUTO"
            ventes_auto.append(item_norm)
        else:
            item_norm["classification"] = "CONTACT_REPERTOIRE_A_FILTRER"
            contacts_nommes.append(item_norm)

    dates_lues.sort()
    date_deb_lue = dates_lues[0] if dates_lues else None
    date_fin_lue = dates_lues[-1] if dates_lues else None
    periode_conforme = True
    alerte_periode = ""
    if dt_deb_att and date_deb_lue and date_deb_lue < dt_deb_att:
        # Les lignes pré-RCCM seront gérées par la troncature RCCM ; on le signale proprement
        alerte_periode = f"Le relevé contient des dates antérieures à {dt_deb_att} (seront tronquées avant création)."
    if dt_fin_att and date_fin_lue and date_fin_lue > dt_fin_att:
        periode_conforme = False
        alerte_periode = f"La date de fin du relevé ({date_fin_lue}) dépasse la période demandée ({dt_fin_att})."

    question_groupee = ""
    if contacts_nommes:
        items_str = ", ".join(
            f"[{idx}. {c['expediteur']} : {c['montant_brut_fcfa']:,} F]".replace(",", " ")
            for idx, c in enumerate(contacts_nommes, 1)
        )
        question_groupee = (
            "Sur votre relevé Orange Money, j'ai repéré ces transferts provenant de vos contacts enregistrés : "
            f"{items_str}. Lesquels sont des envois personnels/familiaux à exclure de vos ventes ? "
            "(Répondez par les numéros, ex : 1, ou « Aucun »)"
        )

    return {
        "periode_conforme": periode_conforme,
        "alerte_periode": alerte_periode,
        "date_debut_lue": date_deb_lue,
        "date_fin_lue": date_fin_lue,
        "nb_debits_ignores": nb_debits_ignores,
        "ventes_auto_numeros_bruts": ventes_auto,
        "contacts_nommes_a_filtrer": contacts_nommes,
        "total_ventes_auto_fcfa": sum(x["montant_brut_fcfa"] for x in ventes_auto),
        "question_groupee_whatsapp": question_groupee,
    }


def appliquer_filtrage_contacts_om(
    contacts_a_filtrer: List[Dict[str, Any]],
    reponse_utilisateur: str,
) -> Dict[str, Any]:
    """
    Applique la réponse du commerçant sur la liste des contacts nommés OM :
      - Les numéros cités (ou 'Tous') sont totalement exclus (0 F CA, 0 F 104/455).
      - Les autres (ou si 'Aucun') sont validés comme ventes (5213 Net + 6318 frais / 701-706 dans J-OM).
    """
    rep = str(reponse_utilisateur or "").strip().lower()
    if any(k in rep for k in ("aucun", "rien", "aucune", "personne", "non", "zéro", "zero")) or rep == "0":
        indices_exclus = set()
    elif any(k in rep for k in ("tous", "tout", "toutes", "toute la liste")):
        indices_exclus = set(range(1, len(contacts_a_filtrer) + 1))
    else:
        indices_exclus = {int(n) for n in re.findall(r"\b(\d{1,2})\b", rep) if 1 <= int(n) <= len(contacts_a_filtrer)}

    ventes_validees: List[Dict[str, Any]] = []
    exclus_familiaux: List[Dict[str, Any]] = []
    for idx, c in enumerate(contacts_a_filtrer, 1):
        if idx in indices_exclus:
            exclus_familiaux.append(c)
        else:
            ventes_validees.append(c)

    return {
        "ventes_validees": ventes_validees,
        "exclus_familiaux": exclus_familiaux,
        "total_ventes_validees_fcfa": sum(int(x.get("montant_brut_fcfa") or 0) for x in ventes_validees),
        "total_exclus_fcfa": sum(int(x.get("montant_brut_fcfa") or 0) for x in exclus_familiaux),
    }
