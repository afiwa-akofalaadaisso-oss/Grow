# -*- coding: utf-8 -*-
"""
Grow - Grand Extracteur Local Robuste (100% Hors-API / 0 Crédit / 0 FCFA)
Traitement déterministe ultra-rapide pour PME et commerces au Sénégal.
Norme SYSCOHADA SMT - Dakar.
"""

import re
import unicodedata
import time
from datetime import datetime
from typing import Optional, Dict, Any, Tuple


def _fmt_fcfa(v) -> str:
    """Formate un montant FCFA avec des points comme séparateurs de milliers (ex: 650.000)."""
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return str(v)



def normaliser_texte(texte: str) -> str:
    """Nettoie et normalise une chaîne de caractères pour faciliter la recherche par motifs."""
    if not texte:
        return ""
    # Conserver les accents de base pour l'affichage mais nettoyer les espaces et caractères invisibles
    propre = texte.replace("\u202f", " ").replace("\xa0", " ").strip()
    return propre


# ==============================================================================
# 1. PARSEUR LOCAL DE MONTANTS ET DEVISE FCFA (Sénégal)
# ==============================================================================

MOTS_NOMBRES = {
    "zero": 0, "zéro": 0, "un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5,
    "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "quinze": 15, "vingt": 20,
    "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60, "cent": 100
}


def parse_montant_fcfa(texte: str) -> int:
    """
    Extrait un montant entier en FCFA depuis n'importe quel texte ou expression locale :
    - '500mille', '500 mille', '500k', '500 k' -> 500 000
    - '1 million', '2.5 millions', '1,5m' -> 1 000 000, 2 500 000, 1 500 000
    - '25.000 F', '25 000 FCFA', '25000frs', '25.000fcfa' -> 25 000
    - 'dix mille', 'cent mille', 'cinquante mille' -> 10 000, 100 000, 50 000
    """
    if not texte:
        return 0

    clean = normaliser_texte(texte).lower()

    # 0.0 Auto-correction en direct dans un vocal ("15 000... non pardon 20 000 FCFA", "plutôt 20 000", "en fait 20 000")
    # Retire le montant barré avant le marqueur de correction pour ne garder QUE la valeur finale corrigée !
    clean = re.sub(
        r'\b\d[\d\s\.,]*(?:k|mille|millions?|fcfa|cfa|francs?|f)?\s*(?:\.{2,}|,)?\s*'
        r'(?:non\s+pardon|pardon|non\s+plutot|plutot|non\s+en\s+fait|en\s+fait|je\s+veux\s+dire|enfin\s+non|excuse[- ]?moi)\b[,\s]*',
        ' ',
        clean,
        flags=re.IGNORECASE,
    )

    # 0. Élimination STRICTE des numéros de téléphone sénégalais (ex: 78 877 38 27, 788773827, 221788773827)
    # afin de ne JAMAIS prendre un numéro de téléphone pour un montant de 788 millions de FCFA !
    clean_sans_tel = re.sub(
        r'(?:\+?221\s*)?(?:70|75|76|77|78|33)[\s\.-]?\d{3}[\s\.-]?\d{2}[\s\.-]?\d{2}\b',
        '', clean, flags=re.IGNORECASE
    )
    clean_sans_tel = re.sub(
        r'\b(?:221)?(?:70|75|76|77|78|33)\d{7}\b',
        '', clean_sans_tel, flags=re.IGNORECASE
    )

    # 0.bis Élimination des quantités d'articles pour ne pas confondre quantité et montant (ex: '500 sacs', '10 cartons')
    clean_sans_qte = re.sub(
        r'\b\d+\s*(?:sacs?|sacu|kg|kilos?|colis|cartons?|caisses?|unit[ée]s?|pi[èe]ces?|bouteilles?|litres?|paquets?)\b',
        '', clean_sans_tel, flags=re.IGNORECASE
    )

    # Rapprocher les chiffres séparés par un espace ou point de millier (ex: 50 000 -> 50000, 150.000 -> 150000)
    clean_nombres = re.sub(r'(?<=\d)[\s\.](?=\d{3}\b)', '', clean_sans_qte)

    # 1. Millions (ex: 2.5 millions, 1 million, 3m)
    mil_match = re.search(r'(\d+[\.,]?\d*)\s*(?:million|millions|m)\b', clean, re.IGNORECASE)
    if mil_match:
        try:
            val = float(mil_match.group(1).replace(',', '.'))
            return int(val * 1_000_000)
        except Exception:
            pass

    # 2. Mille ou K (ex: 500mille, 500 mille, 500k, 25k)
    mille_match = re.search(r'(\d+)\s*(?:mille|milles|k)\b', clean_sans_qte, re.IGNORECASE)
    if mille_match:
        try:
            return int(mille_match.group(1)) * 1_000
        except Exception:
            pass

    # 3. Mots littéraires courants (ex: cent mille, cinquante mille, dix mille)
    if "cent mille" in clean: return 100_000
    if "cinquante mille" in clean: return 50_000
    if "quarante mille" in clean: return 40_000
    if "trente mille" in clean: return 30_000
    if "vingt mille" in clean: return 20_000
    if "dix mille" in clean: return 10_000
    if "cinq mille" in clean: return 5_000

    # 4. Montants explicites après verbe de coût/total en wolof ou français (def, muy def, fait, montant, coût)
    motif_cout = re.search(r'(?:muy def|mu def|defal|def|fait|co[uû]te?|montant|somme|prix|fey|fay)\D*(\d[\d\s\.]{2,10})', clean, re.IGNORECASE)
    if motif_cout:
        digits = re.sub(r'[^\d]', '', motif_cout.group(1))
        if digits:
            return int(digits)

    # 5. Montants suivis de FCFA, F, FRS, CFA
    motif_devise = re.search(r'(\d[\d\s\.]{2,10})\s*(?:f\b|fcfa\b|frs\b|cfa\b)', clean_sans_qte, re.IGNORECASE)
    if motif_devise:
        digits = re.sub(r'[^\d]', '', motif_devise.group(1))
        if digits:
            return int(digits)

    # 6. Détection après mot-clé explicite (capital, montant, prix, solde, caisse)
    motif_cle = re.search(r'(?:capital|montant|prix|solde|caisse|coût|valeur)\D*(\d[\d\s\.]{2,10})', clean_sans_qte, re.IGNORECASE)
    if motif_cle:
        digits = re.sub(r'[^\d]', '', motif_cle.group(1))
        if digits:
            return int(digits)

    # 7. Fallback chiffres isolés dans texte nettoyé des quantités (on prend le plus grand nombre)
    tous_chiffres = re.findall(r'\b\d{3,9}\b', clean_nombres)
    if tous_chiffres:
        nums = [int(c) for c in tous_chiffres]
        # Élimination stricte des numéros de téléphone résiduels ou années (ex: 2024-2027, préfixes 70-78)
        nums_valides = [
            n for n in nums
            if not (1990 <= n <= 2035)
            and not (700000000 <= n <= 799999999)
            and not (330000000 <= n <= 339999999)
        ]
        if nums_valides:
            return max(nums_valides)

    return 0


# ==============================================================================
# 2. PARSEUR D'IDENTITÉ ADMINISTRATIVE PME & ATTESTATION NINEA (Sénégal)
# ==============================================================================

FORMES_JURIDIQUES = [
    ("ENTREPRISE INDIVIDUELLE", ["entreprise individuelle", "individuelle", "etablissement", "ets"]),
    ("SARL", ["sarl", "société à responsabilité limitée", "societe a responsabilite limitee"]),
    ("SUARL", ["suarl", "société unipersonnelle", "societe unipersonnelle"]),
    ("SAS", ["sas", "société par actions simplifiée", "societe par actions simplifiee"]),
    ("GIE", ["gie", "groupement d'intérêt économique", "groupement d interet economique"]),
    ("SA", ["société anonyme", "societe anonyme", r'\bsa\b'])
]


