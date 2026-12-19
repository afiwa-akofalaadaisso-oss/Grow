"""
Générateur officiel de Fiche d'Inventaire Annuel à l'instant t (PDF & Excel .xlsx)
à l'effigie de Growth PME (design naturel, sobre et professionnel).
"""

import io
import os
import zipfile
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as _xml_esc

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _fmt_num(val: Any) -> str:
    try:
        f = float(val or 0)
        if f.is_integer():
            return f"{int(f):,}".replace(",", " ")
        return f"{f:,.2f}".replace(",", " ").rstrip("0").rstrip(".")
    except Exception:
        return "0"


def _fmt_fcfa(val: Any) -> str:
    try:
        return f"{int(round(float(val or 0))):,}".replace(",", " ")
    except Exception:
        return "0"


def _col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def generer_inventaire_annuel_pdf(
    fiche: Dict[str, Any],
    entreprise_info: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Génère la Fiche d'Inventaire Annuel en PDF (A4 paysage) à l'effigie de Growth."""
    ent = entreprise_info or {}
    nom_ent = str(ent.get("nom_entreprise") or ent.get("nom") or "Mon Entreprise").strip()
    tel_ent = str(ent.get("telephone") or ent.get("telephone_whatsapp") or "").strip()
    ninea_ent = str(ent.get("ninea") or "").strip()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=11 * mm,
        bottomMargin=11 * mm,
        title=str(fiche.get("titre") or "Fiche d'Inventaire Annuel — Growth"),
    )

    c_charcoal = colors.HexColor("#110f10")
    c_orange = colors.HexColor("#c2410c")
    c_orange_soft = colors.HexColor("#fff7ed")
    c_border = colors.HexColor("#e5e7eb")
    c_muted = colors.HexColor("#5f5b5d")
    c_green = colors.HexColor("#15803d")

    st_title = ParagraphStyle("grTitle", fontName="Helvetica-Bold", fontSize=14, textColor=colors.white, leading=17)
    st_sub = ParagraphStyle("grSub", fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#fed7aa"), leading=11)
    st_meta = ParagraphStyle("grMeta", fontName="Helvetica", fontSize=8, textColor=colors.HexColor("#e5e7eb"), alignment=TA_RIGHT, leading=11)
    st_kpi_lbl = ParagraphStyle("grKpiL", fontName="Helvetica-Bold", fontSize=7, textColor=c_muted, leading=9)
    st_kpi_val = ParagraphStyle("grKpiV", fontName="Helvetica-Bold", fontSize=10.5, textColor=c_charcoal, leading=13)
    st_kpi_val_org = ParagraphStyle("grKpiVO", fontName="Helvetica-Bold", fontSize=10.5, textColor=c_orange, leading=13)
    st_th = ParagraphStyle("grTh", fontName="Helvetica-Bold", fontSize=7.2, textColor=colors.white, alignment=TA_CENTER, leading=9)
    st_td_l = ParagraphStyle("grTdL", fontName="Helvetica", fontSize=7.4, textColor=c_charcoal, alignment=TA_LEFT, leading=9.5)
    st_td_c = ParagraphStyle("grTdC", fontName="Helvetica", fontSize=7.4, textColor=c_charcoal, alignment=TA_CENTER, leading=9.5)
    st_td_r = ParagraphStyle("grTdR", fontName="Helvetica", fontSize=7.4, textColor=c_charcoal, alignment=TA_RIGHT, leading=9.5)
    st_td_b = ParagraphStyle("grTdB", fontName="Helvetica-Bold", fontSize=7.5, textColor=c_charcoal, alignment=TA_RIGHT, leading=9.5)
    st_td_pos = ParagraphStyle("grTdP", fontName="Helvetica-Bold", fontSize=7.5, textColor=c_green, alignment=TA_RIGHT, leading=9.5)
    st_foot = ParagraphStyle("grFoot", fontName="Helvetica", fontSize=7, textColor=c_muted, alignment=TA_LEFT, leading=9)

    story: List[Any] = []

    # Bandeau en-tête Growth
    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle.png")
    logo_cell: Any = ""
    if os.path.exists(logo_path):
        try:
            logo_cell = Image(logo_path, width=11 * mm, height=11 * mm)
        except Exception:
            logo_cell = ""

    titre_txt = str(fiche.get("titre") or f"Inventaire à ce jour de l'année {fiche.get('annee', '')}")
    sous_txt = str(fiche.get("sous_titre") or "")
    meta_lines = [f"<b>{_xml_esc(nom_ent)}</b>"]
    if tel_ent:
        meta_lines.append(f"Tél : {_xml_esc(tel_ent)}")
    if ninea_ent:
        meta_lines.append(f"NINEA : {_xml_esc(ninea_ent)}")

    hdr_tbl = Table(
        [[
            logo_cell,
            Paragraph(f"<b>{_xml_esc(titre_txt)}</b><br/><font size='8' color='#fed7aa'>{_xml_esc(sous_txt)}</font>", st_title),
            Paragraph("<br/>".join(meta_lines), st_meta),
        ]],
        colWidths=[14 * mm, 185 * mm, 74 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_charcoal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LINEBELOW", (0, 0), (-1, -1), 2.2, c_orange),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # Barre KPI Synthèse à l'instant t
    tot = fiche.get("totaux") or {}
    kpi_tbl = Table(
        [[
            Paragraph(f"CA ENTREPRISE À L'INSTANT T<br/><font size='10.5' color='#c2410c'><b>{_fmt_fcfa(tot.get('ca_instant_t_fcfa'))} F</b></font>", st_kpi_lbl),
            Paragraph(f"CA PRODUITS VENDUS (FICHE)<br/><font size='10.5' color='#110f10'><b>{_fmt_fcfa(tot.get('ca_produits_fcfa'))} F</b></font>", st_kpi_lbl),
            Paragraph(f"BÉNÉFICE SUR PRODUITS VENDUS<br/><font size='10.5' color='#15803d'><b>{_fmt_fcfa(tot.get('benefice_produits_fcfa'))} F</b></font>", st_kpi_lbl),
            Paragraph(f"VALEUR DU STOCK RESTANT<br/><font size='10.5' color='#c2410c'><b>{_fmt_fcfa(tot.get('valeur_stock_restant_fcfa'))} F</b></font>", st_kpi_lbl),
            Paragraph(f"RÉFÉRENCES SUIVIES<br/><font size='10.5' color='#110f10'><b>{int(fiche.get('nb_references') or 0)}</b></font>", st_kpi_lbl),
        ]],
        colWidths=[58 * mm, 58 * mm, 58 * mm, 58 * mm, 41 * mm],
    )
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_orange_soft),
        ("BOX", (0, 0), (-1, -1), 0.7, c_border),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, c_border),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # Tableau principal (11 colonnes)
    headers = [
        Paragraph("Réf / Code", st_th),
        Paragraph("Désignation du produit", st_th),
        Paragraph("Unité", st_th),
        Paragraph("Stock Initial<br/>(Début année)", st_th),
        Paragraph("Total Achats<br/>(Entrées)", st_th),
        Paragraph("Total Ventes<br/>(Sorties)", st_th),
        Paragraph("Stock Final<br/>(Reste actuel)", st_th),
        Paragraph("Prix achat<br/>unit. (F)", st_th),
        Paragraph("Valeur stock<br/>restant (F)", st_th),
        Paragraph("CA produit<br/>vendu (F)", st_th),
        Paragraph("Bénéfice<br/>vendu (F)", st_th),
    ]
    rows: List[List[Any]] = [headers]
    lignes = fiche.get("lignes") or []
    for ln in lignes:
        ben = int(ln.get("benefice_produit_vendu") or 0)
        rows.append([
            Paragraph(_xml_esc(str(ln.get("code") or "")), st_td_c),
            Paragraph(f"<b>{_xml_esc(str(ln.get('produit') or ''))}</b>", st_td_l),
            Paragraph(_xml_esc(str(ln.get("unite") or "")), st_td_c),
            Paragraph(_fmt_num(ln.get("stock_initial")), st_td_r),
            Paragraph(_fmt_num(ln.get("total_achats")), st_td_r),
            Paragraph(_fmt_num(ln.get("total_ventes")), st_td_r),
            Paragraph(f"<b>{_fmt_num(ln.get('stock_final'))}</b>", st_td_b),
            Paragraph(_fmt_fcfa(ln.get("prix_achat_unitaire")), st_td_r),
            Paragraph(f"<b>{_fmt_fcfa(ln.get('valeur_stock_restant'))}</b>", st_td_b),
            Paragraph(_fmt_fcfa(ln.get("ca_produit_vendu")), st_td_r),
            Paragraph(_fmt_fcfa(ben), st_td_pos if ben > 0 else st_td_r),
        ])

    if not lignes:
        rows.append([
            Paragraph("—", st_td_c),
            Paragraph("Aucun article enregistré dans le catalogue.", st_td_l),
            Paragraph("", st_td_c), Paragraph("0", st_td_r), Paragraph("0", st_td_r),
            Paragraph("0", st_td_r), Paragraph("0", st_td_r), Paragraph("0", st_td_r),
            Paragraph("0", st_td_r), Paragraph("0", st_td_r), Paragraph("0", st_td_r),
        ])

    # Ligne Totaux
    rows.append([
        Paragraph("<b>TOTAL</b>", st_td_c),
        Paragraph(f"<b>{len(lignes)} référence(s)</b>", st_td_l),
        Paragraph("", st_td_c),
        Paragraph(f"<b>{_fmt_num(tot.get('stock_initial'))}</b>", st_td_b),
        Paragraph(f"<b>{_fmt_num(tot.get('total_achats'))}</b>", st_td_b),
        Paragraph(f"<b>{_fmt_num(tot.get('total_ventes'))}</b>", st_td_b),
        Paragraph(f"<b>{_fmt_num(tot.get('stock_final'))}</b>", st_td_b),
        Paragraph("—", st_td_c),
        Paragraph(f"<b>{_fmt_fcfa(tot.get('valeur_stock_restant_fcfa'))} F</b>", st_td_b),
        Paragraph(f"<b>{_fmt_fcfa(tot.get('ca_produits_fcfa'))} F</b>", st_td_b),
        Paragraph(f"<b>{_fmt_fcfa(tot.get('benefice_produits_fcfa'))} F</b>", st_td_pos),
    ])

    col_widths = [
        18 * mm, 52 * mm, 22 * mm,
        20 * mm, 20 * mm, 20 * mm, 21 * mm,
        22 * mm, 26 * mm, 26 * mm, 26 * mm,
    ]
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl_style = [
        ("BACKGROUND", (0, 0), (-1, 0), c_orange),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.45, c_border),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("BACKGROUND", (0, -1), (-1, -1), c_orange_soft),
        ("LINEABOVE", (0, -1), (-1, -1), 1.2, c_orange),
    ]
    for r_idx in range(1, len(rows) - 1):
        if r_idx % 2 == 0:
            tbl_style.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#fafaf9")))
    tbl.setStyle(TableStyle(tbl_style))
    story.append(tbl)
    story.append(Spacer(1, 3.5 * mm))
    story.append(Paragraph(
        f"Formules : Stock Final = Stock Initial + Total Achats - Total Ventes  |  "
        f"Valeur du stock restant = Stock Final × Prix d'achat unitaire  |  "
        f"Document généré par Growth PME (SYSCOHADA) le {_xml_esc(str(fiche.get('date_arrete_fr') or ''))}.",
        st_foot,
    ))

    doc.build(story)
    return buf.getvalue()


def generer_inventaire_annuel_xlsx(
    fiche: Dict[str, Any],
    entreprise_info: Optional[Dict[str, Any]] = None,
) -> bytes:
    """
    Génère un classeur Excel (.xlsx) natif avec formules automatiques (=D+E-F, =G*H, =SUM(...))
    et style Growth (charbon #110F10, orange #C2410C, crème #FFF7ED), sans dépendance externe.
    """
    ent = entreprise_info or {}
    nom_ent = str(ent.get("nom_entreprise") or ent.get("nom") or "Mon Entreprise").strip()
    titre = str(fiche.get("titre") or f"Inventaire à ce jour de l'année {fiche.get('annee', '')}")
    sous_titre = str(fiche.get("sous_titre") or "")
    tot = fiche.get("totaux") or {}
    lignes = fiche.get("lignes") or []

    # Styles indices:
    # 0 = normal, 1 = title banner (dark bg, white bold 13pt), 2 = subtitle (warm bg, dark italic),
    # 3 = table header (orange bg, white bold), 4 = text cell, 5 = center cell,
    # 6 = num cell (#,##0), 7 = bold total text, 8 = bold total num (#,##0, warm bg), 9 = kpi highlight
    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0"/>
  </numFmts>
  <fonts count="6">
    <font><sz val="10"/><color rgb="FF110F10"/><name val="Calibri"/></font>
    <font><b/><sz val="13"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFC2410C"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF110F10"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF15803D"/><name val="Calibri"/></font>
  </fonts>
  <fills count="5">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF110F10"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFC2410C"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF7ED"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFE5E7EB"/></left>
      <right style="thin"><color rgb="FFE5E7EB"/></right>
      <top style="thin"><color rgb="FFE5E7EB"/></top>
      <bottom style="thin"><color rgb="FFE5E7EB"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="10">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="3" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="164" fontId="4" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="164" fontId="5" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
  </cellXfs>
</styleSheet>"""

    rows_xml: List[str] = []

    def _str_cell(r: int, c: int, val: str, style: int) -> str:
        ref = f"{_col_letter(c)}{r}"
        return f'<c r="{ref}" t="inlineStr" s="{style}"><is><t>{_xml_esc(val)}</t></is></c>'

    def _num_cell(r: int, c: int, val: float, style: int) -> str:
        ref = f"{_col_letter(c)}{r}"
        return f'<c r="{ref}" s="{style}"><v>{val}</v></c>'

    def _fml_cell(r: int, c: int, formula: str, cached_val: float, style: int) -> str:
        ref = f"{_col_letter(c)}{r}"
        return f'<c r="{ref}" s="{style}"><f>{_xml_esc(formula)}</f><v>{cached_val}</v></c>'

    # Row 1: Growth Title Banner
    r1_cells = [_str_cell(1, 1, f"GROWTH PME — {nom_ent} | {titre}", 1)] + [
        f'<c r="{_col_letter(c)}1" s="1"/>' for c in range(2, 12)
    ]
    rows_xml.append(f'<row r="1" ht="28" customHeight="1">{"".join(r1_cells)}</row>')

    # Row 2: Subtitle & CA à l'instant t
    r2_cells = [
        _str_cell(2, 1, sous_titre, 2),
        *[f'<c r="{_col_letter(c)}2" s="2"/>' for c in range(2, 8)],
        _str_cell(2, 8, "CA à l'instant t :", 7),
        _num_cell(2, 9, float(tot.get("ca_instant_t_fcfa") or 0), 8),
        _str_cell(2, 10, "Bénéfice produits :", 7),
        _num_cell(2, 11, float(tot.get("benefice_produits_fcfa") or 0), 9),
    ]
    rows_xml.append(f'<row r="2" ht="22" customHeight="1">{"".join(r2_cells)}</row>')

    # Row 4: Table Headers
    headers = [
        "Réf / Code",
        "Désignation du produit",
        "Unité",
        "Stock Initial (Début année)",
        "Total Achats (Entrées)",
        "Total Ventes (Sorties)",
        "Stock Final (Reste actuel)",
        "Prix d'achat unitaire (F)",
        "Valeur stock restant (F)",
        "CA produit vendu (F)",
        "Bénéfice vendu (F)",
    ]
    r4_cells = [_str_cell(4, idx, h, 3) for idx, h in enumerate(headers, start=1)]
    rows_xml.append(f'<row r="4" ht="28" customHeight="1">{"".join(r4_cells)}</row>')

    first_data_row = 5
    cur_r = first_data_row
    for ln in lignes:
        si = float(ln.get("stock_initial") or 0)
        ach = float(ln.get("total_achats") or 0)
        vte = float(ln.get("total_ventes") or 0)
        sf = float(ln.get("stock_final") or 0)
        pa = float(ln.get("prix_achat_unitaire") or 0)
        val_r = float(ln.get("valeur_stock_restant") or 0)
        ca_p = float(ln.get("ca_produit_vendu") or 0)
        ben_p = float(ln.get("benefice_produit_vendu") or 0)

        cells = [
            _str_cell(cur_r, 1, str(ln.get("code") or ""), 5),
            _str_cell(cur_r, 2, str(ln.get("produit") or ""), 4),
            _str_cell(cur_r, 3, str(ln.get("unite") or ""), 5),
            _num_cell(cur_r, 4, si, 6),
            _num_cell(cur_r, 5, ach, 6),
            _num_cell(cur_r, 6, vte, 6),
            _fml_cell(cur_r, 7, f"D{cur_r}+E{cur_r}-F{cur_r}", sf, 6),
            _num_cell(cur_r, 8, pa, 6),
            _fml_cell(cur_r, 9, f"G{cur_r}*H{cur_r}", val_r, 6),
            _num_cell(cur_r, 10, ca_p, 6),
            _fml_cell(cur_r, 11, f"IF(J{cur_r}>0,J{cur_r}-(F{cur_r}*H{cur_r}),0)", ben_p, 6),
        ]
        rows_xml.append(f'<row r="{cur_r}" ht="20" customHeight="1">{"".join(cells)}</row>')
        cur_r += 1

    last_data_row = cur_r - 1
    tot_r = cur_r
    if last_data_row >= first_data_row:
        tot_cells = [
            _str_cell(tot_r, 1, "TOTAL", 7),
            _str_cell(tot_r, 2, f"{len(lignes)} référence(s)", 7),
            _str_cell(tot_r, 3, "", 7),
            _fml_cell(tot_r, 4, f"SUM(D{first_data_row}:D{last_data_row})", float(tot.get("stock_initial") or 0), 8),
            _fml_cell(tot_r, 5, f"SUM(E{first_data_row}:E{last_data_row})", float(tot.get("total_achats") or 0), 8),
            _fml_cell(tot_r, 6, f"SUM(F{first_data_row}:F{last_data_row})", float(tot.get("total_ventes") or 0), 8),
            _fml_cell(tot_r, 7, f"SUM(G{first_data_row}:G{last_data_row})", float(tot.get("stock_final") or 0), 8),
            _str_cell(tot_r, 8, "—", 7),
            _fml_cell(tot_r, 9, f"SUM(I{first_data_row}:I{last_data_row})", float(tot.get("valeur_stock_restant_fcfa") or 0), 8),
            _fml_cell(tot_r, 10, f"SUM(J{first_data_row}:J{last_data_row})", float(tot.get("ca_produits_fcfa") or 0), 8),
            _fml_cell(tot_r, 11, f"SUM(K{first_data_row}:K{last_data_row})", float(tot.get("benefice_produits_fcfa") or 0), 9),
        ]
    else:
        tot_cells = [_str_cell(tot_r, 1, "TOTAL", 7)] + [_str_cell(tot_r, c, "", 7) for c in range(2, 12)]
    rows_xml.append(f'<row r="{tot_r}" ht="22" customHeight="1">{"".join(tot_cells)}</row>')

    col_widths = [12, 28, 14, 15, 15, 15, 15, 16, 18, 18, 18]
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate(col_widths, start=1)
    )

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        '<sheetFormatPr defaultRowHeight="18"/>'
        f'<cols>{cols_xml}</cols>'
        f'<sheetData>{"".join(rows_xml)}</sheetData>'
        '<mergeCells count="2">'
        '<mergeCell ref="A1:K1"/>'
        '<mergeCell ref="A2:G2"/>'
        '</mergeCells>'
        '</worksheet>'
    )

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

    rels_root = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    wb_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Inventaire Annuel" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>"""

    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_root)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out.getvalue()


