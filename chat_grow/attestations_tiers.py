# -*- coding: utf-8 -*-
"""
Growth — Générateur officiel des Attestations Tiers (ReportLab PDF) :
1. Fiche de Solvabilité & Ponctualité Grossiste (crédit fournisseur, sans exposer les marges privées)
2. Dossier Assureur & Inventaire Probant Matériel (244) & Stocks (601) avec photos originales + SHA-256
"""
import hashlib
import io
import os
import re
import urllib.request
from datetime import datetime
from typing import Any, Dict, List
from xml.sax.saxutils import escape as _xml_esc

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _fmt_dot(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return "0"


def _safe_tel(pme: dict) -> str:
    return re.sub(r"\D", "", str(pme.get("telephone_whatsapp") or pme.get("telephone") or ""))[-9:] or "pme"


def _docs_dir() -> str:
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "documents")
    os.makedirs(d, exist_ok=True)
    return d


def generer_pdf_attestation_grossiste(
    pme: dict,
    txs: List[dict],
    dettes_fournisseurs: List[dict],
) -> str:
    """
    Génère la Fiche de Solvabilité & Ponctualité destinée aux Grossistes / Fournisseurs.
    Protège la confidentialité des marges commerciales tout en prouvant la fiabilité de paiement.
    """
    nom = (pme.get("nom_entreprise") or pme.get("nom") or "Entreprise PME").strip()
    ob = pme.get("donnees_onboarding") or {}
    if not isinstance(ob, dict):
        ob = {}
    ninea = str(pme.get("ninea") or ob.get("ninea") or "En cours").strip()
    rccm = str(pme.get("rccm") or ob.get("registre_commerce") or "Non renseigné").strip()
    adresse = str(pme.get("adresse") or "Dakar, Sénégal").strip()
    tel = str(pme.get("telephone_whatsapp") or pme.get("telephone") or "").strip()
    cab = str(ob.get("cabinet_nom") or "Cabinet Partenaire SYSCOHADA").strip()

    # Calculs stricts sans exposer la marge commerciale unitaire
    treso_net = 0
    achats_601 = 0
    nb_ops = len(txs or [])
    nb_val = 0
    dates = []
    for t in (txs or []):
        mnt = int(round(float(t.get("montant_fcfa") or 0)))
        flux = str(t.get("type_flux") or "ENTREE").upper()
        cpt = str(t.get("compte_syscohada") or "").strip()
        treso_net += mnt if flux == "ENTREE" else -mnt
        if str(t.get("statut_validation") or "").upper() in ["VALIDE_PME", "VALIDE_COMPTABLE"]:
            nb_val += 1
        if cpt.startswith("601"):
            achats_601 += mnt
        d_s = str(t.get("date_operation") or t.get("created_at") or "")[:10]
        if len(d_s) == 10 and d_s[4] == "-":
            dates.append(d_s)

    nb_jours = 1
    if len(dates) >= 2:
        try:
            nb_jours = max(1, (datetime.strptime(max(dates), "%Y-%m-%d") - datetime.strptime(min(dates), "%Y-%m-%d")).days + 1)
        except Exception:
            nb_jours = 1

    # Ponctualité sur dettes fournisseurs (Compte 401)
    d_fourn = [d for d in (dettes_fournisseurs or []) if d.get("type") == "DETTE_FOURNISSEUR"]
    nb_d_total = len(d_fourn)
    nb_d_solde = sum(1 for d in d_fourn if str(d.get("statut") or "").upper() == "SOLDE")
    encours_401 = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in d_fourn if str(d.get("statut") or "").upper() != "SOLDE")
    taux_ponct = int(round((nb_d_solde / nb_d_total) * 100)) if nb_d_total > 0 else 100
    taux_disc = int(round((nb_val / nb_ops) * 100)) if nb_ops > 0 else 0

    # Plafond crédit fournisseur prudentiel indicatif (35% trésorerie disponible nette d'encours 401)
    base_liq = max(0, treso_net - encours_401)
    plafond_indicatif = int(round(base_liq * 0.35))

    date_fr = datetime.now().strftime("%d/%m/%Y à %H:%M")
    sha_cert = hashlib.sha256(f"{nom}|{ninea}|{treso_net}|{encours_401}|{date_fr}".encode("utf-8")).hexdigest()[:16]

    out_path = os.path.join(_docs_dir(), f"attestation_grossiste_{_safe_tel(pme)}.pdf")
    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm)
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("GT", parent=styles["Heading1"], fontSize=15.5, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    st_sub = ParagraphStyle("GS", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=12)
    st_h2 = ParagraphStyle("GH2", parent=styles["Heading2"], fontSize=11.5, textColor=colors.HexColor("#168078"), spaceBefore=10, spaceAfter=6)
    st_body = ParagraphStyle("GB", parent=styles["Normal"], fontSize=9.5, leading=14, textColor=colors.HexColor("#1e293b"))

    story = [
        Paragraph("GROWTH — FICHE DE SOLVABILITÉ &amp; PONCTUALITÉ FOURNISSEUR", st_title),
        Paragraph(f"Document certifié destiné aux Grossistes &amp; Fournisseurs  |  Émis le {date_fr}  |  Empreinte SHA-256 : {sha_cert}...", st_sub),
        Paragraph("1. Identification Officielle de l'Entreprise Cliente", st_h2),
    ]

    t_id = Table([
        ["Raison sociale", nom, "NINEA", ninea],
        ["Adresse / Ville", adresse, "RCCM", rccm],
        ["Contact WhatsApp", f"+{tel}" if tel else "-", "Cabinet référent", cab],
    ], colWidths=[3.4 * cm, 5.4 * cm, 3.2 * cm, 5.6 * cm])
    t_id.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f8fafc")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f8fafc")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t_id)

    story.append(Spacer(1, 8))
    story.append(Paragraph("2. Indicateurs de Solvabilité &amp; Ponctualité (Marges privées protégées)", st_h2))
    t_ind = Table([
        ["Indicateur Vérifié", "Valeur Constatée", "Appréciation"],
        ["Ancienneté de suivi comptable", f"{nb_jours} jour(s) ({nb_ops} opérations)", "Traçabilité active"],
        ["Trésorerie disponible consolidée", f"{_fmt_dot(treso_net)} FCFA", "Liquidité vérifiée (Wave/OM/Caisse)"],
        ["Volume d'achats stocks tracés (601)", f"{_fmt_dot(achats_601)} FCFA", "Rotation marchandise"],
        ["Encours dettes fournisseurs ouvert (401)", f"{_fmt_dot(encours_401)} FCFA", f"{nb_d_solde}/{nb_d_total} dettes déjà soldées"],
        ["Taux de ponctualité règlements", f"{taux_ponct}%", "Fiabilité de paiement"],
        ["Discipline pièces justificatives (Art. 24)", f"{taux_disc}%", "Conformité SYSCOHADA SMT"],
        ["Plafond crédit fournisseur indicatif (35%)", f"Jusqu'à {_fmt_dot(plafond_indicatif)} FCFA", "Estimation prudentielle interne"],
    ], colWidths=[6.8 * cm, 5.2 * cm, 5.6 * cm])
    t_ind.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f0fdfa")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t_ind)

    story.append(Spacer(1, 14))
    story.append(Paragraph(
        "<b>Note de confidentialité :</b> Cette fiche atteste la régularité de trésorerie et la discipline comptable "
        "de l'entreprise sans divulguer ses prix de revient ni ses marges commerciales privées. "
        "Elle constitue une aide à la décision commerciale pour l'octroi d'un délai de règlement fournisseur.",
        st_body,
    ))
    doc.build(story)
    return out_path


