"""
Module d'Éligibilité SYSCOHADA SMT en 3 étapes (Growth) :
  1. Vérification administrative : NINEA + RCCM obligatoires (+ Attestation pour Société),
     extraction silencieuse des 5 infos + déduction automatique du secteur depuis l'activité NINEA.
  2. Vérification volume : capture d'écran du chiffre d'affaires du mois sur Wave Business
     (avec guidage pas-à-pas : Wave Business -> Chiffres -> code -> Mois -> capture).
  3. Verdict immédiat transparent (0%, 90%, 100%) avec explication exacte en cas de refus
     et orientation APIX/BCE + Service Client (78 195 40 86).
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
    "atelier", "bâtiment", "batiment", "btp",
)


def _norm(txt: Optional[str]) -> str:
    if not txt:
        return ""
    s = unicodedata.normalize("NFD", str(txt))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", s.lower()).strip()


def _fmt_f(val: float) -> str:
    try:
        return f"{int(round(float(val))):,}".replace(",", " ")
    except Exception:
        return str(val)


def classifier_secteur_depuis_ninea(activite_principale: Optional[str], texte_ocr: str = "") -> Dict[str, Any]:
    """
    Déduit automatiquement le secteur SMT (COMMERCE, ARTISANAT, SERVICES ou EXCLU)
    à partir de l'activité exercée lue sur le NINEA / RCCM, et détermine le plafond annuel + module Stock.
    """
    raw_act = str(activite_principale or "").strip()
    source_txt = f"{raw_act} {texte_ocr or ''}".strip()
    s_norm = _norm(source_txt)

    for kw in SECTEURS_EXCLUS_KEYWORDS:
        if _norm(kw) in s_norm:
            return {
                "secteur_smt": "EXCLU",
                "secteur_label": LABELS_SECTEUR["EXCLU"],
                "activite_detectee": raw_act or kw.title(),
                "eligible_secteur": False,
                "module_stock": False,
                "plafond_annuel_fcfa": 0,
                "motif_exclusion": (
                    f"L'activité relevée sur votre document officiel (« {raw_act or kw.title()} ») "
                    "relève d'un secteur financier/réglementé exclu du régime SYSCOHADA SMT."
                ),
            }

    if any(_norm(kw) in s_norm for kw in SECTEURS_ARTISANAT_KEYWORDS):
        return {
            "secteur_smt": "ARTISANAT",
            "secteur_label": LABELS_SECTEUR["ARTISANAT"],
            "activite_detectee": raw_act or "Artisanat",
            "eligible_secteur": True,
            "module_stock": True,
            "plafond_annuel_fcfa": SEUILS_SMT_FCFA["ARTISANAT"],
            "motif_exclusion": "",
        }

    if any(_norm(kw) in s_norm for kw in SECTEURS_COMMERCE_KEYWORDS) or not s_norm:
        return {
            "secteur_smt": "COMMERCE",
            "secteur_label": LABELS_SECTEUR["COMMERCE"],
            "activite_detectee": raw_act or "Commerce / Négoce",
            "eligible_secteur": True,
            "module_stock": True,
            "plafond_annuel_fcfa": SEUILS_SMT_FCFA["COMMERCE"],
            "motif_exclusion": "",
        }

    return {
        "secteur_smt": "SERVICES",
        "secteur_label": LABELS_SECTEUR["SERVICES"],
        "activite_detectee": raw_act or "Prestations de Services",
        "eligible_secteur": True,
        "module_stock": False,
        "plafond_annuel_fcfa": SEUILS_SMT_FCFA["SERVICES"],
        "motif_exclusion": "",
    }


def generer_guide_refus_sans_ninea_rccm(tentative_contournement: bool = False) -> str:
    """Message ferme et utile lorsqu'une entreprise n'a ni NINEA ni RCCM (non éligible 0%)."""
    intro = (
        "🚫 *Accès bloqué — Entreprise non éligible pour le moment (0 %)*\n\n"
        if tentative_contournement
        else "❌ *Votre entreprise n'est malheureusement pas encore éligible à Growth (0 %)*\n\n"
    )
    return (
        f"{intro}"
        "*Pourquoi ?* Pour utiliser l'application et produire des bilans conformes SYSCOHADA reconnus par les banques et cabinets comptables, "
        "votre **NINEA** et votre **Registre de Commerce (RCCM)** officiels sont **strictement obligatoires**.\n\n"
        "📋 *Comment obtenir vos documents rapidement au Sénégal :*\n"
        "• *Où aller :* au guichet unique **APIX / Bureau de Création d'Entreprise (BCE)** à Dakar (ou dans les antennes régionales / Greffe du Tribunal de Commerce, ou en ligne sur `creationdentreprise.sn`), du lundi au vendredi (08h00–16h30).\n"
        "• *Documents à prévoir :* CNI ou Passeport en cours de validité, déclaration sur l'honneur de casier judiciaire (fournie sur place) et justificatif d'adresse / bail.\n"
        "• *Coût officiel indicatif :* **15 000 FCFA** en Entreprise Individuelle (nom propre) ou **25 000 FCFA** avec nom commercial ; pour une Société (SARL/SAS), prévoir frais d'enregistrement + timbres + notaire/statuts selon le capital.\n"
        "• *Délai habituel :* **24h à 48h ouvrées**.\n\n"
        "👉 *Revenez ici dès que vous avez votre NINEA et votre RCCM* pour ouvrir votre compte.\n"
        f"📞 Pour toute autre question ou assistance, contactez notre service client au *{SERVICE_CLIENT_TEL}*."
    )


def generer_guide_capture_wave_business() -> str:
    """Consigne exacte pour la capture d'écran du CA du mois sur Wave Business."""
    return (
        "📊 *Étape suivante — Vérification de votre Chiffre d'Affaires du mois :*\n\n"
        "Envoyez-moi maintenant une **capture d'écran de votre chiffre d'affaires du mois sur Wave Business**.\n\n"
        "📱 *Comment faire (si vous ne savez pas où la trouver) :*\n"
        "1. Entrez dans votre application **Wave Business**\n"
        "2. Cliquez sur **Chiffres**\n"
        "3. Entrez votre **code**\n"
        "4. Cliquez sur **Mois**\n"
        "5. Faites une **capture d'écran** et collez-la ici dans la discussion WhatsApp !"
    )


