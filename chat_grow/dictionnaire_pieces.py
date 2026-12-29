"""
Dictionnaire officiel des Pièces Justificatives Growth (SYSCOHADA SMT).

Définit pour chaque nature d'opération comptable / événement métier la pièce
justificative officielle attendue ou générée automatiquement par Growth,
ainsi que la génération et l'archivage automatique des factures/reçus pour
toutes les ventes et encaissements.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional


DICTIONNAIRE_PIECES_JUSTIFICATIVES: List[Dict[str, Any]] = [
    {
        "code": "VENTE_ENCAISSEE_70X",
        "categorie": "VENTES",
        "categorie_label": "Ventes & Encaissements",
        "comptes": ["701", "702", "704", "706", "707", "708", "758"],
        "flux": "ENTREE",
        "operation": "Vente de marchandises ou prestation de services encaissée (Espèces, Wave, OM, Banque)",
        "piece_justificative": "Facture / Reçu de vente officiel Growth (PDF)",
        "producteur": "AUTO_GROWTH",
        "producteur_label": "Garanti & généré automatiquement par Growth",
        "regle_syscohada": (
            "Growth se porte garant de fournir la facture/reçu : si l'utilisateur la demande, "
            "elle est envoyée et imprimable ; s'il ne la demande pas, Growth l'enregistre et l'archive "
            "tout de même automatiquement dans le classeur des pièces justificatives."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "ENCAISSEMENT_CREANCE_411",
        "categorie": "VENTES",
        "categorie_label": "Ventes & Encaissements",
        "comptes": ["411"],
        "flux": "ENTREE",
        "operation": "Encaissement / Remboursement d'une créance client (carnet de dettes)",
        "piece_justificative": "Reçu d'encaissement / Facture acquittée Growth (PDF)",
        "producteur": "AUTO_GROWTH",
        "producteur_label": "Garanti & généré automatiquement par Growth",
        "regle_syscohada": (
            "Chaque encaissement client (partiel ou total) génère automatiquement un reçu d'encaissement "
            "horodaté et archivé par an et par entreprise."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "AVANCE_CLIENT_4191",
        "categorie": "VENTES",
        "categorie_label": "Ventes & Encaissements",
        "comptes": ["4191"],
        "flux": "ENTREE",
        "operation": "Avance ou acompte reçu d'un client sur commande",
        "piece_justificative": "Reçu d'acompte / d'avance client Growth (PDF)",
        "producteur": "AUTO_GROWTH",
        "producteur_label": "Garanti & généré automatiquement par Growth",
        "regle_syscohada": (
            "L'acompte encaissé est enregistré au compte 4191 (hors CA jusqu'à livraison) et archivé "
            "avec un reçu d'acompte PDF daté."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "VENTE_CREDIT_411",
        "categorie": "VENTES",
        "categorie_label": "Ventes & Encaissements",
        "comptes": ["411"],
        "flux": "CREDIT",
        "operation": "Vente à crédit (créance client ouverte au carnet)",
        "piece_justificative": "Facture de vente à crédit / Bon de livraison + fiche carnet signée",
        "producteur": "HYBRIDE",
        "producteur_label": "Facture Growth + confirmation client",
        "regle_syscohada": (
            "Constate la créance client au carnet jusqu'à encaissement effectif ; la facture mentionne "
            "le statut « À crédit » et le reste à payer."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "ACHAT_ESPECES_60X",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["601", "602", "604", "605", "61", "62", "63", "65"],
        "flux": "SORTIE",
        "operation": "Achat de marchandises, fournitures ou frais généraux payés en Espèces",
        "piece_justificative": "Photo du reçu fournisseur, facture ou ticket de caisse",
        "producteur": "UTILISATEUR",
        "producteur_label": "Fournie par le commerçant (photo/PDF obligatoire)",
        "regle_syscohada": (
            "Toute sortie d'espèces doit être justifiée par une pièce probante. "
            "Au-delà de 100 000 FCFA en espèces, alerte fiscale DGID (paiement traçable requis)."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "ACHAT_MOBILE_BANQUE_60X",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["601", "602", "604", "605", "61", "62", "63", "65"],
        "flux": "SORTIE",
        "operation": "Achat ou dépense payée par Wave, Orange Money ou Banque",
        "piece_justificative": "Capture / reçu opérateur ou ligne de relevé PDF (+ facture fournisseur si >= 100 000 F)",
        "producteur": "HYBRIDE",
        "producteur_label": "Reçu opérateur / Relevé PDF ou photo",
        "regle_syscohada": (
            "La référence opérateur (ID transaction Wave/OM/Banque) assure la traçabilité ; "
            "la facture fournisseur avec NINEA est recommandée pour la déductibilité fiscale."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "LOYER_EAU_ELEC_622_626",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["622", "626", "628"],
        "flux": "SORTIE",
        "operation": "Loyer professionnel, eau (SEN'EAU), électricité (SENELEC), téléphone/internet",
        "piece_justificative": "Quittance de loyer / Contrat de bail / Facture SENELEC, SEN'EAU ou Opérateur",
        "producteur": "UTILISATEUR",
        "producteur_label": "Fournie par le commerçant (photo/PDF)",
        "regle_syscohada": "Charge déductible si la facture ou quittance est au nom de l'entreprise ou du local professionnel.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "FRAIS_BANQUE_MARCHAND_631",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["631"],
        "flux": "SORTIE",
        "operation": "Frais bancaires et commissions marchands (Wave Business / Orange Money Business)",
        "piece_justificative": "Relevé bancaire / Relevé marchand ou bordereau de commission",
        "producteur": "AUTO_GROWTH",
        "producteur_label": "Calculé sur flux marchand ou extrait du relevé",
        "regle_syscohada": "Imputé automatiquement au compte 631 pour rapprocher le net encaissé du chiffre d'affaires brut.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "PRESTATION_SOUS_TRAITANCE_632",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["632", "637"],
        "flux": "SORTIE",
        "operation": "Prestation de service externe, honoraires ou sous-traitance",
        "piece_justificative": "Facture prestataire avec NINEA (ou bordereau de retenue BRS 5 % si sans NINEA)",
        "producteur": "UTILISATEUR",
        "producteur_label": "Facture prestataire (photo/PDF)",
        "regle_syscohada": "Au Sénégal, toute prestation payée à un prestataire sans NINEA est soumise à la BRS de 5 %.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "IMPOTS_TAXES_AMENDES_64X",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["641", "646", "647"],
        "flux": "SORTIE",
        "operation": "Impôts, patentes, taxes municipales, amendes et pénalités",
        "piece_justificative": "Quittance du Trésor Public / Avis d'imposition / Bordereau DGID",
        "producteur": "UTILISATEUR",
        "producteur_label": "Quittance ou bordereau officiel (photo/PDF)",
        "regle_syscohada": "Les amendes et pénalités (647) sont enregistrées en comptabilité mais réintégrées fiscalement (non déductibles).",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "PERTE_STOCK_AVARIE_654",
        "categorie": "CHARGES",
        "categorie_label": "Achats & Dépenses",
        "comptes": ["654"],
        "flux": "SORTIE",
        "operation": "Perte sur stocks, casse ou marchandise avariée",
        "piece_justificative": "Procès-verbal de constat de perte / avarie + fiche de régularisation",
        "producteur": "HYBRIDE",
        "producteur_label": "Déclaration horodatée + PV de constat",
        "regle_syscohada": "Régularise la valeur du stock sans sortie de trésorerie.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "DETTE_FOURNISSEUR_401",
        "categorie": "TIERS",
        "categorie_label": "Dettes & Avances Tiers",
        "comptes": ["401"],
        "flux": "SORTIE",
        "operation": "Achat à crédit auprès d'un fournisseur ou règlement d'une dette fournisseur",
        "piece_justificative": "Facture fournisseur à payer / Bon de livraison + reçu de règlement",
        "producteur": "UTILISATEUR",
        "producteur_label": "Facture fournisseur (photo/PDF obligatoire)",
        "regle_syscohada": "Toute dette fournisseur (401) exige la facture d'origine pour validation au bilan.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "AVANCE_FOURNISSEUR_4091",
        "categorie": "TIERS",
        "categorie_label": "Dettes & Avances Tiers",
        "comptes": ["4091"],
        "flux": "SORTIE",
        "operation": "Avance ou acompte versé à un fournisseur sur commande",
        "piece_justificative": "Reçu d'acompte fournisseur ou preuve de paiement Wave / OM / Banque",
        "producteur": "UTILISATEUR",
        "producteur_label": "Reçu fournisseur ou capture de paiement",
        "regle_syscohada": "Suivie au compte 4091 jusqu'à réception effective de la marchandise (bascule en 601).",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "IMMOBILISATION_2XX",
        "categorie": "PATRIMOINE",
        "categorie_label": "Immobilisations & Patrimoine",
        "comptes": ["21", "22", "23", "24", "241", "244", "245"],
        "flux": "SORTIE",
        "operation": "Acquisition de matériel, équipement, mobilier, informatique ou véhicule",
        "piece_justificative": "Facture d'achat nominative / Acte de cession / Carte grise (véhicule)",
        "producteur": "UTILISATEUR",
        "producteur_label": "Facture nominative (photo/PDF obligatoire)",
        "regle_syscohada": (
            "Obligatoire pour inscrire le bien au registre des immobilisations et justifier "
            "les dotations aux amortissements (et les frais de carburant pour 245)."
        ),
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "CAPITAL_OUVERTURE_101_5XX",
        "categorie": "PATRIMOINE",
        "categorie_label": "Immobilisations & Patrimoine",
        "comptes": ["101", "103", "521", "571"],
        "flux": "ENTREE",
        "operation": "Capital initial, apport de l'exploitant ou solde d'ouverture de trésorerie",
        "piece_justificative": "Attestation de dépôt / Statuts / Relevé de départ ou PV de caisse d'ouverture",
        "producteur": "HYBRIDE",
        "producteur_label": "Pièce juridique ou relevé d'ouverture",
        "regle_syscohada": "Sert de base intouchable au bilan d'ouverture de l'exercice.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "INVENTAIRE_STOCK_311",
        "categorie": "STOCKS",
        "categorie_label": "Stocks & Inventaires",
        "comptes": ["311", "321", "6031", "6032"],
        "flux": "SORTIE",
        "operation": "Inventaire physique de stock (ouverture ou clôture périodique)",
        "piece_justificative": "Fiche / PV d'inventaire physique valorisé (quantités x prix d'achat) + photo/PDF",
        "producteur": "HYBRIDE",
        "producteur_label": "Export catalogue Growth + validation inventaire",
        "regle_syscohada": "Inventaire intermittent SYSCOHADA : la variation de stock (6031) ajuste le résultat à la clôture.",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "PAIE_CHARGES_SOCIALES_66X",
        "categorie": "PAIE",
        "categorie_label": "Salaires & Social",
        "comptes": ["661", "664", "422", "431"],
        "flux": "SORTIE",
        "operation": "Salaires du personnel, primes et cotisations sociales (IPRES, CSS, VRS)",
        "piece_justificative": "Bulletin de paie / Livre de paie émargé + bordereau IPRES / CSS",
        "producteur": "HYBRIDE",
        "producteur_label": "Livre de paie Growth + bordereaux de paiement",
        "regle_syscohada": "Le salaire du dirigeant en Entreprise Individuelle est reclassé en 104 (non déductible).",
        "obligatoire": True,
        "conservation_ans": 10,
    },
    {
        "code": "VIREMENT_INTERNE_585",
        "categorie": "TRESORERIE_PERSO",
        "categorie_label": "Trésorerie & Opérations Exploitant",
        "comptes": ["585"],
        "flux": "SORTIE",
        "operation": "Transfert interne entre comptes de l'entreprise (Caisse <-> Wave <-> OM <-> Banque)",
        "piece_justificative": "Preuve de transfert / bordereau + motif déclaré dans Growth",
        "producteur": "HYBRIDE",
        "producteur_label": "Motif enregistré par Growth + capture éventuelle",
        "regle_syscohada": "Opération strictement neutre (ni produit, ni charge) équilibrant les soldes de trésorerie.",
        "obligatoire": False,
        "conservation_ans": 10,
    },
    {
        "code": "PRELEVEMENT_EXPLOITANT_104",
        "categorie": "TRESORERIE_PERSO",
        "categorie_label": "Trésorerie & Opérations Exploitant",
        "comptes": ["104", "108", "455"],
        "flux": "SORTIE",
        "operation": "Prélèvement personnel de l'exploitant (popote, famille, santé, supermarché) ou compte associé (455)",
        "piece_justificative": "Déclaration exploitant (popote/famille) ou ticket pharmacie/supermarché",
        "producteur": "UTILISATEUR",
        "producteur_label": "Déclaration simple (popote) ou ticket (santé/supermarché)",
        "regle_syscohada": "Débité de la trésorerie mais rigoureusement exclu des charges d'exploitation (compte 104/455).",
        "obligatoire": False,
        "conservation_ans": 10,
    },
]


def lister_dictionnaire_pieces(categorie: str = "", query: str = "") -> List[Dict[str, Any]]:
    """Retourne les entrées du dictionnaire filtrées par catégorie et/ou recherche texte."""
    cat_u = str(categorie or "").strip().upper()
    q_l = str(query or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for entry in DICTIONNAIRE_PIECES_JUSTIFICATIVES:
        if cat_u and cat_u != "ALL" and entry.get("categorie") != cat_u:
            continue
        if q_l:
            hay = " ".join([
                str(entry.get("code") or ""),
                str(entry.get("categorie_label") or ""),
                " ".join(entry.get("comptes") or []),
                str(entry.get("operation") or ""),
                str(entry.get("piece_justificative") or ""),
                str(entry.get("regle_syscohada") or ""),
            ]).lower()
            if q_l not in hay:
                continue
        out.append(entry)
    return out


def resoudre_piece_dictionnaire(
    compte_syscohada: str = "",
    type_flux: str = "",
    source_paiement: str = "",
) -> Dict[str, Any]:
    """Identifie l'entrée du dictionnaire correspondant à une écriture comptable."""
    cpt = "".join(ch for ch in str(compte_syscohada or "") if ch.isdigit())
    flux = str(type_flux or "").upper().strip()
    src = str(source_paiement or "").upper().strip()

    if cpt.startswith("7"):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[0]
    if cpt == "4191":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[2]
    if cpt == "411":
        if flux == "ENTREE" and src not in ("CREDIT", "A_CREDIT", "CARNET"):
            return DICTIONNAIRE_PIECES_JUSTIFICATIVES[1]
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[3]
    if cpt == "585":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[17]
    if cpt.startswith(("104", "108", "455")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[18]
    if cpt.startswith(("21", "22", "23", "24")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[13]
    if cpt.startswith(("101", "103", "521", "571")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[14]
    if cpt.startswith(("31", "32", "603")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[15]
    if cpt.startswith(("66", "42", "43")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[16]
    if cpt == "401":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[11]
    if cpt == "4091":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[12]
    if cpt == "631":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[7]
    if cpt.startswith(("622", "626", "628")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[6]
    if cpt.startswith(("632", "637")):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[8]
    if cpt.startswith("64"):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[9]
    if cpt == "654":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[10]
    if src in ("ESPECES", "CASH", "CAISSE"):
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[4]
    if flux == "ENTREE":
        return DICTIONNAIRE_PIECES_JUSTIFICATIVES[0]
    return DICTIONNAIRE_PIECES_JUSTIFICATIVES[5]


def generer_et_archiver_piece_vente_auto(
    *,
    clean_phone: str,
    entreprise_id: str,
    ob_state: Optional[Dict[str, Any]],
    libelle: str,
    montant_fcfa: int,
    source_paiement: str,
    compte_syscohada: str,
    date_operation: str = "",
    client_nom: str = "",
    transaction_id: Optional[str] = None,
    archive_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Génère et archive automatiquement une Facture / Reçu PDF dans `pieces-privees`
    pour toute vente ou encaissement, même si l'utilisateur n'a pas demandé d'impression.
    """
    if not archive_fn or int(montant_fcfa or 0) <= 0:
        return {}

    from chat_grow.recu_personnalise import generer_recu_personnalise_pdf

    ob = dict(ob_state or {})
    mod_cfg = dict(ob.get("modele_recu") or {})
    docs_e = dict(ob.get("docs_etat_recus") or {})
    nom_ent = str(ob.get("nom_entreprise") or docs_e.get("nom_commercial") or "Votre Entreprise").strip()

    now_dt = datetime.now()
    dt_str = str(date_operation or "").strip()[:10]
    if len(dt_str) == 10 and dt_str[4] == "-":
        annee = dt_str[:4]
        date_fr = f"{dt_str[8:10]}/{dt_str[5:7]}/{dt_str[0:4]}"
    else:
        annee = now_dt.strftime("%Y")
        date_fr = now_dt.strftime("%d/%m/%Y")

    src_u = str(source_paiement or "ESPECES").upper().strip()
    mode_labels = {
        "ESPECES": "Espèces",
        "WAVE": "Wave",
        "WAVE_BUSINESS": "Wave Business",
        "ORANGE_MONEY": "Orange Money",
        "ORANGE_BUSINESS": "Orange Money Business",
        "BANQUE": "Virement / Banque",
        "CREDIT": "À crédit",
    }
    mode_lbl = mode_labels.get(src_u, src_u.title())
    cpt = str(compte_syscohada or "701").strip()
    is_encaissement = cpt in ("411", "4191")
    prefix_num = "ENC" if is_encaissement else "FAC"
    recu_num = f"{prefix_num}-{annee}-{uuid.uuid4().hex[:6].upper()}"

    cfg_full = {
        "nom_entreprise": nom_ent,
        "ninea": ob.get("ninea") or docs_e.get("ninea") or "",
        "rccm": ob.get("registre_commerce") or docs_e.get("rccm") or "",
        "couleur_hex": mod_cfg.get("couleur_hex") or "#168078",
        "couleur_montant_hex": mod_cfg.get("couleur_montant_hex") or "",
        "couleur_fond_hex": mod_cfg.get("couleur_fond_hex") or "#FFFFFF",
        "sans_bordure": bool(mod_cfg.get("sans_bordure", True)),
        "style": mod_cfg.get("style") or "FACTURE_MODERNE",
        "taille_logo": mod_cfg.get("taille_logo") or "MOYEN",
        "afficher_tampon": True,
        "afficher_nature": True,
        "afficher_ninea": True,
        "afficher_rccm": True,
        "afficher_qr": True,
        "mention_bas": mod_cfg.get("mention_bas") or "Pièce justificative archivée automatiquement par Growth",
        "telephone_affiche": mod_cfg.get("telephone_affiche") or "",
        "adresse_affichee": mod_cfg.get("adresse_affichee") or "",
        "logo_path": mod_cfg.get("logo_path") or "",
        "logo_b64": mod_cfg.get("logo_b64") or "",
    }
    det_r = {
        "client_nom": (client_nom or "Client comptoir").strip(),
        "type_document": "RECU",
        "articles": (libelle or "Vente / Encaissement").strip(),
        "montant_fcfa": int(round(float(montant_fcfa))),
        "montant_total_fcfa": int(round(float(montant_fcfa))),
        "montant_paye_fcfa": int(round(float(montant_fcfa))),
        "reste_a_payer_fcfa": 0,
        "mode_code": src_u,
        "mode_label": mode_lbl,
        "est_credit": False,
        "date_recu": f"{date_fr} {now_dt.strftime('%H:%M')}",
        "recu_numero": recu_num,
        "is_devis": False,
    }

    pdf_path, pdf_sha = generer_recu_personnalise_pdf(cfg_full, det_r)
    if not pdf_path or not os.path.isfile(pdf_path):
        return {}
    with open(pdf_path, "rb") as f_pdf:
        pdf_bytes = f_pdf.read()

    type_preuve_code = "RECU_ENCAISSEMENT_AUTO" if is_encaissement else "FACTURE_VENTE_AUTO"
    res_arc = archive_fn(
        raw_bytes=pdf_bytes,
        filename=f"{recu_num}.pdf",
        mime_type="application/pdf",
        entreprise_id=entreprise_id,
        categorie="ventes_factures",
        type_piece="FACTURE_RECU_VENTE",
        type_preuve=type_preuve_code,
        telephone_whatsapp=clean_phone,
        transaction_id=transaction_id,
        metadata_ocr={
            "recu_numero": recu_num,
            "annee": annee,
            "compte_syscohada": cpt,
            "montant_fcfa": int(round(float(montant_fcfa))),
            "auto_archive": True,
        },
        expected_sha256=pdf_sha or "",
        annee=annee,
    )
    return {
        "recu_numero": recu_num,
        "annee": annee,
        "url_fichier": res_arc.get("url_fichier") or "",
        "piece_id": res_arc.get("piece_id") or "",
        "file_sha256": res_arc.get("file_sha256") or pdf_sha or "",
        "type_preuve": type_preuve_code,
    }
