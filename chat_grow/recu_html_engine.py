# -*- coding: utf-8 -*-
"""
Growth — Moteur de Reçus Dynamique HTML/CSS (WeasyPrint + PyMuPDF + IA).

Supprime la limite des options codées en dur : chaque commerçant dispose d'un
template HTML/CSS libre mémorisé dans donnees_onboarding['modele_recu']['html_template'].
Toute demande visuelle (logo à droite/gauche, filigrane en fond, colonnes, cadre,
couleurs, police, signature, style d'un exemplaire photo) fait évoluer ce HTML/CSS
via Gemini, tandis que Python injecte 100 % des montants, dates, numéros séquentiels
et QR code SHA-256 de manière déterministe.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


REQUIRED_PLACEHOLDERS = (
    "{{NOM_ENTREPRISE}}",
    "{{RECU_NUMERO}}",
    "{{DATE_FR}}",
    "{{CLIENT_NOM}}",
    "{{LIGNES_HTML}}",
    "{{TOTAL_FCFA}}",
    "{{DETAILS_PAIEMENT_HTML}}",
    "{{QR_IMG_TAG}}",
    "{{VERIF_FOOTER}}",
)

_FONTS_DIR = Path(__file__).resolve().parent / "static" / "fonts"
_STATIC_DIR = Path(__file__).resolve().parent / "static"

DEFAULT_RECU_HTML = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8" />
<style>
  {{FONT_FACES_CSS}}
  @page { size: 108mm auto; margin: 0; }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 0;
    background: {{BG_COLOR}};
    color: #111827;
    font-family: 'Lato', 'DejaVu Sans', Arial, sans-serif;
    font-size: 10pt;
    line-height: 1.38;
  }
  .ticket {
    position: relative;
    width: 108mm;
    padding: 8mm 7.5mm;
    background: {{BG_COLOR}};
    border: {{TICKET_BORDER}};
    overflow: hidden;
  }
  .header {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    margin-bottom: 4mm;
  }
  .logo-img {
    max-width: {{LOGO_MAX_MM}};
    max-height: {{LOGO_MAX_MM}};
    object-fit: contain;
    margin-bottom: 2.5mm;
  }
  .brand-name {
    font-size: 14.5pt;
    font-weight: 700;
    color: {{BRAND_COLOR}};
    letter-spacing: 0.4px;
    text-transform: uppercase;
  }
  .contact-info {
    font-size: 7.8pt;
    color: #4b5563;
    margin-top: 1mm;
  }
  .dash {
    border-top: 1.2px dashed #9ca3af;
    margin: 3.2mm 0;
  }
  .double-dash {
    border-top: 1.5px dashed #6b7280;
    border-bottom: 1.5px dashed #6b7280;
    height: 2.5px;
    margin: 3.5mm 0;
  }
  .meta-row {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 3mm;
    font-size: 9pt;
    margin-bottom: 1.4mm;
  }
  .meta-left { font-weight: 700; color: #111827; }
  .meta-client { font-weight: 400; color: #1f2937; }
  .meta-right { text-align: right; color: #374151; font-weight: 600; white-space: nowrap; }
  .items-block { margin: 2mm 0; }
  .item-row {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 3mm;
    padding: 1.4mm 0;
  }
  .item-desc { flex: 1; font-weight: 700; color: #111827; word-break: break-word; }
  .item-date { display: block; font-size: 7.5pt; font-weight: 400; color: #4b5563; }
  .item-amt { font-weight: 700; color: {{AMOUNT_COLOR}}; white-space: nowrap; text-align: right; }
  .total-row {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    font-size: 13pt;
    font-weight: 700;
    margin: 1.5mm 0;
  }
  .total-label { color: #111827; }
  .total-value { color: {{AMOUNT_COLOR}}; }
  .pay-row {
    display: flex;
    justify-content: space-between;
    font-size: 9pt;
    margin: 1mm 0;
    color: #374151;
  }
  .pay-row strong { color: #111827; }
  .pay-amt { font-weight: 700; color: {{AMOUNT_COLOR}}; }
  .stamp-wrap { text-align: center; margin: 3.5mm 0 1mm; }
  .stamp {
    display: inline-block;
    padding: 1.4mm 4.5mm;
    border: 1.5px solid #15803d;
    color: #15803d;
    font-weight: 700;
    font-size: 9.5pt;
    letter-spacing: 0.6px;
    border-radius: 2mm;
  }
  .stamp.credit, .stamp.acompte { border-color: #dc2626; color: #dc2626; }
  .footer {
    text-align: center;
    margin-top: 2mm;
  }
  .legal-lines { font-size: 8pt; color: #4b5563; line-height: 1.35; margin-bottom: 2mm; }
  .mention-bas { font-size: 9.5pt; font-weight: 700; color: #111827; margin: 2mm 0; }
  .qr-img { width: 18mm; height: 18mm; margin: 1.5mm auto; display: block; }
  .verif-footer { font-size: 7.4pt; color: #6b7280; margin-top: 1.5mm; }
</style>
</head>
<body>
  <div class="ticket">
    <div class="header">
      {{LOGO_IMG_TAG}}
      <div class="brand-name">{{NOM_ENTREPRISE}}</div>
      {{CONTACT_HTML}}
    </div>
    <div class="dash"></div>
    <div class="meta-row">
      <div class="meta-left">Reçu N° {{RECU_NUMERO}}</div>
      <div class="meta-right">{{DATE_FR}}</div>
    </div>
    <div class="meta-row">
      <div class="meta-client">Client : {{CLIENT_NOM}}</div>
      <div class="meta-right">{{MODE_PAIEMENT}}</div>
    </div>
    <div class="dash"></div>
    <div class="items-block">
      {{LIGNES_HTML}}
    </div>
    <div class="double-dash"></div>
    <div class="total-row">
      <span class="total-label">TOTAL :</span>
      <span class="total-value">{{TOTAL_FCFA}}</span>
    </div>
    {{DETAILS_PAIEMENT_HTML}}
    {{TAMPON_HTML}}
    <div class="dash"></div>
    <div class="footer">
      {{NINEA_RCCM_HTML}}
      <div class="mention-bas">{{MENTION_BAS}}</div>
      {{QR_IMG_TAG}}
      <div class="verif-footer">{{VERIF_FOOTER}}</div>
    </div>
  </div>
</body>
</html>"""


