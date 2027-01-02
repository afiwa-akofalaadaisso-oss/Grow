# -*- coding: utf-8 -*-
"""
Grow - Moteur d'Intelligence Métier & Mini-ChatGPT Spécialisé SYSCOHADA
100% Hors-Crédit API / Déterministe / Instantané / Spécialisé PME Sénégal.
"""

import re
from datetime import datetime
from typing import Optional, Dict, Any, Tuple
try:
    from chat_grow.database import filter_active_transactions
except ImportError:
    from database import filter_active_transactions


def generer_relance_justificatif_produit_ou_service(libelle: str = "", est_achat_ou_dette: bool = False, compte: str = "") -> str:
    """Retourne la relance justificative adaptée automatiquement entre Produit/Marchandise et Prestation de Service."""
    txt = f"{libelle or ''} {compte or ''}".lower()
    mots_service = (
        "706", "service", "prestation", "coiffure", "tresse", "couture", "tailleur",
        "réparation", "reparation", "livraison", "conseil", "formation", "mécanique", "mecanique",
        "design", "graphisme", "nettoyage", "ménage", "menage", "installation", "maintenance",
        "dépannage", "depannage", "plomberie", "électricité", "electricite", "transport", "taxi",
        "location", "consultation", "soin", "massage", "maquillage", "manucure", "pédicure",
        "chantier", "peinture", "menuiserie", "maçon", "macon", "site web", "photo", "vidéo",
        "application", "logiciel", "développement", "developpement", "mobile", "web",
        "informatique", "digital", "marketing", "communication", "audit", "logo", "création", "creation",
    )
    est_service = (str(compte or "").strip() == "706") or any(k in txt for k in mots_service)
    if est_service:
        return (
            "Si vous avez un reçu, une facture, un devis signé, une capture de la confirmation du client "
            "ou une photo du travail réalisé, envoyez-la ici pour la joindre à votre dossier. "
            "Si vous n'avez pas de reçu, je peux vous le créer à l'effigie de votre entreprise, c'est important pour justifier cette opération."
        )
    if est_achat_ou_dette:
        return (
            "Si vous avez un reçu, une facture fournisseur ou une photo de l'article acheté, "
            "envoyez-la ici pour la joindre à votre dossier."
        )
    return (
        "Si vous avez un reçu, une facture ou une photo du produit vendu, "
        "envoyez-la ici pour la joindre à votre dossier. "
        "Si vous n'avez pas de reçu, je peux vous le créer à l'effigie de votre entreprise, c'est important pour justifier cette opération."
    )


def _fmt_fcfa(v) -> str:
    """Formate un montant FCFA avec des points comme séparateurs de milliers (ex: 650.000)."""
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return str(v)



# ==============================================================================
# 1. BASE DE CONNAISSANCES COMPTABLE & JURIDIQUE EXPERTE (SYSCOHADA SMT)
# ==============================================================================

KNOWLEDGE_BASE = [
    {
        "keywords": [r"\bsyscohada\b", r"\bsmt\b", r"systeme comptable", r"norme comptable"],
        "titre": "Qu'est-ce que le SYSCOHADA SMT ?",
        "reponse": (
            "Le SYSCOHADA (Système Comptable OHADA) est le référentiel comptable officiel en vigueur au Sénégal et dans 17 pays d'Afrique de l'Ouest et Centrale.\n\n"
            "Grow applique le Système Minimal de Trésorerie (SMT), spécialement conçu pour les commerçants et PME :\n"
            "• Suivi rigoureux des recettes et dépenses en direct (Wave, Orange Money, Caisse, Banque)\n"
            "• Imputation aux comptes officiels (701 Ventes, 601 Achats, 605 Charges, 622 Loyer...)\n"
            "• Préparation automatique de votre Bilan et Compte de Résultat certifiables par nos agences partenaires ONECCA pour vos dossiers de crédit bancaire."
        )
    },
    {
        "keywords": [r"pourquoi.*justificatif", r"pourquoi.*recu", r"pourquoi.*preuve", r"sans justificatif", r"exiger.*recu"],
        "titre": "Pourquoi chaque dépense en cash exige une pièce justificative ?",
        "reponse": (
            "En comptabilité SYSCOHADA et selon le Code Général des Impôts du Sénégal (DGID), toute charge non justifiée par une pièce probante est rejetée et réintégrée au bénéfice imposable.\n\n"
            "Pourquoi c'est vous qui perdez sans justificatif ?\n"
            "1. Déductibilité fiscale : sans reçu ni facture, vous paierez des impôts sur de l'argent que vous avez pourtant dépensé !\n"
            "2. Crédit bancaire : les banques refusent de financer une entreprise dont les sorties de caisse ne sont pas étayées par des reçus ou des photos de stock.\n"
            "3. Règle Grow : une photo de votre reçu, facture ou marchandise suffit pour certifier la dépense instantanément."
        )
    },
    {
        "keywords": [r"\bninea\b", r"\brccm\b", r"registre de commerce", r"cofi", r"immatriculation"],
        "titre": "NINEA et Registre de Commerce (RCCM)",
        "reponse": (
            "Le NINEA (Numéro d'Identification Nationale des Entreprises et Associations) et le RCCM constituent la carte d'identité juridique de votre entreprise au Sénégal :\n\n"
            "• Le NINEA est délivré par la Direction Générale des Impôts et des Domaines (DGID) ou l'APIX.\n"
            "• Le RCCM est enregistré au Tribunal de Commerce.\n\n"
            "Sur Grow, l'attestation papier NINEA permet de certifier officiellement votre Raison sociale, votre Capital social, votre Forme juridique et votre Activité principale pour que vos bilans soient reconnus par l'État et les institutions financières."
        )
    },
    {
        "keywords": [r"rituel", r"00h", r"minuit", r"20h", r"cloture", r"clôture", r"fin de journee", r"fin de journée", r"bilan du soir"],
        "titre": "Le Bilan de Clôture Quotidien de Minuit (00h00)",
        "reponse": (
            "Chaque nuit à 00h00 (minuit pile), Growth dresse automatiquement le grand bilan consolidé de votre journée terminée :\n\n"
            "• Total des ventes encaissées (Wave, Orange Money, Caisse)\n"
            "• Total des dépenses certifiées avec justificatifs\n"
            "• Marge nette réelle de la journée\n"
            "• Solde exact restant dans chaque compte de trésorerie\n\n"
            "🌙 Pas besoin de répondre la nuit ! Vous pouvez vous reposer en paix et valider votre pointage le lendemain dès 06h00 à votre réveil par une simple note vocale."
        )
    },
    {
        "keywords": [r"agence.*partenaire", r"expert.*comptable", r"comptabilite", r"partenaires", r"certification"],
        "titre": "Conformité Comptable & Experts Référents",
        "reponse": (
            "Grow est une plateforme technologique conçue pour permettre aux PME et à leurs conseils comptables d'établir leurs états financiers conformément au Droit Comptable SYSCOHADA (Système Minimal de Trésorerie SMT).\n\n"
            "Grâce à la traçabilité de vos opérations sur WhatsApp et à l'archivage numérique de vos justificatifs (AUDCIF Art. 24), vos données sont saines, vérifiables et prêtes pour la révision par votre professionnel comptable et la constitution de dossiers de financement bancaire (BHS, CBAO, BOA, Ecobank, PAMECAS, ACEP)."
        )
    },
    {
        "keywords": [r"dette", r"creance", r"créance", r"impaye", r"impayé", r"relance", r"credit client"],
        "titre": "Gestion des Dettes Fournisseurs & Créances Clients",
        "reponse": (
            "Grow suit automatiquement vos impayés sans cahier papier :\n\n"
            "• Pour enregistrer un crédit client : écrivez « Moussa me doit 25 000 FCFA »\n"
            "• Pour enregistrer une dette fournisseur : écrivez « Je dois 50 000 FCFA à Ets Diop »\n"
            "• Pour enregistrer un remboursement : écrivez « Moussa m'a remboursé 10 000 FCFA »\n\n"
            "Grow met à jour le solde restant et génère des rappels de relance tous les 3 jours pour récupérer votre argent sans tension."
        )
    },
    {
        "keywords": [r"compte.*utilises", r"plan comptable", r"comptes.*syscohada", r"compte 701", r"compte 601"],
        "titre": "Comptes SYSCOHADA utilisés par Grow",
        "reponse": (
            "Grow affecte automatiquement chaque flux au bon compte du Système Minimal de Trésorerie :\n"
            "• Compte 701 : Ventes de marchandises et produits finis\n"
            "• Compte 601 : Achats de marchandises et matières premières (Stock)\n"
            "• Compte 605 : Carburant, transport, fournitures et électricité (Senelec/Eau)\n"
            "• Compte 622 : Loyer commercial et charges locatives\n"
            "• Compte 661 : Salaires et rémunérations du personnel\n"
            "• Compte 521 : Banques et Comptes Monnaie Électronique (Wave, Orange Money)\n"
            "• Compte 571 : Caisse espèces (Cash physique)\n"
            "• Compte 401 : Dettes Fournisseurs d'exploitation\n"
            "• Compte 411 : Créances Clients (Impayés)\n"
            "• Compte 104 : Prélèvements personnels de l'exploitant (Popote / Dépenses privées déduites du cash mais préservées des charges pro)\n"
            "• Compte 585 : Virements internes (Transfert neutre entre Wave, OM, Caisse et Banque)\n"
            "• Compte 654 : Pertes sur stocks et avaries (Dépréciation de stock et marchandises détruites/volées)\n"
            "• Compte 284/681 : Amortissements linéaires mensuels du matériel et des immobilisations"
        )
    },
    {
        "keywords": [r"popote", r"depense personnelle", r"dépense personnelle", r"retrait perso", r"compte 104"],
        "titre": "Gestion de la Popote & Prélèvements Personnels (Compte 104)",
        "reponse": (
            "En comptabilité SYSCOHADA (Article 104), les dépenses personnelles de l'entrepreneur (popote familiale, santé, scolarité, ordonnance) ne doivent JAMAIS être mélangées aux charges de l'entreprise.\n\n"
            "Comment Growth gère cela automatiquement ?\n"
            "1. Lorsque vous prenez de l'argent dans la caisse pour votre famille (ex: « 5 000 popote »), la caisse est débitée fidèlement pour refléter votre solde réel.\n"
            "2. En revanche, ce montant n'est PAS comptabilisé dans vos charges d'exploitation : votre résultat net et votre marge commerciale restent propres et crédibles pour les banques.\n"
            "3. Règle justificatif terrain : pour les médicaments / pharmacie / clinique et les courses au supermarché / supérette, la photo du ticket ou de l'ordonnance est OBLIGATOIRE (NON VALIDÉ + rappel toutes les 3h). Pour la popote au marché (vendeuse de tchiep sans reçu) et les sorties en famille, une simple déclaration suffit — aucun reçu obligatoire !"
        )
    },
    {
        "keywords": [r"virement interne", r"transfert interne", r"compte 585", r"wave vers caisse", r"retrait pour caisse"],
        "titre": "Virements Internes de Trésorerie (Compte 585)",
        "reponse": (
            "Le virement interne de trésorerie (Compte SYSCOHADA 585) correspond aux déplacements d'argent entre vos propres comptes :\n\n"
            "• Retrait Wave pour alimenter votre caisse espèces physique\n"
            "• Dépôt d'espèces sur votre compte Orange Money ou à la banque\n"
            "• Transfert de compte à compte\n\n"
            "Impact comptable : C'est une opération STRICTEMENT NEUTRE. Elle ne constitue ni une vente (pas d'impôt supplémentaire) ni une charge d'exploitation (pas de fausse dépense)."
        )
    },
    {
        "keywords": [r"perte.*stock", r"avarie", r"marchandise.*pourrie", r"yakhou", r"compte 654"],
        "titre": "Pertes sur Stocks & Marchandises Avariées (Compte 654)",
        "reponse": (
            "Lorsque des articles sont détériorés, périmés, cassés ou volés (yakhou na), il est capital de les déclarer à Growth :\n\n"
            "• Affectation : Compte SYSCOHADA 654 (Pertes sur stocks et avaries)\n"
            "• Impact immédiat : La valeur du stock dans votre bilan est réajustée à la baisse pour que votre actif reflète exactement ce qui est vendable sur vos étagères.\n"
            "• Exemple : Déclarez simplement « Perte de stock 15 000 marchandise avariée »."
        )
    },
    {
        "keywords": [r"impot", r"impôts", r"fiscalite", r"fiscalité", r"cgu", r"taxe mairie", r"patente"],
        "titre": "Anticipation Fiscale & Réserve CGU / Mairie",
        "reponse": (
            "Au Sénégal, la plupart des commerçants et artisans relèvent de la Contribution Globale Unique (CGU) ou de taxes municipales annuelles.\n\n"
            "Conseil prudentiel Growth :\n"
            "• Mettez systématiquement en réserve 5% de vos encaissements de la journée sur un sous-compte de prévoyance.\n"
            "• Grâce à la comptabilité en temps réel de Growth, vous connaîtrez à l'avance votre assiette imposable exacte sans risquer de pénalité de redressement fiscal par la DGID."
        )
    }
]