def parse_capture_ca_wave_texte(texte: str) -> Dict[str, Any]:
    """Fallback regex local sur OCR d'une capture Wave Business (Chiffres -> Mois)."""
    t = str(texte or "").strip()
    t_low = t.lower()
    est_wb = ("wave" in t_low or "business" in t_low) and any(
        k in t_low for k in ["chiffres", "mois", "chiffre d'affaires", "chiffre d affaires", "encaissements", "total du mois", "reçu ce mois", "recu ce mois"]
    )
    ca_val = 0
    m_ca = re.search(
        r"(?:chiffres?\s*(?:d['’]?affaires)?|mois(?:\s+en\s+cours)?|total(?:\s+du\s+mois)?|encaissements?)\D{0,25}(\d[\d\s\.,]*)\s*(?:f\s*cfa|fcfa|f\b)?",
        t,
        re.IGNORECASE,
    )
    if m_ca:
        ca_val = int(round(float(parse_montant_fcfa(m_ca.group(1)) or 0)))
    elif est_wb:
        m_any = re.search(r"(\d[\d\s\.]{0,12})\s*(?:f\s*cfa|fcfa|f\b)", t, re.IGNORECASE)
        if m_any:
            ca_val = int(round(float(parse_montant_fcfa(m_any.group(1)) or 0)))

    return {
        "est_capture_wave_business_mois": bool(est_wb),
        "ca_mensuel_fcfa": max(0, ca_val),
        "periode_affichee": "Mois en cours" if est_wb else None,
        "indices_montage_suspect": False,
        "motif_rejet": None if est_wb else "Cette image ne montre pas l'écran Wave Business > Chiffres > Mois.",
    }