def nettoyer_nom_entreprise(texte: str) -> str:
    """
    Nettoie rigoureusement le nom d'entreprise en éliminant toutes les phrases
    conversationnelles d'introduction ('mon entreprise est nghy' -> 'Nghy').
    """
    if not texte:
        return ""
    t = texte.strip().strip("\"'«»“”")
    
    # 0. Salutations
    t = re.sub(r"^(?:bonjour|salut|bonsoir|hello|merci|ok|d['’]accord|svp|s['’]il\s+vous\s+pla[îi]t)\s*[,!;:.]?\s*", "", t, flags=re.IGNORECASE).strip()
    
    # A. Formules "le nom (de ...)? (est|c'est|cest|c est|c|:)"
    t = re.sub(r"^(?:le\s+nom(?:\s+commercial)?(?:\s+(?:de\s+|d['’])(?:mon\s+|ma\s+|notre\s+|la\s+|l['’])?\s*(?:entreprise|soci[ée]t[ée]|boutique|commerce|magasin|atelier|agence|bo[îi]te))?\s*(?:est|c['’\s]?est|\bc\b|:))\s*", "", t, flags=re.IGNORECASE).strip()
    
    # B. "(mon|ma|notre|l'|la)\s*(entreprise|société|boutique|commerce|magasin|atelier|agence|boîte|enseigne)\s*(est|c'est|cest|c est|c|s'appelle|se nomme)?\s*:?"
    t = re.sub(r"^(?:(?:mon|ma|notre|l['’\s]?|la)\s*(?:entreprise|soci[ée]t[ée]|boutique|commerce|magasin|atelier|agence|bo[îi]te|enseigne))\s*(?:est|c['’\s]?est|\bc\b|s['’\s]?appelle|se\s+nomme)?\s*:?\s*", "", t, flags=re.IGNORECASE).strip()
    
    # C. "c'est X", "cest X", "c est X", "il s'agit de X", "il sagit de X", "nom: X", "nom X"
    t = re.sub(r"^(?:c['’\s]?est|\bc\b|il\s+s['’\s]?agit\s+de|je\s+m['’\s]?appelle|nous\s+sommes|nom\s*:?)\s*", "", t, flags=re.IGNORECASE).strip()
    
    # D. Répétition si enchaîné (ex: "est X", "c'est X")
    t = re.sub(r"^(?:est|c['’\s]?est|\bc\b|:)\s*", "", t, flags=re.IGNORECASE).strip()
    
    # D2. Normaliser 'la/le/l' boutique X' -> 'Boutique X'
    t = re.sub(r"^(?:la|le|l['’\s]?)\s+(boutique|magasin|atelier|commerce|agence|soci[ée]t[ée]|bo[îi]te)\b", r"\1", t, flags=re.IGNORECASE).strip()
    
    # E. Supprimer les guillemets et ponctuations
    t = t.strip("\"'«»“”.,:;!?-").strip()
    
    if t.isupper() and len(t) <= 8:
        return t
    mots = t.split()
    mots_propres = []
    for m in mots:
        if m.isupper() and len(m) <= 6:
            mots_propres.append(m)
        else:
            mots_propres.append(m.capitalize())
    return " ".join(mots_propres)


def extract_business_identity_local(texte: str, sender_phone: str = "", contact_name: str = "") -> Dict[str, Any]:
    """
    Extrait déterministement l'identité légale de l'entreprise :
    Nom, NINEA, Capital, Forme juridique, Registre de commerce RCCM.
    100% Local - 0 Crédit API.
    """
    if not texte:
        return {
            "nom_entreprise": None,
            "ninea": None,
            "capital_social_fcfa": 0,
            "forme_juridique": None,
            "registre_commerce": None,
            "activite_principale": None
        }

    clean = normaliser_texte(texte)

    # A. NINEA : 7 à 10 chiffres (+ lettre COFI éventuelle, ex: 00780069 2V2)
    ninea = None
    ninea_cofi = re.search(r'\b(\d{7,10})\s*([0-9][A-Z][0-9])\b', clean, re.IGNORECASE)
    if ninea_cofi:
        ninea = f"{ninea_cofi.group(1)} {ninea_cofi.group(2).upper()}"
    else:
        ninea_match = re.search(r'ninea\D*(\d{7,10})', clean, re.IGNORECASE)
        if ninea_match:
            ninea = ninea_match.group(1)
        else:
            all_nums = re.findall(r'\b\d{7,10}\b', clean)
            if all_nums:
                ninea = all_nums[0]

    # B. Capital social
    capital = parse_montant_fcfa(clean)

    # C. Forme juridique
    forme_juridique = None
    clean_lower = clean.lower()
    for forme_nom, keywords in FORMES_JURIDIQUES:
        for kw in keywords:
            if re.search(r'\b' + kw + r'\b', clean_lower):
                forme_juridique = forme_nom
                break
        if forme_juridique:
            break

    # D. Registre de Commerce (RCCM)
    # Formats sénégalais types : SN-DKR-2023-A-1234, SN.DKR.2024.B.56789, SN THS 2021 A 98
    rccm = None
    rccm_match = re.search(r'\b(SN[\.\s\-]?[A-Z]{3}[\.\s\-]?\d{4}[\.\s\-]?[A-Z][\.\s\-]?\d+)\b', clean, re.IGNORECASE)
    if rccm_match:
        rccm = rccm_match.group(1).upper().replace(".", "-").replace(" ", "-")

    # E. Nom de l'entreprise
    nom = None
    # 0. Détection directe phrases : "mon entreprise est nghy", "le nom de mon entreprise est nghy"
    phrase_directe = re.search(r'(?:(?:le\s+nom\s+(?:de\s+(?:mon|ma|notre|la|l[\'’])?\s*(?:entreprise|soci[ée]t[ée]|boutique|commerce|magasin|atelier|agence|bo[îi]te))?\s*(?:est|c[\'’\s]?est|\bc\b|:))|(?:(?:mon|ma|notre|l[\'’\s]?|la)\s*(?:entreprise|soci[ée]t[ée]|boutique|commerce|magasin|atelier|agence|bo[îi]te|enseigne)\s*(?:est|c[\'’\s]?est|\bc\b|s[\'’\s]?appelle|se\s+nomme)?\s*:?))\s*([A-Za-z0-9\s\-]+?)(?:,|\.|\bet\b|\bavec\b|\bninea\b|\bcapital\b|$)', clean, re.IGNORECASE)
    if phrase_directe:
        cand = phrase_directe.group(1).strip()
        cand_clean = nettoyer_nom_entreprise(cand)
        if len(cand_clean) >= 2:
            nom = cand_clean

    # 1. Label explicite : nom de l'entreprise, nom commercial, enseigne (JAMAIS le nom personnel)
    if not nom:
        nom_label = re.search(r'(?:nom\s*(?:de\s*(?:mon|ma|notre|l[\'’])?\s*(?:entreprise|société|societe|boutique|magasin))|nom\s*commercial|enseigne)\s*(?:est|:)?\s*([A-Za-z0-9\s\-]+?)(?:,|\.|\bet\b|\bavec\b|\bninea\b|\bcapital\b|$)', clean, re.IGNORECASE)
        if nom_label:
            cand = nom_label.group(1).strip()
            cand_clean = nettoyer_nom_entreprise(cand)
            if len(cand_clean) >= 2 and cand_clean.lower() not in ['est', 'de', 'mon', 'le', 'la', 'un', 'notre', 'la personne', 'personne']:
                nom = cand_clean

    # 2. Préfixe commercial sénégalais (Boutique, Chez, Société, SARL, SUARL, Ets, Magasin, Atelier, Salon, Pharmacie, etc.)
    if not nom:
        nom_type = re.search(r'\b(Boutique|Société|Societe|SARL|SUARL|SAS|Ets|Etablissement|Magasin|Atelier|Salon|GIE|Pharmacie|Chez|Restaurant|Agence|Cabinet)\s+([A-Za-z0-9\s\-]+?)(?:,|\.|\bet\b|\bavec\b|\bninea\b|\brccm\b|\bcapital\b|$)', clean, re.IGNORECASE)
        if nom_type:
            nom = f"{nom_type.group(1).upper() if nom_type.group(1).upper() in ['SARL', 'SUARL', 'SAS', 'GIE'] else nom_type.group(1).title()} {nom_type.group(2).strip().title()}"

    # 3. Nom précédant 'capital' ou 'ninea' (ex: 'Carine Store, capital 500mille')
    if not nom:
        nom_avant = re.search(r'^([A-Za-z0-9\s\-]{3,35})\s*(?:,|\.|\bet\b|\bavec\b)\s*(?:ninea|capital)\b', clean, re.IGNORECASE)
        if nom_avant:
            cand = nom_avant.group(1).strip()
            if not re.search(r'\b(je|mon|ma|mes|notre|nous|voici|bonjour|salut)\b', cand, re.IGNORECASE):
                nom = cand.title()

    # 4. Fallback label entreprise : X
    if not nom:
        nom_fb = re.search(r'\b(?:entreprise|société|societe)\s*:\s*([A-Za-z0-9\s\-]+?)(?:,|\.|\bet\b|\bavec\b|\bninea\b|\bcapital\b|$)', clean, re.IGNORECASE)
        if nom_fb:
            cand = nom_fb.group(1).strip()
            cand_clean = nettoyer_nom_entreprise(cand)
            if len(cand_clean) >= 2:
                nom = cand_clean

    return {
        "nom_entreprise": nom,
        "ninea": ninea,
        "capital_social_fcfa": capital,
        "forme_juridique": forme_juridique,
        "registre_commerce": rccm,
        "activite_principale": None
    }