def repondre_question_theorique_locale(question: str) -> Optional[str]:
    """
    Recherche dans la base de connaissances métier locale UNIQUEMENT pour les demandes
    de définition formelle pures (ex: 'c'est quoi le syscohada', 'définition ninea').
    Toutes les questions conversationnelles sont traitées directement par l'IA (Gemini / Claude)
    pour garantir une réponse naturelle, intelligente, contextuelle et libre comme ChatGPT.
    """
    if not question:
        return None
    q_lower = question.lower().strip()

    # Si c'est une question conversationnelle (point d'interrogation, question sur le copilote, dialogue)
    # Ne JAMAIS intercepter : laisser l'IA répondre librement comme ChatGPT !
    if (
        "?" in question
        or any(k in q_lower for k in [
            "c'est toi", "cest toi", "est-ce que", "est ce que", "tu peux", "tu fais",
            "pourquoi", "comment", "qui", "quand", "dis-moi", "dis moi", "explique",
            "aide", "relance", "relancer", "conseil", "peux-tu", "peux tu"
        ])
    ):
        return None

    # Ne déclencher la base que si l'utilisateur demande explicitement une définition formelle
    mots_definition = ["c'est quoi", "qu'est ce que", "qu'est-ce que", "definition", "définition", "c est quoi"]
    if not any(d in q_lower for d in mots_definition):
        return None

    for item in KNOWLEDGE_BASE:
        for kw in item["keywords"]:
            if re.search(kw, q_lower):
                return f"{item['titre']}\n\n{item['reponse']}"
    return None


# ==============================================================================
# 2. CONSULTATION EN TEMPS RÉEL DES DONNÉES FINANCIÈRES (0 Crédit / Supabase Direct)
# ==============================================================================

