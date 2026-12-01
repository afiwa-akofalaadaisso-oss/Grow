# -*- coding: utf-8 -*-
"""
Générateur de Tableau de Bord Financier Ultra-HD à l'effigie officielle de GROWTH (1600x1920 px).
- Police TrueType Lato UTF-8 embarquée dans chat_grow/static/fonts/ : zéro flou, zéro accent cassé (Linux & Windows).
- Identité officielle Growth : dégradé #0b3b38 -> #168078 + logo Growth HD incrusté.
- Séparation comptable SYSCOHADA stricte : Ventes (7xx), Charges & Achats (6xx/2xx), Trésorerie (521/571), Popote (104).
- Agrégation intelligente dès qu'une colonne dépasse 5 opérations (y compris 100+, 500+ opérations) :
  regroupement par catégorie SYSCOHADA + ligne '+ N autres opérations' pour rester 100% lisible et exact au franc près.
"""
import os
import re
from collections import defaultdict
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont


def _fmt_dot(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return "0"


def _get_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    """Charge la police Lato UTF-8 embarquée (garantie identique sur Windows & Linux Render)."""
    base_fonts = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "fonts")
    mapping = {
        "black": ["Lato-Black.ttf", "Lato-Bold.ttf", "segoeuib.ttf", "arialbd.ttf"],
        "bold": ["Lato-Bold.ttf", "Lato-Black.ttf", "segoeuib.ttf", "arialbd.ttf"],
        "regular": ["Lato-Regular.ttf", "segoeui.ttf", "arial.ttf"],
    }
    candidates = mapping.get(weight, mapping["regular"])
    win_fonts = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
    linux_fonts = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if weight != "regular" else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if weight != "regular" else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for name in candidates:
        for folder in (base_fonts, win_fonts):
            full_p = os.path.join(folder, name)
            if os.path.exists(full_p):
                try:
                    return ImageFont.truetype(full_p, size)
                except Exception:
                    continue
    for lp in linux_fonts:
        if os.path.exists(lp):
            try:
                return ImageFont.truetype(lp, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


def _truncate_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> str:
    s = str(text or "").strip()
    if not s:
        return "-"
    if draw.textlength(s, font=font) <= max_w:
        return s
    while len(s) > 4 and draw.textlength(s + "...", font=font) > max_w:
        s = s[:-1]
    return s.rstrip() + "..."


def _draw_horizontal_gradient(img: Image.Image, box: tuple, c1: tuple, c2: tuple, radius: int = 0):
    x0, y0, x1, y1 = box
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    grad = Image.new("RGB", (w, h))
    px = grad.load()
    for x in range(w):
        t = x / max(1, w - 1)
        r = int(c1[0] + (c2[0] - c1[0]) * t)
        g = int(c1[1] + (c2[1] - c1[1]) * t)
        b = int(c1[2] + (c2[2] - c1[2]) * t)
        for y in range(h):
            px[x, y] = (r, g, b)
    if radius > 0:
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        md.rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
        img.paste(grad, (x0, y0), mask)
    else:
        img.paste(grad, (x0, y0))


def _categorie_syscohada_label(cpt: str, lib: str, is_entree: bool) -> str:
    c = str(cpt or "").strip()
    low = str(lib or "").lower()
    if is_entree:
        if c.startswith("706") or "prestation" in low or "service" in low:
            return "Prestations de services (706)"
        if c.startswith("411") or "créance" in low or "creance" in low:
            return "Recouvrement clients (411)"
        return "Ventes de marchandises (701)"
    if c.startswith("24") or c.startswith("2") or any(k in low for k in ["fauteuil", "matériel", "materiel", "machine", "équipement"]):
        return "Matériel & Mobilier (244)"
    if c.startswith("601") or any(k in low for k in ["stock", "marchandise", "riz", "huile", "tissu"]):
        return "Achats & Stocks (601)"
    if c.startswith("622") or "loyer" in low:
        return "Loyer & Charges locatives (622)"
    if c.startswith("605") or any(k in low for k in ["senelec", "électricité", "eau", "internet", "carburant", "fourniture"]):
        return "Énergie, Eau & Fournitures (605)"
    if c.startswith("612") or c.startswith("61") or "transport" in low or "livraison" in low:
        return "Transports & Livraisons (612)"
    if c.startswith("661") or c.startswith("66") or "salaire" in low:
        return "Salaires & Personnel (661)"
    if c.startswith("401") or "fournisseur" in low:
        return "Règlements fournisseurs (401)"
    return "Autres charges pro (6xx)"


def _construire_lignes_agregees(ops: list, is_entree: bool, max_rows: int = 5) -> list:
    """
    - Si <= 5 opérations : affiche chaque opération individuellement (montant exact).
    - Si > 5 opérations (ex: 50, 120, 500 opérations) : agrège par catégorie SYSCOHADA
      et affiche les (max_rows - 1) plus gros postes + '+ N autres opérations' pour que
      le total reste 100% exact et l'image toujours ultra-lisible !
    """
    if not ops:
        return []

    if len(ops) <= max_rows:
        rows = []
        for t in ops:
            lib = re.sub(r"\s*/\s*(?:Jaay|Jënd)\b", "", str(t.get("libelle") or ("Vente" if is_entree else "Charge")), flags=re.IGNORECASE).strip()
            mnt = int(round(float(t.get("montant_fcfa") or 0)))
            rows.append((lib, f"{_fmt_dot(mnt)} F"))
        return rows

    # Agrégation intelligente par catégorie SYSCOHADA (supporte 100+, 1000+ opérations sans encombrement !)
    buckets = defaultdict(lambda: {"total": 0, "count": 0})
    for t in ops:
        cat = _categorie_syscohada_label(t.get("compte_syscohada", ""), t.get("libelle", ""), is_entree)
        buckets[cat]["total"] += int(round(float(t.get("montant_fcfa") or 0)))
        buckets[cat]["count"] += 1

    ordered = sorted(buckets.items(), key=lambda kv: kv[1]["total"], reverse=True)
    rows = []
    if len(ordered) <= max_rows:
        for cat, info in ordered:
            rows.append((f"{cat} ({info['count']} op.)", f"{_fmt_dot(info['total'])} F"))
    else:
        for cat, info in ordered[:max_rows - 1]:
            rows.append((f"{cat} ({info['count']} op.)", f"{_fmt_dot(info['total'])} F"))
        rest_ops = sum(info["count"] for _, info in ordered[max_rows - 1:])
        rest_tot = sum(info["total"] for _, info in ordered[max_rows - 1:])
        rows.append((f"+ {rest_ops} autres opérations", f"{_fmt_dot(rest_tot)} F"))
    return rows


def generer_infographie_hebdo(pme: dict, stats: dict = None, out_path: str = None, txs: list = None) -> str:
    """
    Génère le Tableau de Bord Financier Ultra-HD Growth (1600x1920 px),
    ultra-net sur téléphone WhatsApp, 100% aux couleurs Growth (#168078) et conforme SYSCOHADA SMT.
    """
    nom_ent = (pme.get("nom_entreprise") or pme.get("nom") or "Votre Entreprise").strip()
    tel = pme.get("telephone_whatsapp") or pme.get("telephone") or ""
    date_jour = datetime.now().strftime("%d/%m/%Y")
    heure_jour = datetime.now().strftime("%H:%M")

    txs = list(txs or [])

    # 1. Classification SYSCOHADA rigoureuse (exactement alignée sur get_tresorerie_stats_detail)
    ventes_ops = []
    charges_ops = []
    perso_ops = []

    wave_p, om_p, wave_b, om_b, especes_p = 0, 0, 0, 0, 0
    total_ventes, total_charges, total_perso = 0, 0, 0

    for t in txs:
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
            especes_p += delta
        else:
            wave_p += delta

        is_virement = cpt.startswith("585") or "sweep" in raw_lib or "balayage" in raw_lib or "virement" in raw_lib
        is_solde_init = cpt.startswith("521") or cpt.startswith("571") or "solde initial" in raw_lib
        is_perso = cpt.startswith("104") or cpt.startswith("108") or (est_pro is False)

        if is_virement or is_solde_init:
            continue
        if is_perso:
            perso_ops.append(t)
            total_perso += mnt
        elif flux == "ENTREE" or cpt.startswith("7"):
            ventes_ops.append(t)
            total_ventes += mnt
        elif flux == "SORTIE":
            charges_ops.append(t)
            total_charges += mnt

    total_treso = wave_p + om_p + wave_b + om_b + especes_p
    nb_ops_total = len(txs)

    # Fallback si stats explicites passées sans txs
    stats = stats or {}
    if not txs and stats:
        total_ventes = int(re.sub(r"[^\d]", "", str(stats.get("ca", "0"))) or 0)
        total_charges = int(re.sub(r"[^\d]", "", str(stats.get("depenses", "0"))) or 0)
        total_treso = int(re.sub(r"[^\d]", "", str(stats.get("treso", "0"))) or 0)
        nb_ops_total = int(stats.get("nb_operations", 0) or 0)

    resultat_net = total_ventes - total_charges
    marge_pct = round((resultat_net / total_ventes) * 100, 1) if total_ventes > 0 else 0.0
    ratio_charges = round((total_charges / total_ventes) * 100, 1) if total_ventes > 0 else 0.0
    prov_cgu = int(round(total_ventes * 0.03)) if total_ventes > 0 else 0

    if not out_path:
        static_img = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
        os.makedirs(static_img, exist_ok=True)
        safe_tel = "".join(filter(str.isdigit, tel))[-9:] or "pme"
        out_path = os.path.join(static_img, f"synthese_hebdo_{safe_tel}.png")

    # 2. Canvas Ultra-HD Portrait 1600x1740 (Net, équilibré sans espace vide et lisible sans zoomer sur téléphone!)
    W, H = 1600, 1740
    img = Image.new("RGB", (W, H), color="#eef2f6")
    draw = ImageDraw.Draw(img)

    # Polices Lato UTF-8 haute lisibilité
    f_brand = _get_font("black", 42)
    f_brand_sub = _get_font("bold", 22)
    f_badge = _get_font("bold", 21)
    f_company = _get_font("black", 52)
    f_meta = _get_font("bold", 23)
    f_kpi_lbl = _get_font("bold", 20)
    f_kpi_val = _get_font("black", 40)
    f_kpi_sub = _get_font("regular", 20)
    f_sec_title = _get_font("black", 26)
    f_sec_badge = _get_font("bold", 20)
    f_th = _get_font("bold", 19)
    f_row = _get_font("regular", 25)
    f_row_b = _get_font("bold", 25)
    f_tot = _get_font("black", 27)
    f_foot = _get_font("bold", 21)

    PAD = 44

    # 3. Grande Carte Principale Blanche avec ombre douce
    draw.rounded_rectangle([PAD - 4, PAD - 4, W - PAD + 4, H - PAD + 4], radius=34, fill="#dbe3ec")
    draw.rounded_rectangle([PAD, PAD, W - PAD, H - PAD], radius=32, fill="#ffffff")

    # 4. EN-TÊTE OFFICIEL GROWTH (Dégradé #0b3b38 -> #168078 + Vrai Logo Growth HD)
    hdr_x0, hdr_y0, hdr_x1, hdr_y1 = PAD, PAD, W - PAD, PAD + 270
    _draw_horizontal_gradient(img, (hdr_x0, hdr_y0, hdr_x1, hdr_y1), (11, 59, 56), (22, 128, 120), radius=32)
    # Aplatir uniquement les 2 coins bas du bandeau
    _draw_horizontal_gradient(img, (hdr_x0, hdr_y1 - 36, hdr_x1, hdr_y1), (11, 59, 56), (22, 128, 120), radius=0)
    draw = ImageDraw.Draw(img)

    # Logo Growth HD incrusté
    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle_hd.png")
    if not os.path.exists(logo_path):
        logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle.png")
    lx = hdr_x0 + 44
    ly = hdr_y0 + 36
    if os.path.exists(logo_path):
        try:
            logo_im = Image.open(logo_path).convert("RGBA").resize((76, 76), Image.Resampling.LANCZOS)
            # Halo blanc subtil derrière le logo
            draw.rounded_rectangle([lx - 4, ly - 4, lx + 80, ly + 80], radius=20, fill="#ffffff")
            img.paste(logo_im, (lx, ly), logo_im)
        except Exception:
            draw.rounded_rectangle([lx, ly, lx + 76, ly + 76], radius=18, fill="#ffffff")
            draw.text((lx + 22, ly + 14), "G", fill="#168078", font=f_brand)
    else:
        draw.rounded_rectangle([lx, ly, lx + 76, ly + 76], radius=18, fill="#ffffff")
        draw.text((lx + 22, ly + 14), "G", fill="#168078", font=f_brand)

    draw.text((lx + 96, ly + 4), "GROWTH", fill="#ffffff", font=f_brand)
    draw.text((lx + 96, ly + 50), "TABLEAU DE BORD FINANCIER HD", fill="#a7f3d0", font=f_brand_sub)

    # Pilule SYSCOHADA SMT en haut à droite
    b_txt = "SYSCOHADA SMT CERTIFIÉ"
    btw = int(draw.textlength(b_txt, font=f_badge))
    bx1 = hdr_x1 - 44
    bx0 = bx1 - btw - 54
    by0, by1 = ly + 10, ly + 58
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=24, fill="#082f2c", outline="#5eead4", width=2)
    draw.ellipse([bx0 + 18, by0 + 17, bx0 + 32, by0 + 31], fill="#34d399")
    draw.text((bx0 + 42, by0 + 11), b_txt, fill="#ffffff", font=f_badge)

    # Nom de l'entreprise + date + supervision
    ent_aff = _truncate_text(draw, nom_ent, f_company, (hdr_x1 - hdr_x0) - 96)
    draw.text((lx, ly + 106), ent_aff, fill="#ffffff", font=f_company)

    cab_nom = pme.get("cabinet_nom")
    sup_txt = f"Cabinet : {cab_nom}" if cab_nom else "Suivi Certifié Growth"
    meta_line = f"Édité le {date_jour} à {heure_jour}   •   {sup_txt}   •   {nb_ops_total} opération(s) scellée(s)"
    draw.text((lx, ly + 174), _truncate_text(draw, meta_line, f_meta, (hdr_x1 - hdr_x0) - 96), fill="#d1fae5", font=f_meta)

    # 5. RANGÉE DE 4 GRANDES CARTES KPI EN TÊTE
    cur_y = hdr_y1 + 32
    inner_x0 = PAD + 40
    inner_x1 = W - PAD - 40
    inner_w = inner_x1 - inner_x0
    gap = 22
    kpi_w = (inner_w - 3 * gap) // 4
    kpi_h = 166

    kpis = [
        ("VENTES / RECETTES", f"{_fmt_dot(total_ventes)} F", f"{len(ventes_ops)} encaissement(s)", "#0f766e", "#f0fdfa", "#99f6e4"),
        ("CHARGES & ACHATS", f"{_fmt_dot(total_charges)} F", f"{len(charges_ops)} décaissement(s)", "#be123c", "#fff1f2", "#fecdd3"),
        ("TRÉSORERIE TOTALE", f"{_fmt_dot(total_treso)} F", "Solde consolidé réel", "#0f172a", "#f8fafc", "#cbd5e1"),
        ("MARGE / RÉSULTAT", f"{marge_pct}%", f"Net : {_fmt_dot(resultat_net)} F", "#1d4ed8", "#eff6ff", "#bfdbfe"),
    ]
    for i, (lbl, val, sub, accent, bg, bdr) in enumerate(kpis):
        kx0 = inner_x0 + i * (kpi_w + gap)
        kx1 = kx0 + kpi_w
        draw.rounded_rectangle([kx0, cur_y, kx1, cur_y + kpi_h], radius=20, fill=bg, outline=bdr, width=2)
        # Barre accent supérieure
        draw.rounded_rectangle([kx0 + 18, cur_y + 16, kx0 + 68, cur_y + 23], radius=4, fill=accent)
        draw.text((kx0 + 18, cur_y + 34), lbl, fill="#475569", font=f_kpi_lbl)
        # Adapter la police si le montant est très long
        f_v = f_kpi_val if draw.textlength(val, font=f_kpi_val) <= (kpi_w - 36) else _get_font("black", 32)
        draw.text((kx0 + 18, cur_y + 66), val, fill=accent, font=f_v)
        draw.text((kx0 + 18, cur_y + 122), _truncate_text(draw, sub, f_kpi_sub, kpi_w - 36), fill="#64748b", font=f_kpi_sub)

    # 6. DOUBLE TABLEAU ENCAISSEMENTS (7xx) vs DÉCAISSEMENTS (6xx/2xx) — AGRÉGATION AUTO SI > 5 OPÉRATIONS
    cur_y += kpi_h + 30
    col_gap = 26
    col_w = (inner_w - col_gap) // 2
    tbl_h = 540

    def draw_flow_table(x0, y0, w, h, title, count_ops, rows, tot_lbl, tot_val, accent_hex, header_bg):
        draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=22, fill="#ffffff", outline="#cbd5e1", width=2)
        # Bandeau titre du bloc
        draw.rounded_rectangle([x0 + 2, y0 + 2, x0 + w - 2, y0 + 74], radius=20, fill=header_bg)
        draw.rectangle([x0 + 2, y0 + 44, x0 + w - 2, y0 + 74], fill=header_bg)
        draw.ellipse([x0 + 22, y0 + 28, x0 + 38, y0 + 44], fill=accent_hex)
        draw.text((x0 + 50, y0 + 21), title, fill="#0f172a", font=f_sec_title)

        # Badge compteur d'opérations (ex: "142 op." — clair même au-delà de 100!)
        cnt_txt = f"{count_ops} op."
        cw = int(draw.textlength(cnt_txt, font=f_sec_badge))
        cx1 = x0 + w - 20
        cx0 = cx1 - cw - 24
        draw.rounded_rectangle([cx0, y0 + 20, cx1, y0 + 54], radius=14, fill="#ffffff", outline="#cbd5e1", width=1)
        draw.text((cx0 + 12, y0 + 25), cnt_txt, fill=accent_hex, font=f_sec_badge)

        # Sous-en-tête colonnes
        th_y = y0 + 88
        mode_lbl = "POSTE SYSCOHADA (AGRÉGÉ)" if count_ops > 5 else "LIBELLÉ DE L'OPÉRATION"
        draw.text((x0 + 24, th_y), mode_lbl, fill="#64748b", font=f_th)
        mh = "MONTANT"
        mw = int(draw.textlength(mh, font=f_th))
        draw.text((x0 + w - 24 - mw, th_y), mh, fill="#64748b", font=f_th)
        draw.line([(x0 + 20, th_y + 32), (x0 + w - 20, th_y + 32)], fill="#e2e8f0", width=2)

        ry = th_y + 48
        if not rows:
            empty_msg = "Aucune opération enregistrée sur la période"
            draw.text((x0 + 24, ry + 80), empty_msg, fill="#94a3b8", font=f_row)
        else:
            for idx_r, (r_lbl, r_val) in enumerate(rows[:5]):
                vw = int(draw.textlength(r_val, font=f_row_b))
                max_lw = w - 68 - vw
                clean_lbl = _truncate_text(draw, r_lbl, f_row, max_lw)
                draw.text((x0 + 24, ry), clean_lbl, fill="#1e293b", font=f_row)
                draw.text((x0 + w - 24 - vw, ry), r_val, fill="#0f172a", font=f_row_b)
                if idx_r < 4:
                    draw.line([(x0 + 24, ry + 48), (x0 + w - 24, ry + 48)], fill="#f1f5f9", width=2)
                ry += 62

        # Pied Total du tableau
        ty0 = y0 + h - 76
        draw.rounded_rectangle([x0 + 12, ty0, x0 + w - 12, y0 + h - 12], radius=16, fill=header_bg, outline="#cbd5e1", width=1)
        draw.text((x0 + 26, ty0 + 17), tot_lbl, fill="#0f172a", font=f_tot)
        tvw = int(draw.textlength(tot_val, font=f_tot))
        draw.text((x0 + w - 26 - tvw, ty0 + 17), tot_val, fill=accent_hex, font=f_tot)

    rev_rows = _construire_lignes_agregees(ventes_ops, is_entree=True, max_rows=5)
    dep_rows = _construire_lignes_agregees(charges_ops, is_entree=False, max_rows=5)

    draw_flow_table(
        inner_x0, cur_y, col_w, tbl_h,
        "ENCAISSEMENTS (7xx)", len(ventes_ops), rev_rows,
        "TOTAL VENTES", f"{_fmt_dot(total_ventes)} FCFA", "#0f766e", "#f0fdfa"
    )
    draw_flow_table(
        inner_x0 + col_w + col_gap, cur_y, col_w, tbl_h,
        "DÉCAISSEMENTS (6xx/2xx)", len(charges_ops), dep_rows,
        "TOTAL CHARGES", f"{_fmt_dot(total_charges)} FCFA", "#be123c", "#fff1f2"
    )

    # 7. DOUBLE BLOC INFÉRIEUR : VENTILATION TRÉSORERIE RÉELLE & PILOTAGE / POPOTE (104)
    cur_y += tbl_h + 28
    bot_h = 460

    # Gauche : Trésorerie détaillée par canal (exactement les 5 canaux Growth)
    gx0 = inner_x0
    draw.rounded_rectangle([gx0, cur_y, gx0 + col_w, cur_y + bot_h], radius=22, fill="#ffffff", outline="#cbd5e1", width=2)
    draw.rounded_rectangle([gx0 + 2, cur_y + 2, gx0 + col_w - 2, cur_y + 70], radius=20, fill="#f8fafc")
    draw.rectangle([gx0 + 2, cur_y + 42, gx0 + col_w - 2, cur_y + 70], fill="#f8fafc")
    draw.ellipse([gx0 + 22, cur_y + 26, gx0 + 38, cur_y + 42], fill="#168078")
    draw.text((gx0 + 50, cur_y + 20), "TRÉSORERIE PAR CANAL", fill="#0f172a", font=f_sec_title)

    canaux = [
        ("Wave (Compte personnel)", f"{_fmt_dot(wave_p)} FCFA"),
        ("Orange Money (Max it)", f"{_fmt_dot(om_p)} FCFA"),
        ("Wave Business (Marchand)", f"{_fmt_dot(wave_b)} FCFA"),
        ("Orange Business (Marchand)", f"{_fmt_dot(om_b)} FCFA"),
        ("Caisse Espèces physique", f"{_fmt_dot(especes_p)} FCFA"),
    ]
    cy = cur_y + 92
    for idx_c, (c_lbl, c_val) in enumerate(canaux):
        draw.text((gx0 + 26, cy), c_lbl, fill="#334155", font=f_row)
        vw = int(draw.textlength(c_val, font=f_row_b))
        draw.text((gx0 + col_w - 26 - vw, cy), c_val, fill="#0f172a", font=f_row_b)
        if idx_c < 4:
            draw.line([(gx0 + 24, cy + 44), (gx0 + col_w - 24, cy + 44)], fill="#f1f5f9", width=2)
        cy += 56

    # Total Trésorerie bar
    tby0 = cur_y + bot_h - 74
    draw.rounded_rectangle([gx0 + 12, tby0, gx0 + col_w - 12, cur_y + bot_h - 12], radius=16, fill="#0b3b38")
    draw.text((gx0 + 28, tby0 + 16), "TOTAL TRÉSORERIE", fill="#a7f3d0", font=f_tot)
    tv_s = f"{_fmt_dot(total_treso)} FCFA"
    tvw = int(draw.textlength(tv_s, font=f_tot))
    draw.text((gx0 + col_w - 28 - tvw, tby0 + 16), tv_s, fill="#ffffff", font=f_tot)

    # Droite : Pilotage, Popote (104) & Conformité Fiscale
    dx0 = inner_x0 + col_w + col_gap
    draw.rounded_rectangle([dx0, cur_y, dx0 + col_w, cur_y + bot_h], radius=22, fill="#ffffff", outline="#cbd5e1", width=2)
    draw.rounded_rectangle([dx0 + 2, cur_y + 2, dx0 + col_w - 2, cur_y + 70], radius=20, fill="#f8fafc")
    draw.rectangle([dx0 + 2, cur_y + 42, dx0 + col_w - 2, cur_y + 70], fill="#f8fafc")
    draw.ellipse([dx0 + 22, cur_y + 26, dx0 + 38, cur_y + 42], fill="#0f172a")
    draw.text((dx0 + 50, cur_y + 20), "PILOTAGE & CONFORMITÉ", fill="#0f172a", font=f_sec_title)

    pilots = [
        ("Popote / Perso (Compte 104)", f"{_fmt_dot(total_perso)} FCFA"),
        ("Provision fiscale CGU (3%)", f"{_fmt_dot(prov_cgu)} FCFA"),
        ("Poids des charges pro", f"{ratio_charges}% du CA"),
        ("Résultat net d'activité", f"{_fmt_dot(resultat_net)} FCFA"),
        ("Référentiel comptable", "SYSCOHADA SMT"),
    ]
    py_c = cur_y + 92
    for idx_p, (p_lbl, p_val) in enumerate(pilots):
        draw.text((dx0 + 26, py_c), p_lbl, fill="#334155", font=f_row)
        vw = int(draw.textlength(p_val, font=f_row_b))
        val_col = "#0f766e" if idx_p == 3 and resultat_net >= 0 else "#0f172a"
        draw.text((dx0 + col_w - 26 - vw, py_c), p_val, fill=val_col, font=f_row_b)
        if idx_p < 4:
            draw.line([(dx0 + 24, py_c + 44), (dx0 + col_w - 24, py_c + 44)], fill="#f1f5f9", width=2)
        py_c += 56

    # Encart certificat Growth bas droite
    draw.rounded_rectangle([dx0 + 12, tby0, dx0 + col_w - 12, cur_y + bot_h - 12], radius=16, fill="#f0fdfa", outline="#99f6e4", width=2)
    cert_txt = "Séparation Pro / Perso (104) & Archivage 10 ans actifs"
    draw.text((dx0 + 28, tby0 + 18), _truncate_text(draw, cert_txt, f_sec_badge, col_w - 56), fill="#0f766e", font=f_sec_badge)

    # 8. PIED DE PAGE OFFICIEL GROWTH
    foot_y = H - PAD - 66
    draw.line([(inner_x0, foot_y - 16), (inner_x1, foot_y - 16)], fill="#e2e8f0", width=2)
    foot_txt = f"GROWTH  •  Copilote Comptable PME Sénégal  •  Scellé SHA-256  •  Norme SYSCOHADA SMT ({date_jour})"
    fw = int(draw.textlength(foot_txt, font=f_foot))
    draw.text(((W - fw) // 2, foot_y + 4), foot_txt, fill="#475569", font=f_foot)

    img.save(out_path, format="PNG", optimize=True)
    return out_path
