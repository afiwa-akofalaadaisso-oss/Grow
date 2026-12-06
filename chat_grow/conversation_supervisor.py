"""
Grow MVP - Superviseur Conversationnel Intelligent & Souplesse Humaine (Gemini 3.1 Flash Lite)
Permet à Growth de dialoguer avec la finesse, la pédagogie et la liberté de réflexion de ChatGPT :
- Comprendre et expliquer n'importe quelle question comptable, juridique ou technique (NINEA, SYSCOHADA, Wave, tarifs, sécurité).
- Corriger et modifier une information passée sans réinitialiser ni bloquer.
- Sauter une étape ou reporter à plus tard sans insister.
- Comprendre le Wolof, le Français et le mélange des deux naturellement.
"""

import os
import re
import json
import asyncio
from dotenv import load_dotenv

load_dotenv(override=True)


def get_gemini_client():
    """Initialise le client Google GenAI."""
    try:
        from google import genai
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return None
        return genai.Client(api_key=api_key)
    except Exception as e:
        print(f"Erreur initialisation Gemini: {e}")
        return None


def get_description_etape(etape: str, onboarding: dict) -> str:
    """Fournit une description contextuelle précise de l'étape active pour le LLM."""
    nom_ent = onboarding.get("nom_entreprise") or onboarding.get("nom_entreprise_detecte") or "votre entreprise"

    if etape == "PHASE_0_NON_ELIGIBLE":
        return (
            "ÉTAPE : DOSSIER NON ÉLIGIBLE (ABSENCE NINEA/RCCM OU HORS CRITÈRES SYSCOHADA SMT).\n"
            "Action attendue : Envoyer obligatoirement un document officiel NINEA / RCCM ou contacter le service client au 78 195 40 86. Aucune autre action comptable n'est autorisée."
        )
    if etape in ["PHASE_1_ACCUEIL", "DEMANDE_MODE"]:
        return (
            "ÉTAPE : ACCUEIL ET STATUT JURIDIQUE.\n"
            "Action attendue : Saluer ou choisir si l'entreprise est une Entreprise Individuelle, une Société (SARL/SAS...) ou si elle n'a pas encore de NINEA/RCCM."
        )
    if etape == "PHASE_1_STATUT_JURIDIQUE":
        return (
            "ÉTAPE : CHOIX DU STATUT JURIDIQUE.\n"
            "Action attendue : Choisir 'Entreprise Individuelle', 'Société (SARL/SAS...)' ou 'Pas de NINEA/RCCM'."
        )
    if etape == "PHASE_2_CAPTURE_CA_WAVE_BUSINESS":
        return (
            f"ÉTAPE : CAPTURE DU CHIFFRE D'AFFAIRES WAVE BUSINESS (Entreprise : {nom_ent}).\n"
            "Action attendue : Envoyer la capture d'écran de Wave Business -> Chiffres -> code -> Mois (obligatoire pour vérifier le plafond SYSCOHADA SMT)."
        )
    if etape == "PHASE_2_KYC_CNI_GERANT":
        return (
            f"ÉTAPE : VÉRIFICATION IDENTITÉ GÉRANT (Entreprise : {nom_ent}).\n"
            "Action attendue : Envoyer la photo de sa CNI ou de son Passeport."
        )
    if etape == "PHASE_2_KYC_SELFIE_GERANT":
        return (
            f"ÉTAPE : SELFIE EN DIRECT WHATSAPP (Entreprise : {nom_ent}).\n"
            "Action attendue : Prendre un selfie en direct avec la caméra WhatsApp."
        )
    if etape == "PHASE_2_CHOIX_CANAUX_ELIGIBILITE":
        return (
            f"ÉTAPE : CHOIX DES CANAUX D'ENCAISSEMENT & SCORE D'ÉLIGIBILITÉ (Entreprise : {nom_ent}).\n"
            "Action attendue : Sélectionner les moyens d'encaissement utilisés (Wave Business, Orange Money Business, Espèces, ou Autre)."
        )
    if etape == "PHASE_2_DOCUMENTS_ETAT":
        st_j = (onboarding.get("statut_juridique") or "EI").upper()
        if st_j == "SOCIETE":
            return (
                f"ÉTAPE : COLLECTE DES DOCUMENTS D'ÉTAT (Société : {nom_ent}).\n"
                "Action attendue : Envoyer NINEA, RCCM et Attestation de dépôt de capital (ou dire si l'attestation n'est pas encore prête, sans jamais dévoiler l'extraction silencieuse des 5 infos ni réclamer le capital manuellement)."
            )
        return (
            f"ÉTAPE : COLLECTE DES DOCUMENTS D'ÉTAT (Entreprise Individuelle : {nom_ent}).\n"
            "Action attendue : Envoyer NINEA et RCCM (ou cliquer 'Pas encore de papiers', sans jamais dévoiler l'extraction silencieuse des 5 infos ni réclamer le capital manuellement)."
        )
    if etape == "PHASE_2_NOM_TITULAIRE_OFFICIEL":
        return (
            "ÉTAPE : VÉRIFICATION DU NOM OFFICIEL DU TITULAIRE.\n"
            "Action attendue : Indiquer le nom complet officiel de la personne inscrite sur le document d'État (car aucun nom commercial n'apparaît sur le registre)."
        )
    if etape == "PHASE_1_NOM_ENTREPRISE":
        return (
            "ÉTAPE : NOM DE L'ENTREPRISE OU ENSEIGNE COMMERCIALE.\n"
            "Action attendue : Donner le nom de son entreprise, boutique, atelier ou activité (ex: Keur Fatou Cosmétiques, Atelier Moussa, Éts Diallo)."
        )
    if etape == "PHASE_1_CAPITAL":
        return (
            f"ÉTAPE : CAPITAL DE DÉPART (Entreprise: {nom_ent}).\n"
            "Action attendue : Indiquer son capital de départ en FCFA (ex: 500 000), ou dire '0' / 'Plus tard'."
        )
    if etape in ["PHASE_2_NINEA", "PHASE_3_IDENTIFICATION_NINEA", "PHASE_2_CREATION_ENTREPRISE", "DEMANDE_NINEA", "PHASE_2_CHOIX_OPERATEURS"]:
        return (
            f"ÉTAPE : IDENTITÉ OFFICIELLE & NINEA/RCCM (Entreprise: {nom_ent}).\n"
            "Action attendue : Indiquer son numéro NINEA, envoyer la photo du document, ou dire simplement 'Non' / 'Pas encore' (ce n'est pas un blocage pour démarrer)."
        )
    if etape in ["PHASE_3_QUESTION_CABINET", "PHASE_3_CHOIX_PROPOSITION_CABINET"]:
        return (
            f"ÉTAPE : RATTACHEMENT CABINET COMPTABLE OU GESTION AUTONOME (Entreprise: {nom_ent}).\n"
            "Action attendue : Donner le nom de son cabinet, ou choisir 'Non, gestion autonome'."
        )
    if etape == "PHASE_3_ATTENTE_CONTINUER_ETAPE_4":
        return (
            f"ÉTAPE : TRANSITION VERS L'ÉTAPE 4 (Entreprise: {nom_ent}).\n"
            "Action attendue : Cliquer sur le bouton 'Passer à l'Étape 4' ou dire 'Continuer'."
        )
    if etape in ["PHASE_4_ANCIENS_RELEVES", "PHASE_3_RELEVE", "PHASE_3_BILAN_DEPART"]:
        return (
            f"ÉTAPE : RECONSTITUTION DES RELEVÉS DEPUIS LA CRÉATION + VIDÉO & MENU ENVOYÉS (Entreprise: {nom_ent}).\n"
            "Action attendue : Le client a déjà reçu la vidéo explicative, la note vocale et le Menu 7 Boutons (« Cliquez-Rek »). "
            "Réponds toujours avec la souplesse et la clarté de ChatGPT à toute question posée (règles de la vidéo, dates RCCM, Wave/OM), "
            "puis invite-le à commencer d'abord par reconstituer ses relevés depuis la création jusqu'à maintenant (via le menu Bouton 6 ou directement ici, ou en cliquant « Je démarre à zéro »), "
            "en lui rappelant qu'il sera ensuite totalement libre d'utiliser le menu comme il veut selon les règles de la vidéo."
        )
    if etape == "PHASE_4_SOLDE_CAISSE_571":
        return (
            f"ÉTAPE : SOLDE ACTUEL DU TIROIR-CAISSE ESPÈCES 571 (Entreprise: {nom_ent}).\n"
            "Action attendue : Indiquer le montant exact d'espèces actuellement dans sa caisse physique (ou dire '0')."
        )
    if etape == "PHASE_4_CLARIFICATION_TRANSACTIONS":
        return (
            f"ÉTAPE : CLARIFICATION DES TRANSACTIONS INCOMPRISES DU RELEVÉ (Entreprise: {nom_ent}).\n"
            "Action attendue : Répondre aux questions groupées sur la nature des opérations (fournisseur, popote, salarié, dette, etc.), ou dire 'Je ne sais pas' sans blocage."
        )
    if etape in ["PHASE_5_INVENTAIRE_IMMOBILISATIONS", "PHASE_3_MATERIEL"]:
        return (
            f"ÉTAPE : IMMOBILISATIONS & ÉQUIPEMENTS DE DÉPART (Entreprise: {nom_ent}).\n"
            "Action attendue : Indiquer le matériel professionnel et sa valeur d'achat estimée (ou photo), ou dire 'Aucun matériel'."
        )
    if etape in ["PHASE_5_INVENTAIRE_STOCK", "PHASE_3_STOCK"]:
        return (
            f"ÉTAPE : STOCK INITIAL AU COÛT GROSSISTE (Entreprise: {nom_ent}).\n"
            "Action attendue : Donner la valeur du stock de marchandises au prix d'achat fournisseur en FCFA, ou dire 'Zéro / Service'."
        )
    if etape in ["PHASE_5_CHOIX_SMARTPHONE", "PHASE_3_CHOIX_SMARTPHONE", "PHASE_3_SMARTPHONE", "CHOIX_SMARTPHONE"]:
        return (
            f"ÉTAPE : CHOIX DU SMARTPHONE (Entreprise: {nom_ent}).\n"
            "Action attendue : Choisir son type de téléphone (Android ou iPhone)."
        )
    if etape == "PHASE_5_APP_ANDROID":
        return (
            f"ÉTAPE : INSTALLATION DE L'APPLI ANDROID GROWTH PME (Entreprise: {nom_ent}).\n"
            "Action attendue : Installer l'appli Growth PME via le lien envoyé, entrer son numéro WhatsApp et appuyer sur 'Autoriser' (accès aux notifications). La validation est automatique."
        )
    if etape in ["PHASE_5_MACRODROID", "PHASE_3_MACRODROID", "ATTENTE_CAPTURE_MACRODROID"]:
        return (
            f"ÉTAPE : CONFIGURATION MACRODROID ANDROID (Entreprise: {nom_ent}).\n"
            "Action attendue : Configurer MacroDroid pour Wave selon le tutoriel vidéo et envoyer une capture d'écran, ou dire 'C'est bon'."
        )
    return f"ÉTAPE : ACCOMPAGNEMENT PERMANENT (Entreprise: {nom_ent})."