def executer_consultation_donnees_locale(user_text: str, entreprise_id: str, sp) -> Optional[str]:
    """
    Interroge la base de données pour répondre aux questions sur les soldes,
    les ventes du jour ou l'assistance d'automatisation Wave.
    100% Local - 0 Crédit API.
    """
    if not user_text:
        return None

    clean = user_text.lower().strip()

    # 0. Assistance spéciale : Automatisation Wave en attendant l'API officielle
    mots_guide_wave = [
        "sans api", "attendant lapi", "attendant l'api", "connecter wave", "automatiser wave",
        "passerelle wave", "relais wave", "relais sms", "sms forwarder", "comment relier wave",
        "ameliorer mon agent", "en attendant wave"
    ]
    if any(k in clean for k in mots_guide_wave):
        return (
            "📱 COMMENT AUTOMATISER VOS ENCAISSEMENTS WAVE (Sans attendre l'API) :\n\n"
            "En attendant l'activation de votre contrat Wave Business Merchant, vous avez 3 méthodes 100% opérationnelles dès aujourd'hui :\n\n"
            "1. 💬 LE TRANSFERT DE SMS (Le plus simple) :\n"
            "Dès que vous recevez un SMS Wave (« Vous avez reçu 15.000F de... »), transférez-le ou collez-le directement ici sur WhatsApp. "
            "Growth vérifie l'absence de faux SMS/doublon et enregistre automatiquement la vente au compte SYSCOHADA 571.\n\n"
            "2. 📸 LA CAPTURE D'ÉCRAN OU LE RELEVÉ PDF :\n"
            "Prenez une capture d'écran de l'application Wave ou téléchargez votre relevé mensuel Wave (PDF/CSV) et envoyez-le ici. "
            "Notre IA visuelle Gemini extrait 100% des transactions en 2 secondes.\n\n"
            "3. ⚡ LE RELAIS SMS AUTOMATIQUE ANDROID (0 Action requise) :\n"
            "Installez l'application gratuite 'SMS Forwarder' sur votre téléphone Android. Configurez-la pour renvoyer chaque SMS du contact 'Wave' "
            "vers notre passerelle sécurisée : https://rascal-legible-unsheathe.ngrok-free.dev/api/sms-gateway\n"
            "Chaque paiement de client en boutique est ainsi scellé instantanément en tâche de fond !\n\n"
            "Voulez-vous que je vous guide pas à pas sur l'une de ces 3 options ?"
        )

    if not entreprise_id:
        return None

    # 1. Consultation du Solde / De la Trésorerie en cours (Français & Wolof)
    mots_solde = [
        "mon solde", "mes soldes", "solde en caisse", "combien j'ai", "combien jai",
        "argent disponible", "ma tresorerie", "ma trésorerie", "solde wave", "wave solde",
        "combien sur wave", "combien j'ai sur wave", "combien jai sur wave", "mon wave",
        "solde om", "solde orange", "solde caisse", "sama wave", "compte wave", "argent wave",
        "ana sama solde", "ana sama xalis", "ana sama xaalis", "wax ma solde",
        "solde bi", "kom-kom bi", "kom kom", "xaalis bi", "solde", "mes comptes", "tresorerie", "trésorerie",
        "tiroir-caisse", "tiroir caisse", "controle de mon tiroir", "contrôle de mon tiroir", "controle caisse", "contrôle caisse"
    ]
    # Garde stricte : ne JAMAIS détourner un message de correction, de pièce justificative ou de solde initial
    mots_exclusion_solde = [
        "piece justificative", "pièce justificative", "justificatif", "preuve",
        "solde initial", "soldes initiaux", "solde de depart", "solde de départ",
        "soldes de depart", "soldes de départ", "solde depart", "solde départ",
        "bilan de depart", "bilan de départ", "solde d'ouverture", "solde douverture",
        "n'est pas pour", "nest pas pour", "pas pour la", "pas pour le", "pas pour cette",
        "ajouter dans mon journal", "ajouter ds mon journal", "mettre dans mon journal",
        "a ajouter", "à ajouter", "rattacher", "corriger", "modifier", "erreur",
        "capture", "photo", "recu", "reçu", "facture",
        "j'ai vendu", "jai vendu", "j'ai paye", "j'ai payé", "jai paye", "jai payé",
        "j'ai achete", "j'ai acheté", "jai achete", "jai acheté"
    ]
    if any(k in clean for k in mots_solde) and not any(ex in clean for ex in mots_exclusion_solde):
        try:
            txs = []
            if sp and entreprise_id:
                try:
                    txs = sp.table("transactions").select(
                        "source_paiement, type_flux, montant_fcfa, compte_syscohada, libelle, est_professionnel, statut_validation"
                    ).eq("entreprise_id", entreprise_id).execute().data or []
                except Exception:
                    pass
            if not txs:
                try:
                    from database import get_sqlite_conn
                    conn = get_sqlite_conn()
                    cur = conn.cursor()
                    cur.execute(
                        "SELECT source_paiement, type_flux, montant_fcfa, compte_syscohada, libelle, est_professionnel, statut_validation "
                        "FROM transactions WHERE entreprise_id = ?",
                        (entreprise_id,)
                    )
                    rows = cur.fetchall()
                    txs = [dict(r) for r in rows]
                    conn.close()
                except Exception as e_sql:
                    print(f"Info sqlite solde: {e_sql}")
            txs = filter_active_transactions(txs)

            wave = 0
            orange = 0
            wave_business = 0
            orange_business = 0
            especes = 0
            recettes = 0
            depenses = 0

            for t in txs:
                src = str(t.get("source_paiement") or "WAVE").upper()
                montant = int(round(float(t.get("montant_fcfa") or 0)))
                flux = str(t.get("type_flux") or "ENTREE").upper()
                cpt = str(t.get("compte_syscohada") or "").strip()
                raw_lib = str(t.get("libelle") or "").lower()
                est_pro = t.get("est_professionnel", True)
                if isinstance(est_pro, int):
                    est_pro = bool(est_pro)

                delta = montant if flux == "ENTREE" else -montant

                if "WAVE_BUSINESS" in src or "WAVE BUSINESS" in src:
                    wave_business += delta
                elif "ORANGE_BUSINESS" in src or "ORANGE BUSINESS" in src or "OM_BUSINESS" in src:
                    orange_business += delta
                elif "ORANGE" in src or "OM" in src or "MAXIT" in src or "MAX_IT" in src or "MAX IT" in src:
                    orange += delta
                elif "ESPEC" in src or "CAISSE" in src or "CASH" in src:
                    especes += delta
                else:
                    wave += delta

                is_virement = cpt.startswith("585") or "sweep" in raw_lib or "balayage" in raw_lib or "virement" in raw_lib
                is_solde_init = cpt.startswith("521") or cpt.startswith("571") or "solde initial" in raw_lib
                is_perso = cpt.startswith("104") or cpt.startswith("108") or (est_pro is False)

                if not is_virement and not is_solde_init and not is_perso:
                    if flux == "ENTREE" or cpt.startswith("7"):
                        recettes += montant
                    elif flux == "SORTIE":
                        depenses += montant

            total = wave + orange + wave_business + orange_business + especes
            is_wolof = any(w in clean for w in ["ana", "sama", "xalis", "xaalis", "wax", "kom-kom", "tollu"])
            if is_wolof:
                return (
                    f"Sa kom-kom ak sa solde ci direct leegi :\n\n"
                    f"• Wave Business = {_fmt_fcfa(wave_business)} FCFA\n"
                    f"• Orange Business = {_fmt_fcfa(orange_business)} FCFA\n"
                    f"• Espèces = {_fmt_fcfa(especes)} FCFA\n"
                    f"• Recettes = {_fmt_fcfa(recettes)} FCFA\n"
                    f"• Dépenses = {_fmt_fcfa(depenses)} FCFA\n"
                    f"• Total Trésorerie = {_fmt_fcfa(total)} FCFA\n\n"
                    "Lépp leer na ci norme SYSCOHADA SMT."
                )
            return (
                "Situation trésorerie en direct :\n\n"
                f"• Wave Business = {_fmt_fcfa(wave_business)} FCFA\n"
                f"• Orange Business = {_fmt_fcfa(orange_business)} FCFA\n"
                f"• Espèces = {_fmt_fcfa(especes)} FCFA\n"
                f"• Recettes = {_fmt_fcfa(recettes)} FCFA\n"
                f"• Dépenses = {_fmt_fcfa(depenses)} FCFA\n"
                f"• Total Trésorerie = {_fmt_fcfa(total)} FCFA\n\n"
                "Données certifiées à la norme SYSCOHADA SMT."
            )
        except Exception as e:
            print(f"Erreur calcul solde direct : {e}")

    # 2. Consultation des Ventes du Jour (Français & Wolof)
    mots_ventes_jour = [
        "vente d'aujourd'hui", "ventes aujourd'hui", "combien j'ai vendu", "combien jai vendu",
        "chiffre du jour", "recettes du jour",
        "jaay yi tey", "jaay tey", "niaata laa jaay", "niaata am tey", "dug tey", "am na jaay tey"
    ]
    if any(k in clean for k in mots_ventes_jour):
        try:
            today_str = datetime.now().strftime("%Y-%m-%d")
            txs = []
            if sp and entreprise_id:
                try:
                    txs = sp.table("transactions").select("montant_fcfa, source_paiement, libelle, statut_validation").eq("entreprise_id", entreprise_id).eq("type_flux", "ENTREE").gte("created_at", f"{today_str}T00:00:00").execute().data or []
                except Exception:
                    pass
            if not txs:
                try:
                    from database import get_sqlite_conn
                    conn = get_sqlite_conn()
                    cur = conn.cursor()
                    cur.execute("SELECT montant_fcfa, source_paiement, libelle, statut_validation FROM transactions WHERE entreprise_id = ? AND type_flux = 'ENTREE' AND date_operation = ?", (entreprise_id, today_str))
                    rows = cur.fetchall()
                    txs = [{"montant_fcfa": r["montant_fcfa"], "source_paiement": r["source_paiement"], "libelle": r["libelle"], "statut_validation": r["statut_validation"]} for r in rows]
                    conn.close()
                except Exception as e_sql:
                    print(f"Info sqlite ventes: {e_sql}")
            txs = filter_active_transactions(txs)

            total_ventes = sum(int(t.get("montant_fcfa") or 0) for t in txs)
            nb_ventes = len(txs)
            is_wolof = any(w in clean for w in ["jaay", "tey", "niaata", "laa", "dug"])
            if is_wolof:
                return (
                    f"Sa jaay yi tey ({datetime.now().strftime('%d/%m/%Y')}) :\n\n"
                    f"• Limu jaay yi : {nb_ventes}\n"
                    f"• Xaalis bu duggu tey : {_fmt_fcfa(total_ventes)} FCFA\n\n"
                    "Bu ngoonee ci rituel bi nu dresseel la bilan bi lépp."
                )
            return (
                f"Synthèse de vos ventes du jour ({datetime.now().strftime('%d/%m/%Y')}) :\n\n"
                f"• Nombre d'encaissements : {nb_ventes}\n"
                f"• Chiffre d'affaires encaissé : {_fmt_fcfa(total_ventes)} FCFA\n\n"
                "Ce montant sera récapitulé ce soir à 20h00 lors de votre rituel de caisse."
            )
        except Exception as e:
            print(f"Erreur consultation ventes jour : {e}")

    # 3. Consultation ciblée des Créances Clients (411), Dettes Fournisseurs (401) & Salaires / Avances (421/661)
    is_redaction = any(k in clean for k in ["rédige", "redige", "écris", "ecris", "message", "relance", "relancer"])
    q_clients_only = any(k in clean for k in [
        "quel client me doit", "quels clients me doivent", "client me doit", "clients me doivent",
        "qui me doit", "qui doit", "mes creances", "mes créances", "mes credits clients", "mes crédits clients",
        "argent dehors", "clients qui me doivent", "impayés clients", "impayes clients",
        "combien à recevoir", "combien a recevoir", "reste à recevoir", "reste a recevoir",
        "reste à encaisser", "reste a encaisser", "combien on me doit"
    ])
    q_fourn_only = any(k in clean for k in [
        "à qui je dois", "a qui je dois", "quel fournisseur", "quels fournisseurs",
        "dettes fournisseurs", "dette fournisseur", "combien je dois", "je dois à qui", "je dois a qui"
    ])
    q_paie_only = any(k in clean for k in [
        "mes employés", "mes employes", "mes salariés", "mes salaries",
        "reste à payer salaire", "reste a payer salaire", "reste salaire", "salaires à payer", "salaires a payer",
        "avances employés", "avances employes", "combien je dois à mes employés", "combien je dois a mes employes"
    ])
    q_reste_payer = any(k in clean for k in [
        "il me reste combien à payer", "il me reste combien a payer",
        "combien il me reste à payer", "combien il me reste a payer",
        "reste combien à payer", "reste combien a payer",
        "combien je dois encore payer", "reste à payer", "reste a payer"
    ])
    q_both = any(k in clean for k in ["mes dettes", "liste des dettes", "dettes et créances", "dettes et creances"])

    has_montant_declaration = bool(re.search(r"\b\d[\d\s\.,]{2,}\b|\b\d+\s*(?:k|fcfa|cfa|francs?|f)\b", clean, re.IGNORECASE))
    is_creation_action = has_montant_declaration or any(k in clean for k in [
        "enregistre", "ajoute", "note ", "noter ", "nouvelle ", "nouveau ",
        "un client", "une cliente", "j'ai vendu", "jai vendu", "j'ai acheté", "jai achete",
        "rembours", "m'a pay", "ma pay", "acompte", "avance",
    ])

    if not is_redaction and not is_creation_action and (q_clients_only or q_fourn_only or q_paie_only or q_reste_payer or q_both):
        try:
            dettes = sp.table("dettes_creances").select("*").eq("entreprise_id", entreprise_id).neq("statut", "SOLDE").neq("statut", "ANNULE").neq("statut", "IRRECOUVRABLE").execute().data or []
            creances_clients = [d for d in dettes if d.get("type") == "CREANCE_CLIENT"]
            dettes_fournisseurs = [d for d in dettes if d.get("type") == "DETTE_FOURNISSEUR"]

            # Récupérer aussi le Livre de Paie (employés / avances / reste à payer)
            emps_paie = []
            try:
                ent_r = sp.table("entreprises").select("telephone_whatsapp").eq("id", entreprise_id).limit(1).execute()
                ent_ph = (ent_r.data[0].get("telephone_whatsapp") or "") if (ent_r and ent_r.data) else ""
                if ent_ph:
                    from chat_grow.livre_paie import charger_livre_paie, calculer_recap_paie_mois
                    lp_q = charger_livre_paie(sp, ent_ph)
                    recap_q = calculer_recap_paie_mois(lp_q.get("employes") or [], lp_q.get("versements") or [])
                    emps_paie = list(recap_q.get("employes") or [])
            except Exception as e_lpq:
                print(f"Info lecture livre de paie consultation : {e_lpq}")

            def _fmt_fiche_line(item: dict) -> str:
                nom = item.get("tiers_nom") or "Tiers"
                rest = int(round(float(item.get("montant_restant_fcfa") or 0)))
                tot = int(round(float(item.get("montant_initial_fcfa") or rest)))
                paye = max(0, tot - rest)
                meta = parse_notes_carnet(item.get("notes"))
                motif = (meta.get("motif") or "").strip()
                d_deb = str(meta.get("date_debut") or item.get("created_at") or "")[:10]
                d_fr = f"{d_deb[8:10]}/{d_deb[5:7]}/{d_deb[0:4]}" if len(d_deb) == 10 and d_deb[4] == "-" else ""
                ech = str(item.get("date_echeance") or "")[:10]
                ech_fr = f"{ech[8:10]}/{ech[5:7]}/{ech[0:4]}" if len(ech) == 10 and ech[4] == "-" else ""
                details = []
                if motif:
                    details.append(motif)
                if d_fr:
                    details.append(f"depuis le {d_fr}")
                if ech_fr:
                    details.append(f"délai {ech_fr}")
                det_s = f" ({' — '.join(details)})" if details else ""
                return (
                    f"• *Nom :* {nom}{det_s}\n"
                    f"  Montant total : {_fmt_fcfa(tot)} FCFA | Déjà payé : {_fmt_fcfa(paye)} FCFA | Reste : *{_fmt_fcfa(rest)} FCFA*"
                )

            def _fmt_emp_line(emp: dict) -> str:
                nom = emp.get("nom") or "Employé"
                base = int(round(float(emp.get("salaire_base") or 0)))
                verse = int(round(float(emp.get("total_verse") or 0)))
                rest = int(round(float(emp.get("reste_a_payer") or 0)))
                return (
                    f"• *Nom :* {nom}\n"
                    f"  Montant total : {_fmt_fcfa(base)} FCFA | Déjà payé : {_fmt_fcfa(verse)} FCFA | Reste : *{_fmt_fcfa(rest)} FCFA*"
                )

            tot_creances = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in creances_clients)
            tot_dettes = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in dettes_fournisseurs)
            tot_paie_reste = sum(int(round(float(e.get("reste_a_payer") or 0))) for e in emps_paie)

            # Respect strict de la portée demandée : "que les noms", "juste le total", "combien de clients"
            q_noms_only = bool(re.search(
                r"\b(?:(?:que|juste|uniquement|seulement)\s+(?:le|les)\s+noms?|(?:le|les)\s+noms?\s+(?:seulement|uniquement)|sans\s+(?:les?\s+)?montants?|donne(?:z)?[- ]moi\s+(?:le|les)\s+noms?|quels?\s+sont\s+les\s+noms?|(?:le|les)\s+noms?\s+des\s+(?:clients?|fournisseurs?))\b",
                clean,
            )) and not bool(re.search(r"\b(?:avec\s+(?:les?\s+)?montants?|et\s+(?:les?\s+)?montants?|d[ée]tails?)\b", clean))
            q_total_only = bool(re.search(
                r"\b(?:(?:que|juste|uniquement|seulement)\s+le\s+total|total\s+seulement|combien\s+au\s+total)\b",
                clean,
            ))
            q_count_only = bool(re.search(
                r"\bcombien\s+de\s+(?:clients?|fournisseurs?|personnes?|gens)\b",
                clean,
            )) and not q_noms_only

            def _join_noms_fr(items_l: list) -> str:
                seen_n = []
                for it in items_l:
                    nm = str(it.get("tiers_nom") or "").strip()
                    if nm and nm not in seen_n:
                        seen_n.append(nm)
                if not seen_n:
                    return ""
                if len(seen_n) == 1:
                    return seen_n[0]
                return ", ".join(seen_n[:-1]) + " et " + seen_n[-1]

            if q_clients_only and not q_fourn_only and not q_reste_payer and not q_paie_only:
                if not creances_clients:
                    return "Aucun client ne vous doit d'argent actuellement."
                if q_noms_only:
                    return f"Les clients qui vous doivent actuellement sont : {_join_noms_fr(creances_clients)}."
                if q_total_only:
                    return f"Au total, vos clients vous doivent {_fmt_fcfa(tot_creances)} FCFA."
                if q_count_only:
                    return f"Vous avez actuellement {len(creances_clients)} client(s) qui vous doivent de l'argent."
                if len(creances_clients) >= 5:
                    top3 = sorted(creances_clients, key=lambda x: float(x.get("montant_restant_fcfa") or 0), reverse=True)[:3]
                    noms_top = ", ".join(str(x.get("tiers_nom") or "Tiers") for x in top3)
                    entete_c = f"Vous avez {len(creances_clients)} clients qui vous doivent un total de {_fmt_fcfa(tot_creances)} FCFA (les plus gros : {noms_top}).\n"
                else:
                    entete_c = "Voici les clients qui vous doivent actuellement :\n"
                lignes = [entete_c]
                for c in creances_clients:
                    lignes.append(_fmt_fiche_line(c))
                lignes.append(f"\nCréance totale accumulée de tous les clients qui vous doivent : *{_fmt_fcfa(tot_creances)} FCFA*")
                return "\n".join(lignes)

            if q_paie_only and not q_fourn_only and not q_reste_payer:
                if not emps_paie:
                    return "Aucun employé ni salaire en cours enregistré ce mois."
                lignes = ["Voici le point sur vos salaires et avances du mois :\n"]
                for emp in emps_paie:
                    lignes.append(_fmt_emp_line(emp))
                lignes.append(f"\nTotal restant à payer (salaires) : *{_fmt_fcfa(tot_paie_reste)} FCFA*")
                return "\n".join(lignes)

            if (q_fourn_only or q_reste_payer) and not q_clients_only and not q_both:
                if q_noms_only and dettes_fournisseurs:
                    return f"Les fournisseurs à qui vous devez actuellement sont : {_join_noms_fr(dettes_fournisseurs)}."
                if q_total_only and dettes_fournisseurs:
                    return f"Au total, vous devez {_fmt_fcfa(tot_dettes)} FCFA à vos fournisseurs."
                if q_count_only and dettes_fournisseurs:
                    return f"Vous avez actuellement {len(dettes_fournisseurs)} dette(s) fournisseur(s) en cours."
                lignes = []
                if dettes_fournisseurs:
                    if len(dettes_fournisseurs) >= 5:
                        top3_f = sorted(dettes_fournisseurs, key=lambda x: float(x.get("montant_restant_fcfa") or 0), reverse=True)[:3]
                        noms_top_f = ", ".join(str(x.get("tiers_nom") or "Fournisseur") for x in top3_f)
                        lignes.append(f"Vous avez {len(dettes_fournisseurs)} dettes fournisseurs pour un total de {_fmt_fcfa(tot_dettes)} FCFA (les plus grosses : {noms_top_f}).")
                    else:
                        lignes.append("*Fournisseurs à payer :*")
                    lignes.extend(_fmt_fiche_line(d) for d in dettes_fournisseurs)
                    lignes.append(f"Total restant fournisseurs : *{_fmt_fcfa(tot_dettes)} FCFA*")
                elif q_fourn_only and not emps_paie:
                    return "Vous n'avez aucune dette fournisseur en cours actuellement."

                if q_reste_payer and emps_paie:
                    if lignes:
                        lignes.append("")
                    lignes.append("*Salaires & Avances du mois (421/661) :*")
                    lignes.extend(_fmt_emp_line(emp) for emp in emps_paie)
                    lignes.append(f"Total restant salaires : *{_fmt_fcfa(tot_paie_reste)} FCFA*")

                if not lignes:
                    return "Vous n'avez rien à payer en cours (0 FCFA de dettes fournisseurs et 0 FCFA de salaires restants)."
                if dettes_fournisseurs and q_reste_payer and emps_paie:
                    lignes.append(f"\n*Total global restant à payer : {_fmt_fcfa(tot_dettes + tot_paie_reste)} FCFA*")
                return "\n".join(lignes)

            lignes = []
            if creances_clients:
                lignes.append("*Clients qui vous doivent :*")
                lignes.extend(_fmt_fiche_line(c) for c in creances_clients)
                lignes.append(f"Créance totale accumulée de tous les clients qui vous doivent : *{_fmt_fcfa(tot_creances)} FCFA*")
            else:
                lignes.append("*Clients qui vous doivent :* Aucun impayé en cours.")
            lignes.append("")
            if dettes_fournisseurs:
                lignes.append(f"*Fournisseurs à payer* (Reste : {_fmt_fcfa(tot_dettes)} FCFA) :")
                lignes.extend(_fmt_fiche_line(d) for d in dettes_fournisseurs)
            else:
                lignes.append("*Fournisseurs à payer :* Aucune dette en cours.")
            if emps_paie:
                lignes.append("")
                lignes.append(f"*Salaires & Avances du mois* (Reste : {_fmt_fcfa(tot_paie_reste)} FCFA) :")
                lignes.extend(_fmt_emp_line(emp) for emp in emps_paie)
            return "\n".join(lignes)
        except Exception as e:
            print(f"Erreur consultation dettes : {e}")

    # 3b. Analyse de Marge & Rentabilité des articles en stock
    mots_marge = ["marge", "rentabilité", "rentabilite"]
    if any(k in clean for k in mots_marge) and any(w in clean for w in ["stock", "article", "produit", "catalogue", "analyse", "calcul"]):
        try:
            ob_state = {}
            if sp and entreprise_id:
                ent = sp.table("entreprises").select("donnees_onboarding").eq("id", entreprise_id).execute().data
                if ent and isinstance(ent[0].get("donnees_onboarding"), dict):
                    ob_state = ent[0]["donnees_onboarding"]
            from chat_grow.stock_catalogue import charger_catalogue_stock, calculer_totaux_catalogue
            articles, _, _ = charger_catalogue_stock(ob_state)
            if not articles:
                return (
                    "ANALYSE MARGE & RENTABILITÉ\n\n"
                    "Aucun article n'est encore enregistré dans votre inventaire Stock.\n"
                    "Ajoutez vos produits dans l'onglet Stock (prix d'achat et prix de vente) pour calculer votre marge."
                )
            tot = calculer_totaux_catalogue(articles)
            val_achat = int(round(float(tot.get("valeur_achat_fcfa") or 0)))
            val_vente = int(round(float(tot.get("ca_potentiel_fcfa") or 0)))
            marge_tot = int(round(float(tot.get("marge_potentielle_fcfa") or max(0, val_vente - val_achat))))
            pct_marge = round((marge_tot / val_vente) * 100, 1) if val_vente > 0 else 0.0
            lignes_top = []
            for a in articles[:5]:
                nom_a = str(a.get("produit") or "Article").strip()
                pa = float(a.get("prix_achat_unitaire") or 0)
                pv = float(a.get("prix_vente_unitaire") or 0)
                if pv > 0 and pa >= 0:
                    m_u = int(round(pv - pa))
                    p_u = round(((pv - pa) / pv) * 100, 1)
                    lignes_top.append(f"• {nom_a} : marge {'+' if m_u >= 0 else ''}{_fmt_fcfa(m_u)} FCFA/u ({p_u}%)")
            top_txt = ("\n\nDétail par article :\n" + "\n".join(lignes_top)) if lignes_top else ""
            return (
                f"ANALYSE MARGE & RENTABILITÉ STOCK ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                f"• Références en stock : {len(articles)}\n"
                f"• Coût d'achat total : {_fmt_fcfa(val_achat)} FCFA\n"
                f"• CA potentiel (vente) : {_fmt_fcfa(val_vente)} FCFA\n"
                f"• Marge brute potentielle : {_fmt_fcfa(marge_tot)} FCFA ({pct_marge}%)"
                f"{top_txt}"
            )
        except Exception as e:
            print(f"Erreur analyse marge : {e}")

    # 3c. Consultation des Immobilisations & Amortissements
    mots_immo = ["immobilisations", "immobilisation", "amortissements", "amortissement", "immos actuelles"]
    if any(k in clean for k in mots_immo) and not any(w in clean for w in ["enregistrer", "acheter", "ajoute", "nouvelle", "nouveau"]):
        if not sp or not entreprise_id:
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Consultation indisponible : entreprise non identifiée ou service de données indisponible."
            )
        try:
            res_ent = sp.table("entreprises").select("donnees_onboarding").eq("id", entreprise_id).limit(1).execute()
        except Exception as e:
            print(f"[EXPERT IMMO ERR] lecture donnees_onboarding entreprise_id={entreprise_id}: {type(e).__name__}: {e}")
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Consultation momentanément indisponible suite à une erreur de lecture des immobilisations."
            )

        raw_rows = (getattr(res_ent, "data", None) or []) if res_ent else []
        if not raw_rows or not isinstance(raw_rows[0], dict):
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Entreprise introuvable."
            )
        ob_raw = raw_rows[0].get("donnees_onboarding")
        if ob_raw is None:
            ob_raw = {}
        elif isinstance(ob_raw, str):
            try:
                import json
                ob_raw = json.loads(ob_raw)
            except Exception as e_json:
                print(f"[EXPERT IMMO ERR] donnees_onboarding JSON invalide entreprise_id={entreprise_id}: {type(e_json).__name__}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Données d'immobilisations illisibles (format invalide)."
                )
        if not isinstance(ob_raw, dict):
            print(f"[EXPERT IMMO ERR] donnees_onboarding non-dict entreprise_id={entreprise_id}")
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Données d'immobilisations malformées."
            )
        ob_dict = ob_raw
        reg_raw = ob_dict.get("immobilisations_registre")
        if reg_raw is not None and not isinstance(reg_raw, list):
            print(f"[EXPERT IMMO ERR] immobilisations_registre malforme entreprise_id={entreprise_id}")
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Registre des immobilisations malformé."
            )

        import math
        registre = []
        for idx, item in enumerate(reg_raw or []):
            if not isinstance(item, dict):
                print(f"[EXPERT IMMO ERR] entree registre non-dict idx={idx} entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données dans le registre des immobilisations (entrée malformée)."
                )
            raw_val = item.get("valeur_achat_fcfa")
            if raw_val is None or isinstance(raw_val, bool):
                print(f"[EXPERT IMMO ERR] valeur_achat_fcfa manquante ou booleenne idx={idx} entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données dans le registre des immobilisations (montant invalide)."
                )
            try:
                val_num = float(raw_val)
            except (TypeError, ValueError):
                print(f"[EXPERT IMMO ERR] valeur_achat_fcfa non numerique idx={idx} entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données dans le registre des immobilisations (montant non numérique)."
                )
            if not math.isfinite(val_num) or val_num < 0:
                print(f"[EXPERT IMMO ERR] valeur_achat_fcfa hors bornes idx={idx} entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données dans le registre des immobilisations (montant négatif ou non fini)."
                )
            registre.append(dict(item))

        raw_fb = ob_dict.get("immobilisations_fcfa")
        if raw_fb is None or raw_fb == "":
            immo_init_fb = 0.0
        elif isinstance(raw_fb, bool):
            print(f"[EXPERT IMMO ERR] immobilisations_fcfa booleen entreprise_id={entreprise_id}")
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Anomalie de données (montant initial des immobilisations invalide)."
            )
        else:
            try:
                immo_init_fb = float(raw_fb)
            except (TypeError, ValueError):
                print(f"[EXPERT IMMO ERR] immobilisations_fcfa non numerique entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données (montant initial des immobilisations non numérique)."
                )
            if not math.isfinite(immo_init_fb) or immo_init_fb < 0:
                print(f"[EXPERT IMMO ERR] immobilisations_fcfa hors bornes entreprise_id={entreprise_id}")
                return (
                    f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                    "Anomalie de données (montant initial des immobilisations négatif ou non fini)."
                )

        try:
            from chat_grow.main import calculer_tableau_amortissement
        except ImportError:
            from main import calculer_tableau_amortissement
        calc = calculer_tableau_amortissement(registre, immo_init_fallback=immo_init_fb)
        lignes_im = calc.get("lignes") or []
        if not lignes_im:
            return (
                f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                "Aucun bien immobilisé n'est encore enregistré pour votre entreprise.\n"
                "Utilisez « Nouvelle Immobilisation » dans le menu ou dans l'onglet États pour déclarer vos équipements."
            )
        tot_brut = int(calc.get("total_brut") or 0)
        tot_amort = int(calc.get("total_amort_cumule") or 0)
        tot_vnc = int(calc.get("total_vnc") or 0)
        lignes = [
            f"• {str(im.get('designation') or 'Bien').strip()} : Brut {_fmt_fcfa(im.get('valeur_brute') or 0)} F | Amort. {_fmt_fcfa(im.get('amort_cumule') or 0)} F | VNC {_fmt_fcfa(im.get('vnc') or 0)} F"
            for im in lignes_im[:8]
        ]
        return (
            f"IMMOBILISATIONS & AMORTISSEMENTS ({datetime.now().strftime('%d/%m/%Y')})\n\n"
            f"• Biens enregistrés : {len(lignes_im)}\n"
            f"• Valeur brute totale : {_fmt_fcfa(tot_brut)} FCFA\n"
            f"• Amortissements cumulés : {_fmt_fcfa(tot_amort)} FCFA\n"
            f"• Valeur Nette Comptable (VNC) : {_fmt_fcfa(tot_vnc)} FCFA\n\n"
            + "\n".join(lignes)
        )

    # 4. Consultation de la Valeur et de l'État du Stock (Français & Wolof)
    mots_stock = [
        "mon stock", "mes stocks", "stock actuel", "stocks actuels", "stocks restants",
        "valeur de mon stock", "valeur du stock", "état du stock", "etat du stock",
        "combien de stock", "combien j'ai de stock", "combien jai de stock", "sama stock",
        "stock restant", "stock disponible", "niveau de stock"
    ]
    if any(k in clean for k in mots_stock):
        try:
            val_stock = 0
            if sp and entreprise_id:
                try:
                    mois_c = datetime.now().strftime("%Y-%m")
                    st = sp.table("etats_structurels").select("valeur_stock_fcfa").eq("entreprise_id", entreprise_id).eq("periode_mois", mois_c).execute().data
                    if st:
                        val_stock = int(st[0].get("valeur_stock_fcfa") or 0)
                except Exception:
                    pass
            if val_stock == 0 and sp and entreprise_id:
                try:
                    ent = sp.table("entreprises").select("donnees_onboarding").eq("id", entreprise_id).execute().data
                    if ent and ent[0].get("donnees_onboarding"):
                        val_stock = int(ent[0]["donnees_onboarding"].get("valeur_stock_fcfa") or 0)
                except Exception:
                    pass

            is_wolof = any(w in clean for w in ["sama", "stock"])
            statut_stock = "NORMAL"
            if val_stock <= 0:
                statut_stock = "RUPTURE"
            elif val_stock < 50000:
                statut_stock = "FAIBLE"

            if is_wolof and "sama" in clean:
                if statut_stock == "RUPTURE":
                    return (
                        "⚠️ Sa stock marchandise ci bilan bi diekh na (0 FCFA).\n\n"
                        "CONSEIL GROWTH :\n"
                        "Fexeel commandeel fournisseurs yi leegi ngir am marchandise bu duggaat ci sa caisse."
                    )
                return (
                    f"Sa état de stock ci teere bi ({datetime.now().strftime('%d/%m/%Y')}) :\n\n"
                    f"• Valeur stock disponible : {_fmt_fcfa(val_stock)} FCFA\n"
                    f"• Statut : {'Baax na' if statut_stock == 'NORMAL' else 'Dafa dess tuuti'}\n\n"
                    "Bés bu nekk bu nga jaayee, Growth dina déstocker automatiquement ci sa bilan."
                )

            if statut_stock == "RUPTURE":
                return (
                    "⚠️ ALERTE STOCK : Votre stock de marchandises est actuellement à 0 FCFA (Épuisé / Rupture).\n\n"
                    "CONSEILS DE GESTION GROWTH :\n"
                    "1. Prévoyez immédiatement un réassort auprès de vos fournisseurs réguliers.\n"
                    "2. Transférez dès maintenant vos factures ou reçus d'achats pour reconstituer automatiquement votre actif au bilan."
                )
            elif statut_stock == "FAIBLE":
                return (
                    f"Point sur votre stock de marchandises ({datetime.now().strftime('%d/%m/%Y')}) :\n\n"
                    f"• Valeur estimée en stock : {_fmt_fcfa(val_stock)} FCFA\n"
                    "• Statut : Seuil d'alerte (Stock faible)\n\n"
                    "Recommandation : Pensez à passer commande avant d'atteindre la rupture."
                )
            else:
                return (
                    f"Point sur votre stock de marchandises ({datetime.now().strftime('%d/%m/%Y')}) :\n\n"
                    f"• Valeur d'actif en stock : {_fmt_fcfa(val_stock)} FCFA\n"
                    "• Statut : Niveau satisfaisant\n"
                    "• Méthode SYSCOHADA : Déstockage dynamique à chaque vente (CAMV) et revalorisation aux achats."
                )
        except Exception as e:
            print(f"Erreur consultation stock : {e}")

    # 5. Consultation du Score de Bankabilité & Éligibilité au Crédit
    mots_score = [
        "mon score", "score crédit", "score credit", "score bancaire", "score bankability",
        "bankability", "mon dossier bancaire", "combien je peux emprunter", "combien puis je emprunter",
        "capacité d'emprunt", "capacite d'emprunt", "capacité d’emprunt", "capacité emprunt", "capacite emprunt",
        "éligibilité prêt", "eligibilite pret", "pret cofina", "pret baobab", "pret der",
        "demande de pret", "demande de prêt"
    ]
    if any(k in clean for k in mots_score):
        try:
            # Récupération transactions réelles + dettes fournisseurs ouvertes pour calcul prudentiel BCEAO / UEMOA
            txs = []
            dettes_fourn_total = 0
            if sp and entreprise_id:
                txs = filter_active_transactions(sp.table("transactions").select(
                    "montant_fcfa, type_flux, source_paiement, statut_validation, est_professionnel, compte_syscohada, libelle, date_operation, created_at"
                ).eq("entreprise_id", entreprise_id).execute().data or [])
                try:
                    d_rows = sp.table("dettes_creances").select("montant_restant_fcfa, type, statut").eq("entreprise_id", entreprise_id).neq("statut", "SOLDE").execute().data or []
                    dettes_fourn_total = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in d_rows if d.get("type") == "DETTE_FOURNISSEUR")
                except Exception:
                    dettes_fourn_total = 0

            recettes = 0
            charges_pro = 0
            perso_104 = 0
            tx_cert = 0
            dates_obs = []

            for t in txs:
                mnt = int(round(float(t.get("montant_fcfa") or 0)))
                flux = str(t.get("type_flux") or "ENTREE").upper()
                cpt = str(t.get("compte_syscohada") or "").strip()
                raw_lib = str(t.get("libelle") or "").lower()
                est_pro = t.get("est_professionnel", True)
                if isinstance(est_pro, int):
                    est_pro = bool(est_pro)

                d_str = str(t.get("date_operation") or t.get("created_at") or "")[:10]
                if len(d_str) == 10 and d_str[4] == "-":
                    dates_obs.append(d_str)

                if str(t.get("statut_validation") or "").upper() in ["VALIDE_PME", "VALIDE_COMPTABLE"]:
                    tx_cert += 1

                is_virement = cpt.startswith("585") or "sweep" in raw_lib or "balayage" in raw_lib or "virement" in raw_lib
                is_solde_init = cpt.startswith("521") or cpt.startswith("571") or "solde initial" in raw_lib
                is_perso = cpt.startswith("104") or cpt.startswith("108") or (est_pro is False)

                if is_virement or is_solde_init:
                    continue
                if is_perso:
                    perso_104 += mnt
                elif flux == "ENTREE" or cpt.startswith("7"):
                    recettes += mnt
                elif flux == "SORTIE":
                    charges_pro += mnt

            # Durée réelle d'historique observé (les banques UEMOA exigent 3 à 6 mois de suivi)
            nb_jours = 1
            if len(dates_obs) >= 2:
                try:
                    d_min = datetime.strptime(min(dates_obs), "%Y-%m-%d")
                    d_max = datetime.strptime(max(dates_obs), "%Y-%m-%d")
                    nb_jours = max(1, (d_max - d_min).days + 1)
                except Exception:
                    nb_jours = 1
            mois_obs = max(1.0, nb_jours / 30.0)

            excedent_net_total = max(0, recettes - charges_pro - perso_104)
            caf_mensuelle = int(excedent_net_total / mois_obs) if excedent_net_total > 0 else 0
            # Ratio prudentiel BCEAO : mensualité max <= 33% de la Capacité d'Autofinancement (CAF) mensuelle
            mensualite_max = int(caf_mensuelle * 0.33)
            # Formule financière réelle d'actualisation à annuités constantes (taux indicatif PME UEMOA : 12%/an = 1%/mois)
            r_m = 0.12 / 12.0
            cap_12 = int(mensualite_max * (1 - (1 + r_m) ** (-12)) / r_m) if mensualite_max > 0 else 0
            cap_24 = int(mensualite_max * (1 - (1 + r_m) ** (-24)) / r_m) if mensualite_max > 0 else 0

            taux_cert = (tx_cert / len(txs)) if txs else 0.0
            taux_marge = ((recettes - charges_pro) / recettes) if recettes > 0 else 0.0
            pts_treso = 30 if excedent_net_total >= 500000 else (22 if excedent_net_total >= 200000 else (14 if excedent_net_total >= 50000 else (6 if excedent_net_total > 0 else 0)))
            pts_marge = 25 if taux_marge >= 0.25 else (18 if taux_marge >= 0.15 else (10 if taux_marge > 0 else 0))
            pts_tracabilite = int(taux_cert * 25)
            pts_historique = 20 if nb_jours >= 90 else (12 if nb_jours >= 30 else (6 if len(txs) >= 5 else 2))
            score_final = min(100, pts_treso + pts_marge + pts_tracabilite + pts_historique) if txs else 0
            grade = "A+" if score_final >= 85 else ("A" if score_final >= 70 else ("B" if score_final >= 55 else "C"))

            avert_hist = (
                f"\nNote d'ancienneté : Historique actuel de {nb_jours} jour(s) — estimation préliminaire. "
                "Les banques et microfinances exigent en général 3 à 6 mois de suivi régulier."
                if nb_jours < 90 else ""
            )
            dettes_line = f"\n• Dettes fournisseurs en cours : {_fmt_fcfa(dettes_fourn_total)} FCFA" if dettes_fourn_total > 0 else ""

            return (
                f"DIAGNOSTIC PRUDENTIEL DE CAPACITÉ D'EMPRUNT (ESTIMATION INTERNE)\n"
                f"Méthode CAF / Ratio 33% BCEAO & SYSCOHADA SMT ({datetime.now().strftime('%d/%m/%Y')})\n\n"
                f"• Score de dossier : {score_final}/100 (Grade {grade})\n"
                f"• Recettes réelles (7xx) : {_fmt_fcfa(recettes)} FCFA\n"
                f"• Charges pro (6xx/2xx) : {_fmt_fcfa(charges_pro)} FCFA\n"
                f"• Prélèvements perso (104) : {_fmt_fcfa(perso_104)} FCFA{dettes_line}\n"
                f"• Excédent net mensuel estimé (CAF) : {_fmt_fcfa(caf_mensuelle)} FCFA / mois\n"
                f"• Pièces certifiées : {int(taux_cert * 100)}%\n\n"
                f"CAPACITÉ D'EMPRUNT INDICATIVE (taux moyen 12%/an, ratio 33%) :\n"
                f"• Mensualité maximale soutenable : {_fmt_fcfa(mensualite_max)} FCFA / mois\n"
                f"• Estimation sur 12 mois : jusqu'à {_fmt_fcfa(cap_12)} FCFA\n"
                f"• Estimation sur 24 mois : jusqu'à {_fmt_fcfa(cap_24)} FCFA{avert_hist}\n\n"
                "STATUT PARTENAIRES FINANCIERS :\n"
                "Aucune banque ni institution de microfinance partenaire n'est encore intégrée à Growth pour le moment.\n"
                "Votre dossier SYSCOHADA SMT (visé par votre cabinet comptable) reste toutefois au format officiel pour être déposé auprès de l'établissement de votre choix."
            )
        except Exception as e:
            print(f"Erreur consultation bankability : {e}")

    return None


