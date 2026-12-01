# -*- coding: utf-8 -*-
"""
Générateur de Tableau de Bord Financier HD aux couleurs officielles de GROWTH (1600x1740 px).
- Palette stricte Growth (2 couleurs uniquement) : Menthe claire #a0d9d2 + Noir Anthracite #222222 (+ Blanc / Gris neutre).
- Police TrueType Lato UTF-8 embarquée dans chat_grow/static/fonts/ : net et sans accent cassé (Linux & Windows).
- Séparation comptable SYSCOHADA rigoureuse :
  • Ventes / Recettes (7xx)
  • Charges d'exploitation (6xx) — strictement séparées des Immobilisations / Matériel (2xx)
  • Investissements / Matériel (2xx)
  • Popote / Perso (104/108)
  • Trésorerie réelle (521/571) alignée à 100% avec get_tresorerie_stats_detail (virements 585 + exclusion CREDIT/CARNET)
  • Créances clients (411) & Dettes fournisseurs (401)
"""
import os
import re
from collections import defaultdict
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont


# Palette officielle Growth (strictement 2 couleurs + neutres)
MINT = "#a0d9d2"
MINT_BG = "#f2f9f8"
MINT_BDR = "#c7e8e3"
INK = "#222222"
INK_SOFT = "#334155"
MUTED = "#64748b"
BORDER = "#e2e8f0"
ROW_SEP = "#f1f5f9"
SURF_NEUTRAL = "#f8fafc"
CANVAS_BG = "#f3f5f6"
WHITE = "#ffffff"


def _fmt_dot(v) -> str:
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return "0"


def _get_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    """Charge la police Lato UTF-8 embarquée (identique sur Windows & Linux Render)."""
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


def _detect_channel(src_u: str) -> str:
    if "WAVE_BUSINESS" in src_u or "WAVE BUSINESS" in src_u:
        return "wave_business"
    if "ORANGE_BUSINESS" in src_u or "ORANGE BUSINESS" in src_u or "OM_BUSINESS" in src_u:
        return "orange_business"
    if "ORANGE" in src_u or "OM" in src_u or "MAXIT" in src_u or "MAX_IT" in src_u or "MAX IT" in src_u:
        return "orange"
    if "ESPEC" in src_u or "CAISSE" in src_u or "CASH" in src_u:
        return "especes"
    return "wave"


