# ==============================================================================
# PORTAILS PARTENAIRES LECTURE SEULE : BAILLEURS / COHORTE PME & BANQUE BCEAO
# ==============================================================================

@app.get("/portail-bailleur", response_class=HTMLResponse)
async def serve_portail_bailleur():
    html_path = os.path.join(TEMPLATES_DIR, "portail_bailleur.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Portail Bailleurs en cours d'initialisation</h1>", status_code=200)


@app.get("/portail-banque", response_class=HTMLResponse)
async def serve_portail_banque():
    html_path = os.path.join(TEMPLATES_DIR, "portail_banque.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>Portail Banque en cours d'initialisation</h1>", status_code=200)


@app.get("/api/partenaires/bilan-pdf")
async def api_partenaires_bilan_pdf(phone: str = ""):
    """Génère et sert le Bilan Officiel SYSCOHADA PDF (Lecture seule) pour le Portail Banque / Audit."""
    from chat_grow.pdf_generator import generer_bilan_pdf
    clean_p = re.sub(r"\D", "", str(phone or ""))
    sp = get_supabase()
    if not sp or not clean_p:
        return JSONResponse({"error": "Numéro PME requis."}, status_code=400)
    ent = get_or_create_entreprise(sp, clean_p) or {}
    ent_id = ent.get("id")
    txs = sp.table("transactions").select("*").eq("entreprise_id", ent_id).order("date_operation", desc=True).execute().data or [] if ent_id else []
    pdf_path = generer_bilan_pdf(ent, ecritures=txs)
    return FileResponse(pdf_path, media_type="application/pdf", filename=os.path.basename(pdf_path))


@app.post("/api/partenaires/autorisation-banque")
async def api_toggle_autorisation_banque(request: Request):
    """Active ou révoque le consentement d'accès Banque (Lecture seule) sur un dossier PME."""
    body = await request.json()
    ent_id = str(body.get("entreprise_id") or "").strip()
    autorise = bool(body.get("autorise", True))
    sp = get_supabase()
    if not sp or not ent_id:
        return JSONResponse({"error": "entreprise_id requis."}, status_code=400)
    res = sp.table("entreprises").select("id,donnees_onboarding").eq("id", ent_id).limit(1).execute()
    if not res.data:
        return JSONResponse({"error": "Entreprise introuvable."}, status_code=404)
    ob = res.data[0].get("donnees_onboarding") or {}
    if not isinstance(ob, dict):
        ob = {}
    ob["autorisation_banque"] = autorise
    ob["autorisation_banque_date"] = datetime.now().strftime("%d/%m/%Y à %H:%M") if autorise else None
    sp.table("entreprises").update({"donnees_onboarding": ob}).eq("id", ent_id).execute()
    return {"status": "ok", "autorise": autorise, "date": ob.get("autorisation_banque_date")}