# ==============================================================================
# 3. PARSEUR LOCAL DES NOTIFICATIONS & SMS OPÉRATEURS (Wave, OM, Free)
# ==============================================================================

def parse_operator_sms_local(sms_text: str) -> Optional[Dict[str, Any]]:
    """
    Découpe et catégorise automatiquement un SMS Wave, Orange Money ou Free Money.
    100% Local - 0 Crédit API.
    """
    if not sms_text:
        return None

    clean = normaliser_texte(sms_text)
    lower = clean.lower()

    # Une déclaration humaine ("J'ai payé 50000 de loyer", "Vente 120000 par Orange Business", "Achat stock 50000")
    # n'est PAS une notification SMS opérateur automatique (qui utilise "Vous avez reçu / envoyé", "Solde", "Réf", etc.).
    est_declaration_humaine = bool(re.match(
        r"^\s*(?:j['’]ai|jai|je\s+viens|je\s+|dama\s+|nous\s+avons|vente\b|achat\b|d[ée]pense\b|loyer\b|salaire\b|carburant\b|popote\b)",
        lower
    ))
    a_marqueur_sms_officiel = any(m in lower for m in [
        "vous avez reçu", "vous avez recu", "vous avez envoyé", "vous avez envoye",
        "nouveau solde", "solde:", "solde :", "frais:", "frais :", "réf:", "ref:", "id transaction", "id:"
    ]) or bool(re.search(r"\b(?:wv-|ci\d{6,}|mp\d{6,}|tx\d{5,})", lower))
    if est_declaration_humaine and not a_marqueur_sms_officiel:
        return None

    # Détection précise Wave (Personnel vs Business)
    is_wave_biz = ("wave" in lower or "wv-" in lower or "w-" in lower) and any(b in lower for b in ["business", "marchand", "merchant", "magasin", "pro"])
    is_wave = is_wave_biz or "wave" in lower or "wv-" in lower or "w-" in lower or bool(re.search(r'\bw-[a-z0-9]+', lower))
    
    # Détection précise Orange Money (Personnel vs Business)
    is_om_biz = ("orange" in lower or "om" in lower) and any(b in lower for b in ["business", "marchand", "pro", "sonatel business"])
    is_om = is_om_biz or "orange money" in lower or "orangemoney" in lower or "om" in lower or bool(re.search(r'\b(?:ci|mp)\d{6,}', lower))
    
    # Détection Free Money
    is_free = "free money" in lower or "freemoney" in lower

    if not (is_wave or is_om or is_free or any(k in lower for k in [
        "reçu", "recu", "transfert", "paiement", "recevoir", "dépôt", "depot", "crédité", "credite",
        "envoyé", "envoye", "envoi", "transféré", "transfere", "succès", "succes", "payé", "paye"
    ])):
        return None

    if is_wave_biz:
        operateur = "WAVE_BUSINESS"
        nom_op_affiche = "Wave Business"
    elif is_wave:
        operateur = "WAVE"
        nom_op_affiche = "Wave Mobile Money"
    elif is_om_biz:
        operateur = "ORANGE_BUSINESS"
        nom_op_affiche = "Orange Business"
    elif is_om:
        operateur = "ORANGE_MONEY"
        nom_op_affiche = "Orange Money"
    elif is_free:
        operateur = "FREE_MONEY"
        nom_op_affiche = "Free Money"
    else:
        operateur = "WAVE"
        nom_op_affiche = "Wave Mobile Money"
    type_flux = "ENTREE"
    montant = 0
    frais = 0
    tiers_nom = None
    tiers_phone = None
    reference = None
    solde_nouveau = 0

    # 1. Type de flux (ENTREE ou SORTIE)
    if any(k in lower for k in [
        "vous avez envoyé", "vous avez envoye", "envoyé", "envoye", "envoi",
        "transféré", "transfere", "transfert de", "payé", "paye", "paiement de",
        "retrait de", "débité", "debite", "achat de", "règlement"
    ]) and not any(k in lower for k in ["vous avez reçu", "vous avez recu", "venez de recevoir", "reçu de"]):
        type_flux = "SORTIE"
    elif any(k in lower for k in ["vous avez reçu", "vous avez recu", "venez de recevoir", "reçu de", "recu de", "dépôt de", "depot de", "dépôt", "depot", "crédité", "credite"]):
        type_flux = "ENTREE"
    else:
        type_flux = "ENTREE"

    # 2. Montant de l'opération
    # 2.a Priorité absolue : Montant formel suivi d'une devise (F, FCFA, Frs, CFA)
    m_match = re.search(
        r'(?:reçu|recu|recevoir|transfert de|paiement de|retrait de|dépôt de|depot de|envoyé|envoye|envoi(?: de)?|transféré|transfere|montant:?)\s*(?:de\s+)?(\d[\d\s\.,]{0,9}\d|\d)\s*(?:f\b|fcfa\b|frs\b|cfa\b)',
        lower
    )
    if not m_match:
        # 2.b Fallback sans devise explicite
        m_match = re.search(
            r'(?:reçu|recu|recevoir|transfert de|paiement de|retrait de|dépôt de|depot de|envoyé|envoye|envoi(?: de)?|transféré|transfere|montant:?)\s*(?:de\s+)?(\d[\d\s\.,]{1,10})\b',
            lower
        )
    if m_match:
        raw_m = m_match.group(1).strip()
        raw_m = re.sub(r'[\.,]00(?:\b|$)', '', raw_m)
        if re.search(r'\d+\.\d{3}', raw_m):
            raw_m = raw_m.replace('.', '')
        try:
            montant = int(float(re.sub(r'[^\d.]', '', raw_m) or 0))
        except Exception:
            montant = int(re.sub(r'[^\d]', '', raw_m) or 0)
    else:
        montant = parse_montant_fcfa(clean)

    # Sécurité anti-confusion absolue : un numéro de téléphone ne peut JAMAIS être un montant !
    if (700000000 <= montant <= 799999999) or (330000000 <= montant <= 339999999) or (1990 <= montant <= 2035):
        montant = 0

    # 2.bis Frais de transfert / retrait (Wave / OM) & distinction Brut vs Net
    frais_match = re.search(r'(?:frais\s*(?:marchand|d[ée]duits?|op[ée]rateur)?\s*:?|frais\s+de)\s*(\d[\d\s\.,]{1,8})\s*(?:f\b|fcfa\b|frs\b|cfa\b)?', lower)
    if not frais_match:
        frais_match = re.search(r'(\d[\d\s\.,]{1,8})\s*(?:f|fcfa|frs|cfa)\s+de\s+frais', lower)
    if frais_match:
        try:
            raw_f = re.sub(r'[\.,]00(?:\b|$)', '', frais_match.group(1).strip())
            frais = int(float(re.sub(r'[^\d.]', '', raw_f) or 0))
        except Exception:
            frais = 0
    if "brut" not in lower and "net" in lower and frais > 0 and montant > 0:
        m_brut_alt = re.search(r'(\d[\d\s\.,]{1,10})\s*(?:f|fcfa)\s*brut', lower)
        if not m_brut_alt and montant > frais:
            # Si seul le net est mentionné avec des frais ("Reçu 198 000 F net, frais 2 000 F")
            montant = montant + frais

    # 3. Référence de transaction
    ref_match = re.search(r'(?:réf|ref|id|transaction)\s*:?\s*([A-Za-z0-9\.\-_]+)', clean, re.IGNORECASE)
    if ref_match:
        reference = ref_match.group(1).strip()
    elif "w-" in lower or "t_" in lower or "m_" in lower:
        code_match = re.search(r'\b([TMWhW][_\-][A-Za-z0-9]+)\b', clean)
        if code_match:
            reference = code_match.group(1).strip()

    # 4. Tiers (Nom et Téléphone)
    phone_match = re.search(r'\b((?:221)?\s*(?:77|78|76|70|75)\s*\d{3}\s*\d{2}\s*\d{2})\b', clean)
    if phone_match:
        tiers_phone = re.sub(r'[^\d]', '', phone_match.group(1))

    nom_match = re.search(r'(?:de|vers|à|chez)\s+(?:\d{8,12}\s+)?([A-Za-z\s\-]{3,30})(?:\.|\,|\(|\bavec\b|\bréf\b|\bref\b|$)', clean, re.IGNORECASE)
    if nom_match:
        c = nom_match.group(1).strip()
        if c.lower() not in ["votre", "compte", "succès", "frais", "solde"]:
            tiers_nom = c.title()

    # 5. Nouveau solde
    solde_match = re.search(r'(?:nouveau solde|solde:?)\s*(\d[\d\s\.,]{2,12})', lower)
    if solde_match:
        raw_s = re.sub(r'[\.,]00(?:\b|$)', '', solde_match.group(1).strip())
        try:
            solde_nouveau = int(float(re.sub(r'[^\d.]', '', raw_s) or 0))
        except Exception:
            solde_nouveau = int(re.sub(r'[^\d]', '', raw_s) or 0)

    # Imputation SYSCOHADA déterministe (avec verrou Dépôt chez agent / Retrait -> 585 Virement interne)
    est_depot_agent = any(k in lower for k in [
        "depot chez agent", "dépôt chez agent", "depot agent", "dépôt agent",
        "depot cash", "dépôt cash", "versement especes", "retrait wave vers caisse", "retrait chez agent"
    ])
    if est_depot_agent:
        compte = "585"
        type_flux = "VIREMENT_INTERNE"
        libelle = f"Virement interne / Dépôt agent {nom_op_affiche} (Caisse <-> {nom_op_affiche})"
    elif type_flux == "ENTREE":
        compte = "701"  # Ventes de marchandises / Chiffre d'affaires
        libelle = f"Vente encaissée via {nom_op_affiche} - {tiers_nom or 'Client'}"
    else:
        compte = "601"  # Achats par défaut
        libelle = f"Paiement {nom_op_affiche} - {tiers_nom or 'Fournisseur'}"

    return {
        "is_sms": True,
        "operateur": operateur,
        "type_flux": type_flux,
        "montant_fcfa": montant,
        "frais_fcfa": frais,
        "tiers_nom": tiers_nom or ("Agent / Caisse" if est_depot_agent else "Tiers"),
        "tiers_phone": tiers_phone,
        "has_explicit_ref": bool(reference),
        "reference_externe": reference or f"{operateur[:2]}-{int(montant)}-{int(datetime.now().timestamp()) % 100000}",
        "solde_nouveau_fcfa": solde_nouveau,
        "compte_syscohada": compte,
        "libelle": libelle
    }


