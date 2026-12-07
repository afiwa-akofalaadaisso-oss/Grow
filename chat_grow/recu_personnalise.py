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

    # Couleur de marque (hex explicite ou nom français)
    m_hex = re.search(r"#([0-9a-f]{6})\b", t)
    if m_hex:
        out["couleur_hex"] = f"#{m_hex.group(1)}"
    else:
        for nom_c in sorted(COULEURS_MARQUE.keys(), key=len, reverse=True):
            if re.search(rf"\b{re.escape(nom_c)}\b", t):
                out["couleur_hex"] = COULEURS_MARQUE[nom_c]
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


def generer_recu_personnalise_pdf(config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str]:
    """Génère un reçu PDF personnalisé à l'effigie de l'entreprise. Retourne (file_path, sha256)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    docs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "documents")
    os.makedirs(docs_dir, exist_ok=True)
    cli_safe = re.sub(r"[^a-zA-Z0-9]+", "_", str(details.get("client_nom") or "client")).strip("_")[:24] or "client"
    ref_code = f"REC-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    out_path = os.path.join(docs_dir, f"recu_{cli_safe}_{uuid.uuid4().hex[:6]}.pdf")

    brand_hex = config_ent.get("couleur_hex") or "#168078"
    brand_col = colors.HexColor(brand_hex)
    dark_col = colors.HexColor("#0f172a")
    muted_col = colors.HexColor("#64748b")
    soft_bg = colors.HexColor("#f8fafc")

    nom_ent = config_ent.get("nom_entreprise") or "Votre Entreprise"
    ninea = config_ent.get("ninea") or ""
    rccm = config_ent.get("rccm") or ""
    tel_ent = config_ent.get("telephone_affiche") or ""
    adr_ent = config_ent.get("adresse_affichee") or ""
    mention_bas = config_ent.get("mention_bas") or "Merci pour votre confiance !"
    logo_path = config_ent.get("logo_path") or ""

    styles = getSampleStyleSheet()
    st_ent = ParagraphStyle("EntTitle", parent=styles["Heading1"], fontSize=17, textColor=brand_col, spaceAfter=2)
    st_meta = ParagraphStyle("EntMeta", parent=styles["Normal"], fontSize=9, textColor=muted_col, leading=13)
    st_recu = ParagraphStyle("RecuTag", parent=styles["Heading2"], fontSize=13, textColor=dark_col, spaceBefore=8, spaceAfter=8)
    st_foot = ParagraphStyle("RecuFoot", parent=styles["Normal"], fontSize=9.5, textColor=muted_col, leading=14)

    story = []
    meta_parts = []
    if adr_ent:
        meta_parts.append(adr_ent)
    if tel_ent:
        meta_parts.append(f"Tél : {tel_ent}")
    if ninea:
        meta_parts.append(f"NINEA : {ninea}")
    if rccm:
        meta_parts.append(f"RCCM : {rccm}")
    meta_line = " &bull; ".join(meta_parts) if meta_parts else "Reçu officiel"

    header_text = [Paragraph(f"<b>{nom_ent}</b>", st_ent), Paragraph(meta_line, st_meta)]
    if logo_path and os.path.exists(logo_path):
        try:
            img_logo = RLImage(logo_path, width=2.4*cm, height=2.4*cm, kind="proportional")
            t_head = Table([[img_logo, header_text]], colWidths=[3*cm, 14*cm])
            t_head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
            story.append(t_head)
        except Exception:
            story.extend(header_text)
    else:
        story.extend(header_text)

    # Ligne de couleur de marque
    t_bar = Table([[""]], colWidths=[17*cm], rowHeights=[0.12*cm])
    t_bar.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), brand_col)]))
    story.append(Spacer(1, 0.25*cm))
    story.append(t_bar)
    story.append(Spacer(1, 0.3*cm))

    date_fr = str(details.get("date_recu") or "").strip() or datetime.now().strftime("%d/%m/%Y à %H:%M")
    story.append(Paragraph(f"REÇU N° {ref_code} &nbsp;&nbsp;|&nbsp;&nbsp; Le {date_fr}", st_recu))

    mnt_tot = int(round(float(details.get("montant_total_fcfa") or details.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details.get("montant_paye_fcfa") if details.get("montant_paye_fcfa") is not None else (details.get("montant_fcfa") or mnt_tot))))
    reste_p = int(round(float(details.get("reste_a_payer_fcfa") if details.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))

    rows = [
        ["Client", str(details.get("client_nom") or "Client")],
        ["Date", date_fr],
        ["Désignation / Articles", str(details.get("articles") or "Vente / Prestation")],
    ]
    if mnt_tot > 0 and mnt_tot != mnt_paye:
        rows.append(["Montant total", f"{_fmt_fcfa(mnt_tot)} FCFA"])
    rows.append(["Montant payé", f"{_fmt_fcfa(mnt_paye)} FCFA"])
    if reste_p > 0 or details.get("reste_a_payer_fcfa") is not None:
        rows.append(["Reste à payer", f"{_fmt_fcfa(max(0, reste_p))} FCFA"])
    rows.append(["Mode de paiement", str(details.get("mode_label") or "Espèces")])
    rows.append(["Statut", "ACOMPTE / CRÉDIT" if (reste_p > 0 or details.get("est_credit")) else "PAYÉ"])
    tbl = Table(rows, colWidths=[5.5*cm, 11.5*cm])
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), soft_bg),
        ("TEXTCOLOR", (0, 0), (0, -1), brand_col),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
        ("FONTNAME", (1, 2), (1, 2), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 11),
        ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 0.6*cm))
    story.append(Paragraph(f"<b>{mention_bas}</b>", st_foot))
    story.append(Spacer(1, 0.2*cm))
    story.append(Paragraph(f"<font size='8' color='#94a3b8'>Reçu certifié émis par {nom_ent} via Growth • Réf : {ref_code}</font>", st_foot))

    doc = SimpleDocTemplate(out_path, pagesize=A4, rightMargin=2*cm, leftMargin=2*cm, topMargin=1.8*cm, bottomMargin=1.8*cm)
    doc.build(story)

    with open(out_path, "rb") as f_h:
        sha = hashlib.sha256(f_h.read()).hexdigest()
    return out_path, sha


def generer_recu_personnalise_png(config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str]:
    """Génère un reçu Image PNG HD (1080x1280) à l'effigie de l'entreprise, prêt à transférer sur WhatsApp."""
    from PIL import Image, ImageDraw, ImageFont

    imgs_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
    os.makedirs(imgs_dir, exist_ok=True)
    cli_safe = re.sub(r"[^a-zA-Z0-9]+", "_", str(details.get("client_nom") or "client")).strip("_")[:24] or "client"
    ref_code = f"REC-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
    out_path = os.path.join(imgs_dir, f"recu_{cli_safe}_{uuid.uuid4().hex[:6]}.png")

    W, H = 1080, 1280
    brand_rgb = _hex_to_rgb(config_ent.get("couleur_hex") or "#168078")
    dark_rgb = (15, 23, 42)
    muted_rgb = (100, 116, 139)
    border_rgb = (226, 232, 240)
    bg_soft = (248, 250, 252)

    img = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    def _load_font(size: int, bold: bool = False):
        candidates = (
            ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeui.ttf"]
            if bold
            else ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf"]
        )
        for fp in candidates:
            if os.path.exists(fp):
                try:
                    return ImageFont.truetype(fp, size)
                except Exception:
                    pass
        return ImageFont.load_default()

    f_title = _load_font(44, bold=True)
    f_sub = _load_font(24, bold=False)
    f_sec = _load_font(30, bold=True)
    f_lbl = _load_font(26, bold=True)
    f_val = _load_font(28, bold=False)
    f_big = _load_font(46, bold=True)
    f_foot = _load_font(23, bold=False)

    # Bandeau supérieur couleur de marque
    draw.rectangle([(0, 0), (W, 240)], fill=brand_rgb)
    text_x = 64
    logo_path = config_ent.get("logo_path") or ""
    if logo_path and os.path.exists(logo_path):
        try:
            lg = Image.open(logo_path).convert("RGBA")
            lg.thumbnail((150, 150))
            bg_lg = Image.new("RGBA", (lg.width + 16, lg.height + 16), (255, 255, 255, 255))
            bg_lg.paste(lg, (8, 8), lg)
            img.paste(bg_lg.convert("RGB"), (56, 45))
            text_x = 56 + bg_lg.width + 28
        except Exception:
            pass

    nom_ent = str(config_ent.get("nom_entreprise") or "Votre Entreprise")[:32]
    draw.text((text_x, 58), nom_ent, fill=(255, 255, 255), font=f_title)

    meta_bits = []
    if config_ent.get("telephone_affiche"):
        meta_bits.append(f"Tél : {config_ent['telephone_affiche']}")
    if config_ent.get("ninea"):
        meta_bits.append(f"NINEA : {config_ent['ninea']}")
    if config_ent.get("rccm"):
        meta_bits.append(f"RCCM : {config_ent['rccm']}")
    if config_ent.get("adresse_affichee"):
        meta_bits.append(str(config_ent["adresse_affichee"])[:38])
    y_m = 122
    for line_m in (" • ".join(meta_bits[:2]), " • ".join(meta_bits[2:4])):
        if line_m.strip():
            draw.text((text_x, y_m), line_m[:62], fill=(240, 253, 250), font=f_sub)
            y_m += 34

    # En-tête Reçu + Date
    date_fr = str(details.get("date_recu") or "").strip() or datetime.now().strftime("%d/%m/%Y à %H:%M")
    draw.text((64, 285), f"REÇU DE PAIEMENT  •  {ref_code}", fill=dark_rgb, font=f_sec)
    draw.text((64, 330), f"Date : {date_fr}", fill=muted_rgb, font=f_sub)

    mnt_tot = int(round(float(details.get("montant_total_fcfa") or details.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details.get("montant_paye_fcfa") if details.get("montant_paye_fcfa") is not None else (details.get("montant_fcfa") or mnt_tot))))
    reste_p = int(round(float(details.get("reste_a_payer_fcfa") if details.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))

    # Carte Montant principal
    draw.rounded_rectangle([(64, 390), (W - 64, 540)], radius=20, fill=bg_soft, outline=brand_rgb, width=3)
    draw.text((96, 410), "MONTANT PAYÉ", fill=brand_rgb, font=f_sub)
    mnt_txt = f"{_fmt_fcfa(mnt_paye)} FCFA"
    draw.text((96, 452), mnt_txt, fill=dark_rgb, font=f_big)
    badge_txt = f"RESTE {_fmt_fcfa(reste_p)} F" if reste_p > 0 else ("CRÉDIT / ACOMPTE" if details.get("est_credit") else "PAYÉ")
    draw.rounded_rectangle([(W - 350, 440), (W - 96, 500)], radius=14, fill=brand_rgb)
    draw.text((W - 330, 456), badge_txt[:18], fill=(255, 255, 255), font=f_sub)

    # Tableau des lignes
    rows = [
        ("Client", str(details.get("client_nom") or "Client")[:42]),
        ("Articles / Objet", str(details.get("articles") or "Vente / Prestation")[:44]),
        ("Mode de paiement", str(details.get("mode_label") or "Espèces")),
        ("Reste à payer", f"{_fmt_fcfa(max(0, reste_p))} FCFA" + (f" (sur {_fmt_fcfa(mnt_tot)} F)" if mnt_tot > 0 and mnt_tot != mnt_paye else "")),
    ]
    y_row = 595
    for lbl, val in rows:
        draw.rounded_rectangle([(64, y_row), (W - 64, y_row + 92)], radius=12, fill=(255, 255, 255), outline=border_rgb, width=2)
        draw.text((92, y_row + 28), lbl, fill=muted_rgb, font=f_lbl)
        draw.text((420, y_row + 28), val, fill=dark_rgb, font=f_val)
        y_row += 110

    # Pied de page personnalisé
    mention_bas = str(config_ent.get("mention_bas") or "Merci pour votre confiance !")[:72]
    draw.line([(64, 1085), (W - 64, 1085)], fill=border_rgb, width=2)
    draw.text((64, 1112), mention_bas, fill=dark_rgb, font=f_lbl)
    draw.text((64, 1160), f"Reçu officiel émis par {nom_ent} via Growth", fill=muted_rgb, font=f_foot)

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