async def analyser_capture_ca_wave_business_gemini(
    media_bytes: Optional[bytes],
    mime_type: str = "image/jpeg",
    texte_fallback: str = "",
) -> Dict[str, Any]:
    """
    Vérifie strictement que l'image envoyée est une capture Wave Business (onglet Chiffres -> Mois)
    et extrait le chiffre d'affaires mensuel en FCFA.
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
            "Tu es un auditeur financier expert de Wave Business au Sénégal.\n"
            "Analyse cette capture d'écran envoyée sur WhatsApp.\n"
            "Détermine s'il s'agit BIEN de l'écran officiel de l'application **Wave Business** "
            "dans l'onglet **Chiffres** filtré sur **Mois** (et NON une capture Wave personnel, un SMS, une facture papier ou une page blanche).\n\n"
            "Réponds UNIQUEMENT en JSON strict :\n"
            "{\n"
            '  "est_capture_wave_business_mois": true ou false,\n'
            '  "ca_mensuel_fcfa": 0,\n'
            '  "periode_affichee": "ex: Décembre 2026 ou Ce mois-ci, ou null",\n'
            '  "indices_montage_suspect": true si retouche visible / chiffre collé / faux écran, sinon false,\n'
            '  "motif_rejet": "Raison claire si false, sinon null",\n'
            '  "texte_integral_ocr": "Texte lu sur la capture"\n'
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
                try:
                    parsed["ca_mensuel_fcfa"] = max(0, int(round(float(parsed.get("ca_mensuel_fcfa") or 0))))
                except Exception:
                    parsed["ca_mensuel_fcfa"] = 0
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
) -> Dict[str, Any]:
    """
    Évalue l'éligibilité exacte d'une PME au régime SYSCOHADA SMT (0%, 90% ou 100%)
    et génère une explication précise et transparente en cas de non-éligibilité ou d'attente.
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
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "🚫 *Dossier bloqué par sécurité anti-fraude (0 %)*\n\n"
                f"*Pourquoi exactement :* {motif_fraude or 'Incohérence ou réutilisation de pièces détectée.'}\n\n"
                f"📞 Pour toute vérification ou assistance, contactez notre service client au *{SERVICE_CLIENT_TEL}*."
            ),
        }

    # 1. Absence NINEA ou RCCM -> Non éligible (0%)
    if not (has_ninea and has_rccm):
        manquants = []
        if not has_ninea:
            manquants.append("votre **NINEA**")
        if not has_rccm:
            manquants.append("votre **RCCM**")
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_PAPIERS_MANQUANTS",
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "❌ *Dossier incomplet — Non éligible pour le moment (0 %)*\n\n"
                f"*Pourquoi exactement :* Il manque encore {' et '.join(manquants)}. "
                "L'application exige obligatoirement le NINEA et le RCCM officiels pour certifier votre comptabilité.\n\n"
                "👉 Envoyez ici la pièce manquante ou contactez notre service client au *"
                f"{SERVICE_CLIENT_TEL}*."
            ),
        }

    # 2. Secteur exclu du SMT
    if not (secteur_info or {}).get("eligible_secteur", True) or secteur_code == "EXCLU":
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_SECTEUR_EXCLU",
            "ca_annuel_estime_fcfa": 0,
            "message": (
                "❌ *Votre entreprise n'est pas éligible au régime Growth / SYSCOHADA SMT (0 %)*\n\n"
                f"*Pourquoi exactement :* {(secteur_info or {}).get('motif_exclusion') or 'Secteur exclu du Système Minimal de Trésorerie.'}\n"
                "Ce régime simplifié couvre exclusivement le Commerce, l'Artisanat et les Services de petite taille.\n\n"
                f"📞 Notre service client (*{SERVICE_CLIENT_TEL}*) peut vous orienter vers un accompagnement comptable adapté au Système Normal."
            ),
        }

    # 3. Capture Wave Business attendue
    if not ca_capture_validee or ca_mensuel_wave_fcfa is None:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "ATTENTE_CAPTURE_WAVE_BUSINESS",
            "ca_annuel_estime_fcfa": 0,
            "message": generer_guide_capture_wave_business(),
        }

    ca_mois = max(0, int(ca_mensuel_wave_fcfa or 0))
    ca_an = ca_mois * 12

    # 4. Vérification des plafonds SYSCOHADA SMT (30M / 40M / 60M FCFA)
    if ca_an > plafond_an:
        return {
            "eligible": False,
            "score_pct": 0,
            "code": "NON_ELIGIBLE_PLAFOND_SMT",
            "ca_annuel_estime_fcfa": ca_an,
            "message": (
                "❌ *Votre entreprise n'est pas éligible au régime SYSCOHADA SMT (0 %)*\n\n"
                "*Pourquoi exactement :* D'après votre capture Wave Business du mois (*"
                f"{_fmt_f(ca_mois)} FCFA*), votre chiffre d'affaires annualisé est estimé à *{_fmt_f(ca_an)} FCFA / an* "
                f"({_fmt_f(ca_mois)} × 12).\n"
                f"Ce volume dépasse le plafond légal SYSCOHADA SMT fixé à *{_fmt_f(plafond_an)} FCFA / an* "
                f"pour votre secteur (**{secteur_lbl}** — activité : _{activite_det}_).\n"
                "Votre entreprise relève légalement du **Système Normal OHADA** et doit être suivie par un cabinet comptable classique.\n\n"
                f"📞 Si ce mois était exceptionnel ou pour être mis en relation avec un cabinet, contactez notre service client au *{SERVICE_CLIENT_TEL}*."
            ),
        }

    # 5. Société sans attestation de dépôt -> Éligible à 90 % (utilisable en attente)
    if statut_j == "SOCIETE" and not has_attestation_capital:
        return {
            "eligible": True,
            "score_pct": 90,
            "code": "ELIGIBLE_90_ATTENTE_ATTESTATION",
            "ca_annuel_estime_fcfa": ca_an,
            "message": (
                f"👏 *Bravo {nom_entreprise} ! Votre dossier est éligible à 90 % au régime SYSCOHADA SMT.*\n\n"
                f"• **NINEA, RCCM et secteur ({activite_det} → {secteur_lbl}) :** validés.\n"
                f"• **Volume d'activité :** {_fmt_f(ca_mois)} FCFA/mois (estimé {_fmt_f(ca_an)} FCFA/an, conforme au plafond {_fmt_f(plafond_an)} FCFA).\n"
                "• **Pourquoi 90 % et pas encore 100 % :** il manque votre **attestation de dépôt de capital**. "
                "Vous pouvez utiliser l'application dès maintenant, mais votre capital restera à **0 FCFA** au Bilan jusqu'à réception de cette attestation (rappels automatiques tous les 3 jours)."
            ),
        }

    # 6. Éligibilité complète 100 %
    return {
        "eligible": True,
        "score_pct": 100,
        "code": "ELIGIBLE_100",
        "ca_annuel_estime_fcfa": ca_an,
        "message": (
            f"🎉 *Félicitations {nom_entreprise} ! Votre dossier est 100 % éligible à l'accompagnement comptable et bancaire "
            "(régime SYSCOHADA - Système Minimal de Trésorerie).*\n\n"
            f"Votre NINEA et votre activité de **{activite_det}** ({secteur_lbl}) ainsi que votre volume Wave Business "
            f"(*{_fmt_f(ca_mois)} FCFA/mois*, sous le plafond de *{_fmt_f(plafond_an)} FCFA/an*) sont validés.\n"
            "Passons maintenant à la finalisation de votre identité gérant et à la configuration de votre patrimoine de départ pour préparer votre futur dossier bancaire."
        ),
    }
