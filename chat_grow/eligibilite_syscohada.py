"""
Module d'Éligibilité SYSCOHADA SMT en 3 conditions (Growth) :
  1. Vérification administrative : NINEA + RCCM obligatoires (+ Attestation pour Société),
     extraction silencieuse des 5 infos + déduction automatique du secteur depuis l'activité NINEA.
  2. Vérification volume : capture d'écran EXACTE de Wave Business -> Chiffres -> Mois
     (refus strict de tout autre format) et extraction du CA du MOIS DERNIER
     (section « Par rapport aux mois précédents ») pour calculer le CA annuel (x 12) face aux plafonds SMT.
  3. Utilisation de Wave Business pour les encaissements de l'entreprise :
     prouvée automatiquement par l'envoi de la capture (sans question supplémentaire).
"""
import os
import re
import json
import unicodedata
from typing import Any, Dict, Optional

from local_extractor import parse_montant_fcfa


SERVICE_CLIENT_TEL = "78 195 40 86"

SEUILS_SMT_FCFA = {
    "COMMERCE": 60_000_000,
    "ARTISANAT": 40_000_000,
    "SERVICES": 30_000_000,
}

LABELS_SECTEUR = {
    "COMMERCE": "Commerce / Négoce",
    "ARTISANAT": "Artisanat",
    "SERVICES": "Prestations de Services",
    "EXCLU": "Activité réglementée hors SYSCOHADA SMT",
}

SECTEURS_EXCLUS_KEYWORDS = (
    "banque", "établissement financier", "etablissement financier", "microfinance", "sfd",
    "institution financière", "institution financiere", "assurance", "réassurance", "reassurance",
    "courtage d'assurance", "bourse", "gestion d'actifs", "monnaie électronique", "monnaie electronique",
    "change manuel", "transfert d'argent agréé", "établissement de crédit", "etablissement de credit",
)

SECTEURS_COMMERCE_KEYWORDS = (
    "commerce", "négoce", "negoce", "boutique", "vente", "distribution", "achat", "revente",
    "supermarché", "supermarche", "épicerie", "epicerie", "alimentation", "quincaillerie",
    "friperie", "cosmétique", "cosmetique", "pharmacie", "électronique", "electronique",
    "import", "export", "textile", "prêt-à-porter", "pret-a-porter", "magasin", "dépôt", "depot",
    "grossiste", "détaillant", "detaillant", "marchandises", "mercerie", "librairie", "papeterie",
)

SECTEURS_ARTISANAT_KEYWORDS = (
    "artisan", "artisanat", "couture", "tailleur", "menuiserie", "ébénisterie", "ebenisterie",
    "mécanique", "mecanique", "garage", "maçonnerie", "maconnerie", "plomberie", "électricité",
    "electricite", "soudure", "ferronnerie", "boulangerie", "pâtisserie", "patisserie", "coiffure",
    "cordonnerie", "maroquinerie", "bijouterie", "tapisserie", "fabrication", "transformation",
    "atelier", "bâtiment", "batiment", "btp", "restauration", "traiteur",
)

SECTEURS_SERVICES_KEYWORDS = (
    "prestation de service", "prestations de services", "prestations intellectuelles",
    "prestation intellectuelle", "service", "services", "conseil", "consulting", "cabinet",
    "agence", "informatique", "logiciel", "developpement", "automatisation",
    "intelligence artificielle", "ingenierie", "architecture", "audit", "comptabilite",
    "marketing", "communication", "formation", "transport", "livraison", "logistique",
    "nettoyage", "gardiennage", "securite", "maintenance", "depannage", "evenementiel",
    "design", "studio", "hebergement", "immobilier", "location", "courtage", "freelance",
)