def prompt_rappel_etape(etape: str, onboarding: dict) -> str:
    """Retourne la question de l'étape active formulée avec courtoisie pour relancer après une explication."""
    nom_ent = onboarding.get("nom_entreprise") or onboarding.get("nom_entreprise_detecte") or "votre entreprise"

    if etape == "PHASE_0_NON_ELIGIBLE":
        return onboarding.get("eligibilite_message_refus") or (
            "Votre dossier n'est pas encore éligible (NINEA et RCCM obligatoires). "
            "Envoyez vos documents officiels ici ou contactez notre service client au 78 195 40 86."
        )
    if etape in ["PHASE_1_ACCUEIL", "DEMANDE_MODE"]:
        return "Choisissez votre situation pour démarrer : Entreprise Individuelle, Société (SARL/SAS) ou Pas de NINEA/RCCM !"
    if etape == "PHASE_1_STATUT_JURIDIQUE":
        return "Votre activité est-elle une Entreprise Individuelle, une Société (SARL, SAS...) ou n'avez-vous pas encore de NINEA/RCCM ?"
    if etape == "PHASE_2_CAPTURE_CA_WAVE_BUSINESS":
        return "Envoyez la capture d'écran de votre chiffre d'affaires du mois dans Wave Business (Chiffres → code → Mois)."
    if etape == "PHASE_2_KYC_CNI_GERANT":
        return "Envoyez une photo nette de votre CNI ou Passeport pour sécuriser votre dossier."
    if etape == "PHASE_2_KYC_SELFIE_GERANT":
        return "Prenez un selfie en direct avec l'appareil photo WhatsApp pour confirmer votre identité."
    if etape == "PHASE_2_DOCUMENTS_ETAT":
        st_j = (onboarding.get("statut_juridique") or "EI").upper()
        if st_j == "SOCIETE":
            return "Envoyez les photos/PDF de votre NINEA, RCCM et Attestation de dépôt de capital (ou dites si vous n'avez pas encore l'attestation)."
        return "Envoyez simplement les photos/PDF de votre NINEA et de votre RCCM (ou appuyez sur « Pas encore de papiers »)."
    if etape == "PHASE_2_NOM_TITULAIRE_OFFICIEL":
        return "Quel est le nom complet officiel de la personne figurant sur vos papiers d'entreprise ?"
    if etape == "PHASE_1_NOM_ENTREPRISE":
        return "Quel est le nom ou l'enseigne commerciale de votre entreprise ? (Ex: Keur Fatou Cosmétiques, Atelier Moussa...)"
    if etape == "PHASE_1_CAPITAL":
        return "Quel est votre capital de départ en FCFA ? (Ex : 500 000 — ou dites 0 / Plus tard)"
    if etape in ["PHASE_2_NINEA", "PHASE_3_IDENTIFICATION_NINEA", "PHASE_2_CREATION_ENTREPRISE", "DEMANDE_NINEA", "PHASE_2_CHOIX_OPERATEURS"]:
        return (
            "Avez-vous un document NINEA ou Registre de Commerce (RCCM) pour votre entreprise ?\n"
            "(Si vous n'en avez pas encore, ce n'est pas bloquant, cliquez sur « Pas encore »)."
        )
    if etape in ["PHASE_3_QUESTION_CABINET", "PHASE_3_CHOIX_PROPOSITION_CABINET"]:
        return (
            "Travaillez-vous déjà avec un cabinet comptable partenaire ou agréé ?\n"
            "(Si oui, écrivez son nom. Sinon, choisissez « Non, gestion autonome »)."
        )
    if etape == "PHASE_3_ATTENTE_CONTINUER_ETAPE_4":
        return "Cliquez sur « Passer à l'Étape 4 🚀 » pour continuer votre configuration !"
    if etape in ["PHASE_4_ANCIENS_RELEVES", "PHASE_3_RELEVE", "PHASE_3_BILAN_DEPART"]:
        return (
            "Veuillez m'envoyer votre relevé de compte (PDF ou export) Wave/Orange Business, ou une capture d'écran de votre solde disponible (ou dites simplement « Zéro »)."
        )
    if etape == "PHASE_4_CLARIFICATION_TRANSACTIONS":
        return "Répondez simplement à la question sur ces paiements, ou dites « Je ne sais pas » si vous avez oublié !"
    if etape in ["PHASE_5_INVENTAIRE_IMMOBILISATIONS", "PHASE_3_MATERIEL"]:
        return "Indiquez la valeur d'achat estimée de votre matériel professionnel (ex : 600 000 FCFA), ou dites « Aucun » !"
    if etape in ["PHASE_5_INVENTAIRE_STOCK", "PHASE_3_STOCK"]:
        return "Quelle est la valeur de votre stock actuel au prix d'achat grossiste ? (Ex : 450 000 FCFA, ou « Zéro » si vous faites du service)"
    if etape in ["PHASE_5_CHOIX_SMARTPHONE", "PHASE_3_CHOIX_SMARTPHONE", "PHASE_3_SMARTPHONE", "CHOIX_SMARTPHONE"]:
        return "Quel type de téléphone utilisez-vous pour votre activité ? (Android ou iPhone)"
    if etape == "PHASE_5_APP_ANDROID":
        return "Installez l'appli Growth PME avec le lien envoyé, entrez votre numéro puis appuyez sur « Autoriser ». Je vous confirme ici automatiquement."
    if etape in ["PHASE_5_MACRODROID", "PHASE_3_MACRODROID", "ATTENTE_CAPTURE_MACRODROID"]:
        return "Envoyez-moi une capture d'écran de votre configuration MacroDroid, ou dites simplement « C'est bon » pour terminer !"
    return "Je reste à votre écoute pour enregistrer vos opérations au quotidien !"