def weasyprint_disponible() -> bool:
    """Indique si WeasyPrint et PyMuPDF sont opérationnels dans cet environnement."""
    try:
        import weasyprint  # noqa: F401
        import fitz  # noqa: F401
        return True
    except Exception:
        return False


def _build_font_faces_css() -> str:
    reg = _FONTS_DIR / "Lato-Regular.ttf"
    bold = _FONTS_DIR / "Lato-Bold.ttf"
    parts = []
    if reg.exists():
        parts.append(f"@font-face {{ font-family: 'Lato'; font-weight: 400; src: url('{reg.as_uri()}'); }}")
    if bold.exists():
        parts.append(f"@font-face {{ font-family: 'Lato'; font-weight: 700; src: url('{bold.as_uri()}'); }}")
    return "\n  ".join(parts)


def _fmt_fcfa(v: Any) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", " ")
    except Exception:
        return str(v)


def _sanitize_html_template(raw_html: str) -> str:
    """Nettoie tout script, handler inline ou URL distante dans le HTML généré par l'IA."""
    s = str(raw_html or "").strip()
    s = re.sub(r"^```(?:html)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)
    s = re.sub(r"<script\b[^>]*>.*?</script>", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"<iframe\b[^>]*>.*?</iframe>", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"\bon[a-z]+\s*=\s*(['\"]).*?\1", "", s, flags=re.IGNORECASE | re.DOTALL)
    s = re.sub(r"(?:src|href)\s*=\s*(['\"])https?://.*?\1", "src=\"\"", s, flags=re.IGNORECASE)
    s = re.sub(r"url\(\s*['\"]?https?://[^)]+\)", "none", s, flags=re.IGNORECASE)
    return s.strip()


def valider_template_html(html_str: str) -> bool:
    """Vérifie que toutes les variables comptables et de sécurité obligatoires sont présentes."""
    if not html_str or "<html" not in html_str.lower() or "</html>" not in html_str.lower():
        return False
    return all(ph in html_str for ph in REQUIRED_PLACEHOLDERS)


def build_base_html_from_config(config_ent: Dict[str, Any]) -> str:
    """Construit un template HTML initial cohérent à partir d'un modele_recu classique."""
    brand = str(config_ent.get("couleur_hex") or "#168078").strip()
    amt = str(config_ent.get("couleur_montant_hex") or "#111827").strip()
    bg = str(config_ent.get("couleur_fond_hex") or "#FFFFFF").strip()
    sans_bord = bool(config_ent.get("sans_bordure", True))
    border_css = "none" if sans_bord else f"1px solid {brand}"
    sz_map = {"PETIT": "14mm", "MOYEN": "20mm", "GRAND": "28mm"}
    logo_max = sz_map.get(str(config_ent.get("taille_logo") or "MOYEN").upper(), "20mm")
    return (
        DEFAULT_RECU_HTML
        .replace("{{BRAND_COLOR}}", brand)
        .replace("{{AMOUNT_COLOR}}", amt)
        .replace("{{BG_COLOR}}", bg)
        .replace("{{TICKET_BORDER}}", border_css)
        .replace("{{LOGO_MAX_MM}}", logo_max)
    )


async def modifier_template_html_ia(
    template_actuel_html: Optional[str],
    demande_utilisateur: str,
    config_ent: Optional[Dict[str, Any]] = None,
    image_bytes: Optional[bytes] = None,
    image_mime: str = "image/jpeg",
) -> Optional[str]:
    """
    Fait évoluer librement le template HTML/CSS du commerçant selon ses instructions
    (ex: logo à droite, filigrane au fond, signature, colonnes, couleurs, style photo)
    tout en préservant strictement les placeholders comptables {{...}}.
    """
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    anth_key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not api_key and not anth_key:
        return None

    base_html = template_actuel_html if valider_template_html(str(template_actuel_html or "")) else build_base_html_from_config(config_ent or {})
    ph_list = ", ".join(list(REQUIRED_PLACEHOLDERS) + ["{{LOGO_IMG_TAG}}", "{{LOGO_DATA_URI}}", "{{TAMPON_HTML}}", "{{NINEA_RCCM_HTML}}", "{{MENTION_BAS}}", "{{PAYE_FCFA}}", "{{RESTE_FCFA}}", "{{MODE_PAIEMENT}}", "{{CONTACT_HTML}}", "{{FONT_FACES_CSS}}"])

    prompt_html = f"""Tu es un expert designer HTML/CSS spécialisé dans les reçus commerciaux pour WeasyPrint (largeur 108mm, rendu PDF & PNG).
Modifie le template HTML/CSS ci-dessous pour appliquer EXACTEMENT la demande visuelle du commerçant.

DEMANDE DU COMMERÇANT :
\"\"\"{demande_utilisateur}\"\"\"

RÈGLES IMPÉRATIVES :
1. CONSERVER ABSOLUMENT TOUS ces placeholders exacts dans le HTML (ne jamais les supprimer ni les renommer) :
   {ph_list}
2. Tu es TOTALEMENT LIBRE sur la mise en page HTML & CSS :
   - Positionnement du logo (à droite, à gauche, centré, flex en ligne avec le nom de l'entreprise...)
   - Logo en filigrane/watermark au fond du ticket : utilise `<img src="{{{{LOGO_DATA_URI}}}}" style="position:absolute; top:50%; left:50%; transform:translate(-50%,-50%); width:68mm; opacity:0.08; pointer-events:none; z-index:0;" />` (et `.ticket > *:not(.wm-logo) {{ position:relative; z-index:1; }}`) uniquement si un filigrane/fond est demandé ; note que si l'utilisateur n'a pas de logo, `src=""` sera masqué proprement si tu mets une classe conditionnelle ou style sûr.
   - Bordures, ombres, couleurs d'en-tête/montants/fond, taille de texte, encadrés, zone de signature, police (`Lato`, `DejaVu Sans`), etc.
3. Garde `@page {{ size: 108mm auto; margin: 0; }}` et une largeur principale `.ticket {{ width: 108mm; }}` et garde `{{{{FONT_FACES_CSS}}}}` dans `<style>`.
4. AUCUN `<script>`, AUCUNE URL externe `http://` ou `https://`.
5. Retourne UNIQUEMENT le code HTML complet (`<!DOCTYPE html>...</html>`) sans balises markdown ni texte autour.

TEMPLATE ACTUEL :
{base_html}"""

    if api_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            parts: List[Any] = [types.Part.from_text(text=prompt_html)]
            if image_bytes:
                parts.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime or "image/jpeg"))

            for model_name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
                try:
                    resp = await asyncio.wait_for(
                        asyncio.to_thread(
                            client.models.generate_content,
                            model=model_name,
                            contents=[types.Content(role="user", parts=parts)],
                            config=types.GenerateContentConfig(temperature=0.15, max_output_tokens=4096),
                        ),
                        timeout=15.0,
                    )
                    cand_html = _sanitize_html_template(getattr(resp, "text", "") or "")
                    if valider_template_html(cand_html):
                        return cand_html
                    print(f"[HTML STUDIO ({model_name})] Template rejeté (placeholder manquant).")
                except Exception as e_m:
                    print(f"[HTML STUDIO] Erreur {model_name} : {type(e_m).__name__}: {e_m}")
                    continue
        except Exception as e_top:
            print(f"[HTML STUDIO] Erreur Gemini : {e_top}")

    # Repli fiable Claude Haiku 4.5 (1.8s, sans quota gratuit 20 RPD)
    if anth_key:
        try:
            import httpx
            content_blocks: List[Dict[str, Any]] = []
            if image_bytes:
                content_blocks.append({
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": image_mime or "image/jpeg",
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    },
                })
            content_blocks.append({"type": "text", "text": prompt_html})
            async with httpx.AsyncClient(timeout=18.0) as hcli:
                r_cl = await hcli.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": anth_key,
                        "anthropic-version": "2023-06-01",
                        "content-type": "application/json",
                    },
                    json={
                        "model": "claude-haiku-4-5-20251001",
                        "max_tokens": 4096,
                        "temperature": 0.15,
                        "messages": [{"role": "user", "content": content_blocks}],
                    },
                )
            if r_cl.status_code == 200:
                txt_cl = "".join(
                    b.get("text", "") for b in (r_cl.json().get("content") or []) if b.get("type") == "text"
                )
                cand_cl = _sanitize_html_template(txt_cl)
                if valider_template_html(cand_cl):
                    return cand_cl
        except Exception as e_cl:
            print(f"[HTML STUDIO] Erreur Claude Haiku : {e_cl}")
    return None


