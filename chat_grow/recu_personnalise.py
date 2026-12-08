"""
Module Reçus & Factures Personnalisés à l'Effigie de l'Entreprise (Growth)
- 100 % à la demande du commerçant
- Choix libre du format : Image PNG HD (affichage direct WhatsApp) ou PDF officiel
- Personnalisation par description vocale OU à partir d'une photo d'exemplaire (Gemini Vision)
- Intégration du logo, couleur de marque, NINEA, RCCM, téléphone, adresse et pied de page
- Empreinte SHA-256 pour rattachement direct comme pièce justificative comptable si le client dit « Oui »
"""

import hashlib
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional, Tuple


COULEURS_MARQUE: Dict[str, str] = {
    "vert": "#168078",
    "emeraude": "#047857",
    "émeraude": "#047857",
    "turquoise": "#0d9488",
    "bleu": "#1d4ed8",
    "marine": "#1e3a8a",
    "bleu marine": "#1e3a8a",
    "noir": "#111827",
    "sombre": "#111827",
    "dore": "#b45309",
    "doré": "#b45309",
    "or": "#b45309",
    "jaune": "#ca8a04",
    "rouge": "#b91c1c",
    "bordeaux": "#881337",
    "violet": "#6d28d9",
    "mauve": "#7e22ce",
    "rose": "#be185d",
    "orange": "#c2410c",
    "marron": "#78350f",
    "gris": "#374151",
}