# ==============================================================================
# 4. PARSEUR LOCAL D'OPÉRATIONS FINANCIÈRES & CHARGES COURANTES (SYSCOHADA)
# ==============================================================================

def detecter_source_paiement_explicite(text: str) -> tuple:
    """
    Détecte si un opérateur ou un mode de paiement (Wave, Wave Business, Orange Money / Max it,
    Orange Business, Espèces/Cash, Banque) est explicitement mentionné dans le message.
    Retourne (source_code, True) si mentionné, sinon (None, False).
    """
    if not text:
        return (None, False)
    low = normaliser_texte(text).lower()

    # 1. Opérateurs Business spécifiques d'abord (avant les génériques)
    if any(k in low for k in ["wave business", "wave pro", "wave marchand", "wave entreprise", "wave_business"]):
        return ("WAVE_BUSINESS", True)
    if any(k in low for k in ["orange business", "orange money business", "om business", "maxit business", "max it business", "orange marchand", "orange_business"]):
        return ("ORANGE_BUSINESS", True)

    # 2. Wave personnel
    if re.search(r"\bwave\b", low):
        return ("WAVE", True)

    # 3. Orange Money / Max it
    if any(k in low for k in ["orange money", "orange_money", "orange", "max it", "maxit", "max-it"]) or re.search(r"\bom\b", low):
        return ("ORANGE_MONEY", True)

    # 4. Banque / Virement / Chèque
    if any(k in low for k in ["banque", "bancaire", "chèque", "cheque", "virement", "kàmp", "carte bancaire"]):
        return ("BANQUE", True)

    # 5. Espèces / Cash / Liquide / Caisse / Wolof ci loxo
    if any(k in low for k in ["espece", "espèces", "espèce", "especes", "liquide", "caisse", "ci loxo", "main propre", "main a main", "main à main"]) or re.search(r"\b(?:cash|loxo)\b", low):
        return ("ESPECES", True)

    return (None, False)