def _norm(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def _nettoyer_boilerplate_ocr_secteur(texte_ocr: str) -> str:
    """Supprime les mentions administratives standard ('Registre de commerce', 'APIX', 'ANSD') avant déduction sectorielle."""
    s = _norm(texte_ocr)
    if not s:
        return ""
    for bp in (
        r"\bregistre de commerce et de credit mobilier\b",
        r"\bregistre du? commerce\b",
        r"\btribunal de commerce\b",
        r"\bgreffe du tribunal de commerce\b",
        r"\bchambre de commerce\b",
        r"\bcode de commerce\b",
        r"\bcentre de formalites des entreprises\b",
        r"\bbureau de creation d[' ]entreprise\b",
    ):
        s = re.sub(bp, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _fmt_f(val: float) -> str:
    try:
        return f"{int(round(float(val))):,}".replace(",", " ")
    except Exception:
        return str(val)


def classifier_secteur_depuis_ninea(activite_principale: Optional[str], texte_ocr: str = "") -> Dict[str, Any]:
    """
    Déduit automatiquement le secteur SMT (COMMERCE, ARTISANAT, SERVICES ou EXCLU)
    et la nature (SERVICES sans stock vs PRODUITS/MIXTE avec stock)
    à partir de l'activité exercée lue sur le NINEA / RCCM.
    """
    raw_act = str(activite_principale or "").strip()
    act_norm = _norm(raw_act)
    ocr_clean = _nettoyer_boilerplate_ocr_secteur(texte_ocr or "")
    s_norm = act_norm if act_norm else ocr_clean
    combined_norm = f"{act_norm} {ocr_clean}".strip()

    for kw in SECTEURS_EXCLUS_KEYWORDS:
        if _norm(kw) in combined_norm:
            return {
                "secteur_smt": "EXCLU",
                "secteur_label": LABELS_SECTEUR["EXCLU"],
                "nature_activite": "EXCLU",
                "nature_label": LABELS_SECTEUR["EXCLU"],
                "activite_detectee": raw_act or kw.title(),
                "eligible_secteur": False,
                "module_stock": False,
                "plafond_annuel_fcfa": 0,
                "motif_exclusion": (
                    f"L'activité relevée sur votre document officiel (« {raw_act or kw.title()} ») "
                    "relève d'un secteur financier/réglementé exclu du régime SYSCOHADA SMT."
                ),
            }

    if not s_norm:
        return {
            "secteur_smt": "COMMERCE",
            "secteur_label": LABELS_SECTEUR["COMMERCE"],
            "nature_activite": "PRODUITS",
            "nature_label": "Vente de produits / marchandises (avec stock)",
            "activite_detectee": "Commerce / Négoce",
            "eligible_secteur": True,
            "module_stock": True,
            "plafond_annuel_fcfa": SEUILS_SMT_FCFA["COMMERCE"],
            "motif_exclusion": "",
        }

    has_artisanat = any(_norm(kw) in s_norm for kw in SECTEURS_ARTISANAT_KEYWORDS)
    has_commerce = any(_norm(kw) in s_norm for kw in SECTEURS_COMMERCE_KEYWORDS)
    has_services = any(_norm(kw) in s_norm for kw in SECTEURS_SERVICES_KEYWORDS)

    # Si activite_principale ne contenait aucun mot-clé mais ocr_clean en contient un, compléter prudemment
    if not (has_artisanat or has_commerce or has_services) and ocr_clean:
        has_artisanat = any(_norm(kw) in ocr_clean for kw in SECTEURS_ARTISANAT_KEYWORDS)
        has_commerce = any(_norm(kw) in ocr_clean for kw in SECTEURS_COMMERCE_KEYWORDS)
        has_services = any(_norm(kw) in ocr_clean for kw in SECTEURS_SERVICES_KEYWORDS)

    if has_artisanat:
        nature = "MIXTE" if has_services else "PRODUITS"
        return {
            "secteur_smt": "ARTISANAT",
            "secteur_label": LABELS_SECTEUR["ARTISANAT"],
            "nature_activite": nature,
            "nature_label": "Artisanat & Services (avec stock)" if nature == "MIXTE" else "Artisanat / Fabrication (avec stock)",
            "activite_detectee": raw_act or "Artisanat",
            "eligible_secteur": True,
            "module_stock": True,
            "plafond_annuel_fcfa": SEUILS_SMT_FCFA["ARTISANAT"],
            "motif_exclusion": "",
        }

    if has_commerce:
        nature = "MIXTE" if has_services else "PRODUITS"
        return {
            "secteur_smt": "COMMERCE",
            "secteur_label": LABELS_SECTEUR["COMMERCE"],
            "nature_activite": nature,
            "nature_label": "Produits & Services (avec stock)" if nature == "MIXTE" else "Vente de produits / marchandises (avec stock)",
            "activite_detectee": raw_act or "Commerce / Négoce",
            "eligible_secteur": True,
            "module_stock": True,
            "plafond_annuel_fcfa": SEUILS_SMT_FCFA["COMMERCE"],
            "motif_exclusion": "",
        }

    return {
        "secteur_smt": "SERVICES",
        "secteur_label": LABELS_SECTEUR["SERVICES"],
        "nature_activite": "SERVICES",
        "nature_label": "Prestations de services (sans stock)",
        "activite_detectee": raw_act or "Prestations de Services",
        "eligible_secteur": True,
        "module_stock": False,
        "plafond_annuel_fcfa": SEUILS_SMT_FCFA["SERVICES"],
        "motif_exclusion": "",
    }


def generer_guide_refus_sans_ninea_rccm(tentative_contournement: bool = False) -> str:
    """Message ferme et utile lorsqu'une entreprise n'a ni NINEA ni RCCM (non éligible 0%)."""
    intro = (
        "🚫 Accès bloqué — Entreprise non éligible pour le moment (0 %)\n\n"
        if tentative_contournement
        else "❌ Votre entreprise n'est malheureusement pas encore éligible à Growth (0 %)\n\n"
    )
    return (
        f"{intro}"
        "Pourquoi ? Pour utiliser l'application et produire des bilans conformes SYSCOHADA reconnus par les banques et cabinets comptables, "
        "votre NINEA et votre Registre de Commerce (RCCM) officiels sont strictement obligatoires.\n\n"
        "📋 Création Entreprise Individuelle au BCE de l'APIX :\n"
        "• Où aller & Horaires : au Bureau de Création d'Entreprise (BCE) de l'APIX. Dépôt des demandes de 8h à 11h (obligatoirement par vous-même ou une personne munie d'une procuration légalisée).\n"
        "• Pièces à fournir :\n"
        "  - 2 copies de la CNI (nationaux) ou 2 copies du Passeport (étrangers) ;\n"
        "  - 1 extrait de casier judiciaire (< 3 mois) ou Déclaration sur l'Honneur (modèle disponible à l'APIX, à régulariser sous 75 jours ; + casier du pays d'origine < 3 mois pour les étrangers) ;\n"
        "  - 1 certificat de résidence (délivré par la Mairie ou la Police) ;\n"
        "  - 1 copie du certificat de mariage (Mairie, uniquement si vous êtes marié(e) — non demandé si célibataire) ;\n"
        "  - 2 timbres fiscaux de 2 000 FCFA (pour le RC et le NINEA, disponibles sur place à l'APIX).\n"
        "• Frais de constitution :\n"
        "  - 14 000 FCFA (personne physique sans nom commercial) ;\n"
        "  - 25 000 FCFA (personne physique avec nom commercial) ;\n"
        "  (+ les 2 timbres fiscaux de 2 000 FCFA sur place ; pour une Société SARL/SAS, prévoir frais d'enregistrement, timbres et notaire/statuts selon le capital).\n"
        "• Délai officiel : immatriculation en 48h au niveau du BCE de l'APIX.\n\n"
        "👉 Revenez ici dès que vous avez votre NINEA et votre RCCM pour ouvrir votre compte.\n"
        f"📞 Pour toute autre question ou assistance, contactez notre service client au {SERVICE_CLIENT_TEL}."
    )


def generer_guide_creation_societe_apix() -> str:
    """Réponse claire lorsqu'un prospect en attente d'immatriculation pose une question sur la création d'une Société (SARL/SAS/SUARL)."""
    return (
        "🏢 Création d'une Société (SARL, SAS, SUARL) au Sénégal :\n\n"
        "Contrairement à l'Entreprise Individuelle, la création d'une société passe par un Notaire puis par le BCE de l'APIX :\n\n"
        "• Étape 1 — Notaire & Dépôt de capital :\n"
        "  - Rédaction et signature des Statuts chez le Notaire ;\n"
        "  - Dépôt du capital social sur un compte bancaire bloqué (ou entre les mains du Notaire) pour obtenir l'Attestation de dépôt de capital / DNSV.\n\n"
        "• Étape 2 — Pièces à fournir pour le dossier BCE / APIX :\n"
        "  - Statuts notariés et DNSV (déclaration de souscription et versement) ;\n"
        "  - 2 copies de la CNI (nationaux) ou du Passeport (étrangers) des associés et du gérant ;\n"
        "  - Extrait de casier judiciaire (< 3 mois) du gérant ou Déclaration sur l'Honneur (à régulariser sous 75 jours) ;\n"
        "  - Justificatif d'adresse / contrat de bail du siège social ;\n"
        "  - Formulaire de demande au BCE de l'APIX et timbres fiscaux.\n\n"
        "• Coût & Délai indicatifs :\n"
        "  - Frais de notaire + droits d'enregistrement + timbres fiscaux + frais BCE/APIX (variables selon le capital et le notaire ; généralement à partir d'environ 150 000 à 250 000 FCFA hors capital déposé) ;\n"
        "  - Délai d'immatriculation au BCE de l'APIX : 48h une fois le dossier notarié complet déposé (dépôt de 8h à 11h).\n\n"
        "👉 Dès que vous recevez votre NINEA, votre RCCM et votre Attestation de dépôt de capital, cliquez ci-dessous pour démarrer sur Growth.\n"
        f"📞 Besoin d'orientation ou de mise en relation ? Service client : {SERVICE_CLIENT_TEL}."
    )


def generer_guide_refus_sans_wave_business() -> str:
    """Explication exacte lorsqu'une PME indique ne pas utiliser Wave Business pour ses encaissements."""
    return (
        "❌ Votre dossier n'est pas encore éligible à Growth (0 %)\n\n"
        "Pourquoi exactement ? Une des 3 conditions d'éligibilité est d'utiliser Wave Business pour les encaissements de votre entreprise "
        "(avec la capture de l'écran Chiffres → Mois montrant le chiffre d'affaires du mois dernier).\n\n"
        "👉 Dès que votre compte Wave Business est actif, envoyez la capture ici pour débloquer votre dossier.\n"
        f"📞 Pour toute question ou accompagnement d'activation, contactez notre service client au {SERVICE_CLIENT_TEL}."
    )


def generer_guide_capture_wave_business() -> str:
    """Consigne claire pour obtenir la capture d'écran du chiffre d'affaires du MOIS DERNIER sur Wave Business."""
    return (
        "Étape 2 — Chiffre d'affaires du mois dernier (Wave Business)\n\n"
        "J'ai besoin d'une capture d'écran montrant votre chiffre d'affaires du mois dernier (pas celui de ce mois-ci).\n\n"
        "Comment la prendre dans Wave Business :\n"
        "1. Ouvrez Wave Business et cliquez sur Chiffres\n"
        "2. Entrez votre code\n"
        "3. Cliquez sur Mois\n"
        "4. En bas de cet écran, dans « Par rapport aux mois précédents », on voit votre chiffre d'affaires du mois dernier\n"
        "5. Faites une capture de tout cet écran et envoyez-la ici dans la discussion.\n\n"
        "(Tout autre écran ou format sera refusé.)"
    )


def parse_capture_ca_wave_texte(texte: str) -> Dict[str, Any]:
    """
    Validation stricte par regex/OCR du format EXACT Wave Business :
    Chiffres / Total encaissé / Aujourd'hui | Semaine | Mois / Résumé de ce mois-ci / Par rapport aux mois précédents.
    Extrait le CA du MOIS DERNIER (première barre de « Par rapport aux mois précédents »).
    """
    t = str(texte or "").strip()
    t_low = _norm(t)

    has_chiffres = "chiffres" in t_low
    has_total_enc = ("total encaisse" in t_low) or ("paiements recus" in t_low) or ("revenu net" in t_low)
    has_resume_mois = ("resume de ce mois" in t_low) or ("aujourd'hui" in t_low and "semaine" in t_low and "mois" in t_low) or ("frais wave" in t_low)
    has_mois_prec = "par rapport aux mois precedents" in t_low

    est_format_exact = has_chiffres and (has_total_enc or has_resume_mois) and has_mois_prec

    ca_mois_courant = 0
    m_cur = re.search(r"total\s+encaiss[ée]\s*[:\n\s]*(\d[\d\s\.,]*)\s*f?\b", t, re.IGNORECASE)
    if m_cur:
        ca_mois_courant = int(round(float(parse_montant_fcfa(m_cur.group(1)) or 0)))

    ca_mois_dernier = None
    mois_dernier_label = None
    if has_mois_prec:
        after_sec = t_low.split("par rapport aux mois precedents", 1)[1]
        # Cherche les couples valeur + mois (ex: "450 000" / "1.2m" / "0" suivis de "nov." / "oct." / etc.)
        m_bars = re.findall(
            r"(\d[\d\s\.,]*\s*[km]?)\s+(janv?|f[ée]vr?|mars|avr|mai|juin|juil|ao[ûu]t|sept?|oct|nov|d[ée]c)\.?",
            after_sec,
            re.IGNORECASE,
        )
        if not m_bars:
            # Chercher valeurs numériques avant la liste des mois
            nums = re.findall(r"\b(\d[\d\s\.,]*\s*[km]?)\b", after_sec)
            months = re.findall(r"\b(janv?|fevr?|mars|avr|mai|juin|juil|aout|sept?|oct|nov|dec)\.?\b", after_sec)
            if nums and len(months) >= 2:
                ca_mois_dernier = int(round(float(parse_montant_fcfa(nums[0]) or 0)))
                mois_dernier_label = months[0].capitalize()
            elif nums and len(months) == 1:
                ca_mois_dernier = int(round(float(parse_montant_fcfa(nums[0]) or 0)))
                mois_dernier_label = months[0].capitalize()
        else:
            # La barre de gauche est le mois précédent (ex: Nov. avant Déc.)
            ca_mois_dernier = int(round(float(parse_montant_fcfa(m_bars[0][0]) or 0)))
            mois_dernier_label = m_bars[0][1].capitalize()

    if not est_format_exact:
        return {
            "est_capture_wave_business_mois": False,
            "format_valide": False,
            "ca_mois_dernier_fcfa": None,
            "ca_mois_en_cours_fcfa": ca_mois_courant,
            "ca_mensuel_fcfa": 0,
            "mois_dernier_label": None,
            "indices_montage_suspect": False,
            "motif_rejet": (
                "Format refusé : cette capture ne correspond pas à l'écran officiel Wave Business "
                "(« Chiffres → Total encaissé → onglet Mois → Résumé de ce mois-ci → Par rapport aux mois précédents »)."
            ),
        }

    return {
        "est_capture_wave_business_mois": True,
        "format_valide": True,
        "ca_mois_dernier_fcfa": ca_mois_dernier if ca_mois_dernier is not None else ca_mois_courant,
        "ca_mois_en_cours_fcfa": ca_mois_courant,
        "ca_mensuel_fcfa": ca_mois_dernier if ca_mois_dernier is not None else ca_mois_courant,
        "mois_dernier_label": mois_dernier_label or "Mois dernier",
        "periode_affichee": mois_dernier_label or "Mois dernier",
        "indices_montage_suspect": False,
        "motif_rejet": None,
    }


async def analyser_capture_ca_wave_business_gemini(
    media_bytes: Optional[bytes],
    mime_type: str = "image/jpeg",
    texte_fallback: str = "",
) -> Dict[str, Any]:
    """
    Vérifie STRICTEMENT que l'image respecte le format exact Wave Business :
      - Titre en haut : « Chiffres » (flèche retour '<')
      - Libellé « Total encaissé » + montant
      - Sélecteur « Aujourd'hui | Semaine | Mois » avec l'onglet « Mois » ACTIF (blanc)
      - Carte « Résumé de ce mois-ci » (X paiements reçus / Frais Wave* / Revenu net)
      - Carte « Par rapport aux mois précédents » affichant les barres des mois (ex: Nov., Déc.)
    Refuse tout autre format et extrait en priorité le chiffre d'affaires du MOIS DERNIER (barre de gauche dans « Par rapport aux mois précédents »).
    """
    loc = parse_capture_ca_wave_texte(texte_fallback)
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or not media_bytes:
        return loc

    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        part = types.Part.from_bytes(data=media_bytes, mime_type=mime_type or "image/jpeg")
        prompt = (
            "Tu es un auditeur strict de l'application Wave Business au Sénégal.\n"
            "Vérifie que cette image correspond EXACTEMENT au format de l'écran Wave Business -> Chiffres -> Mois :\n"
            "1. Titre en haut : 'Chiffres' avec flèche retour '<'\n"
            "2. 'Total encaissé' avec montant en FCFA\n"
            "3. Onglets 'Aujourd'hui | Semaine | Mois' avec l'onglet 'Mois' sélectionné (et NON 'Aujourd'hui' ni 'Semaine')\n"
            "4. Bloc 'Résumé de ce mois-ci' (paiements reçus, Frais Wave*, Revenu net)\n"
            "5. Bloc 'Par rapport aux mois précédents' montrant la barre du mois dernier (à gauche, ex: Nov.) et du mois en cours (à droite, ex: Déc.)\n\n"
            "Si UN SEUL de ces éléments manque, ou si c'est Wave Personnel, l'écran d'accueil avec QR code, un SMS, une facture ou un montage -> mets est_capture_wave_business_mois = false.\n"
            "IMPORTANT : Ne retiens pas le chiffre du mois en cours pour le CA ; extrais le montant de la barre du MOIS DERNIER dans 'Par rapport aux mois précédents' (ca_mois_dernier_fcfa). "
            "Note : sur ce graphique Wave Business, les montants peuvent être abrégés (ex: 450k = 450000, 1,2M = 1200000, 0 = 0) — convertis toujours en entier FCFA.\n\n"
            "Réponds UNIQUEMENT en JSON strict :\n"
            "{\n"
            '  "est_capture_wave_business_mois": true ou false,\n'
            '  "onglet_actif": "Mois" ou "Aujourd\'hui" ou "Semaine" ou "Autre",\n'
            '  "has_resume_mois": true ou false,\n'
            '  "has_mois_precedents": true ou false,\n'
            '  "ca_mois_dernier_fcfa": 0,\n'
            '  "mois_dernier_label": "ex: Nov.",\n'
            '  "ca_mois_en_cours_fcfa": 0,\n'
            '  "indices_montage_suspect": true si retouche ou faux écran, sinon false,\n'
            '  "motif_rejet": "Explication exacte si false, sinon null"\n'
            "}"
        )
        res = None
        for _m in ("gemini-3.1-flash-lite", "gemini-2.5-flash"):
            try:
                res = client.models.generate_content(model=_m, contents=[part, prompt])
                if res and getattr(res, "text", None):
                    break
            except Exception:
                pass
        if res and getattr(res, "text", None):
            m = re.search(r"\{.*\}", res.text.strip(), re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                ong = str(parsed.get("onglet_actif") or "").lower()
                format_ok = (
                    bool(parsed.get("est_capture_wave_business_mois"))
                    and ("mois" in ong or ong == "")
                    and (parsed.get("has_resume_mois") is not False)
                    and (parsed.get("has_mois_precedents") is not False)
                )
                parsed["est_capture_wave_business_mois"] = format_ok
                parsed["format_valide"] = format_ok
                if not format_ok and not parsed.get("motif_rejet"):
                    parsed["motif_rejet"] = (
                        "Format refusé : la capture doit montrer l'écran Wave Business « Chiffres » avec l'onglet « Mois » "
                        "sélectionné et le bloc « Par rapport aux mois précédents »."
                    )
                for _k in ("ca_mois_dernier_fcfa", "ca_mois_en_cours_fcfa"):
                    try:
                        parsed[_k] = max(0, int(round(float(parsed.get(_k) or 0))))
                    except Exception:
                        parsed[_k] = 0
                parsed["ca_mensuel_fcfa"] = parsed["ca_mois_dernier_fcfa"]
                parsed["periode_affichee"] = parsed.get("mois_dernier_label") or "Mois dernier"
                return parsed
    except Exception as e:
        print(f"Erreur analyse capture Wave Business : {e}")

    return loc


def evaluer_eligibilite_syscohada(
    statut_juridique: str,
    has_ninea: bool,
    has_rccm: bool,
    has_attestation_capital: bool,
    secteur_info: Dict[str, Any],
    ca_mensuel_wave_fcfa: Optional[int],
    ca_capture_validee: bool,
    nom_entreprise: str = "Votre Entreprise",
    fraude_bloquante: bool = False,
    motif_fraude: str = "",
    mois_reference_label: str = "le mois dernier",
) -> Dict[str, Any]:
    """
    Évalue les 3 conditions d'éligibilité SYSCOHADA SMT (0%, 90% ou 100%) :
      1. NINEA + RCCM obligatoires (+ Attestation de dépôt pour Société, 90% si en attente)
      2. Secteur autorisé & CA annuel estimé (CA du mois dernier x 12) <= plafond SMT (60M / 40M / 30M)
      3. Utilisation de Wave Business pour les encaissements (prouvée par l'envoi de la capture)
    """
    statut_j = str(statut_juridique or "EI").upper()
    secteur_code = str((secteur_info or {}).get("secteur_smt") or "COMMERCE").upper()
    secteur_lbl = str((secteur_info or {}).get("secteur_label") or LABELS_SECTEUR.get(secteur_code, "Commerce"))
    activite_det = str((secteur_info or {}).get("activite_detectee") or secteur_lbl)
    plafond_an = int((secteur_info or {}).get("plafond_annuel_fcfa") or SEUILS_SMT_FCFA.get(secteur_code, 60_000_000))

    if fraude_bloquante:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "BLOQUE_SECURITE_FRAUDE",
            "utilise_wave_business": False,
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "🚫 Dossier bloqué — vérification de conformité requise (0 %)\n\n"
                f"Pourquoi exactement : {motif_fraude or 'Incohérence ou réutilisation de pièces détectée.'}\n\n"
                f"📞 Pour toute vérification ou assistance, contactez notre service client au {SERVICE_CLIENT_TEL}."
            ),
        }

    # Condition 1 : NINEA et RCCM obligatoires
    if not (has_ninea and has_rccm):
        manquants = []
        if not has_ninea:
            manquants.append("votre NINEA")
        if not has_rccm:
            manquants.append("votre RCCM")
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_PAPIERS_MANQUANTS",
            "utilise_wave_business": bool(ca_capture_validee),
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "❌ Dossier incomplet — Non éligible pour le moment (0 %)\n\n"
                f"Pourquoi exactement : Il manque encore {' et '.join(manquants)}. "
                "L'application exige obligatoirement le NINEA et le RCCM officiels pour certifier votre comptabilité.\n\n"
                f"👉 Envoyez ici la pièce manquante ou contactez notre service client au {SERVICE_CLIENT_TEL}."
            ),
        }

    # Condition 2a : Secteur autorisé au SMT
    if not (secteur_info or {}).get("eligible_secteur", True) or secteur_code == "EXCLU":
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_SECTEUR_EXCLU",
            "utilise_wave_business": bool(ca_capture_validee),
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "❌ Votre entreprise n'est pas éligible au régime Growth / SYSCOHADA SMT (0 %)\n\n"
                f"Pourquoi exactement : {(secteur_info or {}).get('motif_exclusion') or 'Secteur exclu du Système Minimal de Trésorerie.'}\n"
                "Ce régime simplifié couvre exclusivement le Commerce, l'Artisanat et les Services de petite taille.\n\n"
                f"📞 Notre service client ({SERVICE_CLIENT_TEL}) peut vous orienter vers un accompagnement comptable adapté au Système Normal."
            ),
        }

    # Condition 3 : Utilisation de Wave Business (prouvée par l'envoi de la capture exacte)
    if not ca_capture_validee or ca_mensuel_wave_fcfa is None:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "ATTENTE_CAPTURE_WAVE_BUSINESS",
            "utilise_wave_business": False,
            "ca_annuel_estime_fcfa": 0,
            "message": generer_guide_capture_wave_business(),
        }

    ca_mois_dernier = max(0, int(ca_mensuel_wave_fcfa or 0))
    ca_an = ca_mois_dernier * 12

    # Condition 2b : Plafonds SYSCOHADA SMT calculés sur le CA du mois dernier (x 12)
    if ca_an > plafond_an:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_PLAFOND_SMT",
            "utilise_wave_business": True,
            "ca_annuel_estime_fcfa": ca_an,
            "message": (
                "❌ Votre entreprise n'est pas éligible au régime SYSCOHADA SMT (0 %)\n\n"
                f"Pourquoi exactement : D'après votre capture Wave Business pour {mois_reference_label} ("
                f"{_fmt_f(ca_mois_dernier)} FCFA), votre chiffre d'affaires annuel estimé est de {_fmt_f(ca_an)} FCFA / an "
                f"({_fmt_f(ca_mois_dernier)} × 12).\n"
                f"Ce volume dépasse le plafond légal SYSCOHADA SMT fixé à {_fmt_f(plafond_an)} FCFA / an "
                f"pour votre secteur ({secteur_lbl} — activité : {activite_det}).\n"
                "Votre entreprise relève légalement du Système Normal OHADA et doit être suivie par un cabinet comptable classique.\n\n"
                f"📞 Si ce mois était exceptionnel ou pour être mis en relation avec un cabinet, contactez notre service client au {SERVICE_CLIENT_TEL}."
            ),
        }

    # Société sans attestation -> Éligible 90 %
    if statut_j == "SOCIETE" and not has_attestation_capital:
        return {
            "eligible": True,
            "score_pct": 90,
            "code": "ELIGIBLE_90_ATTENTE_ATTESTATION",
            "utilise_wave_business": True,
            "ca_annuel_estime_fcfa": ca_an,
            "message": (
                f"👏 Bravo {nom_entreprise} ! Votre dossier est éligible à 90 % au régime SYSCOHADA SMT.\n\n"
                f"• Conditions validées : NINEA + RCCM, activité {activite_det} ({secteur_lbl}), encaissements Wave Business "
                f"({_fmt_f(ca_mois_dernier)} FCFA sur {mois_reference_label} → estimé {_fmt_f(ca_an)} FCFA/an, sous le plafond {_fmt_f(plafond_an)} FCFA).\n"
                "• Pourquoi 90 % et pas encore 100 % : il manque votre attestation de dépôt de capital. "
                "Vous pouvez utiliser l'application dès maintenant, mais votre capital restera à 0 FCFA au Bilan jusqu'à réception de cette attestation (rappels automatiques tous les 3 jours)."
            ),
        }

    # Éligibilité complète 100 %
    return {
        "eligible": True,
        "score_pct": 100,
        "code": "ELIGIBLE_100",
        "utilise_wave_business": True,
        "ca_annuel_estime_fcfa": ca_an,
        "message": (
            f"🎉 Félicitations {nom_entreprise} ! Votre dossier est 100 % éligible à l'accompagnement comptable et bancaire "
            "(régime SYSCOHADA - Système Minimal de Trésorerie).\n\n"
            f"Votre NINEA, votre activité de {activite_det} ({secteur_lbl}) et vos encaissements Wave Business "
            f"({_fmt_f(ca_mois_dernier)} FCFA sur {mois_reference_label} → {_fmt_f(ca_an)} FCFA/an, sous le plafond de {_fmt_f(plafond_an)} FCFA/an) sont validés.\n"
            "Passons maintenant à la finalisation de votre identité gérant et à la configuration de votre patrimoine de départ pour préparer votre futur dossier bancaire."
        ),
    }
