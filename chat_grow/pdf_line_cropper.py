# -*- coding: utf-8 -*-
"""
Growth — Extracteur & Découpeur Visuel Haute Définition des Lignes de Relevés PDF (Art. 24 SYSCOHADA).
- Quand un commerçant envoie un relevé PDF (Wave Business, Orange Money, Banque) pour son bilan de départ :
  1. Extrait les colonnes brutes exactes (Horodatage, Identifiant de transaction, Type, Montant, Frais, Solde, Devise).
  2. Découpe directement depuis le PDF original (via PyMuPDF / fitz à 220 DPI) l'en-tête exact du tableau
     + la ligne exacte de l'opération en une image PNG authentique (image/png -> acceptée à 100% par Supabase Storage).
"""
import io
import json
import re
from typing import Any, Dict, List, Optional


def extraire_lignes_brutes_pdf(pdf_bytes: bytes) -> List[Dict[str, str]]:
    """
    Extrait les lignes brutes exactes d'un relevé Wave Business PDF (via pypdf ou fitz)
    en préservant les 7 colonnes officielles :
    horodatage, identifiant, type_tx, montant, frais, solde, devise.
    """
    texte = ""
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        texte = "\n".join(page.get_text("text") for page in doc)
        doc.close()
    except Exception:
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(pdf_bytes))
            texte = "\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception:
            return []

    tokens = texte.split()
    rows: List[Dict[str, str]] = []
    for i, tok in enumerate(tokens):
        if tok in ("merchant_payment", "merchant_sweep", "payout", "transfer", "payment"):
            tx_type = tok
            # Identifiant de transaction (juste avant le type)
            tx_id = tokens[i - 1] if i > 0 else ""
            if tx_id and not (tx_id.startswith("T_") or tx_id.startswith("LT_")):
                if i >= 2 and (tokens[i - 2].startswith("T_") or tokens[i - 2].startswith("LT_")):
                    tx_id = tokens[i - 2] + tx_id

            # Horodatage complet (date YYYY-MM-DD + heure HH:MM:SS+00:00)
            date_part = ""
            time_part = ""
            for j in range(max(0, i - 6), i):
                if re.match(r"^\d{4}-\d{2}-\d{2}$", tokens[j]):
                    date_part = tokens[j]
                    if j + 1 < i and re.match(r"^\d{2}:\d{2}:\d{2}", tokens[j + 1]):
                        time_part = tokens[j + 1]
                    break
            horo = f"{date_part} {time_part}".strip() if date_part else ""

            montant_s = tokens[i + 1] if i + 1 < len(tokens) else "0"
            frais_s = tokens[i + 2] if i + 2 < len(tokens) else "0"
            solde_s = tokens[i + 3] if i + 3 < len(tokens) else ""
            devise_s = tokens[i + 4] if (i + 4 < len(tokens) and len(tokens[i + 4]) <= 5 and tokens[i + 4].isalpha()) else "XOF"

            rows.append({
                "horodatage": horo,
                "date": date_part,
                "identifiant": tx_id,
                "type_tx": tx_type,
                "montant": montant_s,
                "frais": frais_s,
                "solde": solde_s,
                "devise": devise_s,
            })
    return rows