@app.get("/api/partenaires/cohorte")
async def api_partenaires_cohorte():
    """
    Agrège les indicateurs réels de cohorte PME (Lecture seule) pour :
    - Bailleurs / Fonds / Programmes PME
    - Banques / Analystes Crédit (Trésorerie par canal + évolution mensuelle 3-12m, Bilan & Visa,
      CAF & ratio 33% BCEAO, Carnet Dettes 401 & Créances 411 détaillés, Sondage grosses pièces SHA-256, NINEA/RCCM, Consentement PME).
    """
    from chat_grow.visa_manager import load_demandes_visa
    sp = get_supabase()
    if not sp:
        return {"kpis": {}, "pmes": []}

    ents = sp.table("entreprises").select("*").execute().data or []
    all_txs = sp.table("transactions").select("*").execute().data or []
    all_prvs = []
    try:
        all_prvs = sp.table("preuves_numeriques").select("transaction_id,url_fichier,hash_sha256").execute().data or []
    except Exception:
        all_prvs = []
    all_dc = []
    try:
        all_dc = sp.table("dettes_creances").select("*").neq("statut", "SOLDE").execute().data or []
    except Exception:
        all_dc = []
    demandes_visa = load_demandes_visa() or []

    prv_by_tx = {}
    for pr in all_prvs:
        tid = pr.get("transaction_id")
        if tid and tid not in prv_by_tx:
            prv_by_tx[tid] = pr

    txs_by_ent = {}
    for t in all_txs:
        txs_by_ent.setdefault(t.get("entreprise_id"), []).append(t)

    dc_by_ent = {}
    for d in all_dc:
        dc_by_ent.setdefault(d.get("entreprise_id"), []).append(d)

    visa_by_phone = {}
    for v in demandes_visa:
        vp = re.sub(r"\D", "", str(v.get("telephone") or ""))
        if vp and vp not in visa_by_phone:
            visa_by_phone[vp] = v

    pmes_out = []
    tot_ca_cohorte = 0
    nb_formalisees = 0
    nb_viables = 0
    sum_disc = 0

    for e in ents:
        eid = e.get("id")
        nom = (e.get("nom_entreprise") or "").strip()
        if not nom or nom.lower() in ["entreprise test", "nouvelle entreprise"]:
            continue
        ob = e.get("donnees_onboarding") or {}
        if not isinstance(ob, dict):
            ob = {}
        phone_clean = re.sub(r"\D", "", str(e.get("telephone_whatsapp") or ""))
        ninea = str(e.get("ninea") or ob.get("ninea") or "").strip()
        rccm = str(e.get("rccm") or ob.get("registre_commerce") or "").strip()
        est_formalise = bool(ninea and len(re.sub(r"\D", "", ninea)) >= 6 and "cours" not in ninea.lower() and "non" not in ninea.lower())

        etxs = txs_by_ent.get(eid, [])
        recettes, charges, perso_104 = 0, 0, 0
        wave_p, om_p, wave_b, om_b, esp_p = 0, 0, 0, 0, 0
        nb_valides = 0
        dates_obs = []
        monthly_map = {}
        top_pieces = []

        for t in etxs:
            mnt = int(round(float(t.get("montant_fcfa") or 0)))
            flux = str(t.get("type_flux") or "ENTREE").upper()
            cpt = str(t.get("compte_syscohada") or "").strip()
            raw_lib = str(t.get("libelle") or "").lower()
            src = str(t.get("source_paiement") or "WAVE").upper()
            est_pro = t.get("est_professionnel", True)
            if isinstance(est_pro, int):
                est_pro = bool(est_pro)

            delta = mnt if flux == "ENTREE" else -mnt
            if "WAVE_BUSINESS" in src or "WAVE BUSINESS" in src:
                wave_b += delta
            elif "ORANGE_BUSINESS" in src or "ORANGE BUSINESS" in src or "OM_BUSINESS" in src:
                om_b += delta
            elif "ORANGE" in src or "OM" in src or "MAXIT" in src or "MAX_IT" in src or "MAX IT" in src:
                om_p += delta
            elif "ESPEC" in src or "CAISSE" in src or "CASH" in src:
                esp_p += delta
            else:
                wave_p += delta

            if str(t.get("statut_validation") or "").upper() in ["VALIDE_PME", "VALIDE_COMPTABLE"]:
                nb_valides += 1

            d_s = str(t.get("date_operation") or t.get("created_at") or "")[:10]
            ym = d_s[:7] if (len(d_s) >= 7 and d_s[4] == "-") else datetime.now().strftime("%Y-%m")
            if len(d_s) == 10 and d_s[4] == "-":
                dates_obs.append(d_s)

            pr = prv_by_tx.get(t.get("id"))
            if pr and pr.get("url_fichier"):
                top_pieces.append({
                    "libelle": t.get("libelle") or "Pièce",
                    "montant": mnt,
                    "date": d_s,
                    "compte": cpt,
                    "url": pr.get("url_fichier"),
                    "hash": pr.get("hash_sha256") or "",
                })

            is_virement = cpt.startswith("585") or "sweep" in raw_lib or "balayage" in raw_lib or "virement" in raw_lib
            is_solde_init = cpt.startswith("521") or cpt.startswith("571") or "solde initial" in raw_lib
            is_perso = cpt.startswith("104") or cpt.startswith("108") or (est_pro is False)

            if is_virement or is_solde_init:
                continue

            m_entry = monthly_map.setdefault(ym, {"mois": ym, "recettes": 0, "charges": 0, "perso": 0})
            if is_perso:
                perso_104 += mnt
                m_entry["perso"] += mnt
            elif flux == "ENTREE" or cpt.startswith("7"):
                recettes += mnt
                m_entry["recettes"] += mnt
            elif flux == "SORTIE":
                charges += mnt
                m_entry["charges"] += mnt

        treso_net = wave_p + om_p + wave_b + om_b + esp_p
        flux_mensuels = sorted(monthly_map.values(), key=lambda x: x["mois"])[-12:]
        for fm in flux_mensuels:
            fm["net"] = fm["recettes"] - fm["charges"] - fm["perso"]

        nb_jours = 1
        if len(dates_obs) >= 2:
            try:
                nb_jours = max(1, (datetime.strptime(max(dates_obs), "%Y-%m-%d") - datetime.strptime(min(dates_obs), "%Y-%m-%d")).days + 1)
            except Exception:
                nb_jours = 1
        mois_obs = max(1.0, nb_jours / 30.0)

        res_net = recettes - charges
        marge_pct = round((res_net / recettes) * 100, 1) if recettes > 0 else 0.0
        discipline_pct = int(round((nb_valides / len(etxs)) * 100)) if etxs else 0
        est_viable = res_net > 0

        excedent_caf = max(0, recettes - charges - perso_104)
        caf_m = int(excedent_caf / mois_obs) if excedent_caf > 0 else 0
        mens_33 = int(caf_m * 0.33)
        r_m = 0.12 / 12.0
        cap_12 = int(mens_33 * (1 - (1 + r_m) ** (-12)) / r_m) if mens_33 > 0 else 0
        cap_24 = int(mens_33 * (1 - (1 + r_m) ** (-24)) / r_m) if mens_33 > 0 else 0

        edc = dc_by_ent.get(eid, [])
        dettes_list = []
        creances_list = []
        for x in edc:
            item_dc = {
                "tiers": x.get("tiers_nom") or "Tiers",
                "initial": int(round(float(x.get("montant_initial_fcfa") or 0))),
                "restant": int(round(float(x.get("montant_restant_fcfa") or 0))),
                "echeance": x.get("date_echeance") or "Non définie",
                "statut": x.get("statut") or "EN_COURS",
            }
            if x.get("type") == "DETTE_FOURNISSEUR":
                dettes_list.append(item_dc)
            else:
                creances_list.append(item_dc)

        dettes_401 = sum(x["restant"] for x in dettes_list)
        creances_411 = sum(x["restant"] for x in creances_list)

        pts_tr = 30 if excedent_caf >= 500000 else (22 if excedent_caf >= 200000 else (14 if excedent_caf >= 50000 else (6 if excedent_caf > 0 else 0)))
        pts_mg = 25 if marge_pct >= 25 else (18 if marge_pct >= 15 else (10 if marge_pct > 0 else 0))
        pts_dc = int((discipline_pct / 100.0) * 25)
        pts_hs = 20 if nb_jours >= 90 else (12 if nb_jours >= 30 else (6 if len(etxs) >= 5 else 2))
        score_cr = min(100, pts_tr + pts_mg + pts_dc + pts_hs) if etxs else 0
        grade = "A+" if score_cr >= 85 else ("A" if score_cr >= 70 else ("B" if score_cr >= 55 else "C"))

        v_info = visa_by_phone.get(phone_clean) or {}
        bilan_visa = {
            "statut": v_info.get("statut") or "NON_DEMANDE",
            "visa_reference": v_info.get("visa_reference") or "",
            "signataire": v_info.get("signataire") or v_info.get("cabinet_nom") or ob.get("cabinet_nom") or "Cabinet Partenaire",
            "date_approbation": v_info.get("date_approbation") or v_info.get("date_demande") or "",
            "pdf_url": f"/api/partenaires/bilan-pdf?phone={phone_clean}" if phone_clean else "",
        }

        tot_ca_cohorte += recettes
        if est_formalise:
            nb_formalisees += 1
        if est_viable:
            nb_viables += 1
        sum_disc += discipline_pct

        top_pieces.sort(key=lambda x: x["montant"], reverse=True)
        pmes_out.append({
            "id": eid,
            "nom": nom,
            "telephone": phone_clean,
            "secteur": e.get("secteur_activite") or ob.get("activite_principale") or "Commerce & Services",
            "adresse": e.get("adresse") or "Dakar, Sénégal",
            "ninea": ninea or "En cours",
            "rccm": rccm or "Non renseigné",
            "est_formalise": est_formalise,
            "autorisation_banque": bool(ob.get("autorisation_banque", True)),
            "autorisation_banque_date": ob.get("autorisation_banque_date") or "",
            "recettes": recettes,
            "charges": charges,
            "perso_104": perso_104,
            "resultat_net": res_net,
            "marge_pct": marge_pct,
            "tresorerie": treso_net,
            "tresorerie_canaux": {
                "wave": wave_p,
                "orange": om_p,
                "wave_business": wave_b,
                "orange_business": om_b,
                "especes": esp_p,
                "total": treso_net,
            },
            "flux_mensuels": flux_mensuels,
            "nb_operations": len(etxs),
            "discipline_pct": discipline_pct,
            "est_viable": est_viable,
            "nb_jours_historique": nb_jours,
            "caf_mensuelle": caf_m,
            "mensualite_max_33": mens_33,
            "capacite_12m": cap_12,
            "capacite_24m": cap_24,
            "dettes_fournisseurs": dettes_401,
            "creances_clients": creances_411,
            "dettes_detail": dettes_list,
            "creances_detail": creances_list,
            "bilan_visa": bilan_visa,
            "score_credit": score_cr,
            "grade": grade,
            "top_pieces": top_pieces[:8],
        })

    pmes_out.sort(key=lambda x: x["recettes"], reverse=True)
    n_p = len(pmes_out)
    kpis = {
        "nb_pmes": n_p,
        "ca_cumule": tot_ca_cohorte,
        "taux_formalisation": int(round((nb_formalisees / n_p) * 100)) if n_p else 0,
        "taux_discipline": int(round(sum_disc / n_p)) if n_p else 0,
        "taux_viabilite": int(round((nb_viables / n_p) * 100)) if n_p else 0,
    }
    return {"kpis": kpis, "pmes": pmes_out}