def generer_modele_stock_xlsx() -> bytes:
    """
    Génère un modèle Excel (.xlsx) Growth pour l'import de stock :
    - Feuille 1 ('Catalogue Stock') : en-têtes Growth en ligne 1 (100% compatible ré-import),
      colonnes larges, bordures, format numérique #,##0, et formule automatique Valeur stock (=C*E).
    - Feuille 2 ('Guide Growth') : notice rapide à l'effigie de Growth.
    """
    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0"/>
  </numFmts>
  <fonts count="4">
    <font><sz val="10"/><color rgb="FF110F10"/><name val="Calibri"/></font>
    <font><b/><sz val="10.5"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="12"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFC2410C"/><name val="Calibri"/></font>
  </fonts>
  <fills count="6">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF110F10"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFC2410C"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF7ED"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFAFAF9"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFE5E7EB"/></left>
      <right style="thin"><color rgb="FFE5E7EB"/></right>
      <top style="thin"><color rgb="FFE5E7EB"/></top>
      <bottom style="thin"><color rgb="FFE5E7EB"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="9">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="164" fontId="3" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="3" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
  </cellXfs>
</styleSheet>"""

    def _s(r: int, c: int, val: str, style: int) -> str:
        return f'<c r="{_col_letter(c)}{r}" t="inlineStr" s="{style}"><is><t>{_xml_esc(val)}</t></is></c>'

    def _n(r: int, c: int, val: float, style: int) -> str:
        return f'<c r="{_col_letter(c)}{r}" s="{style}"><v>{val}</v></c>'

    def _f(r: int, c: int, formula: str, cached: float, style: int) -> str:
        return f'<c r="{_col_letter(c)}{r}" s="{style}"><f>{_xml_esc(formula)}</f><v>{cached}</v></c>'

    headers = [
        "Produit",
        "Catégorie",
        "Quantité",
        "Unité",
        "Prix_Achat_Unitaire",
        "Prix_Vente_Unitaire",
        "Valeur_Stock",
    ]
    rows_s1 = [
        f'<row r="1" ht="28" customHeight="1">{"".join(_s(1, i, h, 1) for i, h in enumerate(headers, 1))}</row>'
    ]
    exemples = [
        ("Riz parfumé 25 kg", "Alimentation", 20, "sac", 12500, 14000),
        ("Huile 5 L", "Alimentation", 15, "bidon", 5000, None),
        ("Skip liquide", "Entretien", 12, "bouteille", 1800, 2200),
    ]
    for r_idx, (prod, cat, qte, u, pa, pv) in enumerate(exemples, start=2):
        cells = [
            _s(r_idx, 1, prod, 2),
            _s(r_idx, 2, cat, 2),
            _n(r_idx, 3, qte, 4),
            _s(r_idx, 4, u, 3),
            _n(r_idx, 5, pa, 4),
            _n(r_idx, 6, pv, 4) if pv is not None else f'<c r="F{r_idx}" s="4"/>',
            _f(r_idx, 7, f'IF(AND(C{r_idx}<>"",E{r_idx}<>""),C{r_idx}*E{r_idx},"")', qte * pa, 6),
        ]
        rows_s1.append(f'<row r="{r_idx}" ht="21" customHeight="1">{"".join(cells)}</row>')

    for r_idx in range(5, 26):
        cells = [
            f'<c r="A{r_idx}" s="2"/>',
            f'<c r="B{r_idx}" s="2"/>',
            f'<c r="C{r_idx}" s="4"/>',
            f'<c r="D{r_idx}" s="3"/>',
            f'<c r="E{r_idx}" s="4"/>',
            f'<c r="F{r_idx}" s="4"/>',
            f'<c r="G{r_idx}" s="6"><f>IF(AND(C{r_idx}&lt;&gt;"",E{r_idx}&lt;&gt;""),C{r_idx}*E{r_idx},"")</f></c>',
        ]
        rows_s1.append(f'<row r="{r_idx}" ht="20" customHeight="1">{"".join(cells)}</row>')

    cols_s1 = "".join(
        f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>'
        for i, w in enumerate([28, 18, 13, 14, 22, 22, 18], start=1)
    )
    sheet1_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        '<sheetFormatPr defaultRowHeight="20"/>'
        f'<cols>{cols_s1}</cols>'
        f'<sheetData>{"".join(rows_s1)}</sheetData>'
        '</worksheet>'
    )

    g_title = _s(1, 1, "GROWTH PME — MODÈLE D'IMPORT STOCK", 7)
    g_step1 = _s(3, 1, "1. Remplissez vos produits dans l'onglet « Catalogue Stock » (à partir de la ligne 2).", 8)
    g_step2 = _s(4, 1, "2. Ne modifiez pas la ligne 1 (en-têtes) : la colonne Valeur_Stock se calcule automatiquement.", 2)
    g_step3 = _s(5, 1, "3. Importez ensuite ce fichier dans Growth (Stock -> Importer Excel/CSV).", 2)
    guide_rows = [
        f'<row r="1" ht="28" customHeight="1">{g_title}<c r="B1" s="7"/></row>',
        f'<row r="3" ht="22" customHeight="1">{g_step1}</row>',
        f'<row r="4" ht="22" customHeight="1">{g_step2}</row>',
        f'<row r="5" ht="22" customHeight="1">{g_step3}</row>',
    ]
    sheet2_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
        '<cols><col min="1" max="1" width="76" customWidth="1"/></cols>'
        f'<sheetData>{"".join(guide_rows)}</sheetData>'
        '<mergeCells count="1"><mergeCell ref="A1:B1"/></mergeCells>'
        '</worksheet>'
    )

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

    rels_root = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

    wb_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Catalogue Stock" sheetId="1" r:id="rId1"/>
    <sheet name="Guide Growth" sheetId="2" r:id="rId2"/>
  </sheets>
</workbook>"""

    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_root)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2_xml)
    return out.getvalue()