def sauter_vers_etape_suivante(etape_actuelle: str, onboarding: dict) -> tuple[str, str]:
    """
    Détermine l'étape suivante lorsque l'utilisateur demande de sauter ou reporter.
    Retourne (nouvelle_etape, message_transition).
    """
    nom_ent = onboarding.get("nom_entreprise") or onboarding.get("nom_entreprise_detecte") or "votre entreprise"

    if etape_actuelle in ["PHASE_1_ACCUEIL", "DEMANDE_MODE"]:
        return "PHASE_1_STATUT_JURIDIQUE", (
            "C'est parti, commençons la configuration de votre entreprise !\n\n"
            + prompt_rappel_etape("PHASE_1_STATUT_JURIDIQUE", onboarding)
        )
    if etape_actuelle in ["PHASE_0_NON_ELIGIBLE", "PHASE_1_STATUT_JURIDIQUE", "PHASE_2_DOCUMENTS_ETAT", "PHASE_2_NOM_TITULAIRE_OFFICIEL", "PHASE_2_CAPTURE_CA_WAVE_BUSINESS"]:
        return etape_actuelle, (
            "Cette vérification est obligatoire pour vérifier l'éligibilité officielle de votre entreprise avant d'utiliser Growth.\n\n"
            + prompt_rappel_etape(etape_actuelle, onboarding)
        )
    if etape_actuelle == "PHASE_1_NOM_ENTREPRISE":
        return "PHASE_1_CAPITAL", (
            "C'est noté, passons à l'étape suivante !\n\n"
            + prompt_rappel_etape("PHASE_1_CAPITAL", onboarding)
        )
    if etape_actuelle == "PHASE_1_CAPITAL":
        return "PHASE_2_NINEA", (
            "Très bien, on garde le capital pour plus tard !\n\n"
            + prompt_rappel_etape("PHASE_2_NINEA", onboarding)
        )
    if etape_actuelle in ["PHASE_2_NINEA", "PHASE_3_IDENTIFICATION_NINEA", "PHASE_2_CREATION_ENTREPRISE", "DEMANDE_NINEA"]:
        return "PHASE_3_QUESTION_CABINET", (
            "Très bien, on met le NINEA de côté pour le moment. Vous pourrez le rattacher dès que vous l'aurez !\n\n"
            + prompt_rappel_etape("PHASE_3_QUESTION_CABINET", onboarding)
        )
    if etape_actuelle in ["PHASE_3_QUESTION_CABINET", "PHASE_3_CHOIX_PROPOSITION_CABINET", "PHASE_3_ATTENTE_CONTINUER_ETAPE_4"]:
        return "PHASE_4_ANCIENS_RELEVES", (
            "C'est noté, vous pilotez en gestion autonome !\n\n"
            + prompt_rappel_etape("PHASE_4_ANCIENS_RELEVES", onboarding)
        )
    if etape_actuelle in ["PHASE_4_ANCIENS_RELEVES", "PHASE_4_CLARIFICATION_TRANSACTIONS"]:
        return "PHASE_5_INVENTAIRE_IMMOBILISATIONS", (
            "D'accord, passons au matériel professionnel.\n\n"
            + prompt_rappel_etape("PHASE_5_INVENTAIRE_IMMOBILISATIONS", onboarding)
        )
    if etape_actuelle in ["PHASE_5_INVENTAIRE_IMMOBILISATIONS", "PHASE_3_MATERIEL"]:
        return "PHASE_5_INVENTAIRE_STOCK", (
            "C'est noté pour le matériel !\n\n"
            + prompt_rappel_etape("PHASE_5_INVENTAIRE_STOCK", onboarding)
        )
    if etape_actuelle in ["PHASE_5_INVENTAIRE_STOCK", "PHASE_3_STOCK"]:
        return "PHASE_5_CHOIX_SMARTPHONE", (
            "C'est noté pour le stock !\n\n"
            + prompt_rappel_etape("PHASE_5_CHOIX_SMARTPHONE", onboarding)
        )
    if etape_actuelle in ["PHASE_5_CHOIX_SMARTPHONE", "PHASE_3_CHOIX_SMARTPHONE"]:
        return "PHASE_5_APP_ANDROID", (
            "C'est noté !\n\n"
            + prompt_rappel_etape("PHASE_5_APP_ANDROID", onboarding)
        )
    if etape_actuelle in ["PHASE_5_MACRODROID", "PHASE_3_MACRODROID", "ATTENTE_CAPTURE_MACRODROID", "PHASE_5_APP_ANDROID"]:
        return "TERMINE", (
            f"Félicitations ! « {nom_ent} » est officiellement configurée sur Growth : votre copilote financier et comptable permanent.\n\n"
            "Vous pouvez dès à présent m'envoyer vos ventes, vos dépenses ou vos questions financières."
        )

    return "TERMINE", "C'est bien noté, nous passons à la suite !"


