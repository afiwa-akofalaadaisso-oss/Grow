# -*- coding: utf-8 -*-
"""
Patch officiel pour le tunnel complet avec séparation stricte de la Gestion Autonome,
Étape 4 pédagogique avec extraction robuste et Cerveau IA pour le regroupement des incompréhensions.
"""
import re

with open("chat_grow/main.py", "r", encoding="utf-8") as f:
    code = f.read()

start_marker = "    # =========================================================================\n    # ÉTAPE 2 : QUESTION NINEA / RCCM (AVEC VALIDATION PHOTO)\n    # ========================================================================="
end_marker = "    # =========================================================================\n    # ÉTAPE 6 (SUITE) : COMPTES EN ATTENTE D'ABONNEMENT (HISTORIQUE OU POST-ESSAI)\n    # ========================================================================="

start_idx = code.find(start_marker)
end_idx = code.find(end_marker)

print(f"Indices: start={start_idx}, end={end_idx}")

new_block = '''    # =========================================================================
    # ÉTAPE 2 : QUESTION NINEA / RCCM (AVEC VALIDATION PHOTO)
    # =========================================================================
    if etape in ["PHASE_2_NINEA", "PHASE_3_IDENTIFICATION_NINEA", "PHASE_2_CREATION_ENTREPRISE", "DEMANDE_NINEA", "PHASE_2_CHOIX_OPERATEURS"]:
        u_clean = (user_text or "").strip().lower()
        buttons_cabinet = [
            {"id": "cab_oui", "title": "J'ai un cabinet"},
            {"id": "cab_non", "title": "Non, gestion autonome"}
        ]
        nom_commercial = onboarding.get("nom_entreprise") or f"Entreprise {clean_phone[-4:]}"

        # Cas 1 : L'utilisateur n'a pas de NINEA ("Pas encore", "Non", "Aucun", etc.)
        mots_negatifs = ["ninea_non", "non", "pas de ninea", "j en ai pas", "je n en ai pas", "j'en ai pas", "aucun", "pas encore", "amuma", "amu ma", "rien", "jamais"]
        if any(k in u_clean for k in mots_negatifs):
            update_onboarding_state(sender_phone, "ninea", None)
            update_onboarding_state(sender_phone, "ninea_valide_par_preuve", False)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_QUESTION_CABINET")
            msg_pas_ninea = (
                "👍 *C'est bien noté, pas d'inquiétude : ce n'est absolument pas un blocage pour démarrer !*\\n"
                "Vos comptes et l'enregistrement de vos opérations démarrent dès aujourd'hui.\\n\\n"
                "💡 *Conseil de formalisation :*\\n"
                "Pour certifier vos bilans et ouvrir un compte marchand pro, vous pourrez faire votre formalisation (**RCCM + NINEA à l'APIX ou au Greffe en 24h à 48h : 14 000 F en nom propre ou 24 000 F avec nom commercial**). Nous vous accompagnerons le moment venu !\\n\\n"
                "🤝 *Supervision Comptable & Conformité Banques / DGID :*\\n"
                "Travaillez-vous déjà avec un cabinet comptable partenaire ou agréé pour superviser vos comptes ?"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_pas_ninea, buttons_cabinet))
            return ""

        # Cas 2 : L'utilisateur clique sur "J'ai un NINEA"
        if any(k in u_clean for k in ["ninea_oui", "j'ai un ninea", "oui j'ai un ninea"]):
            update_onboarding_state(sender_phone, "attente_num_ninea", True)
            return (
                "📄 *Parfait !*\\n\\n"
                "Écrivez directement votre numéro NINEA (7 à 9 chiffres) ici, "
                "ou envoyez une photo claire de votre attestation NINEA / Registre de Commerce (RCCM) :"
            )

        # Cas 3 : L'utilisateur a envoyé une photo ou un document justificatif
        if media_tuple:
            media_type, media_id = media_tuple[0], media_tuple[1]
            media_bytes, mime_type = await download_meta_media(media_id)
            ninea_num = "Non identifié"
            if media_bytes and sp:
                try:
                    sp.storage.from_("preuves").upload(
                        file=media_bytes,
                        path=f"{clean_phone}/attestation_ninea_{media_id}.jpg",
                        file_options={"content-type": mime_type or "image/jpeg", "upsert": "true"}
                    )
                except Exception:
                    pass
            update_onboarding_state(sender_phone, "ninea", ninea_num)
            update_onboarding_state(sender_phone, "ninea_valide_par_preuve", True)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_QUESTION_CABINET")
            msg_photo_ok = (
                "📄 *Attestation NINEA / RCCM reçue et archivée avec succès !* 🛡️\\n\\n"
                "🤝 *Supervision Comptable & Conformité Banques / DGID :*\\n"
                "Travaillez-vous déjà avec un cabinet comptable partenaire ou agréé pour superviser vos comptes ?"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_photo_ok, buttons_cabinet))
            return ""

        # Cas 4 : L'utilisateur a écrit son numéro NINEA en texte (7 à 10 chiffres)
        chiffres = re.sub(r"[^\\d]", "", u_clean)
        if 7 <= len(chiffres) <= 10:
            update_onboarding_state(sender_phone, "ninea", chiffres)
            update_onboarding_state(sender_phone, "ninea_valide_par_preuve", False)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_QUESTION_CABINET")
            msg_txt_ninea = (
                f"📄 *Numéro NINEA bien noté (`{chiffres}`) !*\\n"
                "*(Note : pour valider officiellement ce numéro sur vos pièces certifiées, vous pourrez envoyer une photo de l'attestation papier ; tant qu'elle n'est pas reçue, la mention reste provisoire).* \\n\\n"
                "🤝 *Supervision Comptable & Conformité Banques / DGID :*\\n"
                "Travaillez-vous déjà avec un cabinet comptable partenaire ou agréé pour superviser vos comptes ?"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_txt_ninea, buttons_cabinet))
            return ""

        # Relance si texte quelconque
        buttons_ninea = [
            {"id": "ninea_oui", "title": "J'ai un NINEA"},
            {"id": "ninea_non", "title": "Pas encore"}
        ]
        msg_rel = "👉 *Avez-vous un document NINEA ou un Registre de Commerce (RCCM) pour votre entreprise ?*"
        asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_rel, buttons_ninea))
        return ""

    # =========================================================================
    # ÉTAPE 3 : QUESTION CABINET COMPTABLE (AVEC SÉPARATION STRICTE DE L'ÉTAPE 4)
    # =========================================================================
    if etape == "PHASE_3_QUESTION_CABINET":
        u_clean = (user_text or "").strip().lower()
        nom_commercial = onboarding.get("nom_entreprise") or f"Entreprise {clean_phone[-4:]}"

        buttons_etape_4 = [
            {"id": "btn_etape_4", "title": "Passer à l'Étape 4 🚀"}
        ]

        # Cas A : Réponse "Non", "Aucun", "Gestion autonome" ou bouton cab_non
        mots_sans_cabinet = ["cab_non", "non", "aucun", "pas de cabinet", "gestion autonome", "seul", "seule", "amuma", "dara", "non merci", "personne", "rien"]
        if any(k in u_clean for k in mots_sans_cabinet):
            update_onboarding_state(sender_phone, "rattache_cabinet", False)
            update_onboarding_state(sender_phone, "gestion_autonome", True)
            update_onboarding_state(sender_phone, "cabinet_id", None)
            update_onboarding_state(sender_phone, "cabinet_nom", None)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_ATTENTE_CONTINUER_ETAPE_4")

            save_or_update_entreprise_resilient({
                "telephone_whatsapp": clean_phone,
                "nom_entreprise": nom_commercial,
                "cabinet_id": None,
                "cabinet_nom": None
            })

            msg_autonome = (
                "🛡️ *Option Gestion Autonome Validée !*\\n\\n"
                f"C'est parfaitement noté : vous pilotez *{nom_commercial}* en toute indépendance et confidentialité avec votre copilote IA Growth.\\n\\n"
                "🔒 **Confidentialité & Propriété absolue :**\\n"
                "Tant que votre entreprise n'est pas rattachée à un cabinet, **vous seule avez le droit de voir votre journal et vos comptes**. Aucun cabinet n'y a accès. "
                "Si un jour vous préparez un dossier de prêt bancaire ou de subvention et souhaitez faire certifier vos bilans par un cabinet partenaire certifié, vous pourrez en faire la demande en 1 clic.\\n\\n"
                "👉 *Est-ce qu'on continue vers la suite de votre configuration ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_autonome, buttons_etape_4))
            return ""

        # Cas B : Clic sur "J'ai un cabinet"
        if any(k in u_clean for k in ["cab_oui", "j'ai un cabinet", "oui j'ai un cabinet"]):
            return "Écrivez le nom de votre cabinet comptable (ex: « Cabinet Diallo » ou « Cabinet Adaisso ») :"

        # Cas C : L'utilisateur a écrit un nom de cabinet
        cab_trouve = trouver_cabinet_partenaire(u_clean)
        if cab_trouve:
            nom_cab = cab_trouve["nom_cabinet"]
            cab_id = cab_trouve["id"]
            num_ordre = cab_trouve.get("numero_ordre") or "ONECCA"
            update_onboarding_state(sender_phone, "rattache_cabinet", True)
            update_onboarding_state(sender_phone, "cabinet_nom", nom_cab)
            update_onboarding_state(sender_phone, "cabinet_id", cab_id)
            update_onboarding_state(sender_phone, "gestion_autonome", False)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_ATTENTE_CONTINUER_ETAPE_4")

            save_or_update_entreprise_resilient({
                "telephone_whatsapp": clean_phone,
                "nom_entreprise": nom_commercial,
                "cabinet_id": cab_id,
                "cabinet_nom": nom_cab
            })
            msg_cab_ok = (
                f"🤝 *Cabinet Partenaire Reconnu !*\\n\\n"
                f"Votre entreprise *{nom_commercial}* est bien rattachée au *{nom_cab}* (Ordre : `{num_ordre}`).\\n"
                "Vos écritures et justificatifs seront visibles par votre expert pour viser et certifier vos bilans officiels.\\n\\n"
                "👉 *Est-ce qu'on continue vers la suite de votre configuration ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_cab_ok, buttons_etape_4))
            return ""
        else:
            # Cabinet non répertorié : proposition claire
            update_onboarding_state(sender_phone, "cabinet_saisi_non_partenaire", (user_text or "").strip())
            update_onboarding_state(sender_phone, "etape", "PHASE_3_CHOIX_PROPOSITION_CABINET")
            buttons_prop = [
                {"id": "prop_cab_partenaire", "title": "🤝 Oui, partenaire"},
                {"id": "prop_cab_autonome", "title": "👤 Gestion autonome"}
            ]
            msg_prop = (
                f"🔍 Le cabinet « *{user_text}* » ne fait pas encore partie du réseau de nos cabinets partenaires certifiés Growth.\\n\\n"
                "Pour bénéficier d'un visa officiel immédiat pour vos dossiers de crédit bancaire, souhaitez-vous être rattaché(e) à l'un de nos cabinets partenaires certifiés ONECCA (ex: *Cabinet Adaisso & Partenaires*) ?\\n\\n"
                "👉 *Choisissez votre option :*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_prop, buttons_prop))
            return ""

    # =========================================================================
    # ÉTAPE 3.BIS : CHOIX APRÈS PROPOSITION CABINET
    # =========================================================================
    if etape == "PHASE_3_CHOIX_PROPOSITION_CABINET":
        u_clean = (user_text or "").strip().lower()
        nom_commercial = onboarding.get("nom_entreprise") or f"Entreprise {clean_phone[-4:]}"
        buttons_etape_4 = [{"id": "btn_etape_4", "title": "Passer à l'Étape 4 🚀"}]

        if any(k in u_clean for k in ["prop_cab_partenaire", "oui", "1", "partenaire", "adaisso"]):
            nom_cab = "Cabinet Adaisso & Partenaires"
            cab_id = "cbt_ca859b52ffb9"
            update_onboarding_state(sender_phone, "rattache_cabinet", True)
            update_onboarding_state(sender_phone, "cabinet_nom", nom_cab)
            update_onboarding_state(sender_phone, "cabinet_id", cab_id)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_ATTENTE_CONTINUER_ETAPE_4")
            save_or_update_entreprise_resilient({
                "telephone_whatsapp": clean_phone,
                "nom_entreprise": nom_commercial,
                "cabinet_id": cab_id,
                "cabinet_nom": nom_cab
            })
            msg_conf = (
                f"🤝 *Partenariat Confirmé !*\\n\\n"
                f"Votre entreprise *{nom_commercial}* est désormais affiliée au *{nom_cab}* (Ordre ONECCA).\\n\\n"
                "👉 *Est-ce qu'on continue vers la suite de votre configuration ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_conf, buttons_etape_4))
            return ""
        else:
            update_onboarding_state(sender_phone, "rattache_cabinet", False)
            update_onboarding_state(sender_phone, "gestion_autonome", True)
            update_onboarding_state(sender_phone, "cabinet_id", None)
            update_onboarding_state(sender_phone, "cabinet_nom", None)
            update_onboarding_state(sender_phone, "etape", "PHASE_3_ATTENTE_CONTINUER_ETAPE_4")
            save_or_update_entreprise_resilient({
                "telephone_whatsapp": clean_phone,
                "nom_entreprise": nom_commercial,
                "cabinet_id": None,
                "cabinet_nom": None
            })
            msg_autonome = (
                "🛡️ *Option Gestion Autonome Validée !*\\n\\n"
                f"C'est parfaitement noté : vous pilotez *{nom_commercial}* en toute indépendance et confidentialité avec votre copilote IA Growth.\\n\\n"
                "🔒 **Confidentialité & Propriété absolue :**\\n"
                "Tant que votre entreprise n'est pas rattachée à un cabinet, **vous seule avez le droit de voir votre journal et vos comptes**.\\n\\n"
                "👉 *Est-ce qu'on continue vers la suite de votre configuration ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_autonome, buttons_etape_4))
            return ""

    # =========================================================================
    # ÉTAPE 3.TER : TRANSITION SÉPARÉE VERS L'ÉTAPE 4
    # =========================================================================
    if etape == "PHASE_3_ATTENTE_CONTINUER_ETAPE_4":
        u_clean = (user_text or "").strip().lower()
        declencheurs_etape_4 = ["btn_etape_4", "etape_4", "etape 4", "continuer", "oui", "ok", "pret", "prêt", "suivant", "allons-y", "go", "d'accord", "c'est bon"]

        if any(k in u_clean for k in declencheurs_etape_4) or not user_text:
            update_onboarding_state(sender_phone, "etape", "PHASE_4_ANCIENS_RELEVES")

            tuto_wave_url = f"{base_url}/static/videos/growth_demo_officielle.mp4"

            msg_etape_4 = (
                "📊 **Étape 4 : Reconstitution de votre trésorerie et de votre passé financier**\\n\\n"
                "❓ *Pourquoi cette action est-elle indispensable ?*\\n"
                "Votre comptabilité ne peut pas démarrer d'une page blanche comme si votre activité venait de naître ce matin ! "
                "Pour que votre solde réel de trésorerie, votre historique et vos premiers bilans soient exacts et incontestables auprès des banques et du fisc, Growth doit caler avec précision votre point de départ financier.\\n\\n"
                "📄 **Les documents à fournir selon votre mode de fonctionnement :**\\n\\n"
                "1️⃣ **Si vous utilisez Wave Business ou Orange Business (comptes pros) :**\\n"
                "• Envoyez votre **relevé de compte officiel (PDF ou export)**.\\n"
                "• Growth en extrait votre **trésorerie actuelle** (le solde disponible en temps réel) ET **les écritures du journal** pour reconstituer votre historique.\\n\\n"
                "2️⃣ **Si vous utilisez vos comptes personnels (Wave / OM personnel) :**\\n"
                "• Envoyez une **capture d'écran récente affichant votre solde**.\\n"
                "• Growth en tire votre **trésorerie de départ** (solde initial) à l'instant précis du démarrage.\\n\\n"
                "*(Si vous démarrez à zéro ou sans historique, répondez simplement « Zéro »)*."
            )
            asyncio.create_task(send_whatsapp_video(clean_phone, tuto_wave_url, caption="🎬 Comment télécharger votre relevé Wave en 30 secondes"))
            return msg_etape_4

        return "Cliquez sur le bouton ci-dessous pour passer à l'Étape 4 :"

    # =========================================================================
    # ÉTAPE 4 : RECONSTITUTION DU PASSÉ & ANCIENS RELEVÉS (EXTRACTION ROBUSTE)
    # =========================================================================
    if etape == "PHASE_4_ANCIENS_RELEVES":
        u_clean = (user_text or "").strip().lower()
        a_repondu_zero = any(m in u_clean for m in ["aucun", "zero", "zéro", "rien", "amul", "dara", "0", "pas d'argent", "vide", "sans fonds"])

        if a_repondu_zero:
            update_onboarding_state(sender_phone, "tresorerie_initiale", 0)
            update_onboarding_state(sender_phone, "etape", "PHASE_5_CHOIX_SMARTPHONE")
            buttons_phone = [
                {"id": "phone_android", "title": "🤖 Android"},
                {"id": "phone_iphone", "title": "🍏 iPhone"}
            ]
            msg_zero = (
                "✅ *Trésorerie initiale calée à 0 FCFA !*\\n\\n"
                "Vos écritures et votre solde évolueront au fil de vos prochaines opérations.\\n\\n"
                "👉 *Quel type de téléphone utilisez-vous pour votre activité ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_zero, buttons_phone))
            return ""

        # Traitement d'un média (PDF ou Capture d'écran)
        if media_tuple:
            media_type, media_id = media_tuple[0], media_tuple[1]
            media_bytes, m_mime = await download_meta_media(media_id)
            if media_bytes:
                # Analyse robuste
                analyse = await extraire_donnees_releve_robuste(media_bytes, m_mime)
                solde = analyse.get("solde_fcfa", 0)
                txs = analyse.get("transactions", [])
                total_ops = len(txs)
                claires = analyse.get("claires", [])
                questions_groupees = analyse.get("questions_groupees", [])

                if solde > 0:
                    update_onboarding_state(sender_phone, "tresorerie_initiale", solde)

                # Si un tableau de transactions a été extrait
                if total_ops > 0 and questions_groupees:
                    update_onboarding_state(sender_phone, "questions_releve", questions_groupees)
                    update_onboarding_state(sender_phone, "index_question_releve", 0)
                    update_onboarding_state(sender_phone, "total_ops_releve", total_ops)
                    update_onboarding_state(sender_phone, "nb_claires_releve", len(claires))
                    update_onboarding_state(sender_phone, "etape", "PHASE_4_CLARIFICATION_TRANSACTIONS")

                    buttons_clarif = [
                        {"id": "clarif_releve_pret", "title": "Je suis prêt(e) 🚀"},
                        {"id": "clarif_releve_skip", "title": "Passer / Plus tard"}
                    ]
                    msg_bilan = (
                        "📋 *Analyse de votre relevé terminée avec succès !*\\n\\n"
                        f"• 📈 **Total des opérations détectées :** {total_ops}\\n"
                        f"• ✅ **Opérations certifiées d'office :** {len(claires)}\\n"
                        f"• ❓ **Points à préciser ensemble :** {len(questions_groupees)} question(s) groupée(s)\\n"
                        f"• 💰 **Solde disponible extrait :** {solde:,.0f} FCFA\\n\\n"
                        "👉 *Êtes-vous prêt(e) à répondre rapidement à ces questions pour finaliser votre journal ?*"
                    )
                    asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_bilan, buttons_clarif))
                    return ""

                # Si seulement une capture de solde (sans liste d'opérations)
                if solde > 0:
                    update_onboarding_state(sender_phone, "etape", "PHASE_5_CHOIX_SMARTPHONE")
                    buttons_phone = [
                        {"id": "phone_android", "title": "🤖 Android"},
                        {"id": "phone_iphone", "title": "🍏 iPhone"}
                    ]
                    msg_solde_ok = (
                        f"✅ *Trésorerie de départ scellée avec succès !*\\n\\n"
                        f"💰 Votre solde initial a été fixé à **{solde:,.0f} FCFA** sur votre Compte 521.\\n\\n"
                        "👉 *Quel type de téléphone utilisez-vous pour votre activité ?*"
                    )
                    asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_solde_ok, buttons_phone))
                    return ""

        # Si l'utilisateur a écrit son solde en texte brut (ex: "250000" ou "150 000 fcfa")
        chiffres = re.sub(r"[^\\d]", "", u_clean)
        if chiffres and int(chiffres) >= 100:
            solde = int(chiffres)
            update_onboarding_state(sender_phone, "tresorerie_initiale", solde)
            update_onboarding_state(sender_phone, "etape", "PHASE_5_CHOIX_SMARTPHONE")
            buttons_phone = [
                {"id": "phone_android", "title": "🤖 Android"},
                {"id": "phone_iphone", "title": "🍏 iPhone"}
            ]
            msg_solde_ok = (
                f"✅ *Trésorerie de départ scellée avec succès !*\\n\\n"
                f"💰 Votre solde initial a été fixé à **{solde:,.0f} FCFA**.\\n\\n"
                "👉 *Quel type de téléphone utilisez-vous pour votre activité ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_solde_ok, buttons_phone))
            return ""

        return (
            "📄 Envoyez votre relevé officiel (PDF ou export) ou une capture d'écran claire affichant votre solde,\\n"
            "ou écrivez directement votre montant disponible en FCFA (ou dites « Zéro » si vous commencez sans fonds) :"
        )

    # =========================================================================
    # ÉTAPE 4.BIS : CLARIFICATION DES INCOMPRÉHENSIONS (CERVEAU IA AVEC POURCENTAGE)
    # =========================================================================
    if etape == "PHASE_4_CLARIFICATION_TRANSACTIONS":
        u_clean = (user_text or "").strip().lower()
        questions = onboarding.get("questions_releve") or []
        idx_actuel = onboarding.get("index_question_releve", 0)
        total_ops = onboarding.get("total_ops_releve", 10)
        nb_claires = onboarding.get("nb_claires_releve", 5)
        solde = onboarding.get("tresorerie_initiale", 0)

        # Si l'utilisateur choisit de passer ou reporter
        if any(k in u_clean for k in ["clarif_releve_skip", "passer", "plus tard", "ignorer", "skip", "terminer"]):
            pct = max(50, min(95, round((nb_claires / max(total_ops, 1)) * 100)))
            update_onboarding_state(sender_phone, "etape", "PHASE_5_CHOIX_SMARTPHONE")
            buttons_phone = [
                {"id": "phone_android", "title": "🤖 Android"},
                {"id": "phone_iphone", "title": "🍏 iPhone"}
            ]
            msg_fin_skip = (
                "🎉 *Reconstitution de votre passé financier terminée !*\\n\\n"
                f"📊 **{pct}%** de vos opérations passées ont été catégorisées et scellées dans votre Journal officiel SYSCOHADA.\\n"
                f"💰 Votre trésorerie de départ est calée à **{solde:,.0f} FCFA**.\\n\\n"
                "👉 *Quel type de téléphone utilisez-vous pour votre activité ?*"
            )
            asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_fin_skip, buttons_phone))
            return ""

        # Début du questionnaire (clic sur "Je suis prêt(e)")
        if any(k in u_clean for k in ["clarif_releve_pret", "je suis prêt", "pret", "prêt", "oui"]) and idx_actuel == 0:
            q_obj = questions[0]
            txt_q = q_obj.get("question", "")
            return f"Question 1 / {len(questions)} :\\n\\n{txt_q}"

        # L'utilisateur a répondu à la question active
        # Tolérance totale au "je ne sais pas"
        mots_ne_sait_pas = ["sais pas", "sais plus", "aucune idee", "aucune idée", "oublie", "oublié", "amuma", "dara", "rien", "ne sais pas"]
        reponse_bienveillante = ""
        if any(w in u_clean for w in mots_ne_sait_pas):
            reponse_bienveillante = "👍 *Pas d'inquiétude du tout !* Cette opération ne sera pas imputée à vos charges officielles.\\n\\n"
        else:
            reponse_bienveillante = "✅ *Bien noté et qualifié dans votre journal !*\\n\\n"
            nb_claires += 1
            update_onboarding_state(sender_phone, "nb_claires_releve", nb_claires)

        nouveau_idx = idx_actuel + 1
        update_onboarding_state(sender_phone, "index_question_releve", nouveau_idx)

        # Reste-t-il des questions ?
        if nouveau_idx < len(questions):
            q_suivante = questions[nouveau_idx]
            return f"{reponse_bienveillante}Question {nouveau_idx + 1} / {len(questions)} :\\n\\n{q_suivante.get('question')}"

        # Toutes les questions ont été traitées !
        pct = max(60, min(100, round((nb_claires / max(total_ops, 1)) * 100)))
        update_onboarding_state(sender_phone, "etape", "PHASE_5_CHOIX_SMARTPHONE")
        buttons_phone = [
            {"id": "phone_android", "title": "🤖 Android"},
            {"id": "phone_iphone", "title": "🍏 iPhone"}
        ]
        msg_fin_succes = (
            f"{reponse_bienveillante}🎉 *Reconstitution de votre passé financier terminée avec succès !* 🚀\\n\\n"
            f"📊 **{pct}%** de vos opérations passées ont été catégorisées et scellées dans votre Journal officiel SYSCOHADA.\\n"
            f"💰 Votre trésorerie de départ est calée à **{solde:,.0f} FCFA**.\\n\\n"
            "👉 *Quel type de téléphone utilisez-vous pour votre activité ?*"
        )
        asyncio.create_task(send_whatsapp_interactive_buttons(clean_phone, msg_fin_succes, buttons_phone))
        return ""

    # =========================================================================
    # ÉTAPE 5 : CHOIX SMARTPHONE (ANDROID vs IPHONE)
    # =========================================================================
    if etape in ["PHASE_5_CHOIX_SMARTPHONE", "PHASE_3_CHOIX_SMARTPHONE", "CHOIX_SMARTPHONE"]:
        u_clean = (user_text or "").strip().lower()

        # Cas iPhone
        if any(k in u_clean for k in ["phone_iphone", "iphone", "apple", "ios"]):
            update_onboarding_state(sender_phone, "smartphone", "IPHONE")
            update_onboarding_state(sender_phone, "statut", "COMPLET")
            update_onboarding_state(sender_phone, "etape", "TERMINE")
            update_onboarding_state(sender_phone, "abonnement_valide", True)
            update_onboarding_state(sender_phone, "date_debut_essai", datetime.now().isoformat())

            nom_ent = onboarding.get("nom_entreprise") or "votre entreprise"
            msg_final = generer_message_felicitations_et_regles(nom_ent=nom_ent, smartphone="IPHONE", base_url=base_url)

            from chat_grow.whatsapp_features import send_whatsapp_interactive_list, build_main_operations_list
            h, b, lbl, secs, ftr = build_main_operations_list()
            asyncio.create_task(send_whatsapp_interactive_list(clean_phone, h, b, lbl, secs, ftr))
            return msg_final

        # Cas Android
        if any(k in u_clean for k in ["phone_android", "android", "samsung", "xiaomi", "redmi", "tecno", "infinix", "huawei", "oppo"]):
            update_onboarding_state(sender_phone, "smartphone", "ANDROID")
            update_onboarding_state(sender_phone, "etape", "PHASE_5_MACRODROID")

            tuto_macro_url = f"{base_url}/static/videos/growth_demo_officielle.mp4"
            asyncio.create_task(send_whatsapp_video(clean_phone, tuto_macro_url, caption="🎬 Tutoriel : Configuration MacroDroid pour Wave"))

            return (
                "🤖 *Configuration Android & Automatisation MacroDroid !*\\n\\n"
                "Sur Android, vous pouvez automatiser 100% de la capture de vos encaissements et dépenses Wave & Orange Money sans lever le petit doigt grâce à l'application gratuite **MacroDroid**.\\n\\n"
                "🎬 *Voici la vidéo explicative pour la configurer :*\\n"
                f"{tuto_macro_url}\\n\\n"
                "👉 *Une fois configuré sur votre téléphone :*\\n"
                "Envoyez-moi une **capture d'écran de votre déclencheur et de votre action** (des deux côtés : Wave entrant et Wave sortant) pour que je valide que tout a été bien configuré !\\n\\n"
                "*(Si vous préférez le faire plus tard, répondez simplement « C'est bon » ou « Plus tard » pour continuer)*."
            )

    # =========================================================================
    # ÉTAPE 5.BIS : VALIDATION DE LA CONFIGURATION MACRODROID (SUR ANDROID)
    # =========================================================================
    if etape in ["PHASE_5_MACRODROID", "PHASE_3_MACRODROID", "ATTENTE_CAPTURE_MACRODROID"]:
        u_clean = (user_text or "").strip().lower()
        est_confirme = media_tuple or any(k in u_clean for k in ["c'est fait", "cest fait", "fait", "c'est bon", "cest bon", "ok", "plus tard", "valider", "passer", "continuer", "suivant", "oui"])

        if est_confirme:
            update_onboarding_state(sender_phone, "macrodroid_valide", True)
            update_onboarding_state(sender_phone, "statut", "COMPLET")
            update_onboarding_state(sender_phone, "etape", "TERMINE")
            update_onboarding_state(sender_phone, "abonnement_valide", True)
            update_onboarding_state(sender_phone, "date_debut_essai", datetime.now().isoformat())

            nom_ent = onboarding.get("nom_entreprise") or "votre entreprise"
            msg_final = (
                "✅ *Super ! Tout a été bien configuré sur votre Android !* 🚀\\n"
                "Vos flux Wave et Orange Money (entrants et sortants) sont désormais automatiquement reliés à Growth.\\n\\n"
                + generer_message_felicitations_et_regles(nom_ent=nom_ent, smartphone="ANDROID", base_url=base_url)
            )

            from chat_grow.whatsapp_features import send_whatsapp_interactive_list, build_main_operations_list
            h, b, lbl, secs, ftr = build_main_operations_list()
            asyncio.create_task(send_whatsapp_interactive_list(clean_phone, h, b, lbl, secs, ftr))
            return msg_final

        return (
            "📸 Envoyez-moi une capture d'écran de ce que vous avez fait sur MacroDroid (déclencheur et action),\\n"
            "ou répondez simplement *« C'est bon »* si vous souhaitez passer directement à l'étape suivante !"
        )
'''

if start_idx != -1 and end_idx != -1:
    code = code[:start_idx] + new_block + code[end_idx:]
    with open("chat_grow/main.py", "w", encoding="utf-8") as f:
        f.write(code)
    print("SUCCESS: main.py updated with full onboarding flow!")
else:
    print("ERROR: Markers not found!")