def _render_html_receipt_string(html_template: str, config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str]:
    """Injecte toutes les données comptables certifiées dans le template HTML et retourne (html_final, ref_code)."""
    from chat_grow.recu_personnalise import _ensure_logo_path, _prefixed_article_nature, _build_qr_png_bytes

    nom_ent = str(config_ent.get("nom_entreprise") or "Votre Entreprise").strip()
    ninea = str(config_ent.get("ninea") or "").strip()
    rccm = str(config_ent.get("rccm") or "").strip()
    mention_bas = str(config_ent.get("mention_bas") or "Merci pour votre confiance !").strip()
    tel_aff = str(config_ent.get("telephone_affiche") or "").strip()
    adr_aff = str(config_ent.get("adresse_affichee") or "").strip()

    client_nom = str(details.get("client_nom") or "Client").strip()
    is_devis = (str(details.get("type_document") or "").upper() == "DEVIS")
    mode_lbl = str(details.get("mode_label") or details.get("mode_paiement") or ("Proforma" if is_devis else "Espèces")).strip()
    date_fr = str(details.get("date_recu") or datetime.now().strftime("%d/%m/%Y %H:%M"))
    default_pref = "DEV" if is_devis else "REC"
    ref_code = str(details.get("recu_numero") or f"{default_pref}-{datetime.now().strftime('%Y%m%d')}-{os.getpid()}").strip()

    mnt_tot = int(round(float(details.get("montant_total_fcfa") or details.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details.get("montant_paye_fcfa") if details.get("montant_paye_fcfa") is not None else (0 if details.get("est_credit") else (details.get("montant_fcfa") or mnt_tot)))))
    reste_p = int(round(float(details.get("reste_a_payer_fcfa") if details.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))

    # Logo Data URI (100 % autonome pour WeasyPrint)
    logo_b64 = str(config_ent.get("logo_b64") or "").strip()
    if not logo_b64:
        lp = _ensure_logo_path(config_ent)
        if lp and os.path.exists(lp):
            with open(lp, "rb") as f_lg:
                logo_b64 = base64.b64encode(f_lg.read()).decode("ascii")
    logo_data_uri = f"data:image/png;base64,{logo_b64}" if logo_b64 else ""
    logo_img_tag = f'<img src="{logo_data_uri}" class="logo-img" alt="Logo" />' if logo_data_uri else ""

    # Lignes d'articles
    afficher_nat = bool(config_ent.get("afficher_nature"))
    lignes_items = details.get("lignes") if isinstance(details.get("lignes"), list) and len(details.get("lignes")) > 0 else None
    lignes_html_parts: List[str] = []
    if lignes_items:
        for lg in lignes_items:
            d_it = str(lg.get("date") or "").strip()
            a_it = html.escape(_prefixed_article_nature(str(lg.get("article") or "Prestation / Vente").strip(), afficher_nat))
            m_it = int(round(float(lg.get("montant_fcfa") or 0)))
            d_tag = f'<span class="item-date">{html.escape(d_it)}</span>' if d_it else ""
            lignes_html_parts.append(
                f'<div class="item-row"><div class="item-desc">{d_tag}{a_it}</div><div class="item-amt">{_fmt_fcfa(m_it)} FCFA</div></div>'
            )
    else:
        art_str = html.escape(_prefixed_article_nature(str(details.get("articles") or "Vente / Prestation").strip(), afficher_nat))
        lignes_html_parts.append(
            f'<div class="item-row"><div class="item-desc">{art_str}</div><div class="item-amt">{_fmt_fcfa(mnt_tot)} FCFA</div></div>'
        )
    lignes_html = "\n      ".join(lignes_html_parts)

    # Détails de règlement
    if is_devis:
        details_paiement_html = '<div class="pay-row"><span>Validité de l\'offre :</span><strong>15 jours</strong></div>'
    elif reste_p > 0 or details.get("est_credit"):
        details_paiement_html = (
            f'<div class="pay-row"><span>Payé :</span><span class="pay-amt">{_fmt_fcfa(mnt_paye)} FCFA</span></div>'
            f'<div class="pay-row"><strong>Reste à payer :</strong><strong class="pay-amt">{_fmt_fcfa(max(0, reste_p))} FCFA</strong></div>'
        )
    else:
        details_paiement_html = (
            f'<div class="pay-row"><span>Réglé ({html.escape(mode_lbl)}) :</span><span class="pay-amt">{_fmt_fcfa(mnt_paye)} FCFA</span></div>'
        )

    # Tampon
    tampon_html = ""
    if config_ent.get("afficher_tampon"):
        if is_devis:
            tampon_html = '<div class="stamp-wrap"><span class="stamp" style="border-color:#0284c7;color:#0284c7;">DEVIS PROFORMA</span></div>'
        elif reste_p > 0 and mnt_paye == 0:
            tampon_html = '<div class="stamp-wrap"><span class="stamp credit">À CRÉDIT</span></div>'
        elif reste_p > 0:
            tampon_html = '<div class="stamp-wrap"><span class="stamp acompte">ACOMPTE</span></div>'
        else:
            tampon_html = '<div class="stamp-wrap"><span class="stamp">PAYÉ</span></div>'

    # Infos légales & contact
    ninea_rccm_parts = []
    if ninea and config_ent.get("afficher_ninea", True):
        ninea_rccm_parts.append(f"<div>NINEA : {html.escape(ninea)}</div>")
    if rccm and config_ent.get("afficher_rccm", True):
        ninea_rccm_parts.append(f"<div>RCCM : {html.escape(rccm)}</div>")
    ninea_rccm_html = f'<div class="legal-lines">{"".join(ninea_rccm_parts)}</div>' if ninea_rccm_parts else ""

    contact_parts = [html.escape(x) for x in (tel_aff, adr_aff) if x]
    contact_html = f'<div class="contact-info">{" • ".join(contact_parts)}</div>' if contact_parts else ""

    # QR Code SHA-256
    qr_sig = hashlib.sha256(f"{ref_code}|{nom_ent}|{client_nom}|{mnt_tot}|{date_fr}".encode("utf-8")).hexdigest()[:12]
    qr_payload = f"GROWTH|{ref_code}|{nom_ent}|{client_nom}|{mnt_tot}FCFA|{date_fr}|{qr_sig}"
    qr_img_tag = ""
    if config_ent.get("afficher_qr", True):
        try:
            _, qr_buf = _build_qr_png_bytes(qr_payload, size_px=140)
            qr_b64 = base64.b64encode(qr_buf.getvalue()).decode("ascii")
            qr_img_tag = f'<img src="data:image/png;base64,{qr_b64}" class="qr-img" alt="QR" />'
        except Exception:
            qr_img_tag = ""

    verif_footer = (
        f"Devis émis par {html.escape(nom_ent)} via Growth"
        if is_devis
        else f"Reçu officiel émis par {html.escape(nom_ent)} via Growth"
    )

    # Nettoyer éventuel watermark <img> sans logo (src="") pour éviter icône brisée
    out_html = str(html_template)
    if is_devis:
        out_html = out_html.replace("Reçu N°", "Devis N°")
    if not logo_data_uri:
        out_html = re.sub(r"<img[^>]*\{\{LOGO_DATA_URI\}\}[^>]*>", "", out_html, flags=re.IGNORECASE)

    replacements = {
        "{{FONT_FACES_CSS}}": _build_font_faces_css(),
        "{{LOGO_IMG_TAG}}": logo_img_tag,
        "{{LOGO_DATA_URI}}": logo_data_uri,
        "{{NOM_ENTREPRISE}}": html.escape(nom_ent),
        "{{CONTACT_HTML}}": contact_html,
        "{{RECU_NUMERO}}": html.escape(ref_code),
        "{{DATE_FR}}": html.escape(date_fr),
        "{{CLIENT_NOM}}": html.escape(client_nom),
        "{{MODE_PAIEMENT}}": html.escape(mode_lbl),
        "{{LIGNES_HTML}}": lignes_html,
        "{{TOTAL_FCFA}}": f"{_fmt_fcfa(mnt_tot)} FCFA",
        "{{PAYE_FCFA}}": f"{_fmt_fcfa(mnt_paye)} FCFA",
        "{{RESTE_FCFA}}": f"{_fmt_fcfa(max(0, reste_p))} FCFA",
        "{{DETAILS_PAIEMENT_HTML}}": details_paiement_html,
        "{{TAMPON_HTML}}": tampon_html,
        "{{NINEA_RCCM_HTML}}": ninea_rccm_html,
        "{{MENTION_BAS}}": html.escape(mention_bas),
        "{{QR_IMG_TAG}}": qr_img_tag,
        "{{VERIF_FOOTER}}": verif_footer,
    }
    for k, v in replacements.items():
        out_html = out_html.replace(k, v)
    return out_html, ref_code


def generer_recu_html_pdf_et_png(html_template: str, config_ent: Dict[str, Any], details: Dict[str, Any]) -> Tuple[str, str, str, str]:
    """
    Rend le template HTML/CSS du commerçant en PDF (WeasyPrint) + PNG compressé < 150 Ko (PyMuPDF + Pillow).
    Retourne (pdf_path, pdf_sha256, png_path, png_sha256).
    """
    import weasyprint
    import fitz
    from PIL import Image
    from chat_grow.recu_personnalise import build_receipt_filename

    rendered_html, ref_code = _render_html_receipt_string(html_template, config_ent, details)

    docs_dir = _STATIC_DIR / "documents"
    imgs_dir = _STATIC_DIR / "images"
    docs_dir.mkdir(parents=True, exist_ok=True)
    imgs_dir.mkdir(parents=True, exist_ok=True)

    nom_ent = str(config_ent.get("nom_entreprise") or "Entreprise")
    client_nom = str(details.get("client_nom") or "Client")
    doc_pref = "Devis" if str(details.get("type_document") or "").upper() == "DEVIS" else "Recu"
    base_pdf = build_receipt_filename(nom_ent, client_nom, "pdf", str(details.get("date_recu") or ""), prefix=doc_pref)
    uid4 = hashlib.md5(f"{ref_code}{os.getpid()}{datetime.now().timestamp()}".encode("utf-8"), usedforsecurity=False).hexdigest()[:4]
    out_pdf = str(docs_dir / f"{base_pdf[:-4]}_{uid4}.pdf")
    out_png = str(imgs_dir / f"{base_pdf[:-4]}_{uid4}.png")

    weasyprint.HTML(string=rendered_html).write_pdf(out_pdf)

    # Conversion PDF -> PNG net et optimisé < 150 Ko
    doc_pdf = fitz.open(out_pdf)
    try:
        pix_list: List[Image.Image] = []
        for page in doc_pdf:
            pix = page.get_pixmap(dpi=210, alpha=False)
            pix_list.append(Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB"))
    finally:
        doc_pdf.close()

    if len(pix_list) == 1:
        full_img = pix_list[0]
    else:
        w_max = max(im.width for im in pix_list)
        h_sum = sum(im.height for im in pix_list)
        full_img = Image.new("RGB", (w_max, h_sum), (255, 255, 255))
        y_off = 0
        for im in pix_list:
            full_img.paste(im, (0, y_off))
            y_off += im.height

    full_img.save(out_png, format="PNG", optimize=True)
    if os.path.getsize(out_png) > 148 * 1024:
        full_img.convert("P", palette=Image.Palette.ADAPTIVE, colors=128).save(out_png, format="PNG", optimize=True)

    with open(out_pdf, "rb") as fp_pdf:
        pdf_sha = hashlib.sha256(fp_pdf.read()).hexdigest()
    with open(out_png, "rb") as fp_png:
        png_sha = hashlib.sha256(fp_png.read()).hexdigest()
    return out_pdf, pdf_sha, out_png, png_sha