def generer_modele_stock_pdf() -> bytes:
    """Génère un modèle PDF imprimable (A4 paysage) du tableau de stock à l'effigie de Growth."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=11 * mm,
        bottomMargin=11 * mm,
        title="Modèle Stock Growth",
    )

    c_charcoal = colors.HexColor("#110f10")
    c_orange = colors.HexColor("#c2410c")
    c_orange_soft = colors.HexColor("#fff7ed")
    c_border = colors.HexColor("#e5e7eb")
    c_muted = colors.HexColor("#5f5b5d")

    st_title = ParagraphStyle("msTitle", fontName="Helvetica-Bold", fontSize=13.5, textColor=colors.white, leading=17)
    st_meta = ParagraphStyle("msMeta", fontName="Helvetica", fontSize=8, textColor=colors.HexColor("#fed7aa"), alignment=TA_RIGHT, leading=11)
    st_th = ParagraphStyle("msTh", fontName="Helvetica-Bold", fontSize=7.8, textColor=colors.white, alignment=TA_CENTER, leading=10)
    st_td_l = ParagraphStyle("msTdL", fontName="Helvetica", fontSize=8, textColor=c_charcoal, alignment=TA_LEFT, leading=10)
    st_td_c = ParagraphStyle("msTdC", fontName="Helvetica", fontSize=8, textColor=c_charcoal, alignment=TA_CENTER, leading=10)
    st_td_r = ParagraphStyle("msTdR", fontName="Helvetica", fontSize=8, textColor=c_charcoal, alignment=TA_RIGHT, leading=10)
    st_foot = ParagraphStyle("msFoot", fontName="Helvetica", fontSize=7.5, textColor=c_muted, alignment=TA_LEFT, leading=10)

    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle.png")
    logo_cell: Any = ""
    if os.path.exists(logo_path):
        try:
            logo_cell = Image(logo_path, width=11 * mm, height=11 * mm)
        except Exception:
            logo_cell = ""

    hdr_tbl = Table(
        [[
            logo_cell,
            Paragraph("<b>Modèle Catalogue Stock — Growth</b><br/><font size='8' color='#fed7aa'>Fiche prête à remplir à la main ou à scanner directement avec Prendre photo / Uploader image</font>", st_title),
            Paragraph("<b>Format A4 Paysage</b><br/>3 exemples + 15 lignes vierges", st_meta),
        ]],
        colWidths=[14 * mm, 195 * mm, 64 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_charcoal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))

    headers = [
        Paragraph("Produit", st_th),
        Paragraph("Catégorie", st_th),
        Paragraph("Quantité", st_th),
        Paragraph("Unité", st_th),
        Paragraph("Prix achat unit. (F)", st_th),
        Paragraph("Prix vente unit. (F)", st_th),
        Paragraph("Valeur stock (F)", st_th),
    ]
    rows: List[List[Any]] = [headers]
    exemples = [
        ("Riz parfumé 25 kg", "Alimentation", "20", "sac", "12 500", "14 000", "250 000"),
        ("Huile 5 L", "Alimentation", "15", "bidon", "5 000", "—", "75 000"),
        ("Skip liquide", "Entretien", "12", "bouteille", "1 800", "2 200", "21 600"),
    ]
    for prod, cat, qte, u, pa, pv, val in exemples:
        rows.append([
            Paragraph(_xml_esc(prod), st_td_l),
            Paragraph(_xml_esc(cat), st_td_l),
            Paragraph(_xml_esc(qte), st_td_r),
            Paragraph(_xml_esc(u), st_td_c),
            Paragraph(_xml_esc(pa), st_td_r),
            Paragraph(_xml_esc(pv), st_td_r),
            Paragraph(_xml_esc(val), st_td_r),
        ])
    for _ in range(15):
        rows.append(["", "", "", "", "", "", ""])

    tbl = Table(
        rows,
        colWidths=[70 * mm, 42 * mm, 24 * mm, 28 * mm, 36 * mm, 36 * mm, 37 * mm],
        rowHeights=[8.5 * mm] + [7.5 * mm] * (len(rows) - 1),
        repeatRows=1,
    )
    tbl_style = [
        ("BACKGROUND", (0, 0), (-1, 0), c_orange),
        ("GRID", (0, 0), (-1, -1), 0.5, c_border),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("BACKGROUND", (0, 1), (-1, 3), c_orange_soft),
    ]
    for r_i in range(4, len(rows)):
        if r_i % 2 == 1:
            tbl_style.append(("BACKGROUND", (0, r_i), (-1, r_i), colors.HexColor("#fafaf9")))
    tbl.setStyle(TableStyle(tbl_style))

    story = [
        hdr_tbl,
        Spacer(1, 5 * mm),
        tbl,
        Spacer(1, 4 * mm),
        Paragraph("Astuce Growth : remplissez cette fiche puis prenez-la en photo avec « Prendre photo » ou « Uploader image » dans l'onglet Stock pour la remplir automatiquement.", st_foot),
    ]
    doc.build(story)
    return buf.getvalue()


def _parse_int_montant(val: Any) -> int:
    if val is None or val == "-" or val == "":
        return 0
    if isinstance(val, (int, float)):
        return int(round(val))
    s = str(val).strip()
    import re as _re
    s = _re.sub(r"\.0{1,2}(?!\d)", "", s)
    digits = _re.sub(r"[^0-9]", "", s)
    return int(digits) if digits else 0


def generer_journal_pdf(
    ecritures: List[Dict[str, Any]],
    entreprise_info: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Génère le Journal Général des Écritures en PDF (A4 paysage) avec le style officiel Growth (#110f10 + #c2410c)."""
    from datetime import datetime as _dt

    ent = entreprise_info or {}
    nom_ent = str(ent.get("nom_entreprise") or ent.get("nom") or "Mon Entreprise").strip()
    tel_ent = str(ent.get("telephone") or ent.get("telephone_whatsapp") or "").strip()
    ninea_ent = str(ent.get("ninea") or "").strip()
    date_edit = _dt.now().strftime("%d/%m/%Y à %H:%M")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=11 * mm,
        bottomMargin=11 * mm,
        title=f"Journal Général des Écritures — {nom_ent}",
    )

    c_charcoal = colors.HexColor("#110f10")
    c_orange = colors.HexColor("#c2410c")
    c_orange_soft = colors.HexColor("#fff7ed")
    c_border = colors.HexColor("#e5e7eb")
    c_muted = colors.HexColor("#5f5b5d")
    c_green = colors.HexColor("#15803d")

    st_title = ParagraphStyle("jTitle", fontName="Helvetica-Bold", fontSize=14, textColor=colors.white, leading=17)
    st_sub = ParagraphStyle("jSub", fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#fed7aa"), leading=11)
    st_meta = ParagraphStyle("jMeta", fontName="Helvetica", fontSize=8, textColor=colors.HexColor("#e5e7eb"), alignment=TA_RIGHT, leading=11)
    st_kpi_lbl = ParagraphStyle("jKpiL", fontName="Helvetica-Bold", fontSize=7, textColor=c_muted, leading=9)
    st_kpi_val = ParagraphStyle("jKpiV", fontName="Helvetica-Bold", fontSize=10.5, textColor=c_charcoal, leading=13)
    st_kpi_org = ParagraphStyle("jKpiO", fontName="Helvetica-Bold", fontSize=10.5, textColor=c_orange, leading=13)
    st_kpi_grn = ParagraphStyle("jKpiG", fontName="Helvetica-Bold", fontSize=10.5, textColor=c_green, leading=13)
    st_th = ParagraphStyle("jTh", fontName="Helvetica-Bold", fontSize=7.4, textColor=colors.white, alignment=TA_CENTER, leading=9)
    st_td_l = ParagraphStyle("jTdL", fontName="Helvetica", fontSize=7.5, textColor=c_charcoal, alignment=TA_LEFT, leading=9.5)
    st_td_c = ParagraphStyle("jTdC", fontName="Helvetica", fontSize=7.4, textColor=c_charcoal, alignment=TA_CENTER, leading=9.5)
    st_td_r = ParagraphStyle("jTdR", fontName="Helvetica", fontSize=7.5, textColor=c_charcoal, alignment=TA_RIGHT, leading=9.5)
    st_td_b = ParagraphStyle("jTdB", fontName="Helvetica-Bold", fontSize=7.6, textColor=c_charcoal, alignment=TA_RIGHT, leading=9.5)
    st_td_org = ParagraphStyle("jTdO", fontName="Helvetica-Bold", fontSize=7.2, textColor=c_orange, alignment=TA_CENTER, leading=9.5)
    st_foot = ParagraphStyle("jFoot", fontName="Helvetica", fontSize=7, textColor=c_muted, alignment=TA_LEFT, leading=9)

    story: List[Any] = []

    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle.png")
    logo_cell: Any = ""
    if os.path.exists(logo_path):
        try:
            logo_cell = Image(logo_path, width=11 * mm, height=11 * mm)
        except Exception:
            logo_cell = ""

    meta_lines = [f"<b>{_xml_esc(nom_ent)}</b>"]
    if tel_ent:
        meta_lines.append(f"Tél : {_xml_esc(tel_ent)}")
    if ninea_ent:
        meta_lines.append(f"NINEA : {_xml_esc(ninea_ent)}")
    hdr_tbl = Table(
        [[
            logo_cell,
            [
                Paragraph("Journal Général des Écritures Comptables", st_title),
                Paragraph(f"Système Minimal de Trésorerie (SYSCOHADA SMT) • Édité le {_xml_esc(date_edit)}", st_sub),
            ],
            Paragraph("<br/>".join(meta_lines), st_meta),
        ]],
        colWidths=[14 * mm, 189 * mm, 70 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_charcoal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBELOW", (0, 0), (-1, -1), 2.2, c_orange),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 4 * mm))

    tot_debit = sum(_parse_int_montant(ec.get("debit")) for ec in ecritures)
    tot_credit = sum(_parse_int_montant(ec.get("credit")) for ec in ecritures)
    solde_net = tot_credit - tot_debit

    kpi_tbl = Table(
        [[
            [Paragraph("ÉCRITURES", st_kpi_lbl), Paragraph(f"{len(ecritures)}", st_kpi_val)],
            [Paragraph("TOTAL CRÉDITS (ENTRÉES)", st_kpi_lbl), Paragraph(f"{_fmt_fcfa(tot_credit)} F", st_kpi_grn)],
            [Paragraph("TOTAL DÉBITS (SORTIES)", st_kpi_lbl), Paragraph(f"{_fmt_fcfa(tot_debit)} F", st_kpi_org)],
            [Paragraph("SOLDE NET", st_kpi_lbl), Paragraph(f"{_fmt_fcfa(solde_net)} F", st_kpi_val)],
            [Paragraph("CONFORMITÉ", st_kpi_lbl), Paragraph("Certifié SMT • 10 ans", st_kpi_val)],
        ]],
        colWidths=[46 * mm, 57 * mm, 57 * mm, 56 * mm, 57 * mm],
    )
    kpi_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), c_orange_soft),
        ("BOX", (0, 0), (-1, -1), 0.7, c_border),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, c_border),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 4 * mm))

    headers = [
        Paragraph("Date", st_th),
        Paragraph("Réf Pièce", st_th),
        Paragraph("Libellé / Tiers", st_th),
        Paragraph("Compte", st_th),
        Paragraph("Débit (F)", st_th),
        Paragraph("Crédit (F)", st_th),
        Paragraph("Preuve", st_th),
    ]
    rows: List[List[Any]] = [headers]
    for idx, ec in enumerate(ecritures):
        dt_txt = str(ec.get("date") or "")
        if ec.get("heure"):
            dt_txt = f"{dt_txt}<br/>{ec.get('heure')}"
        ref = str(ec.get("ref") or f"PC-2026-{idx + 1:03d}")
        lib = _xml_esc(str(ec.get("libelle") or ""))
        tiers = _xml_esc(str(ec.get("tiers") or ""))
        lib_html = f"<b>{lib}</b>" + (f"<br/><font size='6.5' color='#5f5b5d'>{tiers}</font>" if tiers else "")
        cpt = _xml_esc(str(ec.get("compte") or ""))
        deb = _parse_int_montant(ec.get("debit"))
        cred = _parse_int_montant(ec.get("credit"))
        rows.append([
            Paragraph(dt_txt, st_td_c),
            Paragraph(_xml_esc(ref), st_td_c),
            Paragraph(lib_html, st_td_l),
            Paragraph(cpt, st_td_c),
            Paragraph(f"{_fmt_fcfa(deb)} F" if deb > 0 else "—", st_td_r),
            Paragraph(f"{_fmt_fcfa(cred)} F" if cred > 0 else "—", st_td_r),
            Paragraph("Scellé 10 ans", st_td_org),
        ])
    if not ecritures:
        rows.append([
            Paragraph("—", st_td_c),
            Paragraph("—", st_td_c),
            Paragraph("Aucune écriture comptable sur cette période.", st_td_l),
            Paragraph("—", st_td_c),
            Paragraph("0 F", st_td_r),
            Paragraph("0 F", st_td_r),
            Paragraph("—", st_td_c),
        ])

    rows.append([
        Paragraph("<b>TOTAL</b>", st_td_c),
        Paragraph(f"<b>{len(ecritures)}</b>", st_td_c),
        Paragraph("<b>TOTAL GÉNÉRAL DU JOURNAL COMPTABLE</b>", st_td_l),
        Paragraph("<b>SMT</b>", st_td_c),
        Paragraph(f"{_fmt_fcfa(tot_debit)} F", st_td_b),
        Paragraph(f"{_fmt_fcfa(tot_credit)} F", st_td_b),
        Paragraph("Certifié", st_td_org),
    ])

    tbl = Table(rows, colWidths=[24 * mm, 28 * mm, 101 * mm, 28 * mm, 32 * mm, 32 * mm, 28 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), c_orange),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (0, 0), (-1, -1), 0.7, c_border),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, c_border),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#fafaf9")]),
        ("BACKGROUND", (0, -1), (-1, -1), c_orange_soft),
        ("LINEABOVE", (0, -1), (-1, -1), 1.2, c_orange),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 3.5 * mm))
    story.append(Paragraph(
        f"République du Sénégal • Conforme Acte Uniforme AUDCIF SYSCOHADA (Art. 24) • Document généré par Growth PME le {_xml_esc(date_edit)}.",
        st_foot,
    ))
    doc.build(story)
    return buf.getvalue()