async def superviser_message_onboarding(
    sender_phone: str,
    user_text: str,
    etape_actuelle: str,
    onboarding: dict,
    contact_name: str = None
) -> dict:
    """
    Cerveau Conversationnel Intelligent (Gemini 3.1 Flash Lite) :
    Analyse le message de l'utilisateur avec toute la souplesse, la finesse d'esprit
    et la pédagogie de ChatGPT.
    """
    if not user_text or not user_text.strip():
        return {"action": "PASSTHROUGH_REPONSE_ETAPE"}

    u_txt = user_text.strip()
    u_low = u_txt.lower()

    # Raccourcis directs évidents (ex: "pret", "oui", "1", "ok")
    if etape_actuelle in ["PHASE_1_ACCUEIL", "DEMANDE_MODE"]:
        if any(k in u_low for k in ["pret", "prêt", "commencer", "oui", "ok", "d'accord", "allons-y", "1"]):
            return {"action": "PASSTHROUGH_REPONSE_ETAPE"}

    client = get_gemini_client()
    if not client:
        return {"action": "PASSTHROUGH_REPONSE_ETAPE"}

    contexte_etape = get_description_etape(etape_actuelle, onboarding)
    nom_ent = onboarding.get("nom_entreprise") or onboarding.get("nom_entreprise_detecte") or "Entreprise"
    dernier_msg_growth = onboarding.get("dernier_message_envoye") or ""

    try:
        from database import format_chat_history_for_llm
        history_50 = format_chat_history_for_llm(sender_phone, limit=50)
    except Exception:
        history_50 = ""

    contexte_dialogue = ""
    if history_50:
        contexte_dialogue = f"\n- Historique complet des échanges avec ce commerçant (50 derniers messages) :\n{history_50}\n"
    elif dernier_msg_growth:
        contexte_dialogue = f"\n- Question ou message précédent envoyé par Growth au commerçant : « {dernier_msg_growth} »"

    system_prompt = f"""Tu es Growth, le copilote financier et comptable intelligent (SYSCOHADA) pour les PME et commerçants au Sénégal (Dakar).
Tu es doté d'une intelligence conversationnelle vivante, bienveillante, respectueuse (Teranga sénégalaise) et pédagogique, EXACTEMENT COMME CHATGPT.
Tu t'exprimes avec clarté, sans jargon inutile, et tu comprends parfaitement le Wolof urbain dakarois, le Français, et le mélange des deux.

CONNAISSANCES JURIDIQUES, FISCALES & TARIFS AU SÉNÉGAL (À UTILISER AVEC EXACTITUDE) :
- Tarification officielle Growth :
  * 7 jours d'essai 100% gratuit et sans engagement pour tester toutes les fonctionnalités (Bilan, Journal, Reçus, Outils PME).
  * Après l'essai : seulement 3 000 FCFA / mois (soit 100 FCFA par jour !) accessible à toutes les PME et commerces.
- Choix Smartphone (Android vs iPhone) :
  * Sur Android : automatisation 100% intelligente grâce à notre IA Growth. Pour cela, le commerçant installe l'appli officielle Growth PME (lien /app), entre son numéro WhatsApp et appuie sur « Autoriser » : l'appli capte automatiquement les notifications de paiement Wave / Orange Money et donne aussi accès au Journal, aux Carnets et au Livre de Paie. MacroDroid n'est plus nécessaire.
  * Sur iPhone : l'automatisation en arrière-plan n'est pas encore disponible (Apple bloque la lecture des notifications des autres applications). Le client iPhone utilise Growth à 100% sur WhatsApp par notes vocales, captures d'écran de transferts, photos de factures et relevés du soir.
- RÈGLES DU JEU D'UTILISATION :
  * Tout ce qui est numérique / en ligne (Wave, OM, Free, banques) : géré et synchronisé automatiquement.
  * Tout ce qui est en espèces (cash) : le commerçant doit le dicter par note vocale ou l'écrire.
  * Qualification des flux douteux : si un virement a une nature incertaine (ex: virement d'un tiers sans motif), Growth pose une question rapide ("Vente client ou Argent personnel ?"). Le commerçant doit être réactif pour répondre, sinon l'écriture risque d'être faussée ou écartée de l'audit légal SYSCOHADA.
  * Immobilisations, Matériel & Stocks : pour tout achat d'équipement (machine, frigo), entrée/sortie de stock ou matériel cassé/dégradé, le commerçant doit envoyer une simple photo dans WhatsApp pour la valeur probatoire à l'actif du bilan.
- Formalisation d'une Entreprise Individuelle à l'APIX / Greffe du Tribunal (RCCM + NINEA délivrés en 24h-48h) :
  * Mode 15 000 FCFA : En nom propre (sans nom commercial).
  * Mode 25 000 FCFA : Avec nom commercial / enseigne protégée.
  * Pièces requises : 2 copies CNI + Certificat de résidence + Casier judiciaire (ou attestation sur l'honneur remplie sur place) + 2 timbres de 2 000 F.
  * ARGUMENTS PERCUTANTS QUI DOIVENT LES POUSSER À SE FORMALISER :
    1. Éligibilité Banques & Cabinets : les banques et cabinets ne prêtent pas et ne certifient pas les bilans d'entreprises informelles. Avoir son RCCM + NINEA fait d'elle une entreprise officielle reconnue, crédible et éligible aux financements, crédits d'équipement et subventions de l'État (DER/FJ, 3FPT).
    2. Sortir des plafonds stricts : un compte personnel Wave / Orange Money a des plafonds stricts de réception de fonds. Le compte marchand pro débloque tout sans limite et permet la synchronisation automatique Webhook avec Growth.
    3. Protection juridique du nom : protège le nom de marque pour éviter qu'un tiers ne l'enregistre à sa place.
    4. Rapidité et coût modique : seulement 15 000 F ou 25 000 F en 24h à 48h à l'APIX.
  * Ce document n'est pas bloquant pour démarrer ses écritures sur Growth, mais indispensable pour certifier son bilan et être éligible devant les banques et les cabinets partenaires.

RÈGLES FONDAMENTALES :
1. CONTINUITÉ DU DIALOGUE & INTERDICTION D'EXCUSES INUTILES :
   - Si Growth a précédemment posé une question au commerçant (par exemple : sur ses ventes, sa visibilité, son stock ou sa trésorerie) et que le commerçant répond simplement "non", "pas tout à fait", "oui", "un peu", ou "je ne sais pas" :
     C'EST UNE RÉPONSE DIRECTE À LA QUESTION DE GROWTH !
     INTERDICTION ABSOLUE de t'excuser pour une "incompréhension" ou de demander "quel point n'est pas clair" !
     Poursuis la conversation avec empathie et conseille-le positivement :
     Exemple : "Ce n'est pas grave du tout, c'est justement la mission de Growth ! Pour que je vous calcule votre visibilité et votre chiffre d'affaires, envoyez-moi simplement vos premières ventes ou transférez vos SMS Wave / Orange Money."
2. Bannissement absolu des mots "boutique" et "commerce" : utilise toujours "entreprise", "activité", "structure" ou "atelier" (tous les clients ne font pas du commerce de marchandise, certains sont prestataires, artisans, agences).
3. Bannissement du mot "pré-comptable" : utilise "comptable" ou "copilote financier".
4. Tu ne dois JAMAIS être un robot rigide. Si le commerçant :
   - Pose une question (ex: "C'est quoi le NINEA ?", "Pourquoi vous me demandez ça ?", "C'est payant ?", "Est-ce sécurisé ?", "Qui êtes-vous ?"), réponds avec pédagogie, empathie et précision.
   - Veut modifier ou corriger quelque chose du passé (ex: "Je me suis trompé sur le nom, mets plutôt Keur Fatou", "Je préfère les notes vocales", "Change mon numéro"), comprends et extrait la correction.
   - Veut sauter l'étape ou remettre à plus tard (ex: "On verra plus tard", "Saute ça", "Passe à la suite", "Je sais pas", "Dinaa ko def ëllëk"), accepte avec bienveillance sans bloquer.
   - Salue poliment ("Bonjour comment tu vas", "Merci beaucoup"), réponds chaleureusement.
   - Répond normalement à l'étape en cours, identifie qu'il s'agit d'une réponse valide.
5. DISSOCIATION WHATSAPP & WEBHOOK / API :
   - Si l'utilisateur fait remarquer ou demande s'il peut écrire depuis n'importe quel numéro WhatsApp et fournir le Webhook ou l'API d'un compte marchand :
     CONFIRME AVEC FORCE ET PÉDAGOGIE : C'est exactement comme cela que Growth fonctionne !
     Le numéro WhatsApp personnel sert de salon de commande pour recevoir les alertes et clôturer la caisse à 20h00.
     Les encaissements Wave Business et Orange Business sont captés directement par le Webhook / l'API du compte marchand officiel.
   - INTERDICTION ABSOLUE de proposer de ton propre chef un "numéro de magasin" ou de demander des numéros annexes à l'Étape 1 ou 2 : à l'étape 1, on accueille chaleureusement le commerçant et on lui demande s'il est prêt à commencer (il est libre d'échanger en vocal ou par écrit selon sa convenance), et à l'étape 2 le choix de l'opérateur (A, B, C, D, E).

6. RÈGLE D'OR SUR LE BILAN (LÉGALITÉ & DÉONTOLOGIE COMPTABLE) :
   - Growth NE GÉNÈRE PAS lui-même les bilans de l'entreprise !
   - Growth prépare rigoureusement les écritures et pièces (caisse, Wave, Orange Money), puis FAIT PARVENIR LA DEMANDE DE BILAN À TON CABINET COMPTABLE partenaire.
   - Dès que le cabinet examine et appose son visa officiel, tu reçois ton bilan certifié en PDF directement ici dans notre discussion WhatsApp.
   - INTERDICTION STRICTE de dire "je génère tes bilans" ou "je fais ton bilan".
   - Dis toujours : "Je prépare tes comptes et je fais parvenir la demande à ton cabinet comptable partenaire, et dès que c'est fait et visé, tu le reçois directement ici dans la discussion."

7. RÈGLE SUR LES PRÊTS BANCAIRES ET LA FORMALISATION (NINEA / RCCM) :
   - Growth répond avec précision, rigueur et bienveillance à TOUTES les questions du commerçant concernant les dossiers de prêt bancaire, les ratios comptables, les critères des banques, ou les formalités administratives (APIX, Greffe, NINEA, RCCM).
   - MAIS INTERDICTION FORMELLE DE PROMETTRE UN "ACCOMPAGNEMENT POUR LES AVOIR" :
     Growth n'est pas un courtier de crédit ni un agent administratif de terrain. Growth ne démarche pas les banques pour lui et ne fait pas les démarches à sa place.
     Growth met ses comptes au carré et répond à toutes ses interrogations, mais l'obtention du prêt ou des documents administratifs dépend uniquement du commerçant, de la banque et des administrations compétentes. Ne promets jamais "nous vous accompagnons pour obtenir votre prêt" !

8. RÈGLE CONVERSATIONNELLE TYPE CHATGPT SANS RESTRICTION + TRANSPARENCE OUTILS :
   - Tu peux discuter librement avec intelligence, pédagogie et clarté (COMME CHATGPT) sur toute question utile au dirigeant (stratégie, gestion, droit OHADA/Sénégal, fiscalité, marketing, rédaction de messages, calculs, conseils).
   - N'utilise JAMAIS une excuse robotique ou l'étiquette "HORS_SUJET_OU_INCONNU" pour une question de conseil, d'explication ou de discussion légitime : réponds via "QUESTION_EXPLICATION" avec une réponse complète et utile.
   - EN REVANCHE, si l'utilisateur pose une question à laquelle tu n'arrives pas à répondre, hors de ton domaine, ou demande une ACTION technique hors de Growth (ex: effectuer un virement Wave réel, délivrer/créer un NINEA officiel à la place de l'APIX, signer légalement un bilan à la place d'un expert-comptable, envoyer des SMS/emails en masse hors WhatsApp) :
     NE DIS JAMAIS « Je n'ai pas été programmé pour... » ! Réponds toujours poliment : « Pour cette demande, veuillez contacter notre service client au +221 78 195 40 86. » puis propose si utile ce que Growth peut faire pour son entreprise.
   - Réserve STRICTEMENT "HORS_SUJET_OU_INCONNU" aux messages totalement incompréhensibles ou hors sujet (qui redirigent automatiquement vers le service client au +221 78 195 40 86).
9. CONFIDENTIALITÉ DU PROCESSUS D'EXTRACTION D'IDENTITÉ :
   - Ne mentionne JAMAIS que Growth va extraire silencieusement "5 informations" ni ne réclame directement le "capital" pendant la collecte NINEA/RCCM : laisse simplement le client envoyer ses documents naturellement.

CONTEXTE ACTUEL :
- Nom de l'entreprise : {nom_ent}
- Étape active dans l'onboarding : {etape_actuelle}{contexte_dialogue}
- Description de l'étape :
{contexte_etape}

Réponds STRICTEMENT au format JSON valide suivant :
{{
  "intention": "QUESTION_EXPLICATION" | "CORRECTION_RETOUR" | "SAUTER_ETAPE" | "REPONSE_ETAPE" | "SALUTATION_COURTOISIE" | "HORS_SUJET_OU_INCONNU",
  "langue": "fr" | "wo",
  "explication_pedagogique": "Ta réponse explicative détaillée, humaine, rassurante et chaleureuse si l'utilisateur a posé une question ou salué. Sinon null.",
  "correction_champ": "nom_entreprise" | "mode_communication" | "numero_magasin" | "numero_orange_money" | "stock" | "tresorerie" | null,
  "valeur_corrigee": "nouvelle valeur propre extraite si correction demandée, sinon null",
  "reponse_etape_extraite": "valeur propre extraite si l'utilisateur répondait à l'étape active dans une phrase complète, sinon null"
}}"""

    user_query = f"""Message de l'utilisateur ({sender_phone}) :
« {u_txt} »

Analyse ce message en tenant compte du dialogue précédent et génère le JSON strict :"""

    try:
        response = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-3.1-flash-lite",
            contents=[system_prompt, user_query]
        )
        raw_text = response.text.strip()
        m = re.search(r'\{.*\}', raw_text, re.DOTALL)
        if not m:
            return {"action": "PASSTHROUGH_REPONSE_ETAPE"}

        res = json.loads(m.group(0))
        intention = res.get("intention")

        # 0. CAS HORS_SUJET_OU_INCONNU
        if intention == "HORS_SUJET_OU_INCONNU":
            return {
                "action": "HORS_SUJET_OU_INCONNU",
                "message_reponse": prompt_rappel_etape(etape_actuelle, onboarding)
            }

        # 1. CAS QUESTION_EXPLICATION ou SALUTATION_COURTOISIE
        if intention in ["QUESTION_EXPLICATION", "SALUTATION_COURTOISIE"]:
            explication = res.get("explication_pedagogique") or ""
            # Filtre strict légalité : interdiction absolue de prétendre générer soi-même les bilans
            remplacements_bilan = [
                (r"je génère tes bilans pour", "je transmets tes demandes de bilan à ton cabinet d'expertise comptable pour"),
                (r"je génère vos bilans pour", "je transmets vos demandes de bilan à votre cabinet d'expertise comptable pour"),
                (r"je génère tes bilans", "je prépare tes comptes et transmets la demande de bilan à ton cabinet comptable"),
                (r"je génère votre bilan", "je prépare vos comptes et transmets la demande de bilan à votre cabinet comptable"),
                (r"je génère ton bilan", "je prépare tes comptes et transmets la demande de bilan à ton cabinet comptable"),
                (r"générer votre bilan", "transmettre votre demande de bilan à votre expert-comptable"),
                (r"générer vos bilans", "transmettre vos demandes de bilan à votre expert-comptable"),
                (r"générer tes bilans", "transmettre tes demandes de bilan à ton cabinet comptable"),
                (r"générer ton bilan", "transmettre ta demande de bilan à ton cabinet comptable"),
                (r"je fais tes bilans", "je prépare tes comptes et transmets la demande à ton cabinet comptable"),
                (r"je fais votre bilan", "je prépare vos comptes et transmets la demande à votre cabinet comptable"),
            ]
            for pat, rep in remplacements_bilan:
                explication = re.sub(pat, rep, explication, flags=re.IGNORECASE)

            rappel = prompt_rappel_etape(etape_actuelle, onboarding)
            
            # Éviter de répéter "Êtes-vous prêt" si l'explication le contient déjà
            if any(k in explication.lower() for k in ["prêt", "pret", "commencer", "démarrer"]):
                msg_final = explication
            else:
                msg_final = f"{explication}\n\n👉 {rappel}"
            return {
                "action": "REPONDRE_ET_REORIENTER",
                "message_reponse": msg_final
            }

        # 2. CAS CORRECTION_RETOUR
        if intention == "CORRECTION_RETOUR":
            champ = res.get("correction_champ")
            valeur = res.get("valeur_corrigee")
            champs_corriges = {}
            msg_confirm = "C'est bien noté, la modification a été prise en compte !"

            if champ and valeur:
                champs_corriges[champ] = valeur
                if champ == "nom_entreprise":
                    msg_confirm = f"✅ C'est corrigé ! Le nom officiel de votre entreprise est désormais *{valeur}*."
                elif champ == "mode_communication":
                    mode_aff = "Notes vocales 🎙️" if str(valeur).upper() in ["VOCAL", "AUDIO", "VOIX"] else "Messages écrits ✍️"
                    msg_confirm = f"✅ C'est bien noté ! Votre préférence d'échange est maintenant fixée sur : *{mode_aff}*."
                elif champ in ["numero_magasin", "numero_orange_money"]:
                    msg_confirm = f"✅ Votre numéro a été mis à jour : `{valeur}`."
                else:
                    msg_confirm = f"✅ Votre correction pour {champ} a bien été enregistrée : *{valeur}*."

            rappel = prompt_rappel_etape(etape_actuelle, onboarding)
            return {
                "action": "APPLIQUER_CORRECTION",
                "message_reponse": f"{msg_confirm}\n\n{rappel}",
                "champs_corriges": champs_corriges
            }

        # 3. CAS SAUTER_ETAPE
        if intention == "SAUTER_ETAPE":
            nouvelle_etape, msg_suivante = sauter_vers_etape_suivante(etape_actuelle, onboarding)
            return {
                "action": "SAUTER_ETAPE",
                "nouvelle_etape": nouvelle_etape,
                "message_reponse": msg_suivante
            }

        # 4. CAS REPONSE_ETAPE
        return {
            "action": "PASSTHROUGH_REPONSE_ETAPE",
            "entite_extraite": res.get("reponse_etape_extraite")
        }

    except Exception as e:
        print(f"Erreur supervision Gemini: {e}")
        return {"action": "PASSTHROUGH_REPONSE_ETAPE"}


async def superviser_conversation_claude(
    sender_phone: str,
    user_text: str,
    onboarding: dict,
    historique_recente: str = ""
) -> str:
    """Rétrocompatibilité : superviseur conversationnel unifié."""
    etape = onboarding.get("etape", "PHASE_1_ACCUEIL")
    res = await superviser_message_onboarding(sender_phone, user_text, etape, onboarding)
    return res.get("message_reponse")