def decouper_ligne_pdf_en_png(
    pdf_bytes: bytes,
    *,
    identifiant: str = "",
    date_iso: str = "",
    montant: int = 0,
    type_flux: str = "ENTREE",
) -> Optional[bytes]:
    """
    Découpe directement dans le PDF original (via PyMuPDF / fitz) l'image haute résolution :
    [ Bande d'en-tête exacte du tableau ] + [ Bande exacte de la ligne d'opération ]
    Retourne les octets PNG prêts à être archivés dans Supabase Storage (image/png).
    """
    try:
        import fitz  # PyMuPDF
        from PIL import Image
    except Exception:
        return None

    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return None

    try:
        # 1. Localiser la bande d'en-tête du tableau sur la page 1
        header_img = None
        if len(doc) > 0:
            p0 = doc[0]
            h_hits = []
            for kw in ("Horodatage", "Identifiant", "Montant", "Devise", "Date"):
                h_hits.extend(p0.search_for(kw))
            if h_hits:
                y0_h = max(0, min(r.y0 for r in h_hits) - 10)
                y1_h = min(p0.rect.height, max(r.y1 for r in h_hits) + 12)
                clip_h = fitz.Rect(max(0, p0.rect.x0 + 10), y0_h, p0.rect.x1 - 10, y1_h)
                pix_h = p0.get_pixmap(matrix=fitz.Matrix(2.4, 2.4), clip=clip_h)
                header_img = Image.open(io.BytesIO(pix_h.tobytes("png"))).convert("RGB")

        # 2. Localiser la ligne exacte sur les pages du PDF
        row_img = None
        mnt_signed = str(-abs(int(montant))) if str(type_flux).upper() == "SORTIE" else str(abs(int(montant)))
        mnt_abs = str(abs(int(montant)))

        for page in doc:
            target_rect = None
            # Priorité 1 : recherche exacte par identifiant unique de transaction (ex: T_ZH7XLOLYRS24YAZW)
            if identifiant and len(identifiant) >= 6:
                hits = page.search_for(identifiant)
                if hits:
                    target_rect = hits[0]

            # Priorité 2 : recherche combinée date_iso + montant sur la même bande horizontale Y
            if target_rect is None and date_iso:
                d_hits = page.search_for(date_iso)
                m_hits = page.search_for(mnt_signed) or page.search_for(mnt_abs)
                for dr in d_hits:
                    for mr in m_hits:
                        if abs(dr.y0 - mr.y0) <= 22:
                            target_rect = fitz.Rect(
                                min(dr.x0, mr.x0),
                                min(dr.y0, mr.y0),
                                max(dr.x1, mr.x1),
                                max(dr.y1, mr.y1),
                            )
                            break
                    if target_rect is not None:
                        break

            if target_rect is not None:
                y0_r = max(0, target_rect.y0 - 12)
                y1_r = min(page.rect.height, target_rect.y1 + 18)
                clip_r = fitz.Rect(max(0, page.rect.x0 + 10), y0_r, page.rect.x1 - 10, y1_r)
                pix_r = page.get_pixmap(matrix=fitz.Matrix(2.4, 2.4), clip=clip_r)
                row_img = Image.open(io.BytesIO(pix_r.tobytes("png"))).convert("RGB")
                break

        if row_img is None:
            return None

        # 3. Assembler proprement [En-tête exacte du PDF] + [Ligne exacte du PDF]
        if header_img is not None:
            w = max(header_img.width, row_img.width)
            total_h = header_img.height + row_img.height
            out = Image.new("RGB", (w, total_h), (255, 255, 255))
            out.paste(header_img, (0, 0))
            out.paste(row_img, (0, header_img.height))
        else:
            out = row_img

        buf = io.BytesIO()
        out.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    except Exception as e:
        print(f"[PDF_CROP] Info découpe ligne PDF : {e}")
        return None
    finally:
        try:
            doc.close()
        except Exception:
            pass


def encoder_ligne_releve_json(
    *,
    horodatage: str,
    identifiant: str,
    type_tx: str,
    montant: str,
    frais: str = "0",
    solde: str = "—",
    devise: str = "XOF",
) -> str:
    """Sérialise les 7 colonnes brutes sans guillemets (100% sûr dans les attributs HTML/JS)."""
    def _c(v: str) -> str:
        return str(v or "").replace("|", "/").replace('"', "").replace("'", "").strip()
    return "|".join([
        "RELEVE_ROW",
        _c(horodatage),
        _c(identifiant) or "—",
        _c(type_tx),
        _c(montant) or "0",
        _c(frais) or "0",
        _c(solde) or "—",
        _c(devise) or "XOF",
    ])