def parse_operation_financiere_locale(user_text: str) -> Optional[Dict[str, Any]]:
    """
    Extrait les transactions de vente ou dépense courantes déclarées par texte.
    100% Local - 0 Crédit API.
    Indique via `source_mentionnee` si l'utilisateur a explicitement précisé l'opérateur / espèces.
    """
    if not user_text:
        return None

    clean = normaliser_texte(user_text)
    lower = clean.lower()

    # 0. GARDE-FOU STRICT : Ne JAMAIS enregistrer une question, simulation, devis ou intention future comme une opération réelle !
    if (
        "?" in str(user_text)
        or re.search(
            r"\b(?:si\s+je|si\s+on|comment\s+(?:faire|enregistrer|calculer|g[ée]rer)|pourquoi|combien|est-ce\s+que|est\s+ce\s+que|je\s+veux\s+savoir|explique[rz]?|c['’]est\s+quoi|qu['’]est-ce|devis|proforma)\b",
            lower,
        )
        or re.search(
            r"\b(?:je\s+vais\s+(?:vendre|acheter|payer|d[ée]penser|prendre)|(?:il|elle|on)\s+va\s+(?:acheter|payer|prendre|vendre)|veut\s+(?:acheter|prendre|commander)|voudrait|je\s+compte\s+(?:acheter|vendre|payer)|pr[ée]vois)\b",
            lower,
        )
    ):
        return None

    # 0.bis GARDE-FOU STRICT DETTES & CRÉANCES (401 / 411) :
    # Ne JAMAIS intercepter une déclaration de dette fournisseur ou créance client comme une dépense déjà payée !
    if (
        re.search(r"\bje\s+dois\b|\bme\s+doit\b|\bdette\b|\bcr[ée]ance\b|\b[àa]\s+cr[ée]dit\b|\bsans\s+payer\b|\bpas\s+encore\s+pay[ée]\b", lower)
        or (re.search(r"\bfournisseur\b", lower) and not re.search(r"\b(?:pay[ée]|r[ée]gl[ée]|achet[ée]|achat|wave|orange|esp[èe]ces|cash|liquide|virement)\b", lower))
    ):
        return None

    montant = parse_montant_fcfa(clean)
    if montant <= 0:
        return None

    # Source de paiement explicite (Français & Wolof)
    source_detectee, source_mentionnee = detecter_source_paiement_explicite(lower)
    source = source_detectee or "ESPECES"

    # 0.bis Prélèvements personnels de l'exploitant / Popote / Famille / Santé-Médicaments (SYSCOHADA Compte 104)
    # RÈGLE TERRAIN SÉNÉGAL :
    # - Maladie / Médicaments / Pharmacie / Clinique -> Preuve OBLIGATOIRE (NON VALIDÉ + rappel 3h)
    # - Popote / Courses au Supermarché / Supérette (Auchan, Casino, Carrefour, etc.) -> Ticket OBLIGATOIRE (NON VALIDÉ + rappel 3h)
    # - Popote marché / vendeuse de tchiep / maison (sans supermarché) & Sortie en famille / dépense privée -> VALIDÉ DIRECTEMENT sur simple déclaration !
    mots_sante_perso = [
        "maladie", "malade", "médicament", "medicament", "médicaments", "medicaments",
        "ordonnance", "pharmacie", "pharmacie maison", "clinique", "hôpital", "hopital",
        "docteur", "médecin", "medecin", "consultation", "soins", "santé", "sante",
        "frais médicaux", "frais medicaux", "analyse médicale", "analyse medicale"
    ]
    mots_supermarche = [
        "supermarché", "supermarche", "supérette", "superette", "hypermarché", "hypermarche",
        "auchan", "carrefour", "casino", "citydia", "prix choc", "exclusive", "brioche dorée", "brioche doree"
    ]
    mots_popote_maison = [
        "popote", "argent popote", "dépense maison", "depense maison", "pour la maison",
        "frais maison", "kër", "keur", "khalsou kër", "xalissu kër", "ndogou",
        "repas famille", "marché maison", "marche maison", "cuisine maison", "courses maison",
        "tchiep", "thieb", "thiéboudienne", "thieboudienne", "ceebu", "repas", "déjeuner", "dejeuner", "dîner", "diner"
    ]
    mots_famille_perso = [
        "sortie en famille", "sortie famille", "en famille", "famille",
        "dépense personnelle", "depense personnelle", "dépenses personnelles",
        "dépense perso", "depense perso", "perso", "sama bopp", "sama bop",
        "scolarité", "scolarite", "frais scolaires", "fourniture scolaire", "fournitures scolaires",
        "canal+", "canal plus", "retrait personnel", "retrait perso",
        "loisir", "loisirs", "restaurant famille", "resto famille"
    ]
    is_sante_104 = any(k in lower for k in mots_sante_perso)
    is_superm_104 = any(k in lower for k in mots_supermarche)
    is_popote_104 = any(k in lower for k in mots_popote_maison)
    is_famille_104 = any(k in lower for k in mots_famille_perso)

    mots_loyer_perso = ("loyer personnel", "loyer perso", "loyer maison", "loyer appartement", "loyer domicile", "loyer villa", "loyer familial", "loyer famille", "facture personnelle", "facture perso", "besoin personnel")
    est_loyer_ou_facture_perso = any(k in lower for k in mots_loyer_perso)

    if est_loyer_ou_facture_perso or ((is_sante_104 or is_popote_104 or is_famille_104 or is_superm_104) and not any(k in lower for k in ["loyer", "bail"])):
        if is_sante_104:
            sous_cat_104 = "SANTE_MEDICAMENTS"
            lib_base_104 = "Prélèvement perso — Santé / Médicaments"
        elif is_superm_104:
            sous_cat_104 = "POPOTE_SUPERMARCHE"
            lib_base_104 = "Prélèvement perso — Courses Supermarché"
        elif is_popote_104:
            sous_cat_104 = "POPOTE_MAISON"
            lib_base_104 = "Prélèvement perso — Popote / Maison"
        else:
            sous_cat_104 = "SORTIE_FAMILLE_PERSO"
            lib_base_104 = "Prélèvement perso — Sortie en famille / Privé"
        # RÈGLE TERRAIN : toute popote et dépense familiale/personnelle (104) passe sur déclaration (reçu facultatif)
        besoin_justif_104 = False
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "104",
            "est_professionnel": False,
            "sous_categorie_104": sous_cat_104,
            "libelle_base": lib_base_104,
            "libelle": f"{lib_base_104} ({source})",
            "besoin_justificatif": besoin_justif_104
        }

    # 0.ter Virements internes de trésorerie (SYSCOHADA Compte 585)
    # Important : Transfert neutre de compte à compte (ex: Wave Business -> Wave Perso, Wave -> Caisse)
    mots_virement_interne = [
        "virement interne", "transfert interne", "retrait wave pour caisse", "retrait wave pour la caisse",
        "wave vers caisse", "caisse vers wave", "orange vers caisse", "retrait om pour caisse",
        "alimenter la caisse", "alimenter caisse", "vers compte bancaire", "vers banque",
        "retrait pour la caisse", "transfert de compte",
        "wave business vers wave", "wave business a wave", "wave business à wave",
        "wave business sur wave", "wave business sur mon wave", "vers mon wave", "vers wave perso",
        "sur mon wave perso", "sur mon compte perso", "vers compte perso", "orange business vers orange",
        "orange business à orange", "orange business a orange", "rapatriement", "merchant_sweep",
        "dépôt chez agent", "depot chez agent", "dépôt caisse vers wave", "depot caisse vers wave",
        "dépôt espèces wave", "depot especes wave", "versement banque", "dépôt banque", "depot banque"
    ]
    is_virement = any(k in lower for k in mots_virement_interne) or (
        any(k in lower for k in ["retrait", "virement", "transfert", "transféré", "transfere", "envoyé", "envoye", "déplacé", "deplace"])
        and any(k in lower for k in [
            "pour la caisse", "pour caisse", "vers caisse", "vers wave", "vers orange",
            "sur mon wave", "sur mon om", "sur mon orange", "compte perso", "wave perso",
            "alimenter caisse", "alimenter la caisse", "interne", "autre compte"
        ])
    )
    if is_virement:
        if any(k in lower for k in ["caisse vers wave", "depot chez agent", "dépôt chez agent", "especes vers wave", "espèces vers wave"]):
            src_v = "ESPECES"
            dest_v = "ORANGE_MONEY" if ("orange" in lower or " om" in lower) else ("WAVE_BUSINESS" if "business" in lower else "WAVE")
        elif any(k in lower for k in ["retrait wave", "wave vers caisse", "pour la caisse", "pour caisse", "alimenter caisse", "alimenter la caisse"]):
            src_v = "WAVE_BUSINESS" if "business" in lower else ("ORANGE_MONEY" if "orange" in lower else source)
            dest_v = "ESPECES"
        else:
            src_v = "WAVE_BUSINESS" if "wave business" in lower else ("ORANGE_BUSINESS" if ("orange business" in lower or "om business" in lower) else source)
            dest_v = "ESPECES" if "caisse" in lower else ("BANQUE" if "banque" in lower else ("ORANGE_MONEY" if ("vers orange" in lower or "sur mon om" in lower or "orange perso" in lower) else "WAVE"))
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": src_v,
            "dest_paiement": dest_v,
            "source_mentionnee": True,
            "compte_syscohada": "585",
            "est_professionnel": True,
            "libelle_base": f"Transfert interne ({src_v.replace('_', ' ').title()} → {dest_v.replace('_', ' ').title()})",
            "libelle": f"Transfert interne ({src_v.replace('_', ' ').title()} → {dest_v.replace('_', ' ').title()})",
            "besoin_justificatif": False
        }

    # 0.quater Pertes sur stocks, avaries, vol et marchandises périmées (SYSCOHADA Compte 654)
    mots_perte_stock = [
        "perte de stock", "pertes de stock", "perte stock", "pertes stock", "marchandise pourrie",
        "marchandise avariée", "marchandise abîmée", "marchandises avariées", "stock avarié",
        "stock pourri", "produits périmés", "produit périmé", "produit perime", "jeté à la poubelle",
        "stock jeté", "yakhou", "yakhou na", "volé", "vol de marchandise", "casse de stock"
    ]
    if any(k in lower for k in mots_perte_stock):
        return {
            "is_transaction": True,
            "type_flux": "PERTE_STOCK",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": True,
            "compte_syscohada": "654",
            "est_professionnel": True,
            "libelle_base": "Pertes sur stocks et avaries (SYSCOHADA 654)",
            "libelle": f"Pertes sur stocks et avaries (SYSCOHADA 654)",
            "besoin_justificatif": False
        }

    # 0.quinquies Avances sur salaire / personnel (421) et Avances & Acomptes sur commandes (4091 / 4191)
    if any(k in lower for k in ["avance sur salaire", "avance salaire", "acompte salaire", "avance personnel", "avance employé", "avance employe"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "421",
            "est_professionnel": True,
            "libelle_base": "Avance sur salaire au personnel",
            "libelle": f"Avance sur salaire au personnel ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if re.search(r"\b(?:avance|acompte|arrhes)\b", lower):
        est_fourn_av = (
            any(k in lower for k in ["fournisseur", "grossiste", "chez le fournisseur", "pour commander", "versé à", "verse a", "donné à", "donne a"])
            or (any(k in lower for k in ["versé", "verse", "payé", "paye"]) and not any(k in lower for k in ["client", "reçu", "recu", "m'a", "encaiss"]))
        )
        est_client_av = any(k in lower for k in ["client", "commande", "reçu", "recu", "m'a", "encaiss", "réserv", "reserv"])
        if est_fourn_av:
            return {
                "is_transaction": True,
                "type_flux": "SORTIE",
                "montant_fcfa": montant,
                "source_paiement": source,
                "source_mentionnee": source_mentionnee,
                "compte_syscohada": "4091",
                "est_professionnel": True,
                "libelle_base": "Avance / acompte versé sur commande fournisseur",
                "libelle": f"Avance / acompte versé fournisseur ({source})",
                "besoin_justificatif": source == "ESPECES",
            }
        if est_client_av:
            return {
                "is_transaction": True,
                "type_flux": "ENTREE",
                "montant_fcfa": montant,
                "source_paiement": source,
                "source_mentionnee": source_mentionnee,
                "compte_syscohada": "4191",
                "est_professionnel": True,
                "libelle_base": "Avance / acompte reçu sur commande client",
                "libelle": f"Avance / acompte reçu client ({source})",
                "besoin_justificatif": False,
            }

    # Type de flux & Affectation SYSCOHADA (Français & Wolof)
    # 1. Prestations de services vendues & produits accessoires (706 / 707)
    mots_prestations_706 = [
        "prestation", "service rendu", "honoraire", "honoraires", "main d'oeuvre", "main d'œuvre",
        "réparation facturée", "reparation facturee", "consultation facturée", "formation facturée",
        "commission reçue", "commission recue", "devis encaissé", "travaux facturés"
    ]
    est_depense_honoraire = any(k in lower for k in [
        "notaire", "avocat", "expert-comptable", "expert comptable", "huissier",
        "statuts", "payé", "paye", "réglé", "regle", "versé", "verse", "dépense", "depense", "facture fournisseur"
    ])
    if any(k in lower for k in mots_prestations_706) and not est_depense_honoraire:
        return {
            "is_transaction": True,
            "type_flux": "ENTREE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "706",
            "libelle_base": "Prestation de services vendue",
            "libelle": f"Prestation de services vendue ({source})",
            "besoin_justificatif": False,
        }

    # 1.bis Ventes de marchandises (701) : vente, vendu, encaissement, reçu, jaay, dug na
    mots_ventes = [
        "vente", "vendu", "encaissement", "reçu", "recu", "chiffre d'affaire", "chiffre d affaire",
        "jaay", "jaay na", "jaay naa", "dama jaay", "am na jaay", "dug na", "dugna", "jot naa", "encaisser"
    ]
    if any(k in lower for k in mots_ventes):
        return {
            "is_transaction": True,
            "type_flux": "ENTREE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "701",
            "libelle_base": "Vente de marchandises",
            "libelle": f"Vente de marchandises ({source})",
            "besoin_justificatif": False
        }

    # 2. Achats & Marchandise (Sorties 601) : jënd, jend, achat, marchandise, stock
    mots_achats = [
        "achat", "acheté", "achete", "jënd", "jënd na", "jënd naa", "jend", "jend na", "jend naa",
        "dama jënd", "dama jend", "marchandise", "stock"
    ]
    if any(k in lower for k in mots_achats):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "601",
            "libelle_base": "Achat de marchandises",
            "libelle": f"Achat de marchandises ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 3. Transports & livraisons (612) vs Carburant / énergie (605)
    mots_livraison_612 = [
        "livraison", "coursier", "tiak tiak", "tiak-tiak", "transport", "taxi", "car rapide", "dem ak dikk", "fret", "expédition", "expedition"
    ]
    if any(k in lower for k in mots_livraison_612):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "612",
            "libelle_base": "Frais de transport et livraison",
            "libelle": f"Frais de transport et livraison ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    mots_carburant_605 = ["carburant", "essence", "gasoil", "total", "shell", "ola"]
    if any(k in lower for k in mots_carburant_605):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "605",
            "libelle_base": "Frais de carburant",
            "libelle": f"Frais de carburant ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 4. Loyer : loyer, bail, kër gi (622)
    if any(k in lower for k in ["loyer", "bail", "kër gi", "keur gui", "location boutique", "location magasin"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "622",
            "libelle_base": "Paiement du loyer commercial",
            "libelle": f"Paiement du loyer commercial ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 5. Électricité & Eau (Senelec, Sen'Eau, Woyofal — 605)
    is_eau_boire = any(k in lower for k in ["eau min", "eau à boire", "eau a boire", "bouteille", "pack d'eau", "pack eau", "bonbonne"])
    if (not is_eau_boire) and (
        any(k in lower for k in ["senelec", "woyofal", "électricité", "electricite", "sen'eau", "seneau", "facture eau", "facture d'eau", "kuraŋ"])
        or re.search(r"\bsde\b", lower)
    ):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "605",
            "libelle_base": "Facture Senelec / Eau",
            "libelle": f"Facture Senelec / Eau ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 5.ab Abonnements SaaS / Redevances logicielles (634) & Frais d'établissement SYSCOHADA Révisé (6324/6325/646)
    if any(k in lower for k in ["saas", "abonnement logiciel", "abonnement saas", "whatsapp api", "microsoft 365", "office 365", "google workspace", "redevance logiciel", "redevance licence", "abonnement cloud", "licence mensuelle", "licence annuelle", "canva pro", "chatgpt", "shopify"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "634",
            "libelle_base": "Redevances pour licences et logiciels SaaS",
            "libelle": f"Redevances logiciels / SaaS ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if any(k in lower for k in ["droits d'enregistrement", "droit d'enregistrement", "enregistrement statuts", "enregistrement rccm"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "646",
            "libelle_base": "Droits d'enregistrement et de timbre",
            "libelle": f"Droits d'enregistrement / constitution ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if any(k in lower for k in ["frais d'établissement", "frais d'etablissement", "frais etablissement", "frais de constitution", "frais constitution", "greffe rccm", "frais de greffe", "apix", "bce", "publication légale", "publication legale", "annonce légale"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "6325",
            "libelle_base": "Frais d'actes et constitution (SYSCOHADA Révisé)",
            "libelle": f"Frais d'actes / constitution entreprise ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    # 5.bis Télécommunications / Internet (628), Entretien / Réparations (624), Fournitures diverses (605), Impôts / Taxes (641)
    if any(k in lower for k in ["internet", "wifi", "fibre", "sonatel", "pass internet", "crédit téléphone pro", "credit telephone pro", "recharge pro"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "628",
            "libelle_base": "Frais Internet & Télécommunications",
            "libelle": f"Frais Internet & Télécommunications ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    if any(k in lower for k in ["réparation", "reparation", "maintenance", "entretien", "plombier", "électricien", "electricien", "climatiseur", "frigoriste", "mécanicien", "mecanicien"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "624",
            "libelle_base": "Entretien et réparations",
            "libelle": f"Entretien et réparations ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    if any(k in lower for k in ["amende", "contravention", "pénalité", "penalite", "majoration fiscale", "pv routier"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "647",
            "non_deductible_fiscal": True,
            "libelle_base": "Amende / pénalité (non déductible CGI)",
            "libelle": f"Amende / pénalité non déductible ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if any(k in lower for k in ["honoraire", "honoraires", "expert-comptable", "expert comptable", "avocat", "notaire", "huissier", "consultant"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "6324",
            "libelle_base": "Honoraires et frais d'actes",
            "libelle": f"Honoraires et frais d'actes ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if any(k in lower for k in ["assurance", "prime d'assurance", "police d'assurance", "axa", "nsia", "allianz", "amsa"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "625",
            "libelle_base": "Primes d'assurance professionnelle",
            "libelle": f"Primes d'assurance professionnelle ({source})",
            "besoin_justificatif": source == "ESPECES",
        }

    if any(k in lower for k in ["patente", "impôt", "impot", "taxe municipale", "taxes municipales", "vignette", "timbre fiscal", "dgid", "quittance fiscale"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "641",
            "libelle_base": "Impôts, patentes et taxes",
            "libelle": f"Impôts, patentes et taxes ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    if any(k in lower for k in ["fourniture", "fournitures", "emballage", "emballages", "sachet", "sachets", "carton", "cartons", "ramette", "papier", "encre", "facture diverse", "charge diverse", "charges diverses"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "605",
            "libelle_base": "Fournitures et charges d'exploitation",
            "libelle": f"Fournitures et charges d'exploitation ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 6. Salaires / Rémunérations (661) : salaire, salaires, paie, journalier, fey liggeeykat
    if any(k in lower for k in ["salaire", "salaires", "paie", "journalier", "journaliers", "prime employé", "prime employe", "fey liggeeykat", "fey"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "661",
            "libelle_base": "Règlement salaires du personnel",
            "libelle": f"Règlement salaires du personnel ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    # 6. Achat de stock / Marchandises
    if any(k in lower for k in ["achat", "acheté", "achete", "stock", "marchandise", "fournisseur", "commande"]):
        return {
            "is_transaction": True,
            "type_flux": "SORTIE",
            "montant_fcfa": montant,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "compte_syscohada": "601",
            "libelle_base": "Achat de marchandises / stock",
            "libelle": f"Achat de marchandises / stock ({source})",
            "besoin_justificatif": source == "ESPECES"
        }

    return None


# ==============================================================================
# 5. PARSEUR MULTI-OPÉRATEURS POUR LE BILAN D'OUVERTURE (Étape 5/5)
# ==============================================================================

def parse_soldes_multi_operateurs(texte: str, default_solde: int = 0, default_op: str = "WAVE") -> Dict[str, int]:
    """
    Extrait les soldes initiaux déclarés ou constatés par opérateur :
    Wave, Orange Money, Caisse Espèces, Compte Bancaire.
    Exemples :
    - 'Wave 50 000, Orange Money 30 000 et Caisse 20 000'
    - '150 000 sur Wave et 50 000 en espèces'
    - 'Solde 100 000'
    """
    soldes = {}
    if not texte:
        if default_solde > 0:
            soldes[default_op] = default_solde
        return soldes

    clauses = re.split(r'[,;\n\+]|\bet\b', texte, flags=re.IGNORECASE)
    for clause in clauses:
        c_clean = clause.strip().lower()
        if not c_clean:
            continue
        op = None
        if "wave" in c_clean:
            op = "WAVE"
        elif "orange" in c_clean or "om" in c_clean:
            op = "ORANGE_MONEY"
        elif any(k in c_clean for k in ["caisse", "espece", "especes", "cash"]):
            op = "ESPECES"
        elif any(k in c_clean for k in ["banque", "compte", "bancaire"]):
            op = "BANQUE"

        if op:
            val = parse_montant_fcfa(c_clean)
            if val > 0:
                soldes[op] = val

    if not soldes:
        val_total = parse_montant_fcfa(texte) or default_solde
        if val_total > 0:
            soldes[default_op] = val_total

    return soldes


# ==============================================================================
# 6. PARSEUR LOCAL DES PAIEMENTS MIXTES (WAVE + CASH / OM + CASH)
# ==============================================================================

def parse_paiement_mixte_local(texte: str) -> Optional[Dict[str, Any]]:
    """
    Détecte et ventile les paiements mixtes courants au Sénégal :
    - Exemples :
      * "Vente de 35 000 : 15 000 en espèces et 20 000 par Wave"
      * "Vente 50000 : 30000 wave et 20000 cash"
      * "Client bi fey na 45 000 : 25 000 ci wave ak 20 000 ci loxo"
      * "Achat marchandise 60 000 : 40 000 wave et 20 000 espèces"
    """
    if not texte:
        return None
    clean = normaliser_texte(texte)
    lower = clean.lower()

    # Doit contenir à la fois un moyen digital (Wave/OM) ET du cash/espèces
    has_digital = any(k in lower for k in ["wave", "orange money", "om", "free money"])
    has_cash = any(k in lower for k in ["espece", "espèces", "cash", "liquide", "caisse", "loxo", "ci loxo"])

    if not (has_digital and has_cash):
        return None

    part_wave = 0
    part_om = 0
    part_cash = 0

    # 1. Motif Wave
    m_wave = re.search(r'(\d[\d\s\.]{1,8})\s*(?:k|mille)?\s*(?:sur|par|ci\s+|via)?\s*wave|wave\D*(\d[\d\s\.]{1,8})', lower)
    if m_wave:
        raw_w = m_wave.group(1) or m_wave.group(2)
        part_wave = parse_montant_fcfa(raw_w)

    # 2. Motif Orange Money
    m_om = re.search(r'(\d[\d\s\.]{1,8})\s*(?:k|mille)?\s*(?:sur|par|ci\s+|via)?\s*(?:om|orange\s+money)|(?:om|orange\s+money)\D*(\d[\d\s\.]{1,8})', lower)
    if m_om:
        raw_om = m_om.group(1) or m_om.group(2)
        part_om = parse_montant_fcfa(raw_om)

    # 3. Motif Cash / Espèces
    m_cash = re.search(r'(\d[\d\s\.]{1,8})\s*(?:k|mille)?\s*(?:en\s+|ci\s+)?(?:espece|espèces|cash|liquide|loxo)|(?:espece|espèces|cash|liquide|loxo)\D*(\d[\d\s\.]{1,8})', lower)
    if m_cash:
        raw_c = m_cash.group(1) or m_cash.group(2)
        part_cash = parse_montant_fcfa(raw_c)

    if (part_wave > 0 or part_om > 0) and part_cash > 0:
        total = part_wave + part_om + part_cash
        
        # Détection type de flux
        mots_achats = ["achat", "acheté", "achete", "dépense", "depense", "fournisseur", "jënd", "jend", "payé", "frais"]
        is_sortie = any(k in lower for k in mots_achats)
        type_flux = "SORTIE" if is_sortie else "ENTREE"
        compte = "601" if is_sortie else "701"

        return {
            "is_mixte": True,
            "type_flux": type_flux,
            "total_fcfa": total,
            "part_wave": part_wave,
            "part_om": part_om,
            "part_cash": part_cash,
            "compte_syscohada": compte,
            "libelle": f"{'Vente' if type_flux == 'ENTREE' else 'Achat'} mixte ({f'{_fmt_fcfa(part_wave)} Wave' if part_wave else ''} {f'+ {_fmt_fcfa(part_om)} OM' if part_om else ''} + {_fmt_fcfa(part_cash)} Espèces)"
        }

    return None


# ==============================================================================
# 7. DÉTECTION DE RUPTURE DE STOCK & MARCHANDISES ÉPUISÉES (Sénégal & Wolof)
# ==============================================================================

def detecter_declaration_rupture_stock(texte: str) -> bool:
    """
    Détecte les déclarations d'épuisement ou de rupture de stock en Français ou Wolof :
    - 'le stock est fini', 'plus de stock', 'rupture de stock', 'stock vide', 'stock à zéro'
    - 'marchandise bi diekh na', 'diekh na', 'amul stock', 'stock bi diekh na'
    """
    if not texte:
        return False
    lower = normaliser_texte(texte).lower()
    
    mots_rupture = [
        "le stock est fini", "stock est fini", "stock fini", "plus de stock",
        "rupture de stock", "en rupture", "stock vide", "stock à zéro", "stock a zero",
        "on a plus de marchandise", "je n'ai plus de stock", "il n'y a plus de stock",
        "diekh na", "jex na", "marchandise bi diekh na", "stock bi diekh na", "amul stock",
        "amul marchandise", "stock bi diekh"
    ]
    return any(k in lower for k in mots_rupture)


# ==============================================================================
# 8. EXTRACTION INTELLIGENTE DU SECTEUR D'ACTIVITÉ & LOCALISATION DU COMMERCE
# ==============================================================================

def extraire_activite_et_localisation(texte: str) -> tuple:
    """
    Extrait l'activité principale (secteur) et l'adresse/localisation du commerce (quartier, marché, ville)
    à partir du message ou de la note vocale du commerçant :
    - 'Alimentation Générale & Riz, Marché Sandaga, Dakar' -> ('Alimentation Générale & Riz', 'Marché Sandaga, Dakar')
    - 'Je vends des téléphones au marché colobane' -> ('Téléphones & Accessoires High-Tech', 'Colobane, Dakar')
    - 'Atelier de couture situé à Médina' -> ('Atelier Couture & Stylisme', 'Médina, Dakar')
    """
    if not texte:
        return ("Commerce & Services", "Dakar, Sénégal")
    
    t = texte.strip().strip("\"'«»“”")

    # 1. Tentative avec Gemini si disponible
    try:
        from google import genai
        import os, json
        gem_key = os.getenv("GEMINI_API_KEY")
        if gem_key:
            client_gem = genai.Client(api_key=gem_key)
            prompt = (
                "Tu es un assistant comptable au Sénégal pour des PME et commerçants. "
                "Analyse ce message et extrais en JSON brut strict :\n"
                f'Message: "{t}"\n'
                'Format JSON : {"secteur_activite": "Intitulé du secteur d activité soigné (ex: Alimentation Générale & Riz, Vente de Téléphones, Couture & Stylisme, Blanchisserie)", '
                '"adresse_siege": "Quartier, Marché ou Ville (ex: Marché Sandaga, Dakar ou Colobane, Dakar)"}\n'
                "Réponds UNIQUEMENT le JSON brut sans balises markdown."
            )
            res = client_gem.models.generate_content(
                model="gemini-3.1-flash-lite",
                contents=prompt
            )
            if res.text:
                m_j = re.search(r'\{.*\}', res.text.strip(), re.DOTALL)
                if m_j:
                    d = json.loads(m_j.group(0))
                    sec = d.get("secteur_activite")
                    adr = d.get("adresse_siege")
                    if sec and adr:
                        return (str(sec).strip(), str(adr).strip())
    except Exception:
        pass

    # 2. Parsing local heuristique et robuste
    motifs_sep = [
        r'(.*?)(?:\s*(?:,|;|\/| - )\s*|\s+(?:situ[ée]\s+)?(?:[àa]|au|aux|sur|dans|vers)\s+)(.+)',
    ]
    secteur = ""
    adresse = ""
    for m_regex in motifs_sep:
        match = re.search(m_regex, t, re.IGNORECASE)
        if match:
            part1 = match.group(1).strip()
            part2 = match.group(2).strip()
            # Nettoyage des tournures introductives
            part1 = re.sub(r'^(?:je fais|on fait|nous faisons|je vends|vente de|mon activit[ée] (?:c[\'’]est|est)|activit[ée]\s*:?)\s*', '', part1, flags=re.IGNORECASE).strip()
            part2 = re.sub(r'^(?:je suis [àa]|situ[ée] [àa]|notre boutique est [àa]|magasin [àa]|au|aux|[àa])\s*', '', part2, flags=re.IGNORECASE).strip()
            if part1 and part2:
                secteur = part1.title()
                adresse = part2.title()
                break

    if not secteur:
        secteur = t.title()
    if not adresse:
        adresse = "Dakar, Sénégal"
    elif not any(v in adresse.lower() for v in ["dakar", "thiès", "thies", "mbour", "saint-louis", "touba"]):
        adresse = f"{adresse}, Dakar"

    return (secteur, adresse)