def _fmt_fcfa(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", " ")
    except Exception:
        return str(v)


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = (hex_color or "#168078").strip().lstrip("#")
    if len(h) != 6:
        h = "168078"
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return (22, 128, 120)


def extraire_preferences_recu_texte(user_text: str) -> Dict[str, Any]:
    """Extrait les préférences de personnalisation dictées ou écrites (couleur, format, mention bas de page, téléphone, adresse)."""
    out: Dict[str, Any] = {}
    if not user_text:
        return out
    t = user_text.lower().strip()

    # Format choisi (IMAGE ou PDF)
    if re.search(r"\b(pdf|document\s+pdf)\b", t):
        out["format"] = "PDF"
    elif re.search(r"\b(image|photo|png|visuel|capture)\b", t):
        out["format"] = "IMAGE"

    # Couleur de marque / montants (hex explicite ou nom français)
    m_hex = re.search(r"#([0-9a-f]{6})\b", t)
    if m_hex:
        out["couleur_hex"] = f"#{m_hex.group(1)}"
        out["couleur_montant_hex"] = f"#{m_hex.group(1)}"
    else:
        for nom_c in sorted(COULEURS_MARQUE.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(nom_c)}\b", t):
                out["couleur_hex"] = COULEURS_MARQUE[nom_c]
                out["couleur_montant_hex"] = COULEURS_MARQUE[nom_c]
                out["couleur_nom"] = nom_c
                break

    # Téléphone explicite pour le reçu
    m_tel = re.search(r"((?:\+?221\s*)?(?:7[05678]\s*\d{3}\s*\d{2}\s*\d{2}|\d{2}\s*\d{3}\s*\d{2}\s*\d{2}))", user_text)
    if m_tel:
        out["telephone_affiche"] = re.sub(r"\s+", " ", m_tel.group(1)).strip()

    # Mention / slogan en bas de reçu
    m_msg = re.search(
        r"(?:mention|slogan|pied\s+de\s+page|en\s+bas|message\s+(?:en\s+bas|du\s+bas)|[ée]cris\s+en\s+bas)\s*[:\-]?\s*[«\"']?([^»\"'\n]{4,120})[»\"']?",
        user_text,
        re.IGNORECASE,
    )
    if m_msg:
        out["mention_bas"] = m_msg.group(1).strip(" .")
    elif "ni repris ni échangé" in t or "ni repris ni echange" in t:
        out["mention_bas"] = "Marchandise ni reprise ni échangée. Merci pour votre confiance !"
    elif "merci pour votre fidélité" in t or "merci pour votre fidelite" in t:
        out["mention_bas"] = "Merci pour votre fidélité !"

    # Adresse explicite
    m_adr = re.search(r"(?:adresse|situ[ée]e?\s+[àa])\s*[:\-]?\s*([^\n,\.]{4,80})", user_text, re.IGNORECASE)
    if m_adr:
        out["adresse_affichee"] = m_adr.group(1).strip()

    return out


async def analyser_exemplaire_recu_gemini(media_bytes: bytes, mime_type: str = "image/jpeg") -> Dict[str, Any]:
    """Analyse une photo ou un PDF d'exemplaire de reçu envoyé par le commerçant via Gemini Vision."""
    fallback = {
        "couleur_hex": "#168078",
        "couleur_nom": "vert émeraude",
        "style": "MODERNE",
        "mention_bas": "Merci pour votre confiance !",
        "resume_style": "un style propre et structuré",
    }
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key or not media_bytes:
        return fallback

    try:
        import asyncio
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        part = types.Part.from_bytes(data=media_bytes, mime_type=mime_type or "image/jpeg")
        prompt = (
            "Tu es designer graphique pour reçus commerciaux au Sénégal.\n"
            "Analyse cet exemplaire de reçu/facture envoyé par un commerçant et extrais son style visuel.\n"
            "Réponds UNIQUEMENT en JSON strict :\n"
            "{\n"
            '  "couleur_hex": "#RRGGBB (couleur principale dominante du modèle)",\n'
            '  "couleur_nom": "nom simple en français de la couleur (ex: bleu marine, doré, vert émeraude)",\n'
            '  "style": "MODERNE" ou "CLASSIQUE" ou "MINIMALISTE",\n'
            '  "mention_bas": "phrase de pied de page visible sur l\'exemplaire, ou null",\n'
            '  "resume_style": "description courte en 1 phrase simple (ex: en-tête bleu marine avec tableau bordé et signature en bas)"\n'
            "}"
        )
        for model_name in ("gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.1-flash-lite"):
            try:
                res = await asyncio.to_thread(
                    client.models.generate_content,
                    model=model_name,
                    contents=[part, prompt],
                )
                raw = (getattr(res, "text", None) or "").strip()
                m = re.search(r"\{.*\}", raw, re.DOTALL)
                if m:
                    data = json.loads(m.group(0))
                    if isinstance(data, dict):
                        hx = str(data.get("couleur_hex") or "").strip()
                        if not re.match(r"^#[0-9a-fA-F]{6}$", hx):
                            data["couleur_hex"] = fallback["couleur_hex"]
                        return {**fallback, **{k: v for k, v in data.items() if v}}
            except Exception:
                continue
    except Exception as e:
        print(f"Info analyse exemplaire reçu : {e}")
    return fallback


def extraire_details_recu_demande(user_text: str) -> Dict[str, Any]:
    """Extrait les détails d'un reçu à générer depuis un vocal ou texte ('Fais un reçu pour Moussa, 25 000 FCFA, 2 boubous payés par Wave')."""
    from chat_grow.local_extractor import parse_montant_fcfa, detecter_source_paiement_explicite

    t = (user_text or "").strip()
    t_low = t.lower()
    montant = int(round(float(parse_montant_fcfa(t) or 0)))
    src_det, src_ok = detecter_source_paiement_explicite(t)
    mode_map = {
        "WAVE": "Wave",
        "ORANGE_MONEY": "Orange Money",
        "ESPECES": "Espèces",
        "BANQUE": "Virement / Banque",
    }
    mode_code = src_det if src_ok else "ESPECES"
    mode_label = mode_map.get(mode_code, "Espèces")

    fmt_force = None
    if re.search(r"\ben\s+pdf\b|\bpdf\b", t_low):
        fmt_force = "PDF"
    elif re.search(r"\ben\s+(?:image|photo|png)\b|\bimage\b", t_low):
        fmt_force = "IMAGE"

    # Extraction du nom du client
    client_nom = ""
    m_cli = re.search(
        r"(?:pour|au\s+nom\s+de|[àa]\s+l['’]ordre\s+de|client\s*[:\-]?)\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s\-\'’]{1,35}?)(?:\s*(?:,|de\s+\d|\d|pour\s+|pay[ée]|en\s+pdf|en\s+image)|$)",
        t,
        re.IGNORECASE,
    )
    if m_cli:
        cand_c = m_cli.group(1).strip(" ,.-:")
        if cand_c.lower() not in ("un", "une", "mon", "ma", "le", "la", "moi", "un client", "une cliente"):
            client_nom = cand_c.title()

    # Extraction des articles / objet
    articles = ""
    m_art = re.search(
        r"(?:montant\s+de\s+)?\d[\d\s\.,kK]*\s*(?:fcfa|f\s*cfa|cfa|francs?|f)?\s*(?:,|pour|de|:|-)?\s*([^,\n]{3,90}?)(?:\s*(?:pay[ée]s?\s|r[ée]gl[ée]s?\s|par\s+wave|en\s+esp[èe]ces|par\s+orange|en\s+pdf|en\s+image)|$)",
        t,
        re.IGNORECASE,
    )
    if m_art:
        cand_a = m_art.group(1).strip(" ,.-:")
        cand_a = re.sub(r"^(?:pour|de|d['’])\s+", "", cand_a, flags=re.IGNORECASE).strip()
        if len(cand_a) >= 2 and cand_a.lower() not in ("fcfa", "cfa", "francs", "wave", "especes", "espèces", "orange money", "pdf", "image"):
            articles = cand_a

    est_credit = any(k in t_low for k in ("à crédit", "a credit", "crédit", "credit", "reste à payer", "acompte"))

    return {
        "client_nom": client_nom,
        "montant_fcfa": montant,
        "articles": articles,
        "mode_code": mode_code,
        "mode_label": mode_label,
        "mode_mentionne": bool(src_ok),
        "format_force": fmt_force,
        "est_credit": est_credit,
    }


def _prefixed_article_nature(article: str, afficher_nature: bool = False) -> str:
    """Préfixe 'Service : ' ou 'Produit : ' si le commerçant a activé l'affichage de la nature sur ses reçus."""
    a = str(article or "Prestation / Vente").strip()
    if not afficher_nature or a.lower().startswith(("service :", "produit :", "service -", "produit -")):
        return a
    mots_srv = (
        "service", "prestation", "site web", "web", "application", "logiciel", "développement", "developpement",
        "logo", "design", "graphisme", "coiffure", "tresse", "couture", "réparation", "reparation",
        "livraison", "conseil", "formation", "installation", "maintenance", "nettoyage", "transport", "création", "creation",
    )
    prefix = "Service" if any(k in a.lower() for k in mots_srv) else "Produit"
    return f"{prefix} : {a}"


def generer_recu_personnalise_pdf(config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str]:
    """Génère un reçu PDF style ticket de caisse épuré (par défaut) à l'effigie de l'entreprise. Retourne (file_path, sha256)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    docs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "documents")
    os.makedirs(docs_dir, exist_ok=True)
    cli_safe = re.sub(r"[^a-zA-Z0-9]+", "_", str(details.get("client_nom") or "client")).strip("_")[:24] or "client"
    ref_code = f"REC-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    out_path = os.path.join(docs_dir, f"recu_{cli_safe}_{uuid.uuid4().hex[:6]}.pdf")

    ink = colors.HexColor("#111827")
    amt_hex = str(config_ent.get("couleur_montant_hex") or "").strip()
    amt_col = colors.HexColor(amt_hex) if re.match(r"^#[0-9a-fA-F]{6}$", amt_hex) else ink
    muted = colors.HexColor("#4b5563")
    line_col = colors.HexColor("#9ca3af")

    nom_ent = str(config_ent.get("nom_entreprise") or "Votre Entreprise").strip()
    ninea = str(config_ent.get("ninea") or "").strip()
    rccm = str(config_ent.get("rccm") or "").strip()
    tel_ent = str(config_ent.get("telephone_affiche") or "").strip()
    adr_ent = str(config_ent.get("adresse_affichee") or "").strip()
    mention_bas = str(config_ent.get("mention_bas") or "Merci pour votre confiance !").strip()
    logo_path = str(config_ent.get("logo_path") or "").strip()

    st_title = ParagraphStyle("TkTitle", fontName="Courier-Bold", fontSize=14, leading=17, alignment=TA_CENTER, textColor=ink)
    st_sub = ParagraphStyle("TkSub", fontName="Courier", fontSize=8.5, leading=11.5, alignment=TA_CENTER, textColor=muted)
    st_l = ParagraphStyle("TkL", fontName="Courier", fontSize=9, leading=12, alignment=TA_LEFT, textColor=ink)
    st_r = ParagraphStyle("TkR", fontName="Courier", fontSize=9, leading=12, alignment=TA_RIGHT, textColor=amt_col)
    st_tot_l = ParagraphStyle("TkTotL", fontName="Courier-Bold", fontSize=11, leading=14, alignment=TA_LEFT, textColor=ink)
    st_tot_r = ParagraphStyle("TkTotR", fontName="Courier-Bold", fontSize=12.5, leading=15, alignment=TA_RIGHT, textColor=amt_col)
    st_dash = ParagraphStyle("TkDash", fontName="Courier", fontSize=8.5, leading=10, alignment=TA_CENTER, textColor=line_col)

    W_INNER = 9.2 * cm
    story = []
    if logo_path and os.path.exists(logo_path):
        try:
            img_logo = RLImage(logo_path, width=2.0 * cm, height=2.0 * cm, kind="proportional")
            img_logo.hAlign = "CENTER"
            story.append(img_logo)
            story.append(Spacer(1, 0.2 * cm))
        except Exception:
            pass

    story.append(Paragraph(nom_ent.upper(), st_title))
    if adr_ent:
        story.append(Paragraph(adr_ent, st_sub))
    if tel_ent:
        story.append(Paragraph(f"Tel : {tel_ent}", st_sub))
    story.append(Spacer(1, 0.25 * cm))
    story.append(Paragraph("-" * 44, st_dash))
    story.append(Spacer(1, 0.15 * cm))

    date_fr = str(details.get("date_recu") or "").strip() or datetime.now().strftime("%d/%m/%Y %H:%M")
    client_nom = str(details.get("client_nom") or "Client").strip()
    mode_lbl = str(details.get("mode_label") or details.get("mode_paiement") or "Espèces").strip()

    meta_tbl = Table(
        [
            [Paragraph(f"Recu N° {ref_code[-9:]}", st_l), Paragraph(date_fr, st_r)],
            [Paragraph(f"Client : {client_nom[:22]}", st_l), Paragraph(mode_lbl[:18], st_r)],
        ],
        colWidths=[W_INNER * 0.54, W_INNER * 0.46],
    )
    meta_tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    story.append(meta_tbl)
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph("-" * 44, st_dash))
    story.append(Spacer(1, 0.2 * cm))

    mnt_tot = int(round(float(details.get("montant_total_fcfa") or details.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details.get("montant_paye_fcfa") if details.get("montant_paye_fcfa") is not None else (0 if details.get("est_credit") else (details.get("montant_fcfa") or mnt_tot)))))
    reste_p = int(round(float(details.get("reste_a_payer_fcfa") if details.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))

    afficher_nat = bool(config_ent.get("afficher_nature"))
    articles_str = _prefixed_article_nature(str(details.get("articles") or "Vente / Prestation").strip(), afficher_nat)
    lignes_items = details.get("lignes") if isinstance(details.get("lignes"), list) and len(details.get("lignes")) > 0 else None
    if lignes_items:
        item_rows_pdf = []
        for lg_it in lignes_items:
            d_it = str(lg_it.get("date") or "").strip()
            a_it = _prefixed_article_nature(str(lg_it.get("article") or "Prestation / Vente").strip(), afficher_nat)
            m_it = int(round(float(lg_it.get("montant_fcfa") or 0)))
            lbl_it = f"<font size='7.5' color='#4b5563'>{d_it}</font><br/>{a_it}" if d_it else a_it
            item_rows_pdf.append([Paragraph(lbl_it, st_l), Paragraph(f"{_fmt_fcfa(m_it)} FCFA", st_r)])
    else:
        item_rows_pdf = [[Paragraph(articles_str, st_l), Paragraph(f"{_fmt_fcfa(mnt_tot)} FCFA", st_r)]]
    item_tbl = Table(
        item_rows_pdf,
        colWidths=[W_INNER * 0.62, W_INNER * 0.38],
    )
    item_tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(item_tbl)
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph("=" * 44, st_dash))
    story.append(Spacer(1, 0.15 * cm))

    tot_rows = [[Paragraph("TOTAL :", st_tot_l), Paragraph(f"{_fmt_fcfa(mnt_tot)} FCFA", st_tot_r)]]
    if reste_p > 0 or details.get("est_credit"):
        tot_rows.append([Paragraph("Paye :", st_l), Paragraph(f"{_fmt_fcfa(mnt_paye)} FCFA", st_r)])
        tot_rows.append([Paragraph("Reste a payer :", st_l), Paragraph(f"{_fmt_fcfa(max(0, reste_p))} FCFA", st_r)])
    else:
        tot_rows.append([Paragraph(f"Regle ({mode_lbl}) :", st_l), Paragraph(f"{_fmt_fcfa(mnt_paye)} FCFA", st_r)])

    tot_tbl = Table(tot_rows, colWidths=[W_INNER * 0.50, W_INNER * 0.50])
    tot_tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(tot_tbl)
    story.append(Spacer(1, 0.25 * cm))
    story.append(Paragraph("-" * 44, st_dash))
    story.append(Spacer(1, 0.25 * cm))

    if ninea:
        story.append(Paragraph(f"NINEA : {ninea}", st_sub))
    if rccm:
        story.append(Paragraph(f"RCCM : {rccm}", st_sub))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(mention_bas, st_sub))
    story.append(Spacer(1, 0.12 * cm))
    story.append(Paragraph(f"Emis par {nom_ent} via Growth", st_sub))

    # Format ticket de caisse authentique (10.8 cm x 17.5 cm)
    doc = SimpleDocTemplate(
        out_path,
        pagesize=(10.8 * cm, 17.5 * cm),
        rightMargin=0.8 * cm,
        leftMargin=0.8 * cm,
        topMargin=0.9 * cm,
        bottomMargin=0.9 * cm,
    )
    doc.build(story)

    with open(out_path, "rb") as f_h:
        sha = hashlib.sha256(f_h.read()).hexdigest()
    return out_path, sha


def generer_recu_personnalise_png(config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str]:
    """Génère un reçu Image PNG HD style ticket de caisse papier authentique (par défaut), prêt à transférer sur WhatsApp."""
    from PIL import Image, ImageDraw, ImageFont

    imgs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
    os.makedirs(imgs_dir, exist_ok=True)
    cli_safe = re.sub(r"[^a-zA-Z0-9]+", "_", str(details.get("client_nom") or "client")).strip("_")[:24] or "client"
    ref_code = f"REC-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    out_path = os.path.join(imgs_dir, f"recu_{cli_safe}_{uuid.uuid4().hex[:6]}.png")

    lignes_items = details.get("lignes") if isinstance(details.get("lignes"), list) and len(details.get("lignes")) > 0 else None
    extra_h = max(0, (len(lignes_items) - 1) * 95) if lignes_items else 0
    W, H = 900, 1340 + extra_h
    bg_outer = (241, 245, 249)
    paper_bg = (255, 255, 255)
    ink = (20, 24, 31)
    amt_hex_p = str(config_ent.get("couleur_montant_hex") or "").strip()
    amt_rgb = _hex_to_rgb(amt_hex_p) if re.match(r"^#[0-9a-fA-F]{6}$", amt_hex_p) else ink
    muted = (82, 92, 106)
    dash_col = (156, 163, 175)
    border_col = (218, 224, 232)

    img = Image.new("RGB", (W, H), bg_outer)
    draw = ImageDraw.Draw(img)

    # Feuille ticket blanche centrée avec bordure subtile
    pad_x, pad_y = 54, 48
    draw.rectangle([(pad_x + 4, pad_y + 6), (W - pad_x + 4, H - pad_y + 6)], fill=(224, 230, 238))
    draw.rectangle([(pad_x, pad_y), (W - pad_x, H - pad_y)], fill=paper_bg, outline=border_col, width=2)

    def _load_mono(size: int, bold: bool = False):
        candidates = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
                "C:/Windows/Fonts/consolab.ttf",
                "C:/Windows/Fonts/courbd.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                "C:/Windows/Fonts/consola.ttf",
                "C:/Windows/Fonts/cour.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
        )
        for fp in candidates:
            if os.path.exists(fp):
                try:
                    return ImageFont.truetype(fp, size)
                except Exception:
                    pass
        return ImageFont.load_default()

    f_ent = _load_mono(38, bold=True)
    f_sub = _load_mono(22, bold=False)
    f_txt = _load_mono(25, bold=False)
    f_bold = _load_mono(26, bold=True)
    f_tot = _load_mono(38, bold=True)
    f_small = _load_mono(20, bold=False)

    def _text_w(txt: str, font) -> int:
        bb = draw.textbbox((0, 0), txt, font=font)
        return bb[2] - bb[0]

    def _draw_center(y_pos: int, txt: str, font, fill=ink):
        tw = _text_w(txt, font)
        draw.text(((W - tw) // 2, y_pos), txt, fill=fill, font=font)

    def _draw_lr(y_pos: int, left_t: str, right_t: str, font_l=f_txt, font_r=f_txt, fill_l=ink, fill_r=ink):
        x_l = pad_x + 48
        x_r = W - pad_x - 48 - _text_w(right_t, font_r)
        draw.text((x_l, y_pos), left_t, fill=fill_l, font=font_l)
        draw.text((x_r, y_pos), right_t, fill=fill_r, font=font_r)

    def _draw_dash(y_pos: int, ch: str = "-"):
        line_s = (ch + " ") * 25
        _draw_center(y_pos, line_s.strip(), f_sub, fill=dash_col)

    y = pad_y + 48
    logo_path = str(config_ent.get("logo_path") or "").strip()
    if logo_path and os.path.exists(logo_path):
        try:
            lg = Image.open(logo_path).convert("RGBA")
            lg.thumbnail((110, 110))
            lx = (W - lg.width) // 2
            img.paste(lg, (lx, y), lg)
            y += lg.height + 20
        except Exception:
            pass

    nom_ent = str(config_ent.get("nom_entreprise") or "Votre Entreprise").strip()[:28]
    _draw_center(y, nom_ent.upper(), f_ent, fill=ink)
    y += 54

    if config_ent.get("adresse_affichee"):
        _draw_center(y, str(config_ent["adresse_affichee"])[:40], f_sub, fill=muted)
        y += 32
    if config_ent.get("telephone_affiche"):
        _draw_center(y, f"Tel : {config_ent['telephone_affiche']}", f_sub, fill=muted)
        y += 32

    y += 18
    _draw_dash(y, "-")
    y += 42

    date_fr = str(details.get("date_recu") or "").strip() or datetime.now().strftime("%d/%m/%Y %H:%M")
    client_nom = str(details.get("client_nom") or "Client").strip()[:24]
    mode_lbl = str(details.get("mode_label") or details.get("mode_paiement") or "Espèces").strip()[:18]

    _draw_lr(y, f"Recu N° {ref_code[-9:]}", date_fr, f_txt, f_txt, ink, muted)
    y += 42
    _draw_lr(y, f"Client : {client_nom}", mode_lbl, f_txt, f_bold, ink, ink)
    y += 46

    _draw_dash(y, "-")
    y += 46

    mnt_tot = int(round(float(details.get("montant_total_fcfa") or details.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details.get("montant_paye_fcfa") if details.get("montant_paye_fcfa") is not None else (0 if details.get("est_credit") else (details.get("montant_fcfa") or mnt_tot)))))
    reste_p = int(round(float(details.get("reste_a_payer_fcfa") if details.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))

    afficher_nat_p = bool(config_ent.get("afficher_nature"))
    if lignes_items:
        for lg_it in lignes_items:
            d_it = str(lg_it.get("date") or "").strip()
            a_it = _prefixed_article_nature(str(lg_it.get("article") or "Prestation / Vente").strip(), afficher_nat_p)
            m_it = int(round(float(lg_it.get("montant_fcfa") or 0)))
            if d_it:
                draw.text((pad_x + 48, y), d_it, fill=muted, font=f_small)
                y += 28
            a_short = a_it[:26]
            _draw_lr(y, a_short, f"{_fmt_fcfa(m_it)} FCFA", f_bold, f_bold, ink, amt_rgb)
            y += 38
            if len(a_it) > 26:
                draw.text((pad_x + 48, y), a_it[26:54].strip(), fill=muted, font=f_sub)
                y += 30
            y += 10
    else:
        articles_raw = _prefixed_article_nature(str(details.get("articles") or "Vente / Prestation").strip(), afficher_nat_p)
        # Découpage propre sur 2 lignes si libellé long
        art_lines = []
        cur_l = ""
        for w_a in articles_raw.split():
            if len(cur_l) + len(w_a) + 1 <= 26:
                cur_l = (cur_l + " " + w_a).strip()
            else:
                if cur_l:
                    art_lines.append(cur_l)
                cur_l = w_a
        if cur_l:
            art_lines.append(cur_l)
        if not art_lines:
            art_lines = ["Vente / Prestation"]

        _draw_lr(y, art_lines[0], f"{_fmt_fcfa(mnt_tot)} FCFA", f_bold, f_bold, ink, amt_rgb)
        y += 38
        for extra_l in art_lines[1:3]:
            draw.text((pad_x + 48, y), extra_l, fill=muted, font=f_sub)
            y += 32

    y += 28
    _draw_dash(y, "=")
    y += 48

    _draw_lr(y, "TOTAL :", f"{_fmt_fcfa(mnt_tot)} FCFA", f_tot, f_tot, ink, amt_rgb)
    y += 66

    if reste_p > 0 or details.get("est_credit"):
        _draw_lr(y, "Paye :", f"{_fmt_fcfa(mnt_paye)} FCFA", f_txt, f_txt, muted, amt_rgb)
        y += 40
        _draw_lr(y, "Reste a payer :", f"{_fmt_fcfa(max(0, reste_p))} FCFA", f_bold, f_bold, ink, amt_rgb)
        y += 48
    else:
        _draw_lr(y, f"Regle ({mode_lbl}) :", f"{_fmt_fcfa(mnt_paye)} FCFA", f_txt, f_txt, muted, amt_rgb)
        y += 48

    y += 24
    _draw_dash(y, "-")
    y += 48

    # Bloc pied de page centré (NINEA, RCCM, Mention)
    if config_ent.get("ninea"):
        _draw_center(y, f"NINEA : {config_ent['ninea']}", f_sub, fill=muted)
        y += 34
    if config_ent.get("rccm"):
        _draw_center(y, f"RCCM : {config_ent['rccm']}", f_sub, fill=muted)
        y += 34
    y += 18
    mention_bas = str(config_ent.get("mention_bas") or "Merci pour votre confiance !")[:46]
    _draw_center(y, mention_bas, f_bold, fill=ink)
    y += 48
    _draw_center(y, f"Recu officiel emis par {nom_ent} via Growth", f_small, fill=muted)

    img.save(out_path, format="PNG", optimize=True)
    with open(out_path, "rb") as f_h:
        sha = hashlib.sha256(f_h.read()).hexdigest()
    return out_path, sha


def detecter_ressemblances_recus_vs_releve(
    txs_releve: list,
    operateur_releve: str,
    existing_txs: list,
) -> Tuple[list, list]:
    """
    Compare les entrées d'un relevé Wave/Orange Money aux reçus personnalisés déjà enregistrés en base.
    Si une ligne du relevé ressemble à un reçu existant (même montant + même opérateur + date à ±2 jours),
    elle est isolée dans `ressemblances` pour demander confirmation à l'utilisateur AVANT d'éviter le doublon.
    Retourne (txs_sans_conflit, ressemblances).
    """
    op_up = str(operateur_releve or "").upper().strip()
    if not txs_releve or not existing_txs:
        return list(txs_releve or []), []

    # Filtrer les transactions existantes issues d'un reçu client (même opérateur, ENTREE)
    recus_existants = []
    for ex in existing_txs:
        src_ex = str(ex.get("source_paiement") or "").upper().strip()
        flux_ex = str(ex.get("type_flux") or "").upper().strip()
        lib_ex = str(ex.get("libelle") or "")
        if flux_ex == "ENTREE" and src_ex == op_up and (lib_ex.startswith("Vente (") or "reçu" in lib_ex.lower() or "recu" in lib_ex.lower()):
            recus_existants.append(ex)

    if not recus_existants:
        return list(txs_releve), []

    def _parse_iso(d_str: str):
        try:
            return datetime.strptime(str(d_str or "")[:10], "%Y-%m-%d").date()
        except Exception:
            return None

    used_recu_ids = set()
    txs_clean = []
    ressemblances = []
    for tx_r in txs_releve:
        flux_r = str(tx_r.get("type_flux") or tx_r.get("type") or "").upper()
        mnt_r = int(round(float(tx_r.get("montant_fcfa") or tx_r.get("montant") or 0)))
        dt_r = _parse_iso(tx_r.get("date_operation") or tx_r.get("date") or "")
        match_ex = None
        if flux_r in ("ENTREE", "CREDIT", "IN") and mnt_r > 0:
            for ex in recus_existants:
                ex_id = ex.get("id") or id(ex)
                if ex_id in used_recu_ids:
                    continue
                mnt_ex = int(round(float(ex.get("montant_fcfa") or 0)))
                if mnt_ex != mnt_r:
                    continue
                dt_ex = _parse_iso(ex.get("date_operation") or ex.get("created_at") or "")
                if dt_r and dt_ex and abs((dt_r - dt_ex).days) > 2:
                    continue
                match_ex = ex
                used_recu_ids.add(ex_id)
                break
        if match_ex:
            ressemblances.append({
                "tx_releve": tx_r,
                "recu_existant": {
                    "id": match_ex.get("id"),
                    "libelle": match_ex.get("libelle") or "Reçu client",
                    "montant_fcfa": int(round(float(match_ex.get("montant_fcfa") or 0))),
                    "date_operation": str(match_ex.get("date_operation") or match_ex.get("created_at") or "")[:10],
                    "source_paiement": op_up,
                },
            })
        else:
            txs_clean.append(tx_r)

    return txs_clean, ressemblances
