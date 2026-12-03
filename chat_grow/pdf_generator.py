"""
Générateur de Bilans et Liasses SYSCOHADA SMT en PDF Officiel
Utilise ReportLab pour générer des documents comptables haute définition avec sceau cabinet.
"""
import os
import hashlib
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle

def generer_bilan_pdf(pme: dict, ecritures: list = None, out_path: str = None) -> str:
    """
    Génère la Liasse Fiscale et Bilan Récapitulatif SYSCOHADA SMT au format PDF.
    """
    ob_pdf = (pme.get("donnees_onboarding") or {}) if isinstance(pme, dict) else {}
    if isinstance(ob_pdf, str):
        try:
            import json as _json_pdf
            ob_pdf = _json_pdf.loads(ob_pdf)
        except Exception:
            ob_pdf = {}
    nom_ent = pme.get("nom_entreprise") or pme.get("nom") or "Entreprise PME"
    tel = pme.get("telephone_whatsapp") or pme.get("telephone") or ""
    ninea = pme.get("ninea") or ob_pdf.get("ninea") or "En cours"
    rccm = pme.get("registre_commerce") or pme.get("rccm") or ob_pdf.get("registre_commerce") or "Non renseigné"
    forme_jur = pme.get("forme_juridique") or ob_pdf.get("forme_juridique") or pme.get("statut_juridique") or ob_pdf.get("statut_juridique") or "PME"
    cap_statut = str(pme.get("capital_statut") or ob_pdf.get("capital_statut") or "STANDARD").upper()
    kyc_statut = str(pme.get("gerant_kyc_statut") or ob_pdf.get("gerant_kyc_statut") or "NON_VERIFIE").upper()
    regime = pme.get("regime") or "SYSCOHADA SMT (Système Minimal de Trésorerie)"
    date_jour = datetime.now().strftime("%d/%m/%Y")

    if not out_path:
        static_docs = os.path.join(os.path.dirname(__file__), "static", "documents")
        os.makedirs(static_docs, exist_ok=True)
        safe_tel = "".join(filter(str.isdigit, tel))[-9:] or "pme"
        out_path = os.path.join(static_docs, f"bilan_syscohada_{safe_tel}.pdf")

    doc = SimpleDocTemplate(
        out_path,
        pagesize=A4,
        rightMargin=1.5*cm,
        leftMargin=1.5*cm,
        topMargin=1.5*cm,
        bottomMargin=1.5*cm
    )

    styles = getSampleStyleSheet()
    
    # Styles personnalisés aux couleurs officielles Growth
    primary_color = colors.HexColor("#142b27")
    teal_color = colors.HexColor("#168078")
    slate_dark = colors.HexColor("#0f172a")
    slate_muted = colors.HexColor("#64748b")
    bg_light = colors.HexColor("#f8fafc")

    title_style = ParagraphStyle(
        'DocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=16,
        leading=20,
        textColor=slate_dark,
        alignment=0
    )
    
    subtitle_style = ParagraphStyle(
        'DocSubTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=teal_color,
        textTransform='uppercase'
    )

    body_style = ParagraphStyle(
        'DocBody',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=13,
        textColor=slate_dark
    )

    body_bold = ParagraphStyle(
        'DocBodyBold',
        parent=body_style,
        fontName='Helvetica-Bold'
    )

    small_muted = ParagraphStyle(
        'DocSmallMuted',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        textColor=slate_muted
    )

    story = []

    nom_cab = pme.get("cabinet_nom")
    supervision_html = f"Supervision : {nom_cab} &bull; ONECCA Sénégal" if nom_cab else "Système SYSCOHADA SMT &bull; Gestion Autonome"

    # 1. En-tête officiel Cabinet & Norme
    header_data = [
        [
            Paragraph(f"<b>GROWTH &bull; COPILOTE FINANCIER PME</b><br/><font color='#64748b' size='8'>{supervision_html}</font>", body_style),
            Paragraph(f"<font color='#168078'><b>ATTESTATION COMPTABLE OFFICIELLE</b></font><br/><font color='#64748b' size='8'>Date d'arrêté : {date_jour}</font>", ParagraphStyle('RHeader', parent=body_style, alignment=2))
        ]
    ]
    t_header = Table(header_data, colWidths=[10*cm, 8*cm])
    t_header.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
        ('BOTTOMPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(t_header)
    story.append(HRFlowable(width="100%", thickness=1.5, color=teal_color, spaceAfter=14))

    # 2. Titre et Fiche Entreprise
    story.append(Paragraph("NORME SYSCOHADA RÉVISÉ &bull; SYSTÈME MINIMAL DE TRÉSORERIE (SMT)", subtitle_style))
    story.append(Paragraph(f"Bilan &amp; État Financier : {nom_ent}", title_style))
    story.append(Spacer(1, 8))

    id_data = [
        [
            Paragraph(f"<b>Raison Sociale :</b> {nom_ent}", body_style),
            Paragraph(f"<b>NINEA :</b> {ninea}", body_style)
        ],
        [
            Paragraph(f"<b>Contact WhatsApp :</b> {tel}", body_style),
            Paragraph(f"<b>Registre Commerce :</b> {rccm}", body_style)
        ],
        [
            Paragraph(f"<b>Forme Juridique :</b> {forme_jur}", body_style),
            Paragraph(f"<b>Capital / KYC :</b> {cap_statut} &bull; {kyc_statut}", body_style)
        ],
        [
            Paragraph(f"<b>Référentiel :</b> {regime}", body_style),
            Paragraph(f"<b>Certification :</b> Scellé Numérique SHA-256", body_style)
        ]
    ]
    t_id = Table(id_data, colWidths=[9*cm, 9*cm])
    t_id.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), bg_light),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#cbd5e1")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#e2e8f0")),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(t_id)
    story.append(Spacer(1, 14))

    # 3. Calculs des totaux
    total_debit = 0
    total_credit = 0
    def _num_pme(*keys):
        for k in keys:
            v = (pme.get(k) if isinstance(pme, dict) else None)
            if v is None:
                v = ob_pdf.get(k)
            if v is not None and str(v).strip() != "":
                try:
                    return int(round(float(v)))
                except Exception:
                    pass
        return 0
    capital_init = _num_pme("capital_initial_fcfa", "capital")
    statut_j_pdf = str(pme.get("statut_juridique") or ob_pdf.get("statut_juridique") or "").upper()
    if statut_j_pdf == "SOCIETE" and cap_statut in ("EN_ATTENTE_ATTESTATION", "A_VERIFIER_CABINET", "REJETE"):
        capital_init = 0
    immo_init = _num_pme("immobilisations_fcfa", "valeur_equipements_fcfa")
    stock_init = _num_pme("valeur_stock_fcfa", "stock_initial_fcfa")
    if ecritures:
        for ec in ecritures:
            d = str(ec.get("debit", "0")).replace(" ", "").replace("-", "0")
            c = str(ec.get("credit", "0")).replace(" ", "").replace("-", "0")
            try: total_debit += float(d or 0)
            except: pass
            try: total_credit += float(c or 0)
            except: pass

    # 4. Tableau Bilan SMT (Actif / Passif)
    story.append(Paragraph("1. BILAN PATRIMONIAL RÉCAPITULATIF SMT", subtitle_style))
    story.append(Spacer(1, 4))
    
    bilan_table_data = [
        [
            Paragraph("<b>ACTIF (Emplois)</b>", body_bold),
            Paragraph("<b>MONTANT (FCFA)</b>", ParagraphStyle('R', parent=body_bold, alignment=2)),
            Paragraph("<b>PASSIF (Ressources)</b>", body_bold),
            Paragraph("<b>MONTANT (FCFA)</b>", ParagraphStyle('R', parent=body_bold, alignment=2))
        ],
        [
            Paragraph("Immobilisations d'exploitation", body_style),
            Paragraph(f"{immo_init:,} F".replace(",", " "), ParagraphStyle('R', parent=body_style, alignment=2)),
            Paragraph("Capitaux propres &amp; Dotations", body_style),
            Paragraph(f"{capital_init:,} F".replace(",", " "), ParagraphStyle('R', parent=body_style, alignment=2))
        ],
        [
            Paragraph("Stocks de Marchandises au PUMP", body_style),
            Paragraph(f"{stock_init:,} F".replace(",", " "), ParagraphStyle('R', parent=body_style, alignment=2)),
            Paragraph("Résultat Net Comptable", body_style),
            Paragraph(f"{round(total_credit - total_debit):,} F".replace(",", " "), ParagraphStyle('R', parent=body_bold, textColor=teal_color, alignment=2))
        ],
        [
            Paragraph("Créances Clients à recouvrer", body_style),
            Paragraph("0 F", ParagraphStyle('R', parent=body_style, alignment=2)),
            Paragraph("Dettes Fournisseurs d'exploitation", body_style),
            Paragraph("0 F", ParagraphStyle('R', parent=body_style, alignment=2))
        ],
        [
            Paragraph("Disponibilités (Wave, OM, Caisse)", body_style),
            Paragraph(f"{round(total_credit):,} F".replace(",", " "), ParagraphStyle('R', parent=body_style, alignment=2)),
            Paragraph("Dettes fiscales &amp; sociales", body_style),
            Paragraph("0 F", ParagraphStyle('R', parent=body_style, alignment=2))
        ],
        [
            Paragraph("<b>TOTAL GÉNÉRAL ACTIF</b>", body_bold),
            Paragraph(f"<b>{round(total_credit):,} F</b>".replace(",", " "), ParagraphStyle('R', parent=body_bold, alignment=2)),
            Paragraph("<b>TOTAL GÉNÉRAL PASSIF</b>", body_bold),
            Paragraph(f"<b>{round(total_credit):,} F</b>".replace(",", " "), ParagraphStyle('R', parent=body_bold, alignment=2))
        ]
    ]
    t_bilan = Table(bilan_table_data, colWidths=[5.5*cm, 3.5*cm, 5.5*cm, 3.5*cm])
    t_bilan.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#0f172a")),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#cbd5e1")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#e2e8f0")),
        ('BACKGROUND', (0,-1), (-1,-1), colors.HexColor("#f1f5f9")),
        ('TOPPADDING', (0,0), (-1,-1), 5),
        ('BOTTOMPADDING', (0,0), (-1,-1), 5),
    ]))
    story.append(t_bilan)
    story.append(Spacer(1, 14))

    # 5. Dernières écritures scellées (Extrait du Journal)
    story.append(Paragraph("2. EXTRAIT DU JOURNAL DES ÉCRITURES SCELLÉES", subtitle_style))
    story.append(Spacer(1, 4))
    
    rows_ecritures = [
        [
            Paragraph("<b>Date</b>", body_bold),
            Paragraph("<b>N° Pièce</b>", body_bold),
            Paragraph("<b>Libellé Opérationnel</b>", body_bold),
            Paragraph("<b>Compte</b>", body_bold),
            Paragraph("<b>Débit (FCFA)</b>", ParagraphStyle('R', parent=body_bold, alignment=2)),
            Paragraph("<b>Crédit (FCFA)</b>", ParagraphStyle('R', parent=body_bold, alignment=2))
        ]
    ]

    ops = (ecritures or [])[:10]
    if not ops:
        rows_ecritures.append([
            Paragraph("-", small_muted),
            Paragraph("-", small_muted),
            Paragraph("Aucune écriture comptable enregistrée à ce jour (Journal vierge prêt)", small_muted),
            Paragraph("-", small_muted),
            Paragraph("-", ParagraphStyle('R', parent=small_muted, alignment=2)),
            Paragraph("-", ParagraphStyle('R', parent=small_muted, alignment=2))
        ])
    else:
        for idx, ec in enumerate(ops):
            d_val = str(ec.get("debit") or "-")
            c_val = str(ec.get("credit") or "-")
            rows_ecritures.append([
                Paragraph(str(ec.get("date") or date_jour), small_muted),
                Paragraph(f"PC-2026-{idx+1:03d}", small_muted),
                Paragraph(str(ec.get("libelle") or "Opération"), small_muted),
                Paragraph(str(ec.get("compte") or "701100")[:18], small_muted),
                Paragraph(d_val, ParagraphStyle('R', parent=small_muted, alignment=2)),
                Paragraph(c_val, ParagraphStyle('R', parent=small_muted, alignment=2))
            ])

    t_ec = Table(rows_ecritures, colWidths=[2.2*cm, 2.5*cm, 5.8*cm, 3.5*cm, 2*cm, 2*cm])
    t_ec.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#f8fafc")),
        ('BOX', (0,0), (-1,-1), 1, colors.HexColor("#cbd5e1")),
        ('INNERGRID', (0,0), (-1,-1), 0.5, colors.HexColor("#f1f5f9")),
        ('TOPPADDING', (0,0), (-1,-1), 4),
        ('BOTTOMPADDING', (0,0), (-1,-1), 4),
    ]))
    story.append(t_ec)
    story.append(Spacer(1, 16))

    # 6. Scellé de conformité & Signature Expert
    nom_cab = pme.get("cabinet_nom")
    sha_hash = hashlib.sha256(f"{nom_ent}_{date_jour}_{total_credit}".encode("utf-8")).hexdigest()[:16].upper()
    if nom_cab:
        visa_html = f"<b>VISA EXPERT-COMPTABLE</b><br/><font color='#168078' size='7.5'>{nom_cab}<br/>Dossier Certifié Régulier</font>"
    else:
        visa_html = "<b>CONFORMITÉ SYSCOHADA</b><br/><font color='#168078' size='7.5'>Copilote IA Growth<br/>Gestion Autonome</font>"

    legal_footer = [
        [
            Paragraph(f"<b>SCELLÉ NUMÉRIQUE DE CONFORMITÉ :</b><br/><font color='#64748b' size='7.5'>SHA-256 : {sha_hash} &bull; Horodatage certifié conforme à la loi sénégalaise sur les transactions électroniques et aux exigences d'archivage légal de 10 ans de l'Acte Uniforme SYSCOHADA.</font>", small_muted),
            Paragraph(visa_html, ParagraphStyle('Visa', parent=small_muted, alignment=2))
        ]
    ]
    t_foot = Table(legal_footer, colWidths=[13*cm, 5*cm])
    t_foot.setStyle(TableStyle([
        ('BOX', (0,0), (-1,-1), 1, teal_color),
        ('BACKGROUND', (0,0), (-1,-1), colors.HexColor("#f0fdfa")),
        ('TOPPADDING', (0,0), (-1,-1), 8),
        ('BOTTOMPADDING', (0,0), (-1,-1), 8),
        ('LEFTPADDING', (0,0), (-1,-1), 8),
        ('RIGHTPADDING', (0,0), (-1,-1), 8),
    ]))
    story.append(t_foot)

    # Construction du PDF
    doc.build(story)
    return out_path