def generer_journal_xlsx(
    ecritures: List[Dict[str, Any]],
    entreprise_info: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Génère un classeur Excel (.xlsx) natif pour le Journal Général avec le style Growth (#110F10 + #C2410C)."""
    from datetime import datetime as _dt

    ent = entreprise_info or {}
    nom_ent = str(ent.get("nom_entreprise") or ent.get("nom") or "Mon Entreprise").strip()
    date_edit = _dt.now().strftime("%d/%m/%Y à %H:%M")

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="1">
    <numFmt numFmtId="164" formatCode="#,##0"/>
  </numFmts>
  <fonts count="6">
    <font><sz val="10"/><color rgb="FF110F10"/><name val="Calibri"/></font>
    <font><b/><sz val="13"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFC2410C"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF110F10"/><name val="Calibri"/></font>
    <font><b/><sz val="10"/><color rgb="FF15803D"/><name val="Calibri"/></font>
  </fonts>
  <fills count="5">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF110F10"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFC2410C"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF7ED"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFE5E7EB"/></left>
      <right style="thin"><color rgb="FFE5E7EB"/></right>
      <top style="thin"><color rgb="FFE5E7EB"/></top>
      <bottom style="thin"><color rgb="FFE5E7EB"/></bottom>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="10">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="0" fontId="2" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="0" fontId="3" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center"/></xf>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="0" fontId="4" fillId="4" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="left"/></xf>
    <xf numFmtId="164" fontId="4" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
    <xf numFmtId="164" fontId="5" fillId="4" borderId="1" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="right"/></xf>
  </cellXfs>
</styleSheet>"""

    def cell_s(col_i: int, row_i: int, val: Any, style_i: int) -> str:
        ref = f"{_col_letter(col_i)}{row_i}"
        return f'<c r="{ref}" s="{style_i}" t="inlineStr"><is><t>{_xml_esc(str(val))}</t></is></c>'

    def cell_n(col_i: int, row_i: int, val: Any, style_i: int) -> str:
        ref = f"{_col_letter(col_i)}{row_i}"
        v = int(round(float(val or 0)))
        return f'<c r="{ref}" s="{style_i}"><v>{v}</v></c>'

    def cell_f(col_i: int, row_i: int, formula: str, style_i: int, cached_val: Any = 0) -> str:
        ref = f"{_col_letter(col_i)}{row_i}"
        v = int(round(float(cached_val or 0)))
        return f'<c r="{ref}" s="{style_i}"><f>{_xml_esc(formula)}</f><v>{v}</v></c>'

    tot_debit = sum(_parse_int_montant(ec.get("debit")) for ec in ecritures)
    tot_credit = sum(_parse_int_montant(ec.get("credit")) for ec in ecritures)

    rows_xml: List[str] = []
    # Row 1: Dark banner
    r1_cells = [cell_s(1, 1, f"GROWTH PME — {nom_ent} | Journal Général des Écritures Comptables (SYSCOHADA SMT)", 1)] + [
        cell_s(c, 1, "", 1) for c in range(2, 10)
    ]
    rows_xml.append(f'<row r="1" ht="30" customHeight="1">{"".join(r1_cells)}</row>')

    # Row 2: Subtitle & KPIs
    r2_cells = [
        cell_s(1, 2, f"Édité le {date_edit}", 2),
        cell_s(2, 2, "", 2), cell_s(3, 2, "", 2), cell_s(4, 2, "", 2), cell_s(5, 2, "", 2),
        cell_s(6, 2, "Total Débits :", 7),
        cell_n(7, 2, tot_debit, 8),
        cell_s(8, 2, "Total Crédits :", 7),
        cell_n(9, 2, tot_credit, 9),
    ]
    rows_xml.append(f'<row r="2" ht="20" customHeight="1">{"".join(r2_cells)}</row>')
    rows_xml.append('<row r="3" ht="8" customHeight="1"></row>')

    headers = [
        "N°", "Date", "Réf Pièce", "Libellé de l'Écriture",
        "Compte SYSCOHADA", "Tiers / Bénéficiaire", "Débit (FCFA)", "Crédit (FCFA)", "Statut Audit"
    ]
    r4_cells = [cell_s(i + 1, 4, h, 3) for i, h in enumerate(headers)]
    rows_xml.append(f'<row r="4" ht="30" customHeight="1">{"".join(r4_cells)}</row>')

    start_row = 5
    for idx, ec in enumerate(ecritures):
        r_idx = start_row + idx
        dt_txt = f"{ec.get('date') or ''} {ec.get('heure') or ''}".strip()
        ref = str(ec.get("ref") or f"PC-2026-{idx + 1:03d}")
        deb = _parse_int_montant(ec.get("debit"))
        cred = _parse_int_montant(ec.get("credit"))
        lib_txt = str(ec.get("libelle") or "")
        tiers_txt = str(ec.get("tiers") or "")
        n_lines = max(1, (len(lib_txt) + 38) // 39, (len(tiers_txt) + 23) // 24)
        row_h = max(20, min(68, 15 * n_lines + 5))
        c_list = [
            cell_s(1, r_idx, idx + 1, 5),
            cell_s(2, r_idx, dt_txt, 5),
            cell_s(3, r_idx, ref, 5),
            cell_s(4, r_idx, lib_txt, 4),
            cell_s(5, r_idx, ec.get("compte") or "", 5),
            cell_s(6, r_idx, tiers_txt, 4),
            cell_n(7, r_idx, deb, 6),
            cell_n(8, r_idx, cred, 6),
            cell_s(9, r_idx, "Certifié SYSCOHADA • 10 ans", 5),
        ]
        rows_xml.append(f'<row r="{r_idx}" ht="{row_h}" customHeight="1">{"".join(c_list)}</row>')

    end_row = start_row + max(0, len(ecritures) - 1)
    tot_row = start_row + len(ecritures)
    sum_deb = f"SUM(G{start_row}:G{end_row})" if ecritures else "0"
    sum_cred = f"SUM(H{start_row}:H{end_row})" if ecritures else "0"
    tot_cells = [
        cell_s(1, tot_row, "TOTAL", 7),
        cell_s(2, tot_row, "", 7),
        cell_s(3, tot_row, f"{len(ecritures)} écritures", 7),
        cell_s(4, tot_row, "TOTAL GÉNÉRAL DU JOURNAL COMPTABLE", 7),
        cell_s(5, tot_row, "", 7),
        cell_s(6, tot_row, "", 7),
        cell_f(7, tot_row, sum_deb, 8, tot_debit),
        cell_f(8, tot_row, sum_cred, 9, tot_credit),
        cell_s(9, tot_row, "Balance vérifiée", 7),
    ]
    rows_xml.append(f'<row r="{tot_row}" ht="24" customHeight="1">{"".join(tot_cells)}</row>')

    col_widths = [7, 19, 17, 42, 20, 26, 17, 17, 28]
    cols_xml = "".join(f'<col min="{i+1}" max="{i+1}" width="{w}" customWidth="1"/>' for i, w in enumerate(col_widths))

    sheet1_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetViews><sheetView workbookViewId="0"/></sheetViews>
  <sheetFormatPr defaultRowHeight="19"/>
  <cols>{cols_xml}</cols>
  <sheetData>{"".join(rows_xml)}</sheetData>
  <mergeCells count="2">
    <mergeCell ref="A1:I1"/>
    <mergeCell ref="A2:E2"/>
  </mergeCells>
</worksheet>"""

    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""
    rels_root = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""
    wb_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="Journal Général" sheetId="1" r:id="rId1"/></sheets>
</workbook>"""
    wb_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_root)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/styles.xml", styles_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1_xml)
    return out.getvalue()