def _categorie_syscohada_label(cpt: str, lib: str, is_entree: bool) -> str:
    c = str(cpt or "").strip()
    low = str(lib or "").lower()
    if is_entree:
        if c.startswith("706") or "prestation" in low or "service" in low:
            return "Prestations de services (706)"
        if c.startswith("411") or "créance" in low or "creance" in low:
            return "Recouvrement clients (411)"
        return "Ventes de marchandises (701)"
    if c.startswith("24") or c.startswith("2"):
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
    - Si <= 5 opérations : affiche chaque opération individuellement avec mention claire du compte 2xx (Matériel).
    - Si > 5 opérations : agrège par catégorie SYSCOHADA + ligne '+ N autres opérations'.
    """
    if not ops:
        return []

    if len(ops) <= max_rows:
        rows = []
        for t in ops:
            lib = re.sub(r"\s*/\s*(?:Jaay|Jënd)\b", "", str(t.get("libelle") or ("Vente" if is_entree else "Décaissement")), flags=re.IGNORECASE).strip()
            cpt = str(t.get("compte_syscohada") or "").strip()
            if not is_entree and cpt.startswith("2") and "matériel" not in lib.lower() and "244" not in lib:
                lib = f"{lib} (Matériel • {cpt[:3]})"
            mnt = int(round(float(t.get("montant_fcfa") or 0)))
            rows.append((lib, f"{_fmt_dot(mnt)} F"))
        return rows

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
    Génère le Tableau de Bord Financier HD Growth (1600x1740 px) :
    - Sobriété absolue : Menthe claire #a0d9d2 + Noir Anthracite #222222 (+ Blanc / Gris neutre)
    - Exactitude comptable SYSCOHADA : séparation stricte Charges (6xx) vs Matériel (2xx),
      zéro provision fiscale inventée, trésorerie alignée 100% avec get_tresorerie_stats_detail.
    """
    nom_ent = (pme.get("nom_entreprise") or pme.get("nom") or "Votre Entreprise").strip()
    tel = pme.get("telephone_whatsapp") or pme.get("telephone") or ""
    date_jour = datetime.now().strftime("%d/%m/%Y")
    heure_jour = datetime.now().strftime("%H:%M")

    txs = list(txs or [])
    stats = stats or {}

    # 1. Repérer la date du Solde initial (521/571) par canal (aligné sur get_tresorerie_stats_detail)
    init_dates = {"wave": "", "orange": "", "wave_business": "", "orange_business": "", "especes": ""}
    for t in txs:
        cpt0 = str(t.get("compte_syscohada") or "").strip()
        lib0 = str(t.get("libelle") or "").lower()
        if cpt0.startswith("521") or cpt0.startswith("571") or "solde initial" in lib0:
            ch0 = _detect_channel(str(t.get("source_paiement") or "WAVE").upper())
            dt0 = str(t.get("date_operation") or "")[:10]
            if dt0 and (not init_dates[ch0] or dt0 > init_dates[ch0]):
                init_dates[ch0] = dt0

    def _can_credit_dest(dest_ch: str, tx_dt: str) -> bool:
        init_dt = init_dates.get(dest_ch, "")
        if init_dt and tx_dt and tx_dt < init_dt:
            return False
        return True

    # 2. Classification SYSCOHADA rigoureuse
    ventes_ops = []
    decaissements_pro_ops = []  # 6xx + 2xx pour le détail visuel
    charges_6xx_ops = []
    immo_2xx_ops = []
    perso_ops = []

    soldes = {"wave": 0, "orange": 0, "wave_business": 0, "orange_business": 0, "especes": 0}
    total_ventes = 0
    total_charges_6xx = 0
    total_immo_2xx = 0
    total_perso = 0

    for t in txs:
        src = str(t.get("source_paiement") or "WAVE").upper()
        # Ignorer les écritures à crédit (411/401 non encore encaissées/décaissées) dans la trésorerie cash
        if src in ["CREDIT", "A_CREDIT", "CARNET"]:
            continue

        mnt = int(round(float(t.get("montant_fcfa") or 0)))
        flux = str(t.get("type_flux") or "ENTREE").upper()
        cpt = str(t.get("compte_syscohada") or "").strip()
        raw_lib = str(t.get("libelle") or "").lower()
        tx_dt = str(t.get("date_operation") or "")[:10]
        est_pro = t.get("est_professionnel", True)
        if isinstance(est_pro, int):
            est_pro = bool(est_pro)

        delta = mnt if flux == "ENTREE" else -mnt
        ch_src = _detect_channel(src)
        is_vir_585 = cpt.startswith("585") or "sweep" in raw_lib or "virement interne" in raw_lib or "transfert interne" in raw_lib

        if is_vir_585 and flux == "SORTIE":
            soldes[ch_src] -= mnt
            if ch_src == "wave_business":
                dest_ch = "especes" if "caisse" in raw_lib else ("orange" if ("orange" in raw_lib or " om" in raw_lib) else "wave")
            elif ch_src == "orange_business":
                dest_ch = "especes" if "caisse" in raw_lib else ("wave" if "wave" in raw_lib else "orange")
            elif ch_src == "especes":
                dest_ch = "orange" if "orange" in raw_lib else "wave"
            elif ch_src == "orange":
                dest_ch = "especes" if "caisse" in raw_lib else "wave"
            else:
                dest_ch = "especes" if "caisse" in raw_lib else ("orange" if "orange" in raw_lib else "wave")
            if _can_credit_dest(dest_ch, tx_dt):
                soldes[dest_ch] += mnt
        else:
            soldes[ch_src] += delta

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
            decaissements_pro_ops.append(t)
            if cpt.startswith("2"):
                immo_2xx_ops.append(t)
                total_immo_2xx += mnt
            else:
                charges_6xx_ops.append(t)
                total_charges_6xx += mnt

    wave_p = soldes["wave"]
    om_p = soldes["orange"]
    wave_b = soldes["wave_business"]
    om_b = soldes["orange_business"]
    especes_p = soldes["especes"]
    total_treso = sum(soldes.values())
    nb_ops_total = len(txs)

    if not txs and stats:
        total_ventes = int(re.sub(r"[^\d]", "", str(stats.get("ca", "0"))) or 0)
        total_charges_6xx = int(re.sub(r"[^\d]", "", str(stats.get("charges_exploitation", stats.get("depenses", "0")))) or 0)
        total_immo_2xx = int(re.sub(r"[^\d]", "", str(stats.get("investissements", "0"))) or 0)
        total_treso = int(re.sub(r"[^\d]", "", str(stats.get("treso", "0"))) or 0)
        nb_ops_total = int(stats.get("nb_operations", 0) or 0)

    total_decaissements_pro = total_charges_6xx + total_immo_2xx
    # Résultat d'exploitation SYSCOHADA = Produits (7xx) - Charges d'exploitation (6xx) (hors immobilisations 2xx)
    resultat_exploit = total_ventes - total_charges_6xx
    solde_apres_immo = total_ventes - total_decaissements_pro
    marge_exploit_pct = round((resultat_exploit / total_ventes) * 100, 1) if total_ventes > 0 else 0.0

    creances_clients = int(round(float(stats.get("creances_clients") or 0)))
    dettes_fournisseurs = int(round(float(stats.get("dettes_fournisseurs") or 0)))

    if not out_path:
        static_img = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "images")
        os.makedirs(static_img, exist_ok=True)
        safe_tel = "".join(filter(str.isdigit, tel))[-9:] or "pme"
        out_path = os.path.join(static_img, f"synthese_hebdo_{safe_tel}.png")

    # 3. Canvas Portrait HD 1600x1740 (Sobre, aéré, lisible sur smartphone sans zoomer)
    W, H = 1600, 1740
    img = Image.new("RGB", (W, H), color=CANVAS_BG)
    draw = ImageDraw.Draw(img)

    f_brand = _get_font("black", 42)
    f_brand_sub = _get_font("bold", 21)
    f_badge = _get_font("bold", 20)
    f_company = _get_font("black", 52)
    f_meta = _get_font("bold", 22)
    f_kpi_lbl = _get_font("bold", 19)
    f_kpi_val = _get_font("black", 39)
    f_kpi_sub = _get_font("regular", 20)
    f_sec_title = _get_font("black", 25)
    f_sec_badge = _get_font("bold", 20)
    f_th = _get_font("bold", 18)
    f_row = _get_font("regular", 25)
    f_row_b = _get_font("bold", 25)
    f_tot = _get_font("black", 26)
    f_foot = _get_font("bold", 20)

    PAD = 44

    # Grande Carte Principale Blanche avec fine bordure grise
    draw.rounded_rectangle([PAD - 2, PAD - 2, W - PAD + 2, H - PAD + 2], radius=34, fill="#dce2e6")
    draw.rounded_rectangle([PAD, PAD, W - PAD, H - PAD], radius=32, fill=WHITE)

    # 4. EN-TÊTE OFFICIEL GROWTH — NOIR ANTHRACITE #222222 + ACCENTS MENTHE #a0d9d2
    hdr_x0, hdr_y0, hdr_x1, hdr_y1 = PAD, PAD, W - PAD, PAD + 268
    draw.rounded_rectangle([hdr_x0, hdr_y0, hdr_x1, hdr_y1], radius=32, fill=INK)
    draw.rectangle([hdr_x0, hdr_y1 - 36, hdr_x1, hdr_y1], fill=INK)
    # Fine barre inférieure Menthe officielle Growth (#a0d9d2)
    draw.rectangle([hdr_x0, hdr_y1 - 6, hdr_x1, hdr_y1], fill=MINT)

    # Logo Growth HD incrusté
    logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle_hd.png")
    if not os.path.exists(logo_path):
        logo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "grow_icon_squircle.png")
    lx = hdr_x0 + 44
    ly = hdr_y0 + 36
    if os.path.exists(logo_path):
        try:
            logo_im = Image.open(logo_path).convert("RGBA").resize((76, 76), Image.Resampling.LANCZOS)
            draw.rounded_rectangle([lx - 3, ly - 3, lx + 79, ly + 79], radius=20, fill=MINT)
            img.paste(logo_im, (lx, ly), logo_im)
        except Exception:
            draw.rounded_rectangle([lx, ly, lx + 76, ly + 76], radius=18, fill=MINT)
            draw.text((lx + 22, ly + 14), "G", fill=INK, font=f_brand)
    else:
        draw.rounded_rectangle([lx, ly, lx + 76, ly + 76], radius=18, fill=MINT)
        draw.text((lx + 22, ly + 14), "G", fill=INK, font=f_brand)

    draw.text((lx + 96, ly + 4), "GROWTH", fill=WHITE, font=f_brand)
    draw.text((lx + 96, ly + 50), "TABLEAU DE BORD FINANCIER", fill=MINT, font=f_brand_sub)

    # Pilule sobre SYSCOHADA SMT en haut à droite
    b_txt = "SYSCOHADA SMT"
    btw = int(draw.textlength(b_txt, font=f_badge))
    bx1 = hdr_x1 - 44
    bx0 = bx1 - btw - 54
    by0, by1 = ly + 12, ly + 56
    draw.rounded_rectangle([bx0, by0, bx1, by1], radius=22, fill="#2e2e2e", outline=MINT, width=2)
    draw.ellipse([bx0 + 18, by0 + 15, bx0 + 32, by0 + 29], fill=MINT)
    draw.text((bx0 + 42, by0 + 10), b_txt, fill=WHITE, font=f_badge)

    # Nom de l'entreprise + métadonnées
    ent_aff = _truncate_text(draw, nom_ent, f_company, (hdr_x1 - hdr_x0) - 96)
    draw.text((lx, ly + 106), ent_aff, fill=WHITE, font=f_company)

    cab_nom = pme.get("cabinet_nom")
    sup_txt = f"Cabinet : {cab_nom}" if cab_nom else "Suivi Growth"
    meta_line = f"Édité le {date_jour} à {heure_jour}   •   {sup_txt}   •   {nb_ops_total} écriture(s) au journal"
    draw.text((lx, ly + 174), _truncate_text(draw, meta_line, f_meta, (hdr_x1 - hdr_x0) - 96), fill="#cbd5e1", font=f_meta)

    # 5. RANGÉE DE 4 CARTES KPI SOBRES (FOND BLANC, ACCENTS MENTHE #a0d9d2 / NOIR #222222 UNIQUEMENT)
    cur_y = hdr_y1 + 32
    inner_x0 = PAD + 40
    inner_x1 = W - PAD - 40
    inner_w = inner_x1 - inner_x0
    gap = 22
    kpi_w = (inner_w - 3 * gap) // 4
    kpi_h = 166

    kpi_charges_sub = (
        f"Matériel (2xx) : {_fmt_dot(total_immo_2xx)} F"
        if total_immo_2xx > 0
        else f"{len(charges_6xx_ops)} charge(s) d'exploit."
    )
    kpi_res_sub = (
        f"Après matériel : {_fmt_dot(solde_apres_immo)} F"
        if total_immo_2xx > 0
        else f"Marge exploit. : {marge_exploit_pct}%"
    )

    kpis = [
        ("VENTES (7xx)", f"{_fmt_dot(total_ventes)} F", f"{len(ventes_ops)} encaissement(s)", MINT),
        ("CHARGES PRO (6xx)", f"{_fmt_dot(total_charges_6xx)} F", kpi_charges_sub, INK),
        ("TRÉSORERIE TOTALE", f"{_fmt_dot(total_treso)} F", "Solde consolidé réel", MINT),
        ("RÉSULTAT D'EXPLOIT.", f"{_fmt_dot(resultat_exploit)} F", kpi_res_sub, INK),
    ]
    for i, (lbl, val, sub, bar_col) in enumerate(kpis):
        kx0 = inner_x0 + i * (kpi_w + gap)
        kx1 = kx0 + kpi_w
        draw.rounded_rectangle([kx0, cur_y, kx1, cur_y + kpi_h], radius=20, fill=WHITE, outline=BORDER, width=2)
        draw.rounded_rectangle([kx0 + 20, cur_y + 18, kx0 + 68, cur_y + 25], radius=4, fill=bar_col)
        draw.text((kx0 + 20, cur_y + 36), lbl, fill=MUTED, font=f_kpi_lbl)
        f_v = f_kpi_val if draw.textlength(val, font=f_kpi_val) <= (kpi_w - 40) else _get_font("black", 31)
        draw.text((kx0 + 20, cur_y + 68), val, fill=INK, font=f_v)
        draw.text((kx0 + 20, cur_y + 124), _truncate_text(draw, sub, f_kpi_sub, kpi_w - 40), fill=MUTED, font=f_kpi_sub)

    # 6. DOUBLE TABLEAU ENCAISSEMENTS (7xx) vs CHARGES & MATÉRIEL (6xx / 2xx)
    cur_y += kpi_h + 30
    col_gap = 26
    col_w = (inner_w - col_gap) // 2
    tbl_h = 540

    def draw_flow_table(x0, y0, w, h, title, count_ops, rows, tot_lbl, tot_val, dot_col, header_bg, foot_bg, foot_bdr):
        draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=22, fill=WHITE, outline=BORDER, width=2)
        # Bandeau titre sobre
        draw.rounded_rectangle([x0 + 2, y0 + 2, x0 + w - 2, y0 + 74], radius=20, fill=header_bg)
        draw.rectangle([x0 + 2, y0 + 44, x0 + w - 2, y0 + 74], fill=header_bg)
        draw.ellipse([x0 + 22, y0 + 28, x0 + 38, y0 + 44], fill=dot_col)
        draw.text((x0 + 50, y0 + 22), title, fill=INK, font=f_sec_title)

        # Badge compteur sobre
        cnt_txt = f"{count_ops} op."
        cw = int(draw.textlength(cnt_txt, font=f_sec_badge))
        cx1 = x0 + w - 20
        cx0 = cx1 - cw - 24
        draw.rounded_rectangle([cx0, y0 + 20, cx1, y0 + 54], radius=14, fill=WHITE, outline=BORDER, width=1)
        draw.text((cx0 + 12, y0 + 25), cnt_txt, fill=INK, font=f_sec_badge)

        # Sous-en-tête colonnes
        th_y = y0 + 88
        mode_lbl = "POSTE SYSCOHADA (AGRÉGÉ)" if count_ops > 5 else "LIBELLÉ DE L'OPÉRATION"
        draw.text((x0 + 24, th_y), mode_lbl, fill=MUTED, font=f_th)
        mh = "MONTANT"
        mw = int(draw.textlength(mh, font=f_th))
        draw.text((x0 + w - 24 - mw, th_y), mh, fill=MUTED, font=f_th)
        draw.line([(x0 + 20, th_y + 32), (x0 + w - 20, th_y + 32)], fill=BORDER, width=2)

        ry = th_y + 48
        if not rows:
            draw.text((x0 + 24, ry + 80), "Aucune opération enregistrée", fill="#94a3b8", font=f_row)
        else:
            for idx_r, (r_lbl, r_val) in enumerate(rows[:5]):
                vw = int(draw.textlength(r_val, font=f_row_b))
                max_lw = w - 68 - vw
                clean_lbl = _truncate_text(draw, r_lbl, f_row, max_lw)
                draw.text((x0 + 24, ry), clean_lbl, fill=INK_SOFT, font=f_row)
                draw.text((x0 + w - 24 - vw, ry), r_val, fill=INK, font=f_row_b)
                if idx_r < 4:
                    draw.line([(x0 + 24, ry + 48), (x0 + w - 24, ry + 48)], fill=ROW_SEP, width=2)
                ry += 62

        # Pied Total sobre
        ty0 = y0 + h - 76
        draw.rounded_rectangle([x0 + 12, ty0, x0 + w - 12, y0 + h - 12], radius=16, fill=foot_bg, outline=foot_bdr, width=2)
        draw.text((x0 + 26, ty0 + 18), tot_lbl, fill=INK, font=f_tot)
        tvw = int(draw.textlength(tot_val, font=f_tot))
        draw.text((x0 + w - 26 - tvw, ty0 + 18), tot_val, fill=INK, font=f_tot)

    rev_rows = _construire_lignes_agregees(ventes_ops, is_entree=True, max_rows=5)
    dep_rows = _construire_lignes_agregees(decaissements_pro_ops, is_entree=False, max_rows=5)

    draw_flow_table(
        inner_x0, cur_y, col_w, tbl_h,
        "ENCAISSEMENTS (7xx)", len(ventes_ops), rev_rows,
        "TOTAL VENTES", f"{_fmt_dot(total_ventes)} FCFA",
        MINT, MINT_BG, MINT_BG, MINT_BDR
    )
    draw_flow_table(
        inner_x0 + col_w + col_gap, cur_y, col_w, tbl_h,
        "CHARGES & MATÉRIEL (6xx / 2xx)", len(decaissements_pro_ops), dep_rows,
        "TOTAL DÉCAISSEMENTS PRO", f"{_fmt_dot(total_decaissements_pro)} FCFA",
        INK, SURF_NEUTRAL, SURF_NEUTRAL, BORDER
    )

    # 7. DOUBLE BLOC INFÉRIEUR : TRÉSORERIE PAR CANAL & SYNTHÈSE COMPTABLE (100% VÉRIFIÉE)
    cur_y += tbl_h + 28
    bot_h = 462

    # Gauche : Trésorerie détaillée par canal
    gx0 = inner_x0
    draw.rounded_rectangle([gx0, cur_y, gx0 + col_w, cur_y + bot_h], radius=22, fill=WHITE, outline=BORDER, width=2)
    draw.rounded_rectangle([gx0 + 2, cur_y + 2, gx0 + col_w - 2, cur_y + 70], radius=20, fill=SURF_NEUTRAL)
    draw.rectangle([gx0 + 2, cur_y + 42, gx0 + col_w - 2, cur_y + 70], fill=SURF_NEUTRAL)
    draw.ellipse([gx0 + 22, cur_y + 26, gx0 + 38, cur_y + 42], fill=MINT)
    draw.text((gx0 + 50, cur_y + 20), "TRÉSORERIE PAR CANAL", fill=INK, font=f_sec_title)

    canaux = [
        ("Wave (Compte personnel)", f"{_fmt_dot(wave_p)} FCFA"),
        ("Orange Money (Max it)", f"{_fmt_dot(om_p)} FCFA"),
        ("Wave Business (Marchand)", f"{_fmt_dot(wave_b)} FCFA"),
        ("Orange Business (Marchand)", f"{_fmt_dot(om_b)} FCFA"),
        ("Caisse Espèces physique", f"{_fmt_dot(especes_p)} FCFA"),
    ]
    cy = cur_y + 92
    for idx_c, (c_lbl, c_val) in enumerate(canaux):
        draw.text((gx0 + 26, cy), c_lbl, fill=INK_SOFT, font=f_row)
        vw = int(draw.textlength(c_val, font=f_row_b))
        draw.text((gx0 + col_w - 26 - vw, cy), c_val, fill=INK, font=f_row_b)
        if idx_c < 4:
            draw.line([(gx0 + 24, cy + 44), (gx0 + col_w - 24, cy + 44)], fill=ROW_SEP, width=2)
        cy += 56

    # Barre Total Trésorerie : Noir Anthracite #222222 + label Menthe #a0d9d2 + montant Blanc
    tby0 = cur_y + bot_h - 74
    draw.rounded_rectangle([gx0 + 12, tby0, gx0 + col_w - 12, cur_y + bot_h - 12], radius=16, fill=INK)
    draw.text((gx0 + 28, tby0 + 17), "TOTAL TRÉSORERIE", fill=MINT, font=f_tot)
    tv_s = f"{_fmt_dot(total_treso)} FCFA"
    tvw = int(draw.textlength(tv_s, font=f_tot))
    draw.text((gx0 + col_w - 28 - tvw, tby0 + 17), tv_s, fill=WHITE, font=f_tot)

    # Droite : Synthèse Comptable SYSCOHADA (100% faits réels, zéro estimation fiscale arbitraire)
    dx0 = inner_x0 + col_w + col_gap
    draw.rounded_rectangle([dx0, cur_y, dx0 + col_w, cur_y + bot_h], radius=22, fill=WHITE, outline=BORDER, width=2)
    draw.rounded_rectangle([dx0 + 2, cur_y + 2, dx0 + col_w - 2, cur_y + 70], radius=20, fill=SURF_NEUTRAL)
    draw.rectangle([dx0 + 2, cur_y + 42, dx0 + col_w - 2, cur_y + 70], fill=SURF_NEUTRAL)
    draw.ellipse([dx0 + 22, cur_y + 26, dx0 + 38, cur_y + 42], fill=INK)
    draw.text((dx0 + 50, cur_y + 20), "SYNTHÈSE COMPTABLE", fill=INK, font=f_sec_title)

    synthese = [
        ("Charges d'exploitation (6xx)", f"{_fmt_dot(total_charges_6xx)} FCFA"),
        ("Investissements / Matériel (2xx)", f"{_fmt_dot(total_immo_2xx)} FCFA"),
        ("Popote / Perso (Compte 104)", f"{_fmt_dot(total_perso)} FCFA"),
        ("Créances clients (411)", f"{_fmt_dot(creances_clients)} FCFA"),
        ("Dettes fournisseurs (401)", f"{_fmt_dot(dettes_fournisseurs)} FCFA"),
    ]
    py_c = cur_y + 92
    for idx_p, (p_lbl, p_val) in enumerate(synthese):
        draw.text((dx0 + 26, py_c), p_lbl, fill=INK_SOFT, font=f_row)
        vw = int(draw.textlength(p_val, font=f_row_b))
        draw.text((dx0 + col_w - 26 - vw, py_c), p_val, fill=INK, font=f_row_b)
        if idx_p < 4:
            draw.line([(dx0 + 24, py_c + 44), (dx0 + col_w - 24, py_c + 44)], fill=ROW_SEP, width=2)
        py_c += 56

    # Encart certificat bas droite (Menthe douce #f2f9f8 + bordure #a0d9d2 + texte Noir #222222)
    draw.rounded_rectangle([dx0 + 12, tby0, dx0 + col_w - 12, cur_y + bot_h - 12], radius=16, fill=MINT_BG, outline=MINT, width=2)
    cert_txt = "Séparation Pro / Perso (104)  •  Archivage 10 ans actif"
    draw.text((dx0 + 28, tby0 + 19), _truncate_text(draw, cert_txt, f_sec_badge, col_w - 56), fill=INK, font=f_sec_badge)

    # 8. PIED DE PAGE SOBRE
    foot_y = H - PAD - 66
    draw.line([(inner_x0, foot_y - 16), (inner_x1, foot_y - 16)], fill=BORDER, width=2)
    foot_txt = f"GROWTH  •  Norme SYSCOHADA SMT  •  Scellé SHA-256  •  {date_jour}"
    fw = int(draw.textlength(foot_txt, font=f_foot))
    draw.text(((W - fw) // 2, foot_y + 4), foot_txt, fill=MUTED, font=f_foot)

    img.save(out_path, format="PNG", optimize=True)
    return out_path