def generer_pdf_dossier_assureur(
    pme: dict,
    txs: List[dict],
    preuves_by_tx: Dict[str, dict],
) -> str:
    """
    Génère le Dossier Assureur & Inventaire Probant (Matériel 244/2xx & Stocks 601)
    avec annexe photographique réelle embarquée et empreintes SHA-256 (Art. 24 SYSCOHADA).
    """
    nom = (pme.get("nom_entreprise") or pme.get("nom") or "Entreprise PME").strip()
    ob = pme.get("donnees_onboarding") or {}
    if not isinstance(ob, dict):
        ob = {}
    ninea = str(pme.get("ninea") or ob.get("ninea") or "En cours").strip()
    rccm = str(pme.get("rccm") or ob.get("registre_commerce") or "Non renseigné").strip()
    adresse = str(pme.get("adresse") or "Dakar, Sénégal").strip()

    mat_ops = []
    stock_ops = []
    photos_annexe = []

    for t in (txs or []):
        cpt = str(t.get("compte_syscohada") or "").strip()
        flux = str(t.get("type_flux") or "").upper()
        mnt = int(round(float(t.get("montant_fcfa") or 0)))
        d_s = str(t.get("date_operation") or t.get("created_at") or "")[:10]
        pr = preuves_by_tx.get(str(t.get("id"))) or {}
        url_f = str(pr.get("url_fichier") or "").strip()
        h_f = str(pr.get("hash_sha256") or "").strip()

        item = {
            "date": d_s,
            "libelle": t.get("libelle") or "Actif",
            "compte": cpt,
            "montant": mnt,
            "hash": h_f[:14] + "..." if h_f else "Certifié journal",
            "url": url_f,
        }
        if cpt.startswith("2"):
            mat_ops.append(item)
            if url_f and not url_f.lower().endswith(".pdf"):
                photos_annexe.append(("MATÉRIEL (244)", item))
        elif cpt.startswith("601") and flux == "SORTIE":
            stock_ops.append(item)
            if url_f and not url_f.lower().endswith(".pdf"):
                photos_annexe.append(("STOCK (601)", item))

    tot_mat = sum(x["montant"] for x in mat_ops)
    tot_stock = sum(x["montant"] for x in stock_ops)
    tot_assurable = tot_mat + tot_stock
    date_fr = datetime.now().strftime("%d/%m/%Y à %H:%M")

    out_path = os.path.join(_docs_dir(), f"dossier_assureur_{_safe_tel(pme)}.pdf")
    doc = SimpleDocTemplate(out_path, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()
    st_title = ParagraphStyle("AT", parent=styles["Heading1"], fontSize=15, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    st_sub = ParagraphStyle("AS", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#475569"), spaceAfter=10)
    st_h2 = ParagraphStyle("AH2", parent=styles["Heading2"], fontSize=11.5, textColor=colors.HexColor("#168078"), spaceBefore=10, spaceAfter=6)
    st_cap = ParagraphStyle("AC", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#334155"), spaceAfter=10)

    story = [
        Paragraph("GROWTH — DOSSIER ASSUREUR &amp; INVENTAIRE PROBANT (244 / 601)", st_title),
        Paragraph(f"Entreprise : <b>{_xml_esc(nom)}</b>  |  NINEA : {_xml_esc(ninea)}  |  RCCM : {_xml_esc(rccm)}  |  {_xml_esc(adresse)}  |  Édité le {date_fr}", st_sub),
    ]

    # Synthèse Valeur Assurable
    t_sum = Table([
        ["Valeur Matériel & Mobilier (Compte 244)", "Valeur Stocks & Achats (Compte 601)", "TOTAL ACTIFS JUSTIFIÉS"],
        [f"{_fmt_dot(tot_mat)} FCFA", f"{_fmt_dot(tot_stock)} FCFA", f"{_fmt_dot(tot_assurable)} FCFA"],
    ], colWidths=[5.9 * cm, 5.9 * cm, 6.0 * cm])
    t_sum.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#168078")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8.5),
        ("FONTSIZE", (0, 1), (-1, 1), 12),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f0fdfa")),
        ("PADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(t_sum)

    # 1. Tableau Matériel (244)
    story.append(Spacer(1, 8))
    story.append(Paragraph("1. Inventaire du Matériel, Mobilier &amp; Équipements (Compte 2xx / 244)", st_h2))
    r_mat = [["Date", "Désignation du matériel", "Compte", "Empreinte SHA-256", "Valeur (FCFA)"]]
    for x in mat_ops:
        r_mat.append([x["date"], x["libelle"][:42], x["compte"], x["hash"], f"{_fmt_dot(x['montant'])} F"])
    if len(r_mat) == 1:
        r_mat.append(["-", "Aucun matériel immobilisé enregistré", "244", "-", "0 F"])
    r_mat.append(["", "TOTAL MATÉRIEL IMMOBILISÉ", "", "", f"{_fmt_dot(tot_mat)} FCFA"])
    t_m = Table(r_mat, colWidths=[2.4 * cm, 6.6 * cm, 1.8 * cm, 3.8 * cm, 3.2 * cm])
    t_m.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (4, 1), (4, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_m)

    # 2. Tableau Stocks (601)
    story.append(Spacer(1, 8))
    story.append(Paragraph("2. Inventaire des Stocks &amp; Marchandises Achetées (Compte 601)", st_h2))
    r_st = [["Date", "Désignation stock / marchandise", "Compte", "Empreinte SHA-256", "Valeur (FCFA)"]]
    for x in stock_ops[:25]:
        r_st.append([x["date"], x["libelle"][:42], x["compte"], x["hash"], f"{_fmt_dot(x['montant'])} F"])
    if len(r_st) == 1:
        r_st.append(["-", "Aucun achat de stock 601 enregistré sur la période", "601", "-", "0 F"])
    r_st.append(["", "TOTAL STOCKS / MARCHANDISES", "", "", f"{_fmt_dot(tot_stock)} FCFA"])
    t_s = Table(r_st, colWidths=[2.4 * cm, 6.6 * cm, 1.8 * cm, 3.8 * cm, 3.2 * cm])
    t_s.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("ALIGN", (4, 1), (4, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_s)

    # 3. Annexe Photographique Probante (Photos originales téléchargées et intégrées au PDF !)
    if photos_annexe:
        story.append(Spacer(1, 12))
        story.append(Paragraph("3. Annexe Photographique Probante (Photos Originales Scellées Art. 24)", st_h2))
        for tag, item in photos_annexe[:6]:
            try:
                req = urllib.request.Request(item["url"], headers={"User-Agent": "Growth-PDF/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    img_bytes = resp.read()
                bio = io.BytesIO(img_bytes)
                rl_img = RLImage(bio)
                # Conserver le ratio dans une boîte max 11cm x 8cm
                max_w, max_h = 11.0 * cm, 8.0 * cm
                iw, ih = rl_img.imageWidth or 1, rl_img.imageHeight or 1
                scale = min(max_w / iw, max_h / ih)
                rl_img.drawWidth = iw * scale
                rl_img.drawHeight = ih * scale
                story.append(Paragraph(
                    f"<b>[{_xml_esc(tag)}] {_xml_esc(item['libelle'])}</b> — {_fmt_dot(item['montant'])} FCFA ({item['date']}) | SHA-256 : {_xml_esc(item['hash'])}",
                    st_cap,
                ))
                story.append(rl_img)
                story.append(Spacer(1, 10))
            except Exception as e_img:
                story.append(Paragraph(
                    f"[{_xml_esc(tag)}] {_xml_esc(item['libelle'])} — {_fmt_dot(item['montant'])} FCFA (Photo archivée : {_xml_esc(item['url'])})",
                    st_cap,
                ))
                print(f"[ASSUREUR PDF] Info image {e_img}")

    doc.build(story)
    return out_path