# ==============================================================================
# 3. GESTION DES DETTES & CRÉANCES EN LANGAGE NATUREL (100% Local)
# ==============================================================================

def _nettoyer_nom_tiers(raw_name: str) -> str:
    """Retire les mots d'amorce parasites ('Oui Fatou' -> 'Fatou', 'Bon Ets Diop' -> 'Ets Diop')."""
    s = (raw_name or "").strip()
    s = re.sub(r"^[\s,.:;!?\-]+", "", s)
    prefixes = [
        r"oui\b", r"non\b", r"bon\b", r"ok\b", r"d['’]accord\b", r"en\s+fait\b",
        r"alors\b", r"voil[àa]\b", r"euh+\b", r"et\b", r"puis\b", r"salut\b",
        r"bonjour\b", r"mon\s+client\b", r"ma\s+cliente\b", r"le\s+client\b",
        r"la\s+cliente\b", r"mon\s+fournisseur\b", r"le\s+fournisseur\b",
        r"client\b", r"cliente\b", r"fournisseur\b", r"chez\b", r"le\b", r"la\b", r"l['’]"
    ]
    changed = True
    while changed and s:
        changed = False
        for p in prefixes:
            ns = re.sub(r"^(?:" + p + r")[\s,.:;\-]+", "", s, flags=re.IGNORECASE).strip()
            if ns != s:
                s = ns
                changed = True
    return s.title() if s else "Tiers"


