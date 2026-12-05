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
) -> Dict[str, Any]:
    """
    Calcule la position de trésorerie exacte par poche (5211 Banque, 5212 Wave, 5213 OM, 571 Caisse),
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
    solde_585_transit = 0
    frais_6318 = 0
    apports_455 = 0
    retraits_455 = 0
    prelevements_104 = 0
    ecarts_658 = 0
    ecarts_758 = 0
    cash_gt_100k_sans_preuve: List[Dict[str, Any]] = []
    virements_585_details: List[Dict[str, Any]] = []

    for tx in (transactions or []):
        src = str(tx.get("source_paiement") or "ESPECES").upper().strip()
        if src in ("CREDIT", "A_CREDIT", "CARNET", "PATRIMOINE", "INVENTAIRE", "APUREMENT_OD"):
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

        is_585 = cpt.startswith("585") or flux == "VIREMENT_INTERNE" or any(
            k in raw_lib for k in ("sweep", "virement interne", "transfert interne", "depot agent", "depot chez agent")
        )
        if is_585:
            if flux == "SORTIE" or flux == "VIREMENT_INTERNE":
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
            poches[poche] += mnt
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
    total_treso = poches["banque"] + poches["wave"] + poches["orange"] + poches["caisse"]
    alertes: List[str] = []
    if poches["caisse"] < 0:
        alertes.append("CAISSE_571_NEGATIF")
    if solde_585_transit != 0:
        alertes.append("VIREMENT_585_EN_SUSPENS")
    if solde_455_net < 0:
        alertes.append("COMPTE_COURANT_455_DEBITEUR_ABS")
    if cash_gt_100k_sans_preuve:
        alertes.append("DEPENSES_ESPECES_100K_SANS_FACTURE_DGID")

    return {
        "banque_5211": poches["banque"],
        "wave_5212": poches["wave"],
        "orange_5213": poches["orange"],
        "caisse_571": poches["caisse"],
        "total_tresorerie": total_treso,
        "solde_585_transit": solde_585_transit,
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