def _extraire_date_echeance_texte(user_text: str) -> Optional[str]:
    """Extrait une date d'échéance ISO (YYYY-MM-DD) depuis un texte naturel ('vendredi', 'demain', 'dans 7 jours', 'le 15 décembre', '15/12/2026', 'fin du mois')."""
    if not user_text:
        return None
    from datetime import timedelta
    t = user_text.lower().strip()
    now_d = datetime.now().date()

    # 1. JJ/MM/AAAA ou JJ-MM
    m_date = re.search(r"\b(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?\b", t)
    if m_date:
        dd, mm = int(m_date.group(1)), int(m_date.group(2))
        yy = m_date.group(3)
        yyyy = int(yy) if (yy and len(yy) == 4) else (2000 + int(yy) if yy else now_d.year)
        if 1 <= dd <= 31 and 1 <= mm <= 12:
            return f"{yyyy:04d}-{mm:02d}-{dd:02d}"

    # 2. "le 15 décembre" / "15 decembre"
    mois_map = {
        "janvier": 1, "fevrier": 2, "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
        "juillet": 7, "aout": 8, "août": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12, "décembre": 12,
    }
    m_mois = re.search(r"\b(\d{1,2})\s+(janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre|octobre|novembre|d[ée]cembre)(?:\s+(20\d{2}))?\b", t)
    if m_mois:
        dd = int(m_mois.group(1))
        mm = mois_map.get(m_mois.group(2), 0)
        yyyy = int(m_mois.group(3)) if m_mois.group(3) else now_d.year
        if 1 <= dd <= 31 and 1 <= mm <= 12:
            return f"{yyyy:04d}-{mm:02d}-{dd:02d}"

    # 3. "dans X jours" / "dans X semaines"
    m_j = re.search(r"(?:dans|d[ée]lai\s+(?:de\s+)?)\s*(\d{1,3})\s*jours?", t)
    if m_j:
        return (now_d + timedelta(days=int(m_j.group(1)))).strftime("%Y-%m-%d")
    m_sem = re.search(r"dans\s+(\d{1,2})\s*semaines?", t)
    if m_sem:
        return (now_d + timedelta(days=7 * int(m_sem.group(1)))).strftime("%Y-%m-%d")

    # 4. "demain", "après-demain", "aujourd'hui", "fin du mois"
    if "après-demain" in t or "apres-demain" in t or "apres demain" in t:
        return (now_d + timedelta(days=2)).strftime("%Y-%m-%d")
    if "demain" in t:
        return (now_d + timedelta(days=1)).strftime("%Y-%m-%d")
    if "aujourd'hui" in t or "aujourdhui" in t:
        return now_d.strftime("%Y-%m-%d")
    if "fin du mois" in t:
        nm = now_d.replace(day=28) + timedelta(days=4)
        return (nm - timedelta(days=nm.day)).strftime("%Y-%m-%d")

    # 5. Jour de la semaine ("elle paie vendredi", "lundi prochain", "samedi")
    jours_map = {"lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3, "vendredi": 4, "samedi": 5, "dimanche": 6}
    for j_nom, j_idx in jours_map.items():
        if re.search(rf"\b{j_nom}\b", t):
            delta = (j_idx - now_d.weekday()) % 7
            if delta == 0:
                delta = 7
            return (now_d + timedelta(days=delta)).strftime("%Y-%m-%d")

    return None


def _extraire_motif_et_delai(user_text: str) -> Tuple[str, Optional[str]]:
    """Extrait l'article/motif ('pour 1 sac de macaronis') et un éventuel dernier délai (date ISO)."""
    motif = ""
    date_echeance = _extraire_date_echeance_texte(user_text)

    m_pour = re.search(
        r"\bpour\s+(?:un\s+|une\s+)?(.+?)(?:\s*(?:,|avant\s+le|d[ée]lai|[ée]ch[ée]ance|elle\s+paie|il\s+paie|qui\s+paie|vendredi|lundi|mardi|mercredi|jeudi|samedi|dimanche|demain|dans\s+\d+\s+jours?)|$)",
        user_text,
        re.IGNORECASE,
    )
    if m_pour:
        cand = m_pour.group(1).strip(" .,:;")
        if len(cand) >= 2 and not re.match(r"^\d{1,2}[/\-]\d{1,2}", cand):
            motif = cand[:120]
    return motif, date_echeance


def extraire_paiements_mixtes(user_text: str) -> list:
    """Détecte un paiement mixte sur plusieurs canaux (ex: '10 000 en espèces et 5 000 par Wave')."""
    if not user_text:
        return []
    t = user_text.lower()
    if " et " not in t and "+" not in t and "," not in t:
        return []
    from local_extractor import parse_montant_fcfa
    pattern = re.compile(
        r"(\d[\d\s\.,kK]{0,12})\s*(?:fcfa|f\s*cfa|cfa|francs?|f)?\s*(?:en|par|via|sur|ci)?\s*"
        r"(wave|orange\s*money|orange|om|esp[èe]ces|espece|cash|liquide|banque|virement)",
        re.IGNORECASE,
    )
    results = []
    for m in pattern.finditer(t):
        mnt = int(round(float(parse_montant_fcfa(m.group(1)) or 0)))
        src_raw = m.group(2).lower()
        if "wave" in src_raw:
            src = "WAVE"
        elif "orange" in src_raw or src_raw == "om":
            src = "ORANGE_MONEY"
        elif "banque" in src_raw or "virement" in src_raw:
            src = "BANQUE"
        else:
            src = "ESPECES"
        if mnt > 0:
            results.append({"montant": mnt, "source": src})
    return results if len(results) >= 2 else []


def generer_relance_2_tons(tiers_nom: str, montant_restant: int, motif: str = "", nom_entreprise: str = "notre boutique") -> str:
    """Génère deux messages de relance courts et prêts à transférer au client : Ton Amical & Ton Formel."""
    mnt_s = _fmt_fcfa(montant_restant)
    art_s = f" pour {motif}" if (motif and motif.lower() not in ("crédit enregistré par growth", "crédit marchandise")) else ""
    amical = (
        f"Bonjour {tiers_nom}, j'espère que vous allez bien ! "
        f"Sauf erreur de ma part, il reste {mnt_s} FCFA à régler{art_s}. "
        f"Merci beaucoup et à très vite !"
    )
    formel = (
        f"Bonjour {tiers_nom}, nous vous rappelons que votre solde de {mnt_s} FCFA{art_s} "
        f"chez {nom_entreprise} reste en attente de règlement. "
        f"Merci de bien vouloir régulariser dans les meilleurs délais. Cordialement."
    )
    return (
        f"Voici deux messages de relance prêts à transférer à {tiers_nom} :\n\n"
        f"1. Ton amical (client fidèle) :\n« {amical} »\n\n"
        f"2. Ton formel (retard important) :\n« {formel} »"
    )


def _trouver_ligne_creance_ouverte(sp, entreprise_id: str, tiers_nom: str = "", texte_libre: str = "") -> Optional[dict]:
    """Retrouve une fiche ouverte (dettes_creances) par nom de tiers ou sélectionne la dernière si 'dernier' / fiche unique."""
    try:
        rows = (
            sp.table("dettes_creances").select("*")
            .eq("entreprise_id", entreprise_id)
            .neq("statut", "SOLDE").neq("statut", "ANNULE").neq("statut", "IRRECOUVRABLE")
            .order("created_at", desc=True).execute().data or []
        )
    except Exception:
        rows = []
    if not rows:
        return None

    import unicodedata as _ud_ea
    def _norm_ea(s_ea: str) -> str:
        return "".join(c for c in _ud_ea.normalize("NFD", str(s_ea or "").lower()) if _ud_ea.category(c) != "Mn")

    q_tiers = _norm_ea(tiers_nom).strip()
    if q_tiers in ("", "dernier", "derniere", "last", "celle-ci", "celui-ci"):
        if len(rows) == 1 or q_tiers in ("dernier", "derniere", "last", "celle-ci", "celui-ci"):
            return rows[0]
        # Si texte_libre mentionne un nom connu, on l'utilise sinon le plus récent
        clean_t = _norm_ea(texte_libre)
        for r in rows:
            tn = _norm_ea((r.get("tiers_nom") or "").strip())
            tokens = [w for w in re.split(r"\s+", tn) if len(w) >= 3]
            if tn and (tn in clean_t or any(re.search(r"\b" + re.escape(tok) + r"\b", clean_t) for tok in tokens)):
                return r
        return rows[0]

    for r in rows:
        tn = _norm_ea((r.get("tiers_nom") or "").strip())
        tokens = [w for w in re.split(r"\s+", tn) if len(w) >= 3]
        if tn and (q_tiers in tn or tn in q_tiers or any(re.search(r"\b" + re.escape(tok) + r"\b", q_tiers) for tok in tokens)):
            return r
    return None


def _executer_action_creance_row(
    sp,
    entreprise_id: str,
    matched: dict,
    action_code: str,
    nouveau_montant_fcfa: int = 0,
    nouvel_article: str = "",
    motif_texte: str = "",
) -> Optional[str]:
    """Exécute la mise à jour comptable et base sur une fiche dettes_creances ciblée."""
    import json as _json
    tiers_nom = matched.get("tiers_nom") or "Tiers"
    d_id = matched["id"]
    is_df = matched.get("type") == "DETTE_FOURNISSEUR"
    meta = parse_notes_carnet(matched.get("notes"))
    act = str(action_code or "").upper().strip()

    if act == "COMPENSATION":
        rest_old = int(round(float(matched.get("montant_restant_fcfa") or 0)))
        meta["date_cloture"] = datetime.now().strftime("%Y-%m-%d")
        meta["mode_cloture"] = "COMPENSATION_NATURE"
        meta.setdefault("paiements", []).append({
            "date": datetime.now().strftime("%Y-%m-%d"),
            "montant": rest_old,
            "mode": "COMPENSATION",
            "journal_inscrit": True,
        })
        try:
            sp.table("dettes_creances").update({
                "montant_restant_fcfa": 0,
                "statut": "SOLDE",
                "notes": _json.dumps(meta, ensure_ascii=False),
            }).eq("id", d_id).execute()
            if rest_old > 0:
                sp.table("transactions").insert({
                    "entreprise_id": entreprise_id,
                    "date_operation": datetime.now().strftime("%Y-%m-%d"),
                    "libelle": f"Solde par compensation / en nature - {tiers_nom}",
                    "compte_syscohada": "401" if is_df else "411",
                    "type_flux": "SORTIE" if is_df else "ENTREE",
                    "est_professionnel": True,
                    "montant_fcfa": rest_old,
                    "source_paiement": "COMPENSATION",
                    "statut_validation": "VALIDE_PME",
                }).execute()
        except Exception as e_cp:
            print(f"Erreur compensation créance : {e_cp}")
        return (
            f"C'est enregistré : la {'dette' if is_df else 'créance'} de {tiers_nom} ({_fmt_fcfa(rest_old)} FCFA) "
            "est soldée par compensation en nature, sans toucher ni à votre caisse espèces, ni à Wave, ni à Orange Money."
        )

    if act == "IRRECOUVRABLE":
        rest_old = int(round(float(matched.get("montant_restant_fcfa") or 0)))
        meta["date_cloture"] = datetime.now().strftime("%Y-%m-%d")
        meta["motif_perte"] = str(motif_texte or "")[:120]
        try:
            sp.table("dettes_creances").update({
                "montant_restant_fcfa": 0,
                "statut": "IRRECOUVRABLE",
                "notes": _json.dumps(meta, ensure_ascii=False),
            }).eq("id", d_id).execute()
            if rest_old > 0:
                sp.table("transactions").insert({
                    "entreprise_id": entreprise_id,
                    "date_operation": datetime.now().strftime("%Y-%m-%d"),
                    "libelle": f"Créance irrécouvrable (perte sèche) - {tiers_nom}",
                    "compte_syscohada": "651",
                    "type_flux": "SORTIE",
                    "est_professionnel": True,
                    "montant_fcfa": rest_old,
                    "source_paiement": "OD_PERTE",
                    "statut_validation": "VALIDE_PME",
                }).execute()
        except Exception as e_pt:
            print(f"Erreur passage en perte créance : {e_pt}")
        return (
            f"C'est fait : la créance de {tiers_nom} ({_fmt_fcfa(rest_old)} FCFA) a été classée en perte irrécouvrable "
            "et retirée de votre liste des impayés, avec l'écriture de perte enregistrée en arrière-plan."
        )

    if act == "ANNULER":
        rest_old = int(round(float(matched.get("montant_restant_fcfa") or 0)))
        meta["annule_le"] = datetime.now().strftime("%Y-%m-%d")
        meta["motif_annulation"] = str(motif_texte or "Annulation demandée")[:120]
        try:
            sp.table("dettes_creances").update({
                "montant_restant_fcfa": 0,
                "statut": "ANNULE",
                "notes": _json.dumps(meta, ensure_ascii=False),
            }).eq("id", d_id).execute()
            if rest_old > 0:
                sp.table("transactions").insert({
                    "entreprise_id": entreprise_id,
                    "date_operation": datetime.now().strftime("%Y-%m-%d"),
                    "libelle": f"Avoir / Annulation {'dette fournisseur' if is_df else 'créance client'} (retour produit) - {tiers_nom}",
                    "compte_syscohada": "401" if is_df else "411",
                    "type_flux": "ENTREE" if is_df else "SORTIE",
                    "est_professionnel": True,
                    "montant_fcfa": rest_old,
                    "source_paiement": "CREDIT",
                    "statut_validation": "VALIDE_PME",
                }).execute()
        except Exception as e_an:
            print(f"Erreur annulation créance : {e_an}")
        return (
            f"C'est fait : la {'dette' if is_df else 'créance'} de {tiers_nom} ({_fmt_fcfa(rest_old)} FCFA) "
            "a été annulée (passée à zéro) et l'avoir a été enregistré automatiquement dans votre journal sans fausser votre chiffre d'affaires."
        )

    if act == "MODIFIER_ARTICLE":
        new_art = str(nouvel_article or "").strip(" .,:;")[:120]
        if not new_art:
            return None
        meta["motif"] = new_art
        try:
            sp.table("dettes_creances").update({"notes": _json.dumps(meta, ensure_ascii=False)}).eq("id", d_id).execute()
        except Exception:
            pass
        return f"C'est corrigé : l'article sur la fiche de {tiers_nom} est maintenant « {new_art} »."

    if act == "MODIFIER_MONTANT":
        new_mnt = int(round(float(nouveau_montant_fcfa or 0)))
        if new_mnt <= 0:
            return None
        old_init = int(round(float(matched.get("montant_initial_fcfa") or 0)))
        deja_paye = max(0, old_init - int(round(float(matched.get("montant_restant_fcfa") or 0))))
        new_rest = max(0, new_mnt - deja_paye)
        ecart = new_mnt - old_init
        try:
            sp.table("dettes_creances").update({
                "montant_initial_fcfa": new_mnt,
                "montant_restant_fcfa": new_rest,
                "statut": "SOLDE" if new_rest == 0 else matched.get("statut", "EN_COURS"),
            }).eq("id", d_id).execute()
            if ecart != 0:
                sp.table("transactions").insert({
                    "entreprise_id": entreprise_id,
                    "date_operation": datetime.now().strftime("%Y-%m-%d"),
                    "libelle": f"Régularisation montant {'dette' if is_df else 'créance'} - {tiers_nom} ({_fmt_fcfa(old_init)} → {_fmt_fcfa(new_mnt)} FCFA)",
                    "compte_syscohada": "401" if is_df else "411",
                    "type_flux": "ENTREE" if ((not is_df and ecart > 0) or (is_df and ecart < 0)) else "SORTIE",
                    "est_professionnel": True,
                    "montant_fcfa": abs(ecart),
                    "source_paiement": "CREDIT",
                    "statut_validation": "VALIDE_PME",
                }).execute()
        except Exception as e_mm:
            print(f"Erreur correction montant créance : {e_mm}")
        return (
            f"C'est corrigé : la fiche de {tiers_nom} passe de {_fmt_fcfa(old_init)} FCFA à {_fmt_fcfa(new_mnt)} FCFA "
            f"(reste actuel : {_fmt_fcfa(new_rest)} FCFA) et votre journal a été ajusté automatiquement."
        )

    return None


def appliquer_modification_creance_structuree(
    sp,
    entreprise_id: str,
    action: str,
    tiers_nom: str = "",
    nouveau_montant_fcfa: int = 0,
    nouvel_article: str = "",
    motif_texte: str = "",
) -> Optional[str]:
    """Point d'entrée direct pour l'Agent IA (utilise les arguments JSON structurés sans dépendre de mots-clés stricts)."""
    if not sp or not entreprise_id or not action:
        return None
    matched = _trouver_ligne_creance_ouverte(sp, entreprise_id, tiers_nom=tiers_nom, texte_libre=motif_texte)
    if not matched:
        return None
    return _executer_action_creance_row(
        sp,
        entreprise_id,
        matched,
        action_code=action,
        nouveau_montant_fcfa=nouveau_montant_fcfa,
        nouvel_article=nouvel_article,
        motif_texte=motif_texte,
    )


def gerer_modification_ou_annulation_creance(user_text: str, entreprise_id: str, sp) -> Optional[str]:
    """Gère les corrections de montant, corrections d'article, annulations (avoir), paiements par compensation/troc, et passages en perte irrécouvrable (651)."""
    if not sp or not entreprise_id or not user_text:
        return None
    clean = user_text.lower().strip()
    is_comp = any(k in clean for k in ("compensation", "en nature", "troc", "marchandise à la place", "marchandise a la place", "service à la place", "service a la place"))
    is_perte = any(k in clean for k in ("en perte", "irrécouvrable", "irrecouvrable", "perte sèche", "perte seche", "ne paiera jamais", "a disparu"))
    is_annul = any(k in clean for k in ("annule sa créance", "annule la créance", "annuler sa créance", "annuler la créance", "annule sa dette", "annule le crédit", "annuler le crédit", "m'a rendu", "ma rendu", "retour produit", "avoir sur"))
    is_mod_mnt = any(k in clean for k in ("finalement", "pas ", "au lieu de", "corrige le montant", "modifier le montant", "change le montant")) and any(k in clean for k in ("doit", "créance", "creance", "crédit", "credit", "dette"))
    is_mod_art = any(k in clean for k in ("change l'article", "change l article", "modifier l'article", "corrige l'article", "change le motif", "change l'objet"))
    if not (is_comp or is_perte or is_annul or is_mod_mnt or is_mod_art):
        return None

    matched = _trouver_ligne_creance_ouverte(sp, entreprise_id, tiers_nom="", texte_libre=clean)
    if not matched:
        return None

    if is_comp:
        return _executer_action_creance_row(sp, entreprise_id, matched, "COMPENSATION", motif_texte=user_text)
    if is_perte:
        return _executer_action_creance_row(sp, entreprise_id, matched, "IRRECOUVRABLE", motif_texte=user_text)
    if is_annul:
        return _executer_action_creance_row(sp, entreprise_id, matched, "ANNULER", motif_texte=user_text)
    if is_mod_art:
        m_art = re.search(r"\b(?:en|par|pour)\s+(.+)$", user_text.strip(), re.IGNORECASE)
        new_art = m_art.group(1).strip(" .,:;")[:120] if m_art else ""
        return _executer_action_creance_row(sp, entreprise_id, matched, "MODIFIER_ARTICLE", nouvel_article=new_art, motif_texte=user_text)
    if is_mod_mnt:
        from local_extractor import parse_montant_fcfa
        txt_before_pas = re.split(r"\b(?:pas|au\s+lieu\s+de)\b", user_text, maxsplit=1, flags=re.IGNORECASE)[0]
        new_mnt = int(round(float(parse_montant_fcfa(txt_before_pas) or 0)))
        return _executer_action_creance_row(sp, entreprise_id, matched, "MODIFIER_MONTANT", nouveau_montant_fcfa=new_mnt, motif_texte=user_text)
    return None


def generer_bilan_hebdo_creances(sp, entreprise_id: str) -> str:
    """Résumé vocal court (~10s) du samedi soir : nouvelles créances de la semaine, remboursements encaissés, et client le plus ancien à relancer."""
    if not sp or not entreprise_id:
        return "Aucune créance enregistrée cette semaine."
    from datetime import timedelta
    depuis_7j = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    try:
        all_rows = sp.table("dettes_creances").select("*").eq("entreprise_id", entreprise_id).eq("type", "CREANCE_CLIENT").execute().data or []
    except Exception:
        all_rows = []
    tot_nouvelles = 0
    tot_remb = 0
    ouvertes = []
    for r in all_rows:
        st = str(r.get("statut") or "").upper()
        if st == "ANNULE":
            continue
        dt_c = str(r.get("created_at") or "")[:10]
        if dt_c >= depuis_7j:
            tot_nouvelles += int(round(float(r.get("montant_initial_fcfa") or 0)))
        meta = parse_notes_carnet(r.get("notes"))
        for p in (meta.get("paiements") or []):
            if str(p.get("date") or "")[:10] >= depuis_7j:
                tot_remb += int(round(float(p.get("montant") or 0)))
        if st != "SOLDE" and int(round(float(r.get("montant_restant_fcfa") or 0))) > 0:
            ouvertes.append(r)

    if not ouvertes and tot_nouvelles == 0 and tot_remb == 0:
        return "Bilan créances de la semaine : aucune nouvelle créance et aucun impayé en cours. Tout est propre !"

    prio_txt = ""
    if ouvertes:
        ouvertes.sort(key=lambda x: str(x.get("created_at") or "9999"))
        oldest = ouvertes[0]
        prio_txt = f" Client le plus ancien à relancer en priorité : {oldest.get('tiers_nom')} ({_fmt_fcfa(int(round(float(oldest.get('montant_restant_fcfa') or 0))))} FCFA)."
    return (
        f"Point créances de la semaine : {_fmt_fcfa(tot_nouvelles)} FCFA de nouvelles créances accordées, "
        f"{_fmt_fcfa(tot_remb)} FCFA de remboursements encaissés.{prio_txt}"
    )


def parse_notes_carnet(notes_raw) -> dict:
    """Décode les métadonnées JSON stockées dans dettes_creances.notes (rétro-compatible texte brut)."""
    import json as _json
    if isinstance(notes_raw, dict):
        return dict(notes_raw)
    if isinstance(notes_raw, str) and notes_raw.strip():
        try:
            d = _json.loads(notes_raw)
            if isinstance(d, dict):
                return d
        except Exception:
            return {"motif": notes_raw.strip(), "paiements": [], "journal_inscrit": False}
    return {"motif": "", "paiements": [], "journal_inscrit": False}


def detecter_paiement_carnet(user_text: str, entreprise_id: str, sp) -> Optional[dict]:
    """
    Détecte quand le commerçant déclare qu'un client l'a payé ou qu'il a remboursé une dette fournisseur.
    Retourne les infos structurées pour demander sa PERMISSION avant de modifier le carnet.
    """
    if not sp or not entreprise_id or not user_text:
        return None
    clean = user_text.lower().strip()
    if any(k in clean for k in ["rédige", "redige", "écris", "ecris", "relance", "relancer"]):
        return None
    # Ne JAMAIS confondre une promesse future de paiement ("elle va me rembourser vendredi", "je vais la rembourser demain") avec un remboursement déjà effectué !
    if re.search(r"\b(?:vais?|allons|vont)\s+(?:me\s+|le\s+|la\s+|lui\s+|les\s+|nous\s+)?(?:rembourser|payer|r[ée]gler)\b", clean) or re.search(
        r"\b(?:doit|dois|devra)\s+(?:me\s+|le\s+|la\s+|lui\s+)?(?:rembourser|payer|r[ée]gler)\b|\b(?:remboursera|paiera|r[ée]glera)\b",
        clean,
    ):
        return None

    mots_remb = [
        "m'a remboursé", "m'a rembourse", "ma rembourse", "ma remboursé", "m’a remboursé", "m’a rembourse",
        "a remboursé", "a rembourse", "remboursement", "a payé sa dette", "a paye sa dette",
        "a regle sa dette", "a réglé sa dette", "m'a payé", "m'a paye", "ma paye", "ma payé",
        "m’a payé", "m’a paye", "m'a réglé", "m'a regle", "m'a versé", "m'a verse",
        "m'a donné", "m'a donne", "ma donne", "ma donné", "m’a donné", "m’a donne",
        "j'ai remboursé", "j'ai rembourse", "jai rembourse", "jai remboursé",
        "j'ai payé ma dette", "j'ai paye ma dette", "j'ai réglé ma dette", "j'ai regle ma dette",
        "payé son crédit", "paye son credit", "soldé sa dette", "solde sa dette",
        "soldé son crédit", "solde son credit", "acompte sur dette", "tranche sur dette"
    ]
    if not any(k in clean for k in mots_remb):
        return None

    from local_extractor import parse_montant_fcfa, detecter_source_paiement_explicite
    paiements_mixtes = extraire_paiements_mixtes(clean)
    if paiements_mixtes:
        montant = sum(p["montant"] for p in paiements_mixtes)
        source = paiements_mixtes[0]["source"]
        source_mentionnee = True
    else:
        montant = parse_montant_fcfa(clean)
        src_det, src_ok = detecter_source_paiement_explicite(clean)
        source = src_det if src_ok else ""
        source_mentionnee = bool(src_ok)

    # Chercher les fiches ouvertes en base et matcher par nom de tiers présent dans le message
    try:
        rows = (
            sp.table("dettes_creances")
            .select("*")
            .eq("entreprise_id", entreprise_id)
            .neq("statut", "SOLDE")
            .neq("statut", "ANNULE")
            .neq("statut", "IRRECOUVRABLE")
            .order("created_at", desc=True)
            .execute()
            .data or []
        )
    except Exception:
        rows = []

    if not rows:
        return None

    # Est-ce une dette fournisseur ou une créance client ?
    est_fournisseur_hint = any(k in clean for k in ["j'ai rembours", "jai rembours", "j'ai payé ma dette", "j'ai paye ma dette", "fournisseur", "ma dette"])
    est_client_hint = any(k in clean for k in ["m'a pay", "ma pay", "m’a pay", "m'a rembours", "ma rembours", "m'a vers", "m'a donn", "ma donn", "client", "sa dette", "son crédit", "son credit"])

    import unicodedata as _ud_pk
    def _norm_pk(s_pk: str) -> str:
        return "".join(c for c in _ud_pk.normalize("NFD", str(s_pk or "").lower()) if _ud_pk.category(c) != "Mn")
    clean_pk = _norm_pk(clean)
    # Sécurité HOMONYMES : collecter TOUS les matchs exacts puis partiels (insensible aux accents Éric == Eric)
    exact_matches = []
    token_matches = []
    for r in rows:
        tn = _norm_pk((r.get("tiers_nom") or "").strip())
        if not tn:
            continue
        if tn in clean_pk:
            exact_matches.append(r)
        else:
            tokens = [w for w in re.split(r"\s+", tn) if len(w) >= 3 and w not in {"oui", "ets", "chez", "mon", "client"}]
            if any(re.search(r"\b" + re.escape(tok) + r"\b", clean_pk) for tok in tokens):
                token_matches.append(r)

    matched = None
    if len(exact_matches) > 1:
        # Si l'utilisateur a donné le nom complet (ex. "Fatou Ndiaye") qui contient aussi un prénom plus court ("Fatou"),
        # privilégier le match exact le plus spécifique (le plus long) au lieu de demander une désambiguïsation inutile !
        max_len_em = max(len((r.get("tiers_nom") or "").strip()) for r in exact_matches)
        longest_em = [r for r in exact_matches if len((r.get("tiers_nom") or "").strip()) == max_len_em]
        if len(longest_em) == 1:
            exact_matches = longest_em

    if len(exact_matches) == 1:
        matched = exact_matches[0]
    elif len(exact_matches) > 1:
        return {
            "needs_tiers_choice": True,
            "is_homonyme": True,
            "montant_paiement_fcfa": int(round(float(montant or 0))),
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "paiements_mixtes": paiements_mixtes,
            "fiches": [
                {"id": r["id"], "tiers_nom": r.get("tiers_nom") or "Tiers", "reste": int(round(float(r.get("montant_restant_fcfa") or 0))), "type": r.get("type") or "CREANCE_CLIENT"}
                for r in exact_matches[:6]
            ],
        }
    elif len(token_matches) == 1:
        matched = token_matches[0]
    elif len(token_matches) > 1:
        return {
            "needs_tiers_choice": True,
            "is_homonyme": True,
            "montant_paiement_fcfa": int(round(float(montant or 0))),
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
            "paiements_mixtes": paiements_mixtes,
            "fiches": [
                {"id": r["id"], "tiers_nom": r.get("tiers_nom") or "Tiers", "reste": int(round(float(r.get("montant_restant_fcfa") or 0))), "type": r.get("type") or "CREANCE_CLIENT"}
                for r in token_matches[:6]
            ],
        }

    if not matched:
        cands = rows
        if est_fournisseur_hint and not est_client_hint:
            cands = [r for r in rows if r.get("type") == "DETTE_FOURNISSEUR"] or rows
        elif est_client_hint and not est_fournisseur_hint:
            cands = [r for r in rows if r.get("type") == "CREANCE_CLIENT"] or rows
        if len(cands) == 1:
            matched = cands[0]
        elif len(cands) > 1:
            return {
                "needs_tiers_choice": True,
                "is_homonyme": False,
                "montant_paiement_fcfa": int(round(float(montant or 0))),
                "source_paiement": source,
                "source_mentionnee": source_mentionnee,
                "paiements_mixtes": paiements_mixtes,
                "fiches": [
                    {
                        "id": r["id"],
                        "tiers_nom": r.get("tiers_nom") or "Tiers",
                        "reste": int(round(float(r.get("montant_restant_fcfa") or 0))),
                        "type": r.get("type") or "CREANCE_CLIENT",
                    }
                    for r in cands[:6]
                ],
            }

    if not matched:
        return None

    restant = int(round(float(matched.get("montant_restant_fcfa") or 0)))
    # Si le commerçant dit "Fatou a tout payé / a soldé sa dette" sans chiffre -> montant = restant complet
    if montant <= 0 and any(k in clean for k in ["tout pay", "tout rembours", "soldé", "solde", "entièrement", "entierement", "totalement"]):
        montant = restant

    if montant <= 0:
        return {
            "needs_montant": True,
            "dette_id": matched["id"],
            "type": matched.get("type") or "CREANCE_CLIENT",
            "tiers_nom": matched.get("tiers_nom") or "Tiers",
            "montant_initial_fcfa": int(round(float(matched.get("montant_initial_fcfa") or 0))),
            "montant_restant_fcfa": restant,
            "montant_paiement_fcfa": 0,
            "source_paiement": source,
            "source_mentionnee": source_mentionnee,
        }

    surplus = max(0, int(montant) - int(restant)) if (restant > 0 and montant > restant) else 0
    return {
        "dette_id": matched["id"],
        "type": matched.get("type") or "CREANCE_CLIENT",
        "tiers_nom": matched.get("tiers_nom") or "Tiers",
        "montant_initial_fcfa": int(round(float(matched.get("montant_initial_fcfa") or 0))),
        "montant_restant_fcfa": restant,
        "montant_paiement_fcfa": min(montant, restant) if restant > 0 else montant,
        "montant_saisi_fcfa": int(round(float(montant))),
        "surplus_fcfa": surplus,
        "source_paiement": source,
        "source_mentionnee": source_mentionnee,
        "paiements_mixtes": paiements_mixtes,
    }


def gerer_dette_creance_locale(user_text: str, entreprise_id: str, sp, sender_phone: str = "", on_carnet_created=None) -> Optional[str]:
    """
    Détecte et enregistre les créations de créances clients (411) et dettes fournisseurs (401)
    dans Supabase `dettes_creances` (Carnet) et constate l'écriture à crédit au Journal (source='CREDIT').
    Si sender_phone + on_carnet_created sont fournis, arme pending_preuve_tx pour rattacher un bon/reçu photo.
    """
    if not sp or not entreprise_id or not user_text:
        return None

    clean = user_text.lower().strip()
    if any(k in clean for k in ["rédige", "redige", "écris", "ecris", "message", "relance", "relancer"]):
        return None

    # Si plusieurs créances/dettes sont dictées dans le même message (2+ "me doit"/"je dois" ou 2+ montants),
    # laisser la main au moteur IA (dettes_liste) qui sait enregistrer TOUTES les fiches d'un seul coup !
    _nb_ops_multi = len(re.findall(r"\bme\s+doit\b|\bje\s+dois\b|\bdoit\s+\d", clean))
    _montants_multi = re.findall(r"\b\d{1,3}(?:[\s\.,]\d{3})+\b|\b\d{3,}\b|\b\d+\s*(?:k|mille)\b", clean)
    if _nb_ops_multi >= 2 or len(_montants_multi) >= 2:
        return None

    import json as _json
    from local_extractor import parse_montant_fcfa
    montant = parse_montant_fcfa(clean)
    motif, date_echeance = _extraire_motif_et_delai(user_text)
    today_str = datetime.now().strftime("%Y-%m-%d")
    date_echeance_passee = None
    if date_echeance and date_echeance < today_str:
        date_echeance_passee = date_echeance
        date_echeance = None

    # 1. Création de Créance Client (Un tiers me doit de l'argent)
    # Ex: 'Oui Fatou me doit 20k pour 1 sac de macaronis'
    m_creance = re.search(r'([A-Za-zÀ-ÿ\s\-\'’]{2,35})\s+me\s+doit\b', user_text, re.IGNORECASE)
    if m_creance and montant > 0:
        tiers_nom = _nettoyer_nom_tiers(m_creance.group(1))
        if not tiers_nom or tiers_nom.lower() in ("client", "un client", "quelqu'un", "quelquun", "on", "il", "elle"):
            return (
                f"⚠️ Pour enregistrer cette créance client de {_fmt_fcfa(montant)} FCFA, il me manque le nom du client et l'article ou l'objet.\n\n"
                "Redictez ou écrivez simplement le nom, le montant et l'article (exemple : Fatou Ndiaye me doit 25 000 pour 2 robes)."
            )
        if not motif:
            return (
                f"Pour enregistrer ce crédit client de {_fmt_fcfa(montant)} FCFA sur {tiers_nom}, il me manque encore l'article ou l'objet.\n\n"
                f"Redictez simplement la phrase complète (exemple : {tiers_nom} me doit {_fmt_fcfa(montant)} pour 2 sacs de riz)."
            )
        motif_eff = motif
        meta_notes = _json.dumps({
            "motif": motif_eff,
            "date_debut": today_str,
            "paiements": [],
            "date_cloture": None,
            "journal_creation_inscrit": True,
            "journal_inscrit": False,
        }, ensure_ascii=False)
        try:
            # Vérifier si ce client a déjà des créances ouvertes pour annoncer le cumul !
            ancien_cumul = 0
            try:
                prev_rows = sp.table("dettes_creances").select("montant_restant_fcfa, tiers_nom").eq("entreprise_id", entreprise_id).eq("type", "CREANCE_CLIENT").neq("statut", "SOLDE").neq("statut", "ANNULE").neq("statut", "IRRECOUVRABLE").execute().data or []
                for pr in prev_rows:
                    if (pr.get("tiers_nom") or "").strip().lower() == tiers_nom.strip().lower():
                        ancien_cumul += int(round(float(pr.get("montant_restant_fcfa") or 0)))
            except Exception:
                ancien_cumul = 0
            payload = {
                "entreprise_id": entreprise_id,
                "type": "CREANCE_CLIENT",
                "tiers_nom": tiers_nom,
                "montant_initial_fcfa": montant,
                "montant_restant_fcfa": montant,
                "frequence_relance_jours": 3,
                "statut": "EN_COURS",
                "notes": meta_notes,
            }
            if date_echeance:
                payload["date_echeance"] = date_echeance
            res_dc1 = sp.table("dettes_creances").insert(payload).execute()
            dette_id_1 = res_dc1.data[0].get("id") if (res_dc1 and res_dc1.data) else None
            tx_id_1 = None
            lib_411 = f"Créance client enregistrée (à crédit) - {tiers_nom} ({motif_eff})"
            # Constatation immédiate dans le Journal comptable (Compte 411 — À crédit)
            try:
                res_tx1 = sp.table("transactions").insert({
                    "entreprise_id": entreprise_id,
                    "date_operation": today_str,
                    "libelle": lib_411,
                    "compte_syscohada": "411",
                    "type_flux": "ENTREE",
                    "est_professionnel": True,
                    "montant_fcfa": int(round(montant)),
                    "source_paiement": "CREDIT",
                    "statut_validation": "VALIDE_PME",
                }).execute()
                tx_id_1 = res_tx1.data[0].get("id") if (res_tx1 and res_tx1.data) else None
            except Exception as e_jc1:
                print(f"Info écriture journal création créance 411 : {e_jc1}")
            if on_carnet_created and sender_phone:
                try:
                    on_carnet_created(sender_phone, "pending_preuve_tx", {
                        "tx_id": tx_id_1,
                        "dette_id": dette_id_1,
                        "is_carnet": True,
                        "libelle": lib_411,
                        "montant_fcfa": int(round(montant)),
                        "compte_syscohada": "411",
                        "source_paiement": "CREDIT",
                        "type_flux": "ENTREE",
                    })
                    if not date_echeance and dette_id_1:
                        on_carnet_created(sender_phone, "pending_date_echeance_carnet", {
                            "dette_ids": [dette_id_1],
                            "tiers_noms": [tiers_nom],
                            "type": "CREANCE_CLIENT",
                        })
                except Exception:
                    pass
            delai_txt = f"\n• Date prévue de remboursement : {date_echeance[8:10]}/{date_echeance[5:7]}/{date_echeance[0:4]} (rappel automatique le jour J)" if date_echeance else ""
            if date_echeance_passee:
                d_past_fr = f"{date_echeance_passee[8:10]}/{date_echeance_passee[5:7]}/{date_echeance_passee[0:4]}"
                ask_date_txt = f"\n\nAttention, le {d_past_fr} est déjà passé ! Donnez-moi une date à venir pour que je puisse programmer votre rappel, ou dites Pas de date."
            else:
                ask_date_txt = "" if date_echeance else "\n\nQuelle date de remboursement est prévue pour que je puisse vous le rappeler le jour J ?"
            motif_txt = f"\n• Motif / Article : {motif}" if motif else ""
            cumul_txt = (
                f"\nAvec les {_fmt_fcfa(ancien_cumul)} FCFA précédents, {tiers_nom} vous doit désormais {_fmt_fcfa(ancien_cumul + int(round(montant)))} FCFA au total."
                if ancien_cumul > 0
                else ""
            )
            return (
                "Créance client enregistrée dans votre Carnet Crédits Clients et inscrite au Journal."
                + cumul_txt
                + "\n\nRÉSUMÉ DE LA FICHE :\n"
                f"• Nom : {tiers_nom}\n"
                f"• Montant total : {_fmt_fcfa(montant)} FCFA\n"
                f"• Déjà payé : 0 FCFA\n"
                f"• Reste : {_fmt_fcfa(montant)} FCFA\n"
                f"• Date de début : {datetime.now().strftime('%d/%m/%Y')}{delai_txt}{motif_txt}\n\n"
                "La constatation est visible dans votre Journal. Chaque acompte ou règlement partiel reçu sera également inscrit immédiatement au Journal jusqu'au solde complet.\n\n"
                + generer_relance_justificatif_produit_ou_service(motif_eff, est_achat_ou_dette=False, compte="411")
                + ask_date_txt
            )
        except Exception as e:
            print(f"Erreur création créance locale : {e}")

    # 2. Création de Dette Fournisseur (Je dois de l'argent à un fournisseur / tiers)
    # Ex: 'Je dois 50 000 à Ets Diop pour 2 sacs de riz'
    # Ex: 'Je dois 20k à mon fournisseur d'eau minéral'
    # Ex: '20k fournisseur mabaye' ou 'fournisseur mabaye 20 000'
    mont_d = 0
    tiers_f = ""
    m_dette = re.search(r'je\s+dois\D*?(\d[\d\s\.,kK]{0,12})\D*?(?:à|a|chez)\s+([A-Za-zÀ-ÿ\s\-\'’]{2,45}?)(?:\s+pour\b|\s+avant\b|\s+d[ée]lai\b|$)', user_text, re.IGNORECASE)
    if m_dette:
        mont_d = parse_montant_fcfa(m_dette.group(1)) or montant
        tiers_f = _nettoyer_nom_tiers(m_dette.group(2))
    elif montant > 0 and not re.search(r'\b(?:pay[ée]|r[ée]gl[ée]|vers[ée]|achet[ée]|achat|wave|orange|esp[èe]ces|cash|liquide|virement)\b', clean):
        m_f1 = re.search(r'\bfournisseur\s+(?:de\s+|d[\'’])?([A-Za-zÀ-ÿ\s\-\'’]{2,35}?)(?:\s+\d|\s+pour\b|\s+avant\b|$)', user_text, re.IGNORECASE)
        if m_f1:
            cand_f = _nettoyer_nom_tiers(m_f1.group(1))
            if cand_f and cand_f.lower() not in ["dette", "credit", "crédit", "un", "le", "mon"]:
                mont_d = montant
                tiers_f = cand_f

    if mont_d > 0 and tiers_f:
        if True:
            if not motif:
                return (
                    f"Pour enregistrer cette dette de {_fmt_fcfa(mont_d)} FCFA envers {tiers_f}, il me manque encore la nature de l'achat.\n\n"
                    f"Redictez simplement la phrase complète (exemple : Je dois {_fmt_fcfa(mont_d)} à {tiers_f} pour cartons de marchandise)."
                )
            motif_eff_d = motif
            meta_notes = _json.dumps({
                "motif": motif_eff_d,
                "date_debut": today_str,
                "paiements": [],
                "date_cloture": None,
                "journal_creation_inscrit": True,
                "journal_inscrit": False,
            }, ensure_ascii=False)
            try:
                payload = {
                    "entreprise_id": entreprise_id,
                    "type": "DETTE_FOURNISSEUR",
                    "tiers_nom": tiers_f,
                    "montant_initial_fcfa": mont_d,
                    "montant_restant_fcfa": mont_d,
                    "frequence_relance_jours": 3,
                    "statut": "EN_COURS",
                    "notes": meta_notes,
                }
                if date_echeance:
                    payload["date_echeance"] = date_echeance
                res_dc2 = sp.table("dettes_creances").insert(payload).execute()
                dette_id_2 = res_dc2.data[0].get("id") if (res_dc2 and res_dc2.data) else None
                tx_id_2 = None
                lib_401 = f"Dette fournisseur enregistrée (à crédit) - {tiers_f} ({motif_eff_d})"
                # Constatation immédiate dans le Journal comptable (Compte 401 — À crédit)
                try:
                    res_tx2 = sp.table("transactions").insert({
                        "entreprise_id": entreprise_id,
                        "date_operation": today_str,
                        "libelle": lib_401,
                        "compte_syscohada": "401",
                        "type_flux": "SORTIE",
                        "est_professionnel": True,
                        "montant_fcfa": int(round(mont_d)),
                        "source_paiement": "CREDIT",
                        "statut_validation": "VALIDE_PME",
                    }).execute()
                    tx_id_2 = res_tx2.data[0].get("id") if (res_tx2 and res_tx2.data) else None
                except Exception as e_jc2:
                    print(f"Info écriture journal création dette 401 : {e_jc2}")
                if on_carnet_created and sender_phone:
                    try:
                        on_carnet_created(sender_phone, "pending_preuve_tx", {
                            "tx_id": tx_id_2,
                            "dette_id": dette_id_2,
                            "is_carnet": True,
                            "libelle": lib_401,
                            "montant_fcfa": int(round(mont_d)),
                            "compte_syscohada": "401",
                            "source_paiement": "CREDIT",
                            "type_flux": "SORTIE",
                        })
                        if not date_echeance and dette_id_2:
                            on_carnet_created(sender_phone, "pending_date_echeance_carnet", {
                                "dette_ids": [dette_id_2],
                                "tiers_noms": [tiers_f],
                                "type": "DETTE_FOURNISSEUR",
                            })
                    except Exception:
                        pass
                delai_txt = f"\n• Date prévue de règlement : {date_echeance[8:10]}/{date_echeance[5:7]}/{date_echeance[0:4]} (rappel automatique le jour J)" if date_echeance else ""
                if date_echeance_passee:
                    d_past_fr_d = f"{date_echeance_passee[8:10]}/{date_echeance_passee[5:7]}/{date_echeance_passee[0:4]}"
                    ask_date_txt_d = f"\n\nAttention, le {d_past_fr_d} est déjà passé ! Donnez-moi une date à venir pour que je puisse programmer votre rappel, ou dites Pas de date."
                else:
                    ask_date_txt_d = "" if date_echeance else "\n\nQuelle date d'échéance est prévue pour que je puisse vous le rappeler le jour J ?"
                motif_txt = f"\n• Motif / Article : {motif}" if motif else ""
                return (
                    "Dette fournisseur enregistrée dans votre Carnet Dettes Fournisseurs et inscrite au Journal.\n\n"
                    "RÉSUMÉ DE LA FICHE :\n"
                    f"• Nom : {tiers_f}\n"
                    f"• Montant total : {_fmt_fcfa(mont_d)} FCFA\n"
                    f"• Déjà payé : 0 FCFA\n"
                    f"• Reste : {_fmt_fcfa(mont_d)} FCFA\n"
                    f"• Date de début : {datetime.now().strftime('%d/%m/%Y')}{delai_txt}{motif_txt}\n\n"
                    "La constatation est visible dans votre Journal. Chaque acompte ou règlement partiel versé sera également inscrit immédiatement au Journal jusqu'au solde complet.\n\n"
                    + generer_relance_justificatif_produit_ou_service(motif_eff_d, est_achat_ou_dette=True, compte="401")
                    + ask_date_txt_d
                )
            except Exception as e:
                print(f"Erreur création dette locale : {e}")

    return None

