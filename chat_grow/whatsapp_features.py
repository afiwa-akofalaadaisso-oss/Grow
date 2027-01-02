"""
Growth — Module d'Activation des 7 Piliers WhatsApp Business Officiels
Numéro Officiel : +221 78 195 40 86 (Certifié Meta / WABA ID: 1626510701857010)

Fonctionnalités avancées incluses :
1. Menus Déroulants Natifs (Interactive List Messages)
2. Boutons d'Action Web (Call-To-Action URLs)
3. Génération & Envoi Direct de Documents PDF dans WhatsApp (SYSCOHADA SMT)
4. Relance Automatique des Clients Débiteurs (Carnet de Crédits)
5. Alertes Fiscales & Déclaratives DGID Sénégal (Échéances 15 du mois / 30 avril)
6. Infographies Financières Hebdomadaires (Cartes Images HD 1080x1080)
7. Gestion de la Localisation GPS de la Boutique
"""

import os
import re
import json
import textwrap
import unicodedata
import urllib.parse
import urllib.request
import urllib.error
import asyncio
import contextvars
import mimetypes
from datetime import datetime, date
from typing import Dict, Any, List, Optional
from dotenv import load_dotenv

from chat_grow.pdf_generator import generer_bilan_pdf
from chat_grow.infography_generator import generer_infographie_hebdo


def _fmt_fcfa(v) -> str:
    """Formate un montant FCFA avec des points comme séparateurs de milliers (ex: 650.000)."""
    try:
        return f"{int(round(float(v))):,}".replace(",", ".")
    except Exception:
        return str(v)


DEFAULT_PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID", "1432871489913065")
RENDER_PRODUCTION_URL = "https://grow-2epo.onrender.com"


def get_whatsapp_credentials():
    """Charge les clés d'API WhatsApp Cloud."""
    from chat_grow.database import is_external_outbound_blocked
    if is_external_outbound_blocked():
        return None, ""
    # Charge prioritairement chat_grow/.env si présent
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        load_dotenv(env_path, override=True)
    else:
        load_dotenv(override=True)
    token = os.getenv("WHATSAPP_TOKEN")
    phone_id = os.getenv("PHONE_NUMBER_ID", DEFAULT_PHONE_NUMBER_ID) or DEFAULT_PHONE_NUMBER_ID
    return token, phone_id


def get_media_base_url() -> str:
    """Retourne l'URL publique accessible par les serveurs de Meta WhatsApp pour télécharger les médias."""
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url:
        return render_url
    # Production Growth Render URL
    return RENDER_PRODUCTION_URL


# Collecteur par requête asynchrone pour capturer les PDF/images générés pour l'App Chat
OUTBOUND_CHAT_MEDIA_CTX: contextvars.ContextVar[Optional[List[Dict[str, Any]]]] = contextvars.ContextVar(
    "outbound_chat_media_ctx",
    default=None,
)


def _resoudre_fichier_local_media(url_or_path: str, preferred_folders: List[str]) -> Optional[str]:
    """Résout un chemin local réel depuis un chemin disque, un chemin /static/... ou une URL HTTPS."""
    raw = str(url_or_path or "").strip()
    if not raw:
        return None
    if os.path.isfile(raw):
        return raw

    parsed = urllib.parse.urlparse(raw)
    clean_path = urllib.parse.unquote(parsed.path or raw.split("?", 1)[0]).strip()
    if os.path.isfile(clean_path):
        return clean_path

    base_dir = os.path.dirname(__file__)
    rel_static = clean_path.lstrip("/")
    if rel_static.startswith("static/"):
        candidate = os.path.join(base_dir, rel_static.replace("/", os.sep))
        if os.path.isfile(candidate):
            return candidate

    basename = os.path.basename(clean_path)
    if basename:
        search_dirs = list(preferred_folders) + [
            "documents",
            "images",
            os.path.join("uploads", "preuves"),
            os.path.join("uploads", "chat"),
        ]
        seen = set()
        for folder in search_dirs:
            if folder in seen:
                continue
            seen.add(folder)
            candidate = os.path.join(base_dir, "static", folder, basename)
            if os.path.isfile(candidate):
                return candidate
    return None


def _construire_url_publique_chat(local_file: Optional[str], raw_url: str, fallback_folder: str) -> str:
    """Retourne une URL relative /static/... (ou HTTPS externe) exploitable directement dans l'App Chat."""
    base_dir = os.path.abspath(os.path.dirname(__file__))
    if local_file:
        abs_local = os.path.abspath(local_file)
        static_root = os.path.join(base_dir, "static")
        if abs_local.startswith(static_root + os.sep):
            rel = abs_local[len(static_root):].replace(os.sep, "/")
            return f"/static{rel}"
        return f"/static/{fallback_folder}/{os.path.basename(abs_local)}"

    raw = str(raw_url or "").strip()
    if raw.startswith("/static/"):
        return raw
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlparse(raw)
        if parsed.path.startswith("/static/"):
            return parsed.path + (f"?{parsed.query}" if parsed.query else "")
        return raw
    return raw


def _enregistrer_media_sortant_chat(
    kind: str,
    local_file: Optional[str],
    raw_url: str,
    filename: str = "",
    caption: str = "",
) -> None:
    """Ajoute le média généré au collecteur App Chat de la tâche courante (sans doublons)."""
    collector = OUTBOUND_CHAT_MEDIA_CTX.get()
    if collector is None:
        return
    clean_url = _construire_url_publique_chat(
        local_file,
        raw_url,
        "documents" if kind == "pdf" else "images",
    )
    if not clean_url:
        return
    final_name = (filename or os.path.basename(local_file or "") or os.path.basename(clean_url.split("?", 1)[0]) or "document").strip()
    clean_caption = _strip_probatoire_sha(caption.strip()) if caption and caption.strip() else ""
    for existing in collector:
        if existing.get("url") == clean_url:
            return
    collector.append({
        "type": kind,
        "url": clean_url,
        "filename": final_name,
        "caption": clean_caption[:300] if clean_caption else "",
    })


def enregistrer_ticket_58mm_chat(
    cfg_ent: Dict[str, Any],
    details_r: Dict[str, Any],
    print_url: str = "",
    pdf_url: str = "",
    pdf_filename: str = "",
) -> None:
    """Ajoute un ticket thermique 58 mm noir & blanc au collecteur App Chat à la place de l'image colorée."""
    collector = OUTBOUND_CHAT_MEDIA_CTX.get()
    if collector is None:
        return
    recu_num = str(details_r.get("recu_numero") or "").strip() or f"REC-{datetime.now().strftime('%Y%m%d')}"
    nom_ent = str(cfg_ent.get("nom_entreprise") or "Votre Entreprise").strip()
    mnt_tot = int(round(float(details_r.get("montant_total_fcfa") or details_r.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(details_r.get("montant_paye_fcfa") if details_r.get("montant_paye_fcfa") is not None else (0 if details_r.get("est_credit") else mnt_tot))))
    reste_p = int(round(float(details_r.get("reste_a_payer_fcfa") if details_r.get("reste_a_payer_fcfa") is not None else max(0, mnt_tot - mnt_paye))))
    pdf_rel = _construire_url_publique_chat(None, pdf_url, "documents") if pdf_url else ""
    print_rel = print_url or ""
    if print_rel.startswith(("http://", "https://")):
        p_u = urllib.parse.urlparse(print_rel)
        if p_u.path:
            print_rel = p_u.path + (f"?{p_u.query}" if p_u.query else "")

    for idx_ex, ex in enumerate(list(collector)):
        if ex.get("type") == "ticket_58mm" and ex.get("recu_numero") == recu_num:
            collector.pop(idx_ex)
    collector.append({
        "type": "ticket_58mm",
        "recu_numero": recu_num,
        "type_document": str(details_r.get("type_document") or "RECU").upper(),
        "nom_entreprise": nom_ent,
        "ninea": str(cfg_ent.get("ninea") or "").strip(),
        "rccm": str(cfg_ent.get("rccm") or "").strip(),
        "telephone": str(cfg_ent.get("telephone_affiche") or "").strip(),
        "adresse": str(cfg_ent.get("adresse_affichee") or "").strip(),
        "date_recu": str(details_r.get("date_recu") or datetime.now().strftime("%d/%m/%Y %H:%M")).strip(),
        "client_nom": str(details_r.get("client_nom") or "Client").strip(),
        "articles": str(details_r.get("articles") or "").strip(),
        "lignes": details_r.get("lignes") if isinstance(details_r.get("lignes"), list) else [],
        "montant_total_fcfa": mnt_tot,
        "montant_paye_fcfa": mnt_paye,
        "reste_a_payer_fcfa": reste_p,
        "mode_label": str(details_r.get("mode_label") or details_r.get("mode_code") or "Espèces").strip(),
        "est_credit": bool(details_r.get("est_credit", False)),
        "mention_bas": str(cfg_ent.get("mention_bas") or "Merci pour votre confiance !").strip(),
        "qr_value": f"GROWTH|{recu_num}|{nom_ent[:24]}|{mnt_tot}",
        "print_url": print_rel,
        "pdf_url": pdf_rel,
        "pdf_filename": pdf_filename or f"{recu_num}.pdf",
    })


def _deviner_mime_type(local_file: str, fallback: str) -> str:
    """Détermine le type MIME réel d'un fichier local (PDF, PNG, JPEG, WEBP, CSV, etc.)."""
    guessed, _ = mimetypes.guess_type(local_file)
    if guessed:
        return guessed
    ext = os.path.splitext(local_file)[1].lower()
    return {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".csv": "text/csv",
        ".txt": "text/plain",
    }.get(ext, fallback)


def _uploader_media_vers_meta_sync(
    token: str,
    phone_id: str,
    local_file: str,
    filename: str,
    mime_type: str,
    label: str,
) -> Optional[str]:
    """Upload binaire synchrone (exécuté via asyncio.to_thread) vers Meta Media API."""
    try:
        import requests
        upload_url = f"https://graph.facebook.com/v21.0/{phone_id}/media"
        headers_up = {"Authorization": f"Bearer {token}"}
        safe_name = filename or os.path.basename(local_file)
        with open(local_file, "rb") as f_up:
            r_up = requests.post(
                upload_url,
                headers=headers_up,
                files={"file": (safe_name, f_up, mime_type)},
                data={"messaging_product": "whatsapp"},
                timeout=35,
            )
        if r_up.status_code in (200, 201):
            media_id = r_up.json().get("id")
            print(f"[WHATSAPP {label} MEDIA] {local_file} uploadé vers Meta : media_id={media_id}")
            return media_id
        print(f"[WHATSAPP {label} MEDIA HTTP {r_up.status_code}] {r_up.text[:400]}")
    except Exception as e_up:
        print(f"[WHATSAPP {label} MEDIA ERREUR] {e_up}")
    return None


def _envoyer_payload_meta_sync(
    url: str,
    headers: Dict[str, str],
    payload: Dict[str, Any],
    label: str,
) -> bool:
    """Envoie un payload JSON vers Meta Graph API avec journalisation détaillée en cas d'erreur HTTP."""
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(f"[WHATSAPP {label}] Envoyé vers {payload.get('to')} : statut {resp.status}")
            return True
    except urllib.error.HTTPError as he:
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            err_body = str(he)
        print(f"[WHATSAPP {label} HTTP {he.code}] {err_body}")
        return False
    except Exception as e:
        print(f"[WHATSAPP {label} ERREUR] {e}")
        return False


# ==============================================================================
# 1. ENVOI DE MENUS DÉROULANTS NATIFS (INTERACTIVE LIST MESSAGES)
# ==============================================================================

async def send_whatsapp_flow_message(
    to_phone: str,
    header_text: str,
    body_text: str,
    flow_cta: str,
    flow_id: str,
    screen_id: str = "CHOIX_CANAUX",
    footer_text: str = "Growth • Choix multi-canaux",
    flow_mode: str = "published",
) -> bool:
    """Envoie un formulaire natif WhatsApp Flow (CheckboxGroup multi-sélection sur 1 seul écran)."""
    token, phone_id = get_whatsapp_credentials()
    if not token or not flow_id:
        return False

    clean_phone = str(to_phone).replace("+", "").replace(" ", "").strip()
    url = f"https://graph.facebook.com/v22.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "interactive",
        "interactive": {
            "type": "flow",
            "header": {"type": "text", "text": header_text[:60]},
            "body": {"text": body_text[:1024]},
            "footer": {"text": footer_text[:60]},
            "action": {
                "name": "flow",
                "parameters": {
                    "flow_message_version": "3",
                    "flow_token": f"growth_canaux_{clean_phone}",
                    "flow_id": str(flow_id).strip(),
                    "flow_cta": flow_cta[:20],
                    "flow_action": "navigate",
                    "flow_action_payload": {
                        "screen": screen_id
                    },
                    "mode": flow_mode,
                }
            }
        }
    }

    def _send():
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status in (200, 201)

    try:
        return await asyncio.to_thread(_send)
    except Exception as e:
        print(f"[WHATSAPP FLOW ERREUR] {e}")
        return False


def build_operators_choice_list() -> tuple:
    """Construit les sections et lignes du menu interactif déroulant de choix des comptes/opérateurs."""
    header_text = "SÉLECTION OPÉRATEURS"
    body_text = "Sélectionnez votre opérateur ou le mode de paiement utilisé pour vos encaissements :"
    button_label = "Choisir l'opérateur"
    footer_text = "Growth • Système Officiel"

    sections = [
        {
            "title": "COMPTES PROFESSIONNELS",
            "rows": [
                {
                    "id": "opt_a",
                    "title": "Wave Business",
                    "description": "Compte marchand officiel Wave"
                },
                {
                    "id": "opt_b",
                    "title": "Orange Business",
                    "description": "Compte marchand Sonatel Orange Money"
                },
                {
                    "id": "opt_c",
                    "title": "Wave & Orange Business",
                    "description": "Les deux comptes marchands professionnels"
                }
            ]
        },
        {
            "title": "COMPTES PERSONNELS",
            "rows": [
                {
                    "id": "opt_d",
                    "title": "Comptes Personnels",
                    "description": "Wave perso, Orange Money perso, Espèces"
                },
                {
                    "id": "opt_e",
                    "title": "Mixte Pro & Personnel",
                    "description": "Comptes marchands et fonds personnels"
                }
            ]
        }
    ]
    return header_text, body_text, button_label, sections, footer_text


def build_main_operations_list(
    body_override: str = None,
    include_reconstitution: bool = False,
    include_reconstitution_wave: bool = None,
    include_reconstitution_om: bool = None,
    include_immo_anterieures: bool = None,
) -> tuple:
    """Construit le menu interactif WhatsApp (« Cliquez-Rek ») :
    - 7 actions courantes permanentes ;
    - + jusqu'à 3 boutons à usage unique (verrouillés dès le 1er clic) :
      1. 🗂️ Historique Wave (reconstitution Wave depuis création RCCM)
      2. 🟠 Historique Orange M. (reconstitution Max it OM depuis création)
      3. 🏢 Matériel antérieur (immobilisations achetées avant Growth)
    Total <= 10 lignes (limite Meta WhatsApp), tous les titres <= 24 caractères.
    """
    header_text = "MENU GROWTH « CLIQUEZ-REK »"
    body_text = body_override or (
        "Copilote comptable certifié SYSCOHADA SMT.\n\n"
        "Choisissez une action ci-dessous ou parlez-moi librement :\n"
        "📌 *Astuce :* veuillez épingler ce menu pour toujours en haut de notre discussion pour ne pas avoir à me le redemander à chaque fois."
    )
    button_label = "Choisir une action"
    footer_text = "Growth • Zéro retraitement"

    rows_courantes = [
        {
            "id": "op_vente",
            "title": "💰 Encaisser / Ventes",
            "description": "Ventes cash du jour (brouillard) ou règlement client (411)"
        },
        {
            "id": "op_depense",
            "title": "🧾 Payer dépense / Reçu",
            "description": "Photo facture/reçu (verrou caisse 571 + drapeau > 100k)"
        },
        {
            "id": "op_depot_virement",
            "title": "🔄 Dépôt Cash ↔ Wave/OM",
            "description": "Transfert interne Caisse ⇄ Wave/OM neutralisé (585)"
        },
        {
            "id": "op_carnet",
            "title": "🤝 Crédit & Avances",
            "description": "Vente à crédit (411), avance client (4191) ou dette (401)"
        },
        {
            "id": "op_perso_salaires",
            "title": "👤 Perso & Salaires",
            "description": "Retrait dirigeant (104/455), avance (421) ou salaire (661)"
        },
        {
            "id": "op_releve_dimanche",
            "title": "📄 Relevé Wave/OM Dim.",
            "description": "Relevé PDF de la semaine uniquement (chaque dimanche soir)"
        },
        {
            "id": "op_cloture_soir",
            "title": "📊 Situation & Clôture",
            "description": "Soldes live, 5 chiffres SENTAX (EI) & stock au 31/12"
        }
    ]

    inc_wave = include_reconstitution if include_reconstitution_wave is None else bool(include_reconstitution_wave)
    inc_om = include_reconstitution if include_reconstitution_om is None else bool(include_reconstitution_om)
    inc_immo = include_reconstitution if include_immo_anterieures is None else bool(include_immo_anterieures)

    rows_uniques = []
    if inc_wave:
        rows_uniques.append({
            "id": "op_reconstitution_wave",
            "title": "🗂️ Historique Wave",
            "description": "1 seule fois : relevé Wave depuis création RCCM (bloqué après)"
        })
    if inc_om:
        rows_uniques.append({
            "id": "op_reconstitution_om",
            "title": "🟠 Historique Orange M.",
            "description": "1 seule fois : relevé OM Max it depuis création (bloqué après)"
        })
    if inc_immo:
        rows_uniques.append({
            "id": "op_immo_anterieures",
            "title": "🏢 Matériel antérieur",
            "description": "1 seule fois : équipements achetés avant Growth (bloqué après)"
        })

    if len(rows_uniques) + len(rows_courantes) < 10:
        rows_courantes.append({
            "id": "op_recu_client",
            "title": "🧾 Reçus, Devis & Logo",
            "description": "Créer reçu client, devis proforma ou design perso"
        })

    sections = []
    if rows_uniques:
        sections.append({
            "title": "1 SEULE FOIS (BLOQUÉ)",
            "rows": rows_uniques
        })
    sections.append({
        "title": "ACTIONS CLIQUEZ-REK",
        "rows": rows_courantes
    })

    return header_text, body_text, button_label, sections, footer_text


def build_all_pme_hub_list() -> tuple:
    """Construit le catalogue universel des outils et innovations pour PME & TPE."""
    header_text = "HUB INTÉGRAL PME & TPE"
    body_text = (
        "L'arsenal digital complet pour sécuriser, rentabiliser et faire grandir votre entreprise :\n\n"
        "Sélectionnez un outil spécialisé ci-dessous :"
    )
    button_label = "Ouvrir l'outil"
    footer_text = "Growth • Le Système PME"

    sections = [
        {
            "title": "SÉCURITÉ & ÉQUIPE",
            "rows": [
                {
                    "id": "op_salaires",
                    "title": "Salaires & Avances",
                    "description": "Livre de paie commis & apprentis"
                },
                {
                    "id": "op_cloture_soir",
                    "title": "Clôture de Caisse 20h",
                    "description": "Arrêté de caisse & solde du jour"
                },
                {
                    "id": "op_calculateur_marge",
                    "title": "Calculateur de Marge",
                    "description": "Prix de vente & rentabilité nette"
                },
                {
                    "id": "op_controle_caisse",
                    "title": "Contrôle Tiroir Caisse",
                    "description": "Détecteur écarts & anti-coulage"
                },
                {
                    "id": "op_anti_arnaque",
                    "title": "Anti-Arnaque Wave",
                    "description": "Détecter faux transferts & SMS"
                }
            ]
        },
        {
            "title": "FINANCES & ARCHIVES",
            "rows": [
                {
                    "id": "op_archives_hd",
                    "title": "Archives Tableaux HD",
                    "description": "Carrousel de tous vos tableaux envoyés"
                },
                {
                    "id": "op_pret_express",
                    "title": "Capacité d'Emprunt",
                    "description": "Diagnostic prudentiel BCEAO (ratio 33%)"
                },
                {
                    "id": "op_recu_client",
                    "title": "Émettre Reçu / Devis",
                    "description": "Créer reçu/devis, tous mes reçus & design"
                },
                {
                    "id": "op_scanner_recu",
                    "title": "Scanner Reçu Froissé",
                    "description": "Photo ticket grossiste par IA Vision"
                },
                {
                    "id": "op_menu_principal",
                    "title": "🔙 Menu Principal",
                    "description": "Revenir aux opérations courantes"
                }
            ]
        }
    ]

    return header_text, body_text, button_label, sections, footer_text


def build_innovations_menu_list() -> tuple:
    """Alias rétro-compatible pour le sous-menu Hub PME."""
    return build_all_pme_hub_list()


def _strip_probatoire_sha(txt: str) -> str:
    """Supprime toute mention d'empreinte/preuve/scellé probatoire et SHA-256 des messages WhatsApp."""
    if not txt:
        return ""
    s = str(txt)
    s = re.sub(
        r"(?im)^[^\n]*(?:empreinte\s+probatoire|preuve\s+probatoire|scell[ée]\s+probatoire|preuve\s+visuelle\s+scell[ée]e?)\b[^\n]*\n?",
        "",
        s,
    )
    s = re.sub(
        r"(?im)^[•\-\s]*(?:empreinte|scell[ée])\s+SHA[\-\s]?256\b[^\n]*\n?",
        "",
        s,
    )
    s = re.sub(
        r"\s*\(\s*(?:avec\s+)?(?:empreinte|scell[ée])?\s*SHA[\-\s]?256[^)]*\)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*\b(?:avec\s+)?(?:empreinte|scell[ée]|cryptographiquement\s+sous)\s+SHA[\-\s]?256\b(?:\s*[:\-]?\s*[0-9a-f]{6,64}\.{0,3})?",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\s*\bSHA[\-\s]?256\b(?:\s*[:\-]?\s*[0-9a-f]{6,64}\.{0,3})?",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"\n{3,}", "\n\n", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"[ \t]+([,\.\!\?])", r"\1", s)
    return s.strip()


def _strip_asterisks(txt: str) -> str:
    """Supprime tout astérisque (*) des messages WhatsApp sortants."""
    if not txt:
        return ""
    s = re.sub(r"(?m)^\s*\*\s+", "• ", _strip_probatoire_sha(str(txt)))
    return s.replace("*", "")


async def send_whatsapp_interactive_list(
    to_phone: str,
    header_text: str,
    body_text: str,
    button_label: str,
    sections: list,
    footer_text: str = "Growth • Système Conforme"
) -> bool:
    """
    Envoi d'un menu déroulant interactif natif Meta WhatsApp (jusqu'à 10 options).
    """
    header_text = _strip_asterisks(header_text)
    footer_text = _strip_asterisks(footer_text)
    if body_text:
        body_text = re.sub(r"\b(\d{1,3}(?:,\d{3})+)(?=\s*(?:FCFA|F\s*CFA|CFA|F\b|francs?\b))", lambda m: m.group(1).replace(",", "."), body_text, flags=re.IGNORECASE)
        body_text = _strip_asterisks(body_text)
    token, phone_id = get_whatsapp_credentials()
    if not token or not phone_id or not to_phone:
        return False

    body_text = _strip_asterisks(body_text)
    footer_text = _strip_asterisks(footer_text or "Growth • Copilote Financier PME")
    header_text = _strip_asterisks(header_text or "")

    clean_phone = re.sub(r"\D", "", str(to_phone))
    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8"
    }

    safe_sections = []
    for s in (sections or []):
        safe_rows = []
        for r in s.get("rows", []):
            safe_rows.append({
                "id": str(r.get("id", ""))[:200],
                "title": str(r.get("title", ""))[:24],
                "description": str(r.get("description", ""))[:72]
            })
        safe_sections.append({
            "title": str(s.get("title", ""))[:24],
            "rows": safe_rows
        })

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {
                "type": "text",
                "text": header_text[:60]
            },
            "body": {
                "text": body_text[:1024]
            },
            "footer": {
                "text": footer_text[:60]
            },
            "action": {
                "button": button_label[:20],
                "sections": safe_sections
            }
        }
    }

    def _sync():
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                print(f"[WHATSAPP LIST] Menu interactif envoyé vers {clean_phone} : statut {resp.status}")
                return True
        except Exception as e:
            print(f"[WHATSAPP LIST ERREUR] {e}")
            return False

    return await asyncio.to_thread(_sync)


# ==============================================================================
# 2. ENVOI DE BOUTONS D'ACTION WEB (CALL-TO-ACTION URLS)
# ==============================================================================

async def send_whatsapp_cta_url(
    to_phone: str,
    body_text: str,
    button_text: str,
    url_target: str,
    header_text: Optional[str] = "📊 ACCÈS SÉCURISÉ GROWTH",
    footer_text: Optional[str] = "Growth • Copilote Financier PME"
) -> bool:
    """
    Envoie un message interactif natif avec bouton Call-To-Action URL.
    Si le type cta_url est restreint, repli sur un message texte élégant avec le lien direct.
    """
    token, phone_id = get_whatsapp_credentials()
    if not token or not phone_id or not to_phone:
        return False

    body_text = _strip_asterisks(body_text)
    footer_text = _strip_asterisks(footer_text or "Growth • Copilote Financier PME")
    header_text = _strip_asterisks(header_text or "")

    clean_phone = re.sub(r"\D", "", str(to_phone))
    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8"
    }

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "interactive",
        "interactive": {
            "type": "cta_url",
            "body": {
                "text": body_text[:1024]
            },
            "footer": {
                "text": (footer_text or "Growth • Copilote Financier PME")[:60]
            },
            "action": {
                "name": "cta_url",
                "parameters": {
                    "display_text": button_text[:20],
                    "url": url_target
                }
            }
        }
    }

    def _sync():
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                print(f"[WHATSAPP CTA] Bouton URL envoyé vers {clean_phone} : statut {resp.status}")
                return True
        except Exception as e:
            print(f"[WHATSAPP CTA ERREUR] {e} -> Repli message texte formaté avec lien direct")
            try:
                # Repli propre en cas de restriction de template CTA sur Meta API
                fallback_text = (
                    f"*{header_text}*\n\n"
                    f"{body_text}\n\n"
                    f"👉 *{button_text}* :\n{url_target}\n\n"
                    f"_{footer_text}_"
                )
                text_payload = {
                    "messaging_product": "whatsapp",
                    "to": clean_phone,
                    "type": "text",
                    "text": {"body": fallback_text, "preview_url": True}
                }
                req_fallback = urllib.request.Request(
                    url,
                    data=json.dumps(text_payload, ensure_ascii=False).encode("utf-8"),
                    headers=headers
                )
                with urllib.request.urlopen(req_fallback, timeout=20) as r2:
                    return r2.status == 200
            except Exception as e2:
                print(f"[WHATSAPP CTA FALLBACK ERREUR] {e2}")
                return False

    return await asyncio.to_thread(_sync)


# ==============================================================================
# 3. ENVOI DIRECT DE DOCUMENTS PDF DANS WHATSAPP
# ==============================================================================

async def send_whatsapp_document(
    to_phone: str,
    doc_url: str,
    filename: str,
    caption: str = "",
    app_chat_skip: bool = False,
) -> bool:
    """
    Envoi d'un fichier (PDF/document) dans WhatsApp via upload binaire direct Meta Media API
    ou lien public HTTPS, tout en l'enregistrant pour l'affichage dans le Chat de l'application.
    """
    if not doc_url:
        return False

    local_file = _resoudre_fichier_local_media(doc_url, ["documents", os.path.join("uploads", "preuves")])
    resolved_url = doc_url
    if not str(doc_url).startswith(("http://", "https://")) and local_file:
        rel_public = _construire_url_publique_chat(local_file, doc_url, "documents")
        if rel_public.startswith("/"):
            resolved_url = f"{get_media_base_url()}{rel_public}"

    ext = os.path.splitext(local_file or doc_url.split("?", 1)[0])[1].lower()
    kind = "image" if ext in (".png", ".jpg", ".jpeg", ".webp") else "pdf"
    if not app_chat_skip:
        _enregistrer_media_sortant_chat(kind, local_file, doc_url, filename=filename, caption=caption)

    token, phone_id = get_whatsapp_credentials()
    if not token or not phone_id or not to_phone:
        return False

    clean_phone = re.sub(r"\D", "", str(to_phone))
    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    media_id = None
    if local_file and os.path.isfile(local_file):
        mime = _deviner_mime_type(local_file, "application/pdf")
        media_id = await asyncio.to_thread(
            _uploader_media_vers_meta_sync,
            token,
            phone_id,
            local_file,
            filename or os.path.basename(local_file),
            mime,
            "DOC",
        )

    doc_data = {"id": media_id, "filename": filename} if media_id else {"link": resolved_url, "filename": filename}
    if caption and caption.strip():
        clean_caption = _strip_probatoire_sha(caption.strip())
        if clean_caption:
            doc_data["caption"] = clean_caption[:1024]

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "document",
        "document": doc_data,
    }
    return await asyncio.to_thread(_envoyer_payload_meta_sync, url, headers, payload, f"DOC '{filename}'")


# ==============================================================================
# 4. ENVOI DIRECT D'IMAGES HD DANS WHATSAPP
# ==============================================================================

async def send_whatsapp_image(
    to_phone: str,
    image_url: str,
    caption: str = "",
    app_chat_skip: bool = False,
) -> bool:
    """
    Envoi d'une image HD (reçu, infographie, aperçu) dans WhatsApp via upload binaire direct
    vers Meta Media API, tout en l'enregistrant pour l'affichage dans le Chat de l'application.
    """
    if not image_url:
        return False

    local_file = _resoudre_fichier_local_media(image_url, ["images", os.path.join("uploads", "preuves"), os.path.join("uploads", "chat")])
    resolved_url = image_url
    if not str(image_url).startswith(("http://", "https://")) and local_file:
        rel_public = _construire_url_publique_chat(local_file, image_url, "images")
        if rel_public.startswith("/"):
            resolved_url = f"{get_media_base_url()}{rel_public}"

    if not app_chat_skip:
        _enregistrer_media_sortant_chat("image", local_file, image_url, filename=os.path.basename(local_file or image_url.split("?", 1)[0]), caption=caption)

    token, phone_id = get_whatsapp_credentials()
    if not token or not phone_id or not to_phone:
        return False

    clean_phone = re.sub(r"\D", "", str(to_phone))
    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    media_id = None
    if local_file and os.path.isfile(local_file):
        mime = _deviner_mime_type(local_file, "image/png")
        media_id = await asyncio.to_thread(
            _uploader_media_vers_meta_sync,
            token,
            phone_id,
            local_file,
            os.path.basename(local_file),
            mime,
            "IMAGE",
        )

    img_data = {"id": media_id} if media_id else {"link": resolved_url}
    if caption and caption.strip():
        clean_caption = _strip_probatoire_sha(caption.strip())
        if clean_caption:
            img_data["caption"] = clean_caption[:1024]

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "image",
        "image": img_data,
    }
    return await asyncio.to_thread(_envoyer_payload_meta_sync, url, headers, payload, "IMAGE")


# ==============================================================================
# 5. CARNET DE CRÉDITS & RELANCE AUTOMATIQUE DES DÉBITEURS
# ==============================================================================

CREDITS_DB_FILE = os.path.join(os.path.dirname(__file__), "credits_clients.json")


def load_credits_db() -> dict:
    if os.path.exists(CREDITS_DB_FILE):
        try:
            with open(CREDITS_DB_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_credits_db(data: dict):
    try:
        with open(CREDITS_DB_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[CRÉDITS] Erreur sauvegarde : {e}")


def enregistrer_credit_client(merchant_phone: str, client_nom: str, montant_fcfa: int, description: str = "") -> dict:
    """Enregistre une créance client (vente à crédit) pour suivi et relance."""
    clean_p = re.sub(r"\D", "", str(merchant_phone))
    db = load_credits_db()
    if clean_p not in db:
        db[clean_p] = []

    credit_entry = {
        "id": f"crd_{int(datetime.now().timestamp())}",
        "client": client_nom.strip().title(),
        "montant": int(montant_fcfa),
        "description": description.strip() or "Vente à crédit",
        "date": datetime.now().strftime("%d/%m/%Y"),
        "statut": "NON_PAYE"
    }
    db[clean_p].append(credit_entry)
    save_credits_db(db)
    return credit_entry


def obtenir_credits_clients(merchant_phone: str) -> List[dict]:
    clean_p = re.sub(r"\D", "", str(merchant_phone))
    db = load_credits_db()
    return db.get(clean_p, [])


def generer_message_relance_debiteur(
    client_nom: str,
    montant_du: int,
    nom_boutique: str = "votre boutique",
    tel_marchand: str = ""
) -> str:
    """
    Génère un modèle de message WhatsApp ultra-courtois et respectueux
    prêt à être transféré ou envoyé au client en 1 clic.
    """
    montant_fmt = f"{montant_du:,} FCFA".replace(",", " ")
    
    msg = (
        f"🤝 *Message de Relance Débiteur Courtois*\n\n"
        f"Voici le message prêt à transférer à *{client_nom}* :\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"« Bonjour *{client_nom}*, j'espère que vous vous portez bien ainsi que votre famille.\n\n"
        f"C'est un petit rappel amical concernant le solde de *{montant_fmt}* restant dû pour vos achats chez *{nom_boutique}*.\n\n"
        f"Pour votre commodité, vous pouvez effectuer le règlement par Wave ou Orange Money au numéro suivant :\n"
        f"📱 *{tel_marchand or 'mon numéro habituel'}*\n\n"
        f"Merci infiniment pour votre confiance et bonne journée ! »\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"🇸🇳 *Version Wolof (Optionnelle) :*\n"
        f"« Nanga def {client_nom}, jàmm nga am ? Rappel la rekk ci li desoon ci sa commande ({montant_fmt}) ci {nom_boutique}. Man nga koo yónnee ci Wave wala OM ci sama numéro. Jërëjëf ! »"
    )
    return msg


# ==============================================================================
# 6. ALERTES FISCALES & DÉCLARATIVES DGID SÉNÉGAL
# ==============================================================================

def calculer_alerte_fiscale_dgid(chiffre_affaires: int = 0) -> str:
    """
    Calcule le compte à rebours et les recommandations pour les obligations fiscales sénégalaises.
    - Échéance mensuelle du 15 : Retenues à la source (BRS / VRS / Salaires).
    - Échéance annuelle du 30 avril : Bilan et Liasse Fiscale SYSCOHADA SMT.
    """
    today = date.today()
    
    # 1. Prochaine échéance mensuelle (15 du mois)
    if today.day <= 15:
        prochaine_echeance_15 = date(today.year, today.month, 15)
    else:
        next_month = today.month + 1 if today.month < 12 else 1
        next_year = today.year if today.month < 12 else today.year + 1
        prochaine_echeance_15 = date(next_year, next_month, 15)

    jours_restants_15 = (prochaine_echeance_15 - today).days

    # 2. Prochaine échéance liasse annuelle (30 avril)
    annee_bilan = today.year if today <= date(today.year, 4, 30) else today.year + 1
    echeance_bilan = date(annee_bilan, 4, 30)
    jours_restants_bilan = (echeance_bilan - today).days

    # Estimation provisionnelle indicative
    provision_cgu_estimee = round(chiffre_affaires * 0.02) if chiffre_affaires > 0 else 0
    prov_fmt = f"{provision_cgu_estimee:,} FCFA".replace(",", " ")

    msg = (
        f"🏛️ *CALENDRIER FISCAL DGID SÉNÉGAL*\n\n"
        f"📅 *Échéance Mensuelle : {prochaine_echeance_15.strftime('%d/%m/%Y')}*\n"
        f"⏱️ Plus que *{jours_restants_15} jours* pour déclarer et reverser les retenues à la source (BRS / VRS / Salaires).\n\n"
        f"📚 *Dépôt Liasse Fiscale & Bilan SYSCOHADA :*\n"
        f"Échéance légale : *30/04/{annee_bilan}* (dans {jours_restants_bilan} jours).\n\n"
        f"💡 *Recommandations Fiscales Growth :*\n"
        f"1. Conservez toutes vos factures fournisseurs et tickets pour justifier vos charges déductibles.\n"
        f"2. Votre journal d'écritures et vos pièces justificatives sont archivés de façon sécurisée (Archivage légal 10 ans).\n"
        f"{f'3. Provision préconisée sur vos ventes : *{prov_fmt}* mis de côté.' if provision_cgu_estimee > 0 else '3. Enregistrez vos premières opérations pour calculer vos provisions en direct.'}\n\n"
        f"👉 _Tapez *« Bilan »* à tout moment pour recevoir votre Liasse Fiscale officielle en PDF._"
    )
    return msg


# ==============================================================================
# 7. GESTION DE LA LOCALISATION GPS DE LA BOUTIQUE
# ==============================================================================

def enregistrer_localisation_boutique(
    sender_phone: str,
    latitude: float,
    longitude: float,
    name: str = "",
    address: str = ""
) -> str:
    """
    Enregistre les coordonnées GPS de la boutique du commerçant.
    Permet la certification d'établissement pour la DGID, le NINEA et le cadastre commercial.
    """
    from chat_grow.main import update_onboarding_state, get_onboarding_state
    
    clean_p = re.sub(r"\D", "", str(sender_phone))
    gps_info = {
        "latitude": latitude,
        "longitude": longitude,
        "nom_lieu": name or "Boutique PME",
        "adresse": address or f"Point GPS ({latitude:.5f}, {longitude:.5f})",
        "date_geocodage": datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    }

    try:
        update_onboarding_state(clean_p, "localisation_gps", gps_info)
    except Exception as e:
        print(f"[GPS] Erreur update_onboarding_state : {e}")

    google_maps_link = f"https://www.google.com/maps?q={latitude},{longitude}"

    reponse = (
        f"📍 *LOCALISATION DE VOTRE ENTREPRISE ENREGISTRÉE !*\n\n"
        f"✅ *Établissement Géocodé :*\n"
        f"• Nom : {name or 'Siège / Entreprise'}\n"
        f"• Adresse : {address or 'Emplacement vérifié'}\n"
        f"• Coordonnées : `{latitude:.5f}, {longitude:.5f}`\n\n"
        f"🗺️ *Visualiser sur la carte :*\n{google_maps_link}\n\n"
        f"🏛️ *Utilité Légale & Fiscale :*\n"
        f"Ces coordonnées sont désormais rattachées à votre dossier NINEA et certifient votre implantation officielle auprès de la DGID et de votre expert-comptable."
    )
    return reponse


# ==============================================================================
# DISPATCHEUR HAUT NIVEAU POUR GENERATION ET ENVOI DE PDF & INFOGRAPHIE
# ==============================================================================

async def generer_et_envoyer_bilan_pme(sender_phone: str) -> bool:
    """
    Génère le PDF officiel SYSCOHADA SMT et l'expédie directement par WhatsApp.
    """
    from chat_grow.database import get_entreprise_by_phone_resilient, get_transactions_resilient
    from chat_grow.main import get_onboarding_state

    clean_p = re.sub(r"\D", "", str(sender_phone))
    ent = get_entreprise_by_phone_resilient(clean_p) or {}
    st = get_onboarding_state(clean_p) or {}

    cab_nom = ent.get("cabinet_nom") or st.get("cabinet_nom") or None
    pme_data = {
        "nom_entreprise": ent.get("nom") or st.get("nom_entreprise") or "Votre Entreprise PME",
        "telephone": clean_p,
        "ninea": ent.get("ninea") or st.get("ninea") or "En cours",
        "regime": "SYSCOHADA SMT (Système Minimal de Trésorerie)",
        "secteur": st.get("secteur") or "Commerce Général",
        "cabinet_nom": cab_nom
    }

    ent_id = ent.get("id") or clean_p
    txs = get_transactions_resilient(ent_id) or []
    
    # Adaptation des clés pour le générateur PDF
    ecritures_formattees = []
    for t in txs:
        flux = t.get("type_flux")
        montant = t.get("montant_fcfa", 0)
        ecritures_formattees.append({
            "date": t.get("date_operation", datetime.now().strftime("%d/%m/%Y")),
            "libelle": t.get("libelle", "Opération"),
            "compte": t.get("compte_syscohada", "701100"),
            "debit": montant if flux == "DEPENSE" else 0,
            "credit": montant if flux != "DEPENSE" else 0
        })

    pdf_local_path = generer_bilan_pdf(pme_data, ecritures_formattees)
    nom_propre = re.sub(r"[^\w\s-]", "", pme_data['nom_entreprise']).strip().replace(" ", "_") or "PME"
    pdf_filename = f"Bilan_SYSCOHADA_{nom_propre}.pdf"
    base_url = get_media_base_url()
    public_pdf_url = f"{base_url}/static/documents/{os.path.basename(pdf_local_path)}"

    # Envoi pur du fichier PDF sans aucun commentaire parasite (consigne stricte utilisateur)
    target_pdf = pdf_local_path if os.path.exists(pdf_local_path) else public_pdf_url
    return await send_whatsapp_document(clean_p, target_pdf, pdf_filename, caption="")


generer_et_envoyer_bilan_pdf = generer_et_envoyer_bilan_pme


# ==============================================================================
# 2.bis ARCHIVAGE PERMANENT DES TABLEAUX DE BORD HD & CARROUSEL META (10 CARTES + SUITE ➔)
# ==============================================================================

def _get_onboarding_archive(
    clean_p: str,
    archive_key: str,
    ent: Optional[dict] = None,
    required_field: str = "",
) -> List[Dict[str, Any]]:
    """Récupère une liste d'archives (Supabase + état local), triée du plus récent au plus ancien."""
    from chat_grow.main import get_supabase, get_onboarding_state
    items: List[Dict[str, Any]] = []
    seen_ids = set()

    def _collect(raw_list):
        if not isinstance(raw_list, list):
            return
        for it in raw_list:
            if not isinstance(it, dict):
                continue
            if required_field and not it.get(required_field):
                continue
            iid = str(it.get("id") or (it.get(required_field) if required_field else "") or it.get("recu_numero") or "")
            if not iid or iid in seen_ids:
                continue
            seen_ids.add(iid)
            items.append(it)

    try:
        sp = get_supabase()
        if sp:
            ent_id = (ent or {}).get("id")
            if not ent_id:
                res_e = sp.table("entreprises").select("id,donnees_onboarding").eq("telephone_whatsapp", clean_p).limit(1).execute()
                if res_e.data:
                    ent = res_e.data[0]
                    ent_id = ent.get("id")
            elif "donnees_onboarding" not in (ent or {}):
                res_e = sp.table("entreprises").select("id,donnees_onboarding").eq("id", ent_id).limit(1).execute()
                if res_e.data:
                    ent = res_e.data[0]
            ob = (ent or {}).get("donnees_onboarding") or {}
            if isinstance(ob, dict):
                _collect(ob.get(archive_key))
    except Exception as e_arc_sp:
        print(f"Info lecture archive {archive_key} Supabase : {e_arc_sp}")

    try:
        st = get_onboarding_state(clean_p) or {}
        _collect(st.get(archive_key))
    except Exception:
        pass

    items.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return items


def _save_onboarding_archive_entry(
    clean_p: str,
    archive_key: str,
    entry: Dict[str, Any],
    ent: Optional[dict] = None,
    max_items: int = 100,
    required_field: str = "",
) -> None:
    """Stocke durablement une entrée d'archive dans Supabase + état local."""
    from chat_grow.main import get_supabase, update_onboarding_state
    existing = _get_onboarding_archive(clean_p, archive_key, ent=ent, required_field=required_field)
    entry_id = str(entry.get("id") or "")
    updated = [entry] + [x for x in existing if str(x.get("id") or "") != entry_id]
    updated = updated[:max_items]

    try:
        update_onboarding_state(clean_p, archive_key, updated)
    except Exception as e_loc:
        print(f"Info sauvegarde locale archive {archive_key} : {e_loc}")

    try:
        sp = get_supabase()
        ent_id = (ent or {}).get("id")
        if sp and not ent_id:
            res_e = sp.table("entreprises").select("id,donnees_onboarding").eq("telephone_whatsapp", clean_p).limit(1).execute()
            if res_e.data:
                ent = res_e.data[0]
                ent_id = ent.get("id")
        if sp and ent_id:
            res_ob = sp.table("entreprises").select("donnees_onboarding").eq("id", ent_id).limit(1).execute()
            cur_ob = (res_ob.data[0].get("donnees_onboarding") if (res_ob and res_ob.data) else {}) or {}
            if not isinstance(cur_ob, dict):
                cur_ob = {}
            cur_ob[archive_key] = updated
            sp.table("entreprises").update({"donnees_onboarding": cur_ob}).eq("id", ent_id).execute()
    except Exception as e_sp:
        print(f"Info sauvegarde Supabase archive {archive_key} : {e_sp}")


def _get_tableaux_hd_archive(clean_p: str, ent: Optional[dict] = None) -> List[Dict[str, Any]]:
    """Récupère l'historique complet des Tableaux de Bord HD archivés (Supabase + état local), du plus récent au plus ancien."""
    return _get_onboarding_archive(clean_p, "tableaux_hd_archive", ent=ent, required_field="image_url")


def _save_tableau_hd_archive_entry(clean_p: str, ent: Optional[dict], entry: Dict[str, Any]) -> None:
    """Stocke durablement une nouvelle fiche Tableau de Bord HD dans Supabase + état local."""
    _save_onboarding_archive_entry(
        clean_p, "tableaux_hd_archive", entry, ent=ent, max_items=100, required_field="image_url"
    )


def _get_recus_emis_archive(clean_p: str, ent: Optional[dict] = None) -> List[Dict[str, Any]]:
    """Récupère l'historique complet des reçus et devis émis (Supabase + état local), du plus récent au plus ancien."""
    return _get_onboarding_archive(clean_p, "recus_emis_archive", ent=ent, required_field="recu_numero")


def _save_recu_emis_archive_entry(clean_p: str, ent: Optional[dict], entry: Dict[str, Any]) -> None:
    """Stocke durablement un reçu ou devis émis dans Supabase + état local (jusqu'à 150 pièces)."""
    _save_onboarding_archive_entry(
        clean_p, "recus_emis_archive", entry, ent=ent, max_items=150, required_field="recu_numero"
    )


def _mutate_recus_archive(clean_p: str, mutator_fn, ent: Optional[dict] = None):
    """Applique une mutation atomique sur recus_emis_archive (Supabase + état local)."""
    from chat_grow.main import get_supabase, update_onboarding_state
    existing = _get_recus_emis_archive(clean_p, ent=ent)
    updated, result = mutator_fn(list(existing))
    if updated is None:
        return result
    try:
        update_onboarding_state(clean_p, "recus_emis_archive", updated)
    except Exception as e_loc:
        print(f"Info mutation locale archive reçu : {e_loc}")
    try:
        sp = get_supabase()
        ent_id = (ent or {}).get("id")
        if sp and not ent_id:
            res_e = sp.table("entreprises").select("id,donnees_onboarding").eq("telephone_whatsapp", clean_p).limit(1).execute()
            if res_e.data:
                ent = res_e.data[0]
                ent_id = ent.get("id")
        if sp and ent_id:
            res_ob = sp.table("entreprises").select("donnees_onboarding").eq("id", ent_id).limit(1).execute()
            cur_ob = (res_ob.data[0].get("donnees_onboarding") if (res_ob and res_ob.data) else {}) or {}
            if isinstance(cur_ob, dict):
                cur_ob["recus_emis_archive"] = updated
                sp.table("entreprises").update({"donnees_onboarding": cur_ob}).eq("id", ent_id).execute()
    except Exception as e_sp:
        print(f"Info mutation Supabase archive reçu : {e_sp}")
    return result


def _remove_recu_emis_archive_entry(clean_p: str, item_id: str, ent: Optional[dict] = None) -> bool:
    """Supprime un reçu ou devis erroné de l'archive (Supabase + état local)."""
    target_id = str(item_id or "").strip()
    if not target_id:
        return False

    def _mut(items):
        upd = [x for x in items if str(x.get("id") or "") != target_id and str(x.get("recu_numero") or "") != target_id]
        if len(upd) == len(items):
            return None, False
        return upd, True

    return bool(_mutate_recus_archive(clean_p, _mut, ent=ent))


def _update_recu_emis_archive_entry(clean_p: str, item_id: str, updates: Dict[str, Any], ent: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """Met à jour les champs d'un reçu/devis archivé lors d'une rectification."""
    target_id = str(item_id or "").strip()
    if not target_id or not isinstance(updates, dict) or not updates:
        return None

    def _mut(items):
        changed = None
        for x in items:
            if str(x.get("id") or "") == target_id or str(x.get("recu_numero") or "") == target_id:
                x.update(updates)
                changed = dict(x)
                break
        if changed is None:
            return None, None
        return items, changed

    return _mutate_recus_archive(clean_p, _mut, ent=ent)


def _resume_modele_recu(mod: Dict[str, Any], custom_label: str = "") -> str:
    """Construit un libellé court lisible pour une version de modèle de reçu."""
    if custom_label:
        return custom_label.strip()[:48]
    parts = []
    if mod.get("html_template"):
        parts.append("Studio HTML")
    else:
        st_l = "Facture" if str(mod.get("style") or "").upper() == "FACTURE_MODERNE" else "Ticket"
        parts.append(st_l)
    bg = str(mod.get("couleur_fond_hex") or "").upper()
    if bg in ("#111827", "#000000"):
        parts.append("Fond sombre")
    elif bg == "#FFFDF5":
        parts.append("Fond crème")
    elif bg:
        parts.append("Fond blanc")
    if mod.get("couleur_nom"):
        parts.append(str(mod["couleur_nom"]).lower())
    elif mod.get("couleur_montant_hex"):
        parts.append(str(mod["couleur_montant_hex"]))
    return " • ".join(parts)[:48] or "Modèle personnalisé"


def _signature_visuelle_modele(mod: Dict[str, Any]) -> tuple:
    """Empreinte fonctionnelle d'un modèle de reçu pour éviter les snapshots en double."""
    return (
        str(mod.get("html_template") or "").strip(),
        str(mod.get("style") or ""),
        str(mod.get("couleur_hex") or ""),
        str(mod.get("couleur_montant_hex") or ""),
        str(mod.get("couleur_fond_hex") or ""),
        str(mod.get("taille_logo") or ""),
        bool(mod.get("sans_bordure", True)),
        bool(mod.get("afficher_tampon", False)),
        bool(mod.get("afficher_nature", False)),
        str(mod.get("mention_bas") or ""),
    )


def _get_modele_recu_versions(clean_p: str, ent: Optional[dict] = None) -> List[Dict[str, Any]]:
    """Retourne les versions historiques du modèle de reçu, de la plus récente à la plus ancienne."""
    return _get_onboarding_archive(clean_p, "modele_recu_versions", ent=ent, required_field="modele_recu")


def _sauvegarder_version_modele_recu(
    clean_p: str,
    mod_snapshot: Dict[str, Any],
    label: str = "",
    ent: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """Archive une version du modèle de reçu avant modification (jusqu'à 15 versions)."""
    if not isinstance(mod_snapshot, dict):
        return None
    has_content = bool(
        mod_snapshot.get("html_template")
        or mod_snapshot.get("configure")
        or mod_snapshot.get("couleur_montant_hex")
        or mod_snapshot.get("couleur_hex")
    )
    if not has_content:
        return None

    clean_p = re.sub(r"\D", "", str(clean_p or ""))
    existing = _get_modele_recu_versions(clean_p, ent=ent)
    sig_new = _signature_visuelle_modele(mod_snapshot)
    if existing and _signature_visuelle_modele(existing[0].get("modele_recu") or {}) == sig_new:
        return existing[0]

    max_v = max([int(x.get("version_num") or 0) for x in existing] or [0])
    v_num = max_v + 1
    snap_clean = {k: v for k, v in mod_snapshot.items() if k != "logo_b64"}
    entry = {
        "id": f"v_{v_num}",
        "version_num": v_num,
        "label": _resume_modele_recu(mod_snapshot, custom_label=label),
        "date_fr": datetime.now().strftime("%d/%m %H:%M"),
        "created_at": datetime.now().isoformat(),
        "modele_recu": snap_clean,
    }
    _save_onboarding_archive_entry(
        clean_p, "modele_recu_versions", entry, ent=ent, max_items=15, required_field="modele_recu"
    )
    return entry


def _restaurer_version_modele_recu(
    clean_p: str,
    version_target: Any = "PREVIOUS",
    ent: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """
    Restaure une ancienne version de modèle de reçu ('PREVIOUS', 'v_2', ou numéro 2).
    Sauvegarde d'abord le design courant s'il n'est pas encore archivé afin de pouvoir naviguer avant/arrière.
    """
    from chat_grow.main import get_supabase, get_onboarding_state, update_onboarding_state
    clean_p = re.sub(r"\D", "", str(clean_p or ""))
    ob_cur = get_onboarding_state(clean_p, force_db=True) or {}
    cur_mod = dict(ob_cur.get("modele_recu") or {})
    if cur_mod:
        _sauvegarder_version_modele_recu(clean_p, cur_mod, ent=ent)

    versions = _get_modele_recu_versions(clean_p, ent=ent)
    if not versions:
        return None

    target_entry = None
    vt_str = str(version_target or "PREVIOUS").strip()
    if vt_str.upper() in ("PREVIOUS", "PRECEDENT", "ARRIERE", ""):
        cur_sig = _signature_visuelle_modele(cur_mod)
        for v in versions:
            if _signature_visuelle_modele(v.get("modele_recu") or {}) != cur_sig:
                target_entry = v
                break
        if not target_entry and len(versions) >= 2:
            target_entry = versions[1]
    else:
        num_q = re.sub(r"[^\d]", "", vt_str)
        for v in versions:
            if str(v.get("id") or "") == vt_str or (num_q and str(v.get("version_num") or "") == num_q):
                target_entry = v
                break

    if not target_entry:
        return None

    restored_mod = dict(target_entry.get("modele_recu") or {})
    # Préserver le logo actif si le snapshot ne l'embarquait pas pour rester léger
    if cur_mod.get("logo_b64") and not restored_mod.get("logo_b64"):
        restored_mod["logo_b64"] = cur_mod["logo_b64"]
    if cur_mod.get("logo_path") and not restored_mod.get("logo_path"):
        restored_mod["logo_path"] = cur_mod["logo_path"]
    restored_mod["configure"] = True

    try:
        update_onboarding_state(clean_p, "modele_recu", restored_mod)
    except Exception as e_loc:
        print(f"Info restauration locale modele_recu : {e_loc}")
    try:
        sp = get_supabase()
        ent_id = (ent or {}).get("id")
        if sp and not ent_id:
            res_e = sp.table("entreprises").select("id").eq("telephone_whatsapp", clean_p).limit(1).execute()
            if res_e.data:
                ent_id = res_e.data[0].get("id")
        if sp and ent_id:
            res_ob = sp.table("entreprises").select("donnees_onboarding").eq("id", ent_id).limit(1).execute()
            cur_ob = (res_ob.data[0].get("donnees_onboarding") if (res_ob and res_ob.data) else {}) or {}
            if isinstance(cur_ob, dict):
                cur_ob["modele_recu"] = restored_mod
                sp.table("entreprises").update({"donnees_onboarding": cur_ob}).eq("id", ent_id).execute()
    except Exception as e_sp:
        print(f"Info restauration Supabase modele_recu : {e_sp}")

    return {"version": target_entry, "restored_modele": restored_mod}


async def envoyer_liste_versions_modele_recu(sender_phone: str, page: int = 0) -> str:
    """Affiche dans WhatsApp la liste interactive des anciennes versions de design du reçu."""
    clean_p = re.sub(r"\D", "", str(sender_phone or ""))
    versions = _get_modele_recu_versions(clean_p)
    total = len(versions)
    if total == 0:
        return (
            "Vous n'avez encore qu'un seul design actif (aucune ancienne version archivée).\n\n"
            "Dès que vous demanderez une nouvelle retouche ou un nouveau style, la version précédente sera automatiquement "
            "sauvegardée ici pour vous permettre de revenir en arrière à tout moment !"
        )

    page = max(0, int(page))
    page_size = 9
    start = page * page_size
    if start >= total:
        page = 0
        start = 0
    slice_v = versions[start:start + page_size]

    rows = []
    for v in slice_v:
        vn = v.get("version_num") or "?"
        rows.append({
            "id": f"recu_version_use_{v.get('id')}",
            "title": f"Version #{vn} ({v.get('date_fr', '')})"[:24],
            "description": str(v.get("label") or "Modèle personnalisé")[:72],
        })
    if (start + page_size) < total:
        rows.append({
            "id": f"recu_versions_page_{page + 1}",
            "title": "Voir la suite ➔",
            "description": f"Afficher les versions précédentes ({total - (start + page_size)})",
        })
    elif page > 0:
        rows.append({
            "id": f"recu_versions_page_{page - 1}",
            "title": "⬅️ Page précédente",
            "description": "Revenir aux versions plus récentes",
        })

    await send_whatsapp_interactive_list(
        clean_p,
        header_text="VERSIONS DESIGN REÇU",
        body_text=(
            f"Retrouvez vos {total} ancienne(s) version(s) de design de reçu sauvegardées.\n"
            "Cliquez sur une version pour la restaurer et recevoir son aperçu immédiatement :"
        ),
        button_label="Choisir une version",
        sections=[{"title": "HISTORIQUE DES DESIGNS", "rows": rows}],
        footer_text="Growth • Versions Design",
    )
    return ""


def _reconstruire_recu_archive_fichiers(clean_p: str, entry: Dict[str, Any]) -> Dict[str, str]:
    """Re-génère PNG/PDF à l'identique si le fichier local n'existe plus sur disque (ex: après redéploiement)."""
    from chat_grow.main import get_onboarding_state
    from chat_grow.recu_personnalise import (
        generer_recu_personnalise_pdf,
        generer_recu_personnalise_png,
        build_receipt_filename,
    )

    ob = get_onboarding_state(clean_p, force_db=True) or {}
    mod_cfg = dict(ob.get("modele_recu") or {})
    docs_e = dict(ob.get("docs_etat_recus") or {})
    nom_ent = str(entry.get("nom_entreprise") or ob.get("nom_entreprise") or docs_e.get("nom_commercial") or "Votre Entreprise").strip()
    is_devis = (str(entry.get("type_document") or "").upper() == "DEVIS")

    cfg_full = {
        "nom_entreprise": nom_ent,
        "ninea": ob.get("ninea") or docs_e.get("ninea") or "",
        "rccm": ob.get("registre_commerce") or docs_e.get("rccm") or "",
        "couleur_hex": mod_cfg.get("couleur_hex") or "#168078",
        "couleur_montant_hex": entry.get("couleur_montant_hex") or mod_cfg.get("couleur_montant_hex") or "",
        "couleur_fond_hex": mod_cfg.get("couleur_fond_hex") or "#FFFFFF",
        "sans_bordure": bool(mod_cfg.get("sans_bordure", True)),
        "style": mod_cfg.get("style") or "TICKET_CAISSE",
        "taille_logo": mod_cfg.get("taille_logo") or "MOYEN",
        "afficher_tampon": bool(mod_cfg.get("afficher_tampon", False)),
        "afficher_nature": bool(mod_cfg.get("afficher_nature", False)),
        "afficher_ninea": bool(mod_cfg.get("afficher_ninea", True)),
        "afficher_rccm": bool(mod_cfg.get("afficher_rccm", True)),
        "afficher_qr": bool(mod_cfg.get("afficher_qr", True)),
        "mention_bas": mod_cfg.get("mention_bas") or "Merci pour votre confiance !",
        "telephone_affiche": mod_cfg.get("telephone_affiche") or "",
        "adresse_affichee": mod_cfg.get("adresse_affichee") or "",
        "logo_path": mod_cfg.get("logo_path") or "",
        "logo_b64": mod_cfg.get("logo_b64") or "",
    }
    det_r = {
        "client_nom": entry.get("client_nom") or "Client",
        "type_document": "DEVIS" if is_devis else "RECU",
        "articles": entry.get("articles") or "Vente / Prestation",
        "montant_fcfa": int(round(float(entry.get("montant_total_fcfa") or entry.get("montant_fcfa") or 0))),
        "montant_total_fcfa": int(round(float(entry.get("montant_total_fcfa") or entry.get("montant_fcfa") or 0))),
        "montant_paye_fcfa": int(round(float(entry.get("montant_paye_fcfa") or 0))),
        "reste_a_payer_fcfa": int(round(float(entry.get("reste_a_payer_fcfa") or 0))),
        "mode_code": entry.get("mode_code") or ("DEVIS" if is_devis else "ESPECES"),
        "mode_label": entry.get("mode_label") or ("Proforma" if is_devis else "Espèces"),
        "est_credit": bool(entry.get("est_credit", False)),
        "date_recu": entry.get("date_recu") or entry.get("date_fr") or "",
        "recu_numero": entry.get("recu_numero") or "",
        "is_devis": is_devis,
    }
    fmt_eff = str(entry.get("format_eff") or "BOTH").upper()
    if fmt_eff not in ("IMAGE", "PDF", "BOTH"):
        fmt_eff = "BOTH"

    fp_img, fp_pdf = "", ""
    html_tpl = str(mod_cfg.get("html_template") or "").strip()
    if html_tpl:
        try:
            from chat_grow.recu_html_engine import weasyprint_disponible, generer_recu_html_pdf_et_png
            if weasyprint_disponible():
                p_pdf, _, p_png, _ = generer_recu_html_pdf_et_png(html_tpl, cfg_full, det_r)
                if fmt_eff in ("IMAGE", "BOTH"):
                    fp_img = p_png
                if fmt_eff in ("PDF", "BOTH"):
                    fp_pdf = p_pdf
        except Exception as e_hw:
            print(f"[ARCHIVE RECU WEASYPRINT FALLBACK] {e_hw}")

    if fmt_eff in ("IMAGE", "BOTH") and not fp_img:
        fp_img, _ = generer_recu_personnalise_png(cfg_full, det_r)
    if fmt_eff in ("PDF", "BOTH") and not fp_pdf:
        fp_pdf, _ = generer_recu_personnalise_pdf(cfg_full, det_r)

    base = get_media_base_url().rstrip("/")
    doc_pref = "Devis" if is_devis else "Recu"
    return {
        "image_url": f"{base}/static/images/{os.path.basename(fp_img)}" if fp_img else "",
        "pdf_url": f"{base}/static/documents/{os.path.basename(fp_pdf)}" if fp_pdf else "",
        "pdf_filename": entry.get("pdf_filename") or build_receipt_filename(
            nom_ent, det_r["client_nom"], "pdf", det_r["date_recu"], prefix=doc_pref
        ),
    }


async def envoyer_liste_tous_recus(
    sender_phone: str,
    page: int = 0,
    filtre_client: str = "",
    filtre_type: str = "",
) -> str:
    """Affiche la liste interactive de tous les reçus et devis émis par l'entreprise (paginée 9 par 9)."""
    clean_p = re.sub(r"\D", "", str(sender_phone))
    items = _get_recus_emis_archive(clean_p)
    if filtre_type:
        ft_u = filtre_type.upper()
        items = [it for it in items if str(it.get("type_document") or "RECU").upper() == ft_u]
    if filtre_client:
        fc_l = filtre_client.strip().lower()
        items = [it for it in items if fc_l in str(it.get("client_nom") or "").lower()]

    total = len(items)
    if total == 0:
        if filtre_client or filtre_type:
            return "Aucun reçu ou devis archivé ne correspond à ce filtre."
        return (
            "Vous n'avez encore aucun reçu ni devis archivé.\n\n"
            "Dictez ou écrivez simplement votre premier document (ex. : *« Reçu pour Moussa 25 000 Wave »* "
            "ou *« Devis pour Éric 150 000 site web en PDF »*) : Growth l'archivera automatiquement ici !"
        )

    page = max(0, int(page))
    page_size = 9
    start = page * page_size
    if start >= total:
        page = 0
        start = 0
    slice_items = items[start:start + page_size]

    rows = []
    for it in slice_items:
        is_dev = (str(it.get("type_document") or "RECU").upper() == "DEVIS")
        tag = "Devis" if is_dev else "Reçu"
        cli = str(it.get("client_nom") or "Client").strip()
        rec_num = str(it.get("recu_numero") or it.get("id") or "")
        mnt = _fmt_fcfa(it.get("montant_total_fcfa") or it.get("montant_fcfa") or 0)
        dt_s = str(it.get("date_fr") or it.get("date_recu") or "")[:10]
        rows.append({
            "id": f"recu_view_item_{rec_num}",
            "title": f"{tag} • {cli}"[:24],
            "description": f"{rec_num} • {mnt} FCFA • {dt_s}"[:72],
        })

    if (start + page_size) < total:
        rows.append({
            "id": f"recu_archive_page_{page + 1}",
            "title": "Voir la suite ➔",
            "description": f"Afficher les suivants ({total - (start + page_size)} restants)",
        })
    elif page > 0:
        rows.append({
            "id": f"recu_archive_page_{page - 1}",
            "title": "⬅️ Page précédente",
            "description": "Revenir aux documents plus récents",
        })

    await send_whatsapp_interactive_list(
        clean_p,
        header_text="TOUS VOS REÇUS & DEVIS",
        body_text=(
            f"Retrouvez ci-dessous vos {total} document(s) émis "
            f"(affichage {start + 1} à {start + len(slice_items)}) et cliquez sur l'un d'eux pour le recevoir à nouveau :"
        ),
        button_label="Choisir un document",
        sections=[{"title": "REÇUS & DEVIS ÉMIS", "rows": rows}],
        footer_text="Growth • Archives Reçus",
    )
    return ""


async def envoyer_recu_archive_par_id(sender_phone: str, item_id: str) -> str:
    """Renvoie sur WhatsApp l'image et/ou le PDF du reçu ou devis archivé demandé."""
    clean_p = re.sub(r"\D", "", str(sender_phone))
    items = _get_recus_emis_archive(clean_p)
    target = None
    for it in items:
        if str(it.get("id") or "") == str(item_id) or str(it.get("recu_numero") or "") == str(item_id):
            target = it
            break
    if not target:
        return "Je n'ai pas retrouvé ce reçu ou devis dans vos archives."

    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    img_url = str(target.get("image_url") or "").strip()
    pdf_url = str(target.get("pdf_url") or "").strip()
    pdf_name = str(target.get("pdf_filename") or "Recu_Growth.pdf").strip()

    def _local_asset_exists(u: str, sub: str) -> bool:
        if not u:
            return False
        if "/static/" not in u:
            return True  # URL externe (ex: Supabase Storage)
        return os.path.exists(os.path.join(static_dir, sub, os.path.basename(u.split("?")[0])))

    img_ok = _local_asset_exists(img_url, "images")
    pdf_ok = _local_asset_exists(pdf_url, "documents")
    if not img_ok or not pdf_ok:
        rebuilt = _reconstruire_recu_archive_fichiers(clean_p, target)
        if not img_ok and rebuilt.get("image_url"):
            img_url = rebuilt["image_url"]
        if not pdf_ok and rebuilt.get("pdf_url"):
            pdf_url = rebuilt["pdf_url"]
        if rebuilt.get("pdf_filename"):
            pdf_name = rebuilt["pdf_filename"]

    sent_any = False
    if img_url:
        await send_whatsapp_image(clean_p, img_url, caption="")
        sent_any = True
    if pdf_url:
        await send_whatsapp_document(clean_p, pdf_url, pdf_name, caption="")
        sent_any = True
    if not sent_any:
        return "Impossible de régénérer ce document pour le moment."

    is_dev = (str(target.get("type_document") or "RECU").upper() == "DEVIS")
    lbl_doc = "Devis Proforma" if is_dev else "Reçu"
    mnt = _fmt_fcfa(target.get("montant_total_fcfa") or target.get("montant_fcfa") or 0)
    recu_num_arc = str(target.get("recu_numero") or item_id)
    try:
        print_url_arc = build_thermer_print_page_url(clean_p, recu_num_arc)
        asyncio.create_task(send_whatsapp_cta_url(
            clean_p,
            f"Ticket thermique 58 mm prêt pour impression ({recu_num_arc}) :",
            "Imprimer (Thermer)",
            print_url_arc,
            header_text="IMPRESSION THERMIQUE",
            footer_text="Growth • Thermer iOS",
        ))
    except Exception as _e_th_arc:
        print(f"Info bouton Thermer archive : {_e_th_arc}")
    return (
        f"Voici votre {lbl_doc} *{recu_num_arc}* "
        f"pour {target.get('client_nom', 'Client')} ({mnt} FCFA), prêt à transférer !"
    )


def _strip_accents_ascii(txt: str) -> str:
    """Convertit un texte français en ASCII propre pour les imprimantes thermiques sans table UTF-8."""
    s = unicodedata.normalize("NFKD", str(txt or ""))
    return "".join(ch for ch in s if not unicodedata.combining(ch)).replace("œ", "oe").replace("Œ", "OE")


def _wrap_ticket_58mm(txt: str, width: int = 32) -> str:
    """Découpe un texte long en lignes <= 32 caractères séparées par '<br />' (spécification Thermer)."""
    raw_lines = [ln.strip() for ln in str(txt or "").splitlines() if ln.strip()]
    wrapped: List[str] = []
    for ln in raw_lines:
        parts = textwrap.wrap(ln, width=width, break_long_words=True, break_on_hyphens=False)
        wrapped.extend(parts or [ln])
    return "<br />".join(wrapped) if wrapped else "-"


def build_thermer_entries_from_receipt(
    entry: Dict[str, Any],
    cfg_ent: Optional[Dict[str, Any]] = None,
    ascii_safe: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """
    Construit le dictionnaire [Int: PrintEntry] conforme au schéma officiel
    `tussharmate/ios-thermer-custom-schema` pour impression Bluetooth 58 mm sur iOS.
    """
    cfg = cfg_ent or {}
    entries: Dict[str, Dict[str, Any]] = {}
    idx = 0

    def _tx(s: Any) -> str:
        val = str(s or "").strip()
        return _strip_accents_ascii(val) if ascii_safe else val

    def _add_text(content: str, bold: int = 0, align: int = 0, fmt: int = 0):
        nonlocal idx
        item: Dict[str, Any] = {
            "type": 0,
            "content": content,
            "bold": bold,
            "align": align,
        }
        if fmt != 0:
            item["format"] = fmt
        entries[str(idx)] = item
        idx += 1

    nom_ent = _tx(entry.get("nom_entreprise") or cfg.get("nom_entreprise") or "MON ENTREPRISE")
    logo_url = str(cfg.get("logo_url") or entry.get("logo_url") or "").strip()
    if logo_url.startswith("https://") and len(logo_url) <= 220:
        entries[str(idx)] = {"type": 1, "align": 1, "path": logo_url}
        idx += 1

    _add_text(_wrap_ticket_58mm(nom_ent.upper(), 24), bold=1, align=1, fmt=1)

    header_parts = []
    tel_a = _tx(cfg.get("telephone_affiche") or "")
    adr_a = _tx(cfg.get("adresse_affichee") or "")
    ninea_a = _tx(cfg.get("ninea") or "")
    if tel_a and bool(cfg.get("afficher_telephone", True)):
        header_parts.append(f"Tel: {tel_a}")
    if adr_a:
        header_parts.append(adr_a)
    if ninea_a and bool(cfg.get("afficher_ninea", True)):
        header_parts.append(f"NINEA: {ninea_a}")
    if header_parts:
        _add_text(_wrap_ticket_58mm("\n".join(header_parts), 36), bold=0, align=1, fmt=4)

    _add_text("-" * 32, bold=0, align=1)

    is_dev = str(entry.get("type_document") or "RECU").upper() == "DEVIS"
    titre_doc = "DEVIS PROFORMA" if is_dev else ("RECU DE PAIEMENT" if ascii_safe else "REÇU DE PAIEMENT")
    _add_text(titre_doc, bold=1, align=1, fmt=0)

    recu_num = _tx(entry.get("recu_numero") or entry.get("id") or "REC-0001")
    date_fr = _tx(entry.get("date_fr") or entry.get("date_recu") or datetime.now().strftime("%d/%m/%Y %H:%M"))
    client_nom = _tx(entry.get("client_nom") or "Client")
    meta_lines = f"No: {recu_num}\nDate: {date_fr}\nClient: {client_nom}"
    _add_text(_wrap_ticket_58mm(meta_lines, 32), bold=0, align=0)

    _add_text("-" * 32, bold=0, align=1)

    articles_txt = _tx(entry.get("articles") or "Prestation / Vente")
    _add_text(_wrap_ticket_58mm(articles_txt, 32), bold=0, align=0)

    _add_text("-" * 32, bold=0, align=1)

    mnt_tot = int(round(float(entry.get("montant_total_fcfa") or entry.get("montant_fcfa") or 0)))
    mnt_paye = int(round(float(entry.get("montant_paye_fcfa") or 0)))
    reste_p = int(round(float(entry.get("reste_a_payer_fcfa") or 0)))
    mode_lbl = _tx(entry.get("mode_label") or ("Proforma" if is_dev else "Especes"))

    _add_text(f"TOTAL: {_fmt_fcfa(mnt_tot)} FCFA", bold=1, align=2, fmt=1)

    if reste_p > 0 and not is_dev:
        pay_info = (
            f"Paye: {_fmt_fcfa(mnt_paye)} FCFA\n"
            f"Reste a payer: {_fmt_fcfa(reste_p)} FCFA\n"
            f"Mode: {mode_lbl}"
        )
    elif is_dev:
        pay_info = "Document non comptabilise (Proforma)"
    else:
        pay_info = f"Regle par: {mode_lbl}" if ascii_safe else f"Réglé par : {mode_lbl}"
    _add_text(_wrap_ticket_58mm(pay_info, 32), bold=0, align=0)

    if bool(cfg.get("afficher_qr", True)):
        qr_val = f"GROWTH|{recu_num}|{_strip_accents_ascii(nom_ent)[:20]}|{mnt_tot}FCFA"
        entries[str(idx)] = {"type": 3, "align": 1, "value": qr_val, "size": 40}
        idx += 1

    mention = _tx(cfg.get("mention_bas") or "Merci pour votre confiance !")
    _add_text(_wrap_ticket_58mm(mention, 36), bold=0, align=1, fmt=4)
    _add_text(" ", bold=0, align=0)
    _add_text(" ", bold=0, align=0)
    return entries


def build_thermer_url(entries: Dict[str, Dict[str, Any]]) -> str:
    """Encode les entrées PrintEntry au format `thermer://?data=<percent_encoded_json>`."""
    json_str = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    encoded = urllib.parse.quote(json_str, safe="-._~")
    return f"thermer://?data={encoded}"


def build_thermer_print_page_url(clean_p: str, recu_num: str) -> str:
    """Construit l'URL HTTPS Growth vers la page relais d'impression Thermer iOS."""
    base = get_media_base_url().rstrip("/")
    p_q = urllib.parse.quote(str(clean_p or ""), safe="")
    r_q = urllib.parse.quote(str(recu_num or ""), safe="")
    return f"{base}/imprimer-ticket/{r_q}?phone={p_q}"


async def send_whatsapp_media_carousel(
    to_phone: str,
    body_text: str,
    cards: List[Dict[str, Any]],
) -> bool:
    """
    Envoie un Carrousel natif Meta WhatsApp (Media Card Carousel — 2 à 10 cartes horizontales glissables).
    Chaque entrée de `cards` attend :
      - image_url (str): URL HTTPS publique de l'image HD
      - body (str): texte court de la carte (<= 160 caractères)
      - display_text (str): libellé du bouton CTA URL (<= 20 caractères, ex: 'Voir en HD')
      - url (str): URL ouverte au clic sur le bouton de la carte
    """
    token, phone_id = get_whatsapp_credentials()
    if not token or not phone_id or not to_phone or not cards or len(cards) < 2:
        return False

    clean_phone = re.sub(r"\D", "", str(to_phone))
    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    meta_cards = []
    for idx, c in enumerate(cards[:10]):
        meta_cards.append({
            "card_index": idx,
            "type": "cta_url",
            "header": {
                "type": "image",
                "image": {
                    "link": str(c.get("image_url") or "")
                }
            },
            "body": {
                "text": str(c.get("body") or "Tableau de Bord HD Growth")[:160]
            },
            "action": {
                "name": "cta_url",
                "parameters": {
                    "display_text": str(c.get("display_text") or "Voir en HD")[:20],
                    "url": str(c.get("url") or c.get("image_url") or "")
                }
            }
        })

    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": clean_phone,
        "type": "interactive",
        "interactive": {
            "type": "carousel",
            "body": {
                "text": str(body_text or "Faites défiler vos Tableaux de Bord HD :")[:1024]
            },
            "action": {
                "cards": meta_cards
            }
        }
    }

    def _post():
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status

    try:
        status = await asyncio.to_thread(_post)
        print(f"[WHATSAPP CAROUSEL] Carrousel de {len(meta_cards)} cartes envoyé à {clean_phone} (HTTP {status})")
        return True
    except Exception as e:
        print(f"Erreur envoi WhatsApp Media Carousel : {e}")
        return False


async def envoyer_carrousel_tableaux_hd(sender_phone: str, page: int = 0) -> str:
    """
    Affiche les Tableaux de Bord HD archivés sous forme de Carrousel horizontal Meta (jusqu'à 10 cartes par page).
    Au-delà de 10 cartes, ajoute un bouton flèche natif 'Voir la suite ➔' (et '⬅️ Précédent' si page > 0)
    pour parcourir tous les tableaux stockés !
    """
    from chat_grow.main import send_whatsapp_interactive_buttons
    clean_p = re.sub(r"\D", "", str(sender_phone))
    items = _get_tableaux_hd_archive(clean_p)
    total = len(items)

    if total == 0:
        return (
            "Vous n'avez encore aucun Tableau de Bord HD archivé.\n\n"
            "Demandez-moi d'abord un « Tableau de bord HD » (ou cliquez sur « Tableau de Bord HD » dans le menu) : "
            "Growth l'archivera automatiquement et vous pourrez ensuite parcourir tous vos tableaux en carrousel !"
        )

    page = max(0, int(page))
    page_size = 10
    start = page * page_size
    if start >= total:
        page = 0
        start = 0
    slice_items = items[start:start + page_size]
    has_next = (start + page_size) < total
    has_prev = page > 0
    restants_apres = max(0, total - (start + len(slice_items)))

    # Cas 1 seule carte sur cette page (ex: tout premier tableau ou 11e carte isolée sur la page 2)
    if len(slice_items) == 1:
        it = slice_items[0]
        cap = (
            f"Tableau de Bord HD du {it.get('date_fr', '')} à {it.get('heure', '')}\n"
            f"CA : {it.get('ca', '0 FCFA')} | Dépenses : {it.get('depenses', '0 FCFA')} | Trésorerie : {it.get('treso', '0 FCFA')}"
        )
        await send_whatsapp_image(clean_p, it["image_url"], caption=cap)
        if has_prev:
            await send_whatsapp_interactive_buttons(
                clean_p,
                f"Page {page + 1} — Tableau {start + 1}/{total}. Voulez-vous revenir aux tableaux précédents ?",
                [{"id": f"hd_carousel_page_{page - 1}", "title": "⬅️ Précédent"}]
            )
        return ""

    # Cas Carrousel horizontal natif Meta (2 à 10 cartes)
    cards = []
    for it in slice_items:
        cards.append({
            "image_url": it["image_url"],
            "body": (
                f"Tableau HD du {it.get('date_fr', '')} à {it.get('heure', '')}\n"
                f"CA : {it.get('ca', '0 FCFA')} • Tréso : {it.get('treso', '0 FCFA')}"
            ),
            "display_text": "Voir en HD",
            "url": it["image_url"],
        })

    intro = (
        f"Archives Tableaux de Bord HD ({start + 1} à {start + len(slice_items)} sur {total}) — "
        "Faites glisser horizontalement pour consulter vos tableaux et cliquez sur « Voir en HD » :"
    )
    ok_carousel = await send_whatsapp_media_carousel(clean_p, intro, cards)

    if ok_carousel:
        # Si plus de 10 cartes (ou navigation multi-pages), afficher les boutons flèches natifs Meta
        nav_btns = []
        if has_prev:
            nav_btns.append({"id": f"hd_carousel_page_{page - 1}", "title": "⬅️ Précédent"})
        if has_next:
            nav_btns.append({"id": f"hd_carousel_page_{page + 1}", "title": "Voir la suite ➔"})
        if nav_btns:
            nav_txt = (
                f"Il reste encore {restants_apres} tableau(x) HD archivé(s) après ces 10 cartes."
                if has_next
                else f"Fin de vos {total} tableaux HD archivés (page {page + 1})."
            )
            await asyncio.sleep(0.6)
            await send_whatsapp_interactive_buttons(clean_p, nav_txt, nav_btns)
        return ""

    # Fallback automatique ultra-fiable si l'API Meta refuse le carrousel : Liste Interactive (max 9 + bouton flèche Suite ➔)
    list_slice = items[start:start + 9]
    rows = []
    for it in list_slice:
        rows.append({
            "id": f"hd_view_item_{it.get('id', '')}",
            "title": f"HD {it.get('date_fr', '')} {it.get('heure', '')}"[:24],
            "description": f"CA: {it.get('ca', '0 F')} | Tréso: {it.get('treso', '0 F')}"[:72],
        })
    if (start + 9) < total:
        rows.append({
            "id": f"hd_carousel_page_{page + 1}",
            "title": "Voir la suite ➔",
            "description": f"Afficher les tableaux suivants ({total - (start + 9)} restants)"
        })
    elif has_prev:
        rows.append({
            "id": f"hd_carousel_page_{page - 1}",
            "title": "⬅️ Page précédente",
            "description": "Revenir aux tableaux plus récents"
        })
    await send_whatsapp_interactive_list(
        clean_p,
        header_text="ARCHIVES TABLEAUX HD",
        body_text=f"Sélectionnez le Tableau de Bord HD que vous souhaitez revoir ({total} archivés) :",
        button_label="Choisir un tableau",
        sections=[{"title": "TABLEAUX ARCHIVÉS", "rows": rows}],
        footer_text="Growth • Archives HD",
    )
    return ""


async def envoyer_tableau_hd_par_id(sender_phone: str, item_id: str) -> str:
    """Renvoie l'image HD archivée correspondant à un identifiant précis."""
    clean_p = re.sub(r"\D", "", str(sender_phone))
    items = _get_tableaux_hd_archive(clean_p)
    for it in items:
        if str(it.get("id")) == str(item_id):
            cap = (
                f"Tableau de Bord HD du {it.get('date_fr', '')} à {it.get('heure', '')}\n"
                f"CA : {it.get('ca', '0 FCFA')} | Dépenses : {it.get('depenses', '0 FCFA')} | Trésorerie : {it.get('treso', '0 FCFA')}"
            )
            await send_whatsapp_image(clean_p, it["image_url"], caption=cap)
            return ""
    return "Je n'ai pas retrouvé ce Tableau de Bord HD dans vos archives."


# ==============================================================================
# 2.quater PIÈCES JUSTIFICATIVES DE L'ENTREPRISE (REÇUS / FACTURES / PREUVES)
# ==============================================================================

def _normaliser_url_piece(raw_url: str, sp: Any = None) -> str:
    """Transforme un chemin relatif (/static/... ou preuves/...) en URL accessible."""
    u = str(raw_url or "").strip()
    if not u:
        return ""
    if u.startswith("/api/pieces/") or u.startswith("/api/pme/courriers/"):
        return u
    if u.startswith("http://") or u.startswith("https://"):
        return u
    if u.startswith("/static/"):
        return f"{get_media_base_url().rstrip('/')}{u}"
    if u.startswith("static/"):
        return f"{get_media_base_url().rstrip('/')}/{u}"
    if sp and ("/" in u):
        try:
            key_p = u[len("preuves/"):] if u.startswith("preuves/") else u
            res_s = sp.storage.from_("preuves").create_signed_url(key_p, 300)
            if isinstance(res_s, dict):
                return str(res_s.get("signedURL") or res_s.get("signedUrl") or "")
        except Exception:
            pass
    return u


def _collecter_pieces_justificatives_entreprise(clean_p: str) -> tuple:
    """
    Collecte l'ensemble des pièces justificatives archivées de l'entreprise
    (reçus fournisseurs, factures dépenses/achats, immobilisations et documents officiels).
    Retourne (entreprise_dict, liste_pieces_triees).
    """
    import hashlib
    from chat_grow.database import (
        get_entreprise_by_phone_resilient,
        get_transactions_resilient,
        lister_preuves_documents_officiels_resilient,
    )
    from chat_grow.main import get_supabase

    clean_p = re.sub(r"\D", "", str(clean_p or ""))
    ent = get_entreprise_by_phone_resilient(clean_p) or {"nom_entreprise": "Votre Entreprise", "telephone_whatsapp": clean_p}
    ent_id = ent.get("id")
    sp = get_supabase()

    txs = get_transactions_resilient(str(ent_id)) if ent_id else []
    tx_by_id = {str(t.get("id")): t for t in txs if t.get("id")}

    seen_urls = set()
    pieces: List[Dict[str, Any]] = []

    def _add_piece(
        url_raw: str,
        libelle: str,
        date_op: str = "",
        compte: str = "",
        montant: Any = 0,
        source: str = "",
        type_flux: str = "SORTIE",
        categorie: str = "JUSTIFICATIF_COMPTABLE",
    ) -> None:
        url_eff = _normaliser_url_piece(url_raw, sp=sp)
        if not url_eff:
            return
        dedup_k = url_eff.split("?")[0]
        if dedup_k in seen_urls:
            return
        seen_urls.add(dedup_k)
        pid = hashlib.md5(dedup_k.encode("utf-8", errors="ignore"), usedforsecurity=False).hexdigest()[:12]
        is_pdf = dedup_k.lower().endswith(".pdf")
        pieces.append({
            "id": pid,
            "libelle": str(libelle or "Pièce justificative").strip(),
            "date_op": str(date_op or "")[:10],
            "compte_syscohada": str(compte or "-").strip(),
            "montant_fcfa": int(round(float(montant or 0))),
            "source_paiement": str(source or "-").strip(),
            "type_flux": str(type_flux or "SORTIE").upper(),
            "categorie": categorie,
            "url_fichier": url_eff,
            "is_pdf": is_pdf,
        })

    # 1. Transactions + preuves associées (SQLite + Supabase fusionnés)
    for t in txs:
        prvs = list(t.get("preuves_numeriques") or [])
        if t.get("justificatif_url"):
            prvs.append({"url_fichier": t.get("justificatif_url")})
        for pr in prvs:
            if not isinstance(pr, dict):
                continue
            u_pr = pr.get("url_fichier") or pr.get("url") or ""
            if u_pr:
                _add_piece(
                    u_pr,
                    libelle=t.get("libelle") or "Pièce justificative",
                    date_op=t.get("date_operation") or t.get("created_at") or pr.get("created_at") or "",
                    compte=t.get("compte_syscohada") or "-",
                    montant=t.get("montant_fcfa") or 0,
                    source=t.get("source_paiement") or "-",
                    type_flux=t.get("type_flux") or "SORTIE",
                )

    # 2. Complément direct Supabase preuves_numeriques (au cas où une ligne n'était pas jointe)
    if sp and ent_id:
        try:
            sp_prs = sp.table("preuves_numeriques").select("*").eq("entreprise_id", ent_id).order("created_at", desc=True).limit(150).execute().data or []
            for pr in sp_prs:
                u_pr = pr.get("url_fichier") or ""
                tx_m = tx_by_id.get(str(pr.get("transaction_id") or "")) or {}
                _add_piece(
                    u_pr,
                    libelle=tx_m.get("libelle") or pr.get("type_preuve") or pr.get("type_piece") or "Pièce justificative archivée",
                    date_op=tx_m.get("date_operation") or pr.get("created_at") or "",
                    compte=tx_m.get("compte_syscohada") or "-",
                    montant=tx_m.get("montant_fcfa") or 0,
                    source=tx_m.get("source_paiement") or "-",
                    type_flux=tx_m.get("type_flux") or "SORTIE",
                )
        except Exception as e_sp_pj:
            print(f"Info lecture preuves_numeriques entreprise : {e_sp_pj}")

    # 3. Documents officiels / justificatifs archivés (SQLite preuves_documents + Supabase)
    try:
        docs_off = lister_preuves_documents_officiels_resilient(
            entreprise_id=str(ent_id) if ent_id else None,
            phone=clean_p,
        )
        for d in docs_off:
            u_d = d.get("url_fichier") or ""
            if u_d:
                tp = str(d.get("type_piece") or "Document justificatif").replace("_", " ").title()
                _add_piece(
                    u_d,
                    libelle=f"Justificatif : {tp}",
                    date_op=d.get("created_at") or "",
                    compte="DOC",
                    montant=0,
                    source="Officiel",
                    type_flux="DOC",
                    categorie="DOCUMENT_ENTREPRISE",
                )
    except Exception as e_doc_pj:
        print(f"Info lecture documents officiels entreprise : {e_doc_pj}")

    pieces.sort(key=lambda x: str(x.get("date_op") or ""), reverse=True)
    return ent, pieces


async def envoyer_liste_pieces_justificatives(sender_phone: str, page: int = 0) -> str:
    """
    Affiche la liste interactive des pièces justificatives archivées de l'entreprise
    (avec l'option 'Tout en 1 PDF' en 1re ligne, puis jusqu'à 8 pièces + pagination).
    """
    clean_p = re.sub(r"\D", "", str(sender_phone or ""))
    _, pieces = _collecter_pieces_justificatives_entreprise(clean_p)
    total = len(pieces)

    if total == 0:
        return (
            "📁 *Aucune pièce justificative archivée pour le moment.*\n\n"
            "Chaque photo ou PDF de facture fournisseur, ticket ou reçu que vous envoyez dans ce chat "
            "(pour vos dépenses, achats ou équipements) est automatiquement archivé ici pour votre comptabilité, "
            "votre cabinet et les contrôles."
        )

    page = max(0, int(page))
    page_size = 8
    start = page * page_size
    if start >= total:
        page = 0
        start = 0
    slice_items = pieces[start:start + page_size]

    rows = [
        {
            "id": "justif_export_pdf",
            "title": "📑 Tout en 1 PDF",
            "description": f"Télécharger le recueil complet ({total} pièce(s) justificative(s))"[:72],
        }
    ]
    for offset, it in enumerate(slice_items):
        rank = start + offset + 1
        lib = str(it.get("libelle") or "Pièce").strip()
        date_s = str(it.get("date_op") or "-")[:10]
        mnt_v = int(it.get("montant_fcfa") or 0)
        mnt_s = f"{_fmt_fcfa(mnt_v)} FCFA" if mnt_v > 0 else "Pièce jointe"
        cpt = str(it.get("compte_syscohada") or "-")
        rows.append({
            "id": f"justif_view_item_{it['id']}",
            "title": f"#{rank} {lib}"[:24],
            "description": f"{date_s} • {mnt_s} • Cpt {cpt}"[:72],
        })

    if (start + page_size) < total:
        rows.append({
            "id": f"justif_page_{page + 1}",
            "title": "Voir la suite ➔",
            "description": f"Pièces suivantes ({total - (start + page_size)} restante(s))",
        })
    elif page > 0:
        rows.append({
            "id": f"justif_page_{page - 1}",
            "title": "⬅️ Page précédente",
            "description": "Revenir aux pièces plus récentes",
        })

    await send_whatsapp_interactive_list(
        clean_p,
        header_text="PIÈCES JUSTIFICATIVES PME",
        body_text=(
            f"Vous disposez de {total} pièce(s) justificative(s) archivée(s) "
            f"(affichage {start + 1} à {start + len(slice_items)}).\n\n"
            "Choisissez *« Tout en 1 PDF »* pour obtenir le dossier complet, ou cliquez sur une pièce précise pour l'afficher :"
        ),
        button_label="Ouvrir mes pièces",
        sections=[{"title": "JUSTIFICATIFS ENTREPRISE", "rows": rows}],
        footer_text="Growth • Archivage 10 ans",
    )
    return ""


async def envoyer_dossier_pieces_justificatives_pdf(sender_phone: str) -> str:
    """Génère et envoie le recueil PDF consolidé de toutes les pièces justificatives de l'entreprise."""
    from chat_grow.attestations_tiers import generer_pdf_recueil_justificatifs

    clean_p = re.sub(r"\D", "", str(sender_phone or ""))
    ent, pieces = _collecter_pieces_justificatives_entreprise(clean_p)
    if not pieces:
        return (
            "📁 *Aucune pièce justificative archivée pour le moment.*\n\n"
            "Envoyez d'abord une photo ou un PDF de facture/reçu dans le chat pour constituer votre dossier."
        )

    pdf_path = generer_pdf_recueil_justificatifs(ent, pieces)
    if not pdf_path or not os.path.exists(pdf_path):
        return "Impossible de générer le dossier PDF de vos pièces justificatives pour le moment."

    pdf_url = f"{get_media_base_url().rstrip('/')}/static/documents/{os.path.basename(pdf_path)}"
    await send_whatsapp_document(
        clean_p,
        pdf_url,
        os.path.basename(pdf_path),
        caption="",
    )
    return (
        f"Voici le recueil complet de vos *{len(pieces)} pièce(s) justificative(s)* de l'entreprise en PDF, "
        "prêt pour votre comptabilité ou un contrôle."
    )


async def envoyer_piece_justificative_par_id(sender_phone: str, item_id: str) -> str:
    """Renvoie sur WhatsApp la pièce justificative originale correspondant à item_id."""
    clean_p = re.sub(r"\D", "", str(sender_phone or ""))
    _, pieces = _collecter_pieces_justificatives_entreprise(clean_p)
    target = next((it for it in pieces if str(it.get("id")) == str(item_id)), None)
    if not target:
        return "Je n'ai pas retrouvé cette pièce justificative dans vos archives."

    url_f = str(target.get("url_fichier") or "").strip()
    lib = str(target.get("libelle") or "Pièce justificative")
    date_s = str(target.get("date_op") or "-")[:10]
    mnt_v = int(target.get("montant_fcfa") or 0)
    cap = f"{lib} • {date_s}" + (f" • {_fmt_fcfa(mnt_v)} FCFA" if mnt_v > 0 else "")

    if target.get("is_pdf"):
        fname = os.path.basename(url_f.split("?")[0]) or f"Justificatif_{item_id}.pdf"
        await send_whatsapp_document(clean_p, url_f, fname, caption=cap)
    else:
        await send_whatsapp_image(clean_p, url_f, caption=cap)
    return ""


async def generer_et_envoyer_infographie_pme(sender_phone: str) -> bool:
    """
    Génère l'infographie HD 1080x1080, l'archive de façon permanente (Supabase Storage + historique)
    pour le carrousel, et l'expédie directement par WhatsApp.
    """
    import shutil
    from chat_grow.database import get_entreprise_by_phone_resilient, get_transactions_resilient
    from chat_grow.main import get_onboarding_state, get_supabase, get_tresorerie_stats_detail

    clean_p = re.sub(r"\D", "", str(sender_phone))
    ent = get_entreprise_by_phone_resilient(clean_p) or {}
    st = get_onboarding_state(clean_p) or {}

    nom_ent = ent.get("nom_entreprise") or ent.get("nom") or st.get("nom_entreprise") or st.get("nom_commercial") or "Votre Entreprise"
    cab_nom = ent.get("cabinet_nom") or st.get("cabinet_nom") or None

    pme_data = {
        "nom_entreprise": nom_ent,
        "telephone": clean_p,
        "cabinet_nom": cab_nom
    }

    ent_id = ent.get("id") or clean_p
    txs = get_transactions_resilient(ent_id) or get_transactions_resilient(clean_p) or []

    # Calcul exact des vraies Recettes (7xx), Charges (6xx), Investissements (2xx), Trésorerie & Carnets (411/401)
    sp = get_supabase()
    creances_clients = 0
    dettes_fournisseurs = 0
    charges_6xx = 0
    investissements_2xx = 0
    if sp and ent.get("id"):
        td = get_tresorerie_stats_detail(sp, ent["id"])
        total_ca = td.get("recettes", 0)
        total_dep = td.get("depenses", 0)
        charges_6xx = td.get("charges_exploitation", 0)
        investissements_2xx = td.get("investissements", 0)
        treso = td.get("total_tresorerie", 0)
        try:
            d_rows = sp.table("dettes_creances").select("montant_restant_fcfa, type, statut").eq("entreprise_id", ent["id"]).neq("statut", "SOLDE").execute().data or []
            creances_clients = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in d_rows if d.get("type") == "CREANCE_CLIENT")
            dettes_fournisseurs = sum(int(round(float(d.get("montant_restant_fcfa") or 0))) for d in d_rows if d.get("type") == "DETTE_FOURNISSEUR")
        except Exception:
            pass
    else:
        total_ca = sum(int(t.get("montant_fcfa") or 0) for t in txs if str(t.get("type_flux") or "").upper() == "ENTREE" and not str(t.get("compte_syscohada") or "").startswith(("521", "571", "585")))
        total_dep = sum(int(t.get("montant_fcfa") or 0) for t in txs if str(t.get("type_flux") or "").upper() == "SORTIE" and not str(t.get("compte_syscohada") or "").startswith(("104", "108", "585")))
        charges_6xx = sum(int(t.get("montant_fcfa") or 0) for t in txs if str(t.get("type_flux") or "").upper() == "SORTIE" and not str(t.get("compte_syscohada") or "").startswith(("104", "108", "585", "2")))
        investissements_2xx = sum(int(t.get("montant_fcfa") or 0) for t in txs if str(t.get("type_flux") or "").upper() == "SORTIE" and str(t.get("compte_syscohada") or "").startswith("2"))
        treso = total_ca - total_dep

    stats = {
        "ca": f"{_fmt_fcfa(total_ca)} FCFA",
        "depenses": f"{_fmt_fcfa(total_dep)} FCFA",
        "charges_exploitation": charges_6xx,
        "investissements": investissements_2xx,
        "creances_clients": creances_clients,
        "dettes_fournisseurs": dettes_fournisseurs,
        "treso": f"{_fmt_fcfa(treso)} FCFA",
        "nb_operations": len(txs)
    }

    img_local_path = generer_infographie_hebdo(pme_data, stats, txs=txs)
    now_dt = datetime.now()
    ts_id = now_dt.strftime("%Y%m%d_%H%M%S")
    unique_filename = f"hd_{clean_p}_{ts_id}.png"
    archive_local_path = os.path.join(os.path.dirname(img_local_path), unique_filename)
    try:
        if os.path.exists(img_local_path):
            shutil.copy2(img_local_path, archive_local_path)
    except Exception:
        archive_local_path = img_local_path

    base_url = get_media_base_url()
    public_img_url = f"{base_url}/static/images/{os.path.basename(archive_local_path)}"

    # Archivage permanent dans le stockage privé `pieces-privees` (tableaux_hd)
    if os.path.exists(archive_local_path):
        try:
            from chat_grow.main import _archive_media_private_url
            with open(archive_local_path, "rb") as f_img:
                img_bytes = f_img.read()
            priv_hd_url = _archive_media_private_url(
                raw_bytes=img_bytes,
                filename=unique_filename,
                mime_type="image/png",
                categorie="tableaux_hd",
                entreprise_id=str(ent_id or ""),
                telephone_whatsapp=clean_p,
                type_piece="TABLEAU_HD",
                type_preuve="PHOTO_TABLEAU",
            )
            if priv_hd_url:
                public_img_url = priv_hd_url
        except Exception as e_up_hd:
            print(f"Info upload prive tableau HD : {e_up_hd}")

    # Enregistrer l'entrée dans l'historique persistant des Tableaux HD
    _save_tableau_hd_archive_entry(clean_p, ent, {
        "id": f"hd_{ts_id}",
        "date_fr": now_dt.strftime("%d/%m/%Y"),
        "heure": now_dt.strftime("%H:%M"),
        "created_at": now_dt.isoformat(),
        "image_url": public_img_url,
        "ca": stats["ca"],
        "depenses": stats["depenses"],
        "treso": stats["treso"],
        "nb_operations": len(txs),
    })

    # Dépôt dans Courrier GROWTH (canal interne officiel et authentifié)
    if ent_id and os.path.exists(archive_local_path):
        try:
            from chat_grow.main import _deposer_document_courrier_pme
            with open(archive_local_path, "rb") as _f_hd_c:
                _hd_bytes_c = _f_hd_c.read()
            _deposer_document_courrier_pme(
                entreprise_id=str(ent_id),
                phone=clean_p,
                titre=f"Tableau de Bord HD — {now_dt.strftime('%d/%m/%Y %H:%M')}",
                message=(
                    f"CA : {stats.get('ca', '0 FCFA')} | "
                    f"Dépenses : {stats.get('depenses', '0 FCFA')} | "
                    f"Trésorerie : {stats.get('treso', '0 FCFA')}"
                ),
                raw_bytes=_hd_bytes_c,
                filename=unique_filename,
                mime_type="image/png",
                dossier_nom="Tableaux de Bord HD",
                periode=now_dt.strftime("%Y-%m"),
                notifier=True,
            )
        except Exception as _e_hd_cour:
            print(f"Info depot Courrier tableau HD : {_e_hd_cour}")

    # Envoi pur de l'image haute définition sans aucun commentaire parasite (consigne stricte utilisateur)
    target_img = archive_local_path if os.path.exists(archive_local_path) else public_img_url
    return await send_whatsapp_image(clean_p, target_img, caption="")


def build_qualification_depense_list(montant: float, tiers_nom: str = "Tiers", ref_externe: str = "") -> tuple:
    """Construit la liste interactive de qualification d'une dépense/décaissement (10 options SYSCOHADA)."""
    header_text = "NATURE DE LA DÉPENSE"
    body_text = (
        f"🔔 Paiement de *{_fmt_fcfa(montant)} FCFA* envoyé à *{tiers_nom}*.\n\n"
        "Quelle est la nature comptable de cette dépense ? (Cliquez ci-dessous pour choisir ou écrivez directement votre description) :"
    )
    button_label = "Choisir la nature"
    footer_text = f"Réf: {ref_externe} • Growth SYSCOHADA"

    sections = [
        {
            "title": "ACTIVITÉ & EXPLOITATION",
            "rows": [
                {
                    "id": f"qualif_601_{ref_externe}",
                    "title": "Achat marchandises / Stock",
                    "description": "Paiement fournisseur (Compte 601)"
                },
                {
                    "id": f"qualif_104_{ref_externe}",
                    "title": "Popote / Dépense perso",
                    "description": "Maison, famille, retrait privé (Compte 104)"
                },
                {
                    "id": f"qualif_61_{ref_externe}",
                    "title": "Transport & Carburant",
                    "description": "Livraison, taxi, carburant (Compte 61)"
                },
                {
                    "id": f"qualif_622_{ref_externe}",
                    "title": "Loyer du local",
                    "description": "Bail boutique ou atelier (Compte 622)"
                },
                {
                    "id": f"qualif_605_{ref_externe}",
                    "title": "Électricité, Eau, Box",
                    "description": "Senelec, Sen'Eau, internet (Compte 605)"
                }
            ]
        },
        {
            "title": "AUTRES CHARGES COURANTES",
            "rows": [
                {
                    "id": f"qualif_66_{ref_externe}",
                    "title": "Salaires & Journaliers",
                    "description": "Rémunération du personnel (Compte 66)"
                },
                {
                    "id": f"qualif_401_{ref_externe}",
                    "title": "Remboursement de dette",
                    "description": "Paiement dette fournisseur (Compte 401)"
                },
                {
                    "id": f"qualif_624_{ref_externe}",
                    "title": "Entretien & Réparations",
                    "description": "Dépannage matériel / local (Compte 624)"
                },
                {
                    "id": f"qualif_64_{ref_externe}",
                    "title": "Taxes & Impôts",
                    "description": "DGID, patente, taxes mairie (Compte 64)"
                },
                {
                    "id": f"qualif_autre_{ref_externe}",
                    "title": "Autre nature",
                    "description": "Tapez directement votre texte"
                }
            ]
        }
    ]
    return header_text, body_text, button_label, sections, footer_text


def build_qualification_recette_list(montant: float, tiers_nom: str = "Tiers", ref_externe: str = "") -> tuple:
    """Construit la liste interactive de qualification d'un encaissement (exacte liste des 10 natures)."""
    header_text = "NATURE DE L'OPÉRATION"
    body_text = (
        f"🔔 Encaissement de *{_fmt_fcfa(montant)} FCFA* reçu de *{tiers_nom}*.\n\n"
        "Quelle est la nature exacte de cette opération ? (Cliquez ci-dessous pour choisir ou écrivez directement votre description) :"
    )
    button_label = "Choisir la nature"
    footer_text = f"Réf: {ref_externe} • Growth SYSCOHADA"

    sections = [
        {
            "title": "ACTIVITÉ & EXPLOITATION",
            "rows": [
                {
                    "id": f"qualif_701_{ref_externe}",
                    "title": "Vente de marchandises",
                    "description": "Chiffre d'affaires client (Compte 701)"
                },
                {
                    "id": f"qualif_104_{ref_externe}",
                    "title": "Popote / Dépense perso",
                    "description": "Famille, maison, privé (Compte 104)"
                },
                {
                    "id": f"qualif_601_{ref_externe}",
                    "title": "Achat marchandises / Stock",
                    "description": "Fournisseur (Compte 601)"
                },
                {
                    "id": f"qualif_61_{ref_externe}",
                    "title": "Transport & Carburant",
                    "description": "Livraison, taxi, clando (Compte 61)"
                },
                {
                    "id": f"qualif_622_{ref_externe}",
                    "title": "Loyer du local",
                    "description": "Boutique, atelier (Compte 622)"
                }
            ]
        },
        {
            "title": "AUTRES OPÉRATIONS COURANTES",
            "rows": [
                {
                    "id": f"qualif_605_{ref_externe}",
                    "title": "Électricité, Eau, Internet",
                    "description": "Senelec, Sen'Eau (Compte 605)"
                },
                {
                    "id": f"qualif_66_{ref_externe}",
                    "title": "Salaires & Journaliers",
                    "description": "Rémunération personnel (Compte 66)"
                },
                {
                    "id": f"qualif_401_{ref_externe}",
                    "title": "Remboursement de dette",
                    "description": "Paiement de dette (Compte 401 / 411)"
                },
                {
                    "id": f"qualif_624_{ref_externe}",
                    "title": "Entretien & Réparations",
                    "description": "Dépannage matériel (Compte 624)"
                },
                {
                    "id": f"qualif_autre_{ref_externe}",
                    "title": "Autre nature",
                    "description": "Écrire vous-même la description"
                }
            ]
        }
    ]
    return header_text, body_text, button_label, sections, footer_text


def build_clarification_nature_list(
    question_num: int,
    total_questions: int,
    question_text: str,
    type_flux: str = "SORTIE",
    prefix_feedback: str = ""
) -> tuple:
    """
    Construit le Menu Déroulant Interactif complet (10 natures + Autre + Je ne sais plus)
    pour qualifier une opération floue (SORTIE ou ENTREE) dans un langage simple façon voisin boutiquier.
    """
    flux = (type_flux or "SORTIE").upper()
    header_text = f"POINT RAPIDE ({question_num} / {total_questions})"
    intro = f"{prefix_feedback.strip()}\n\n" if prefix_feedback and prefix_feedback.strip() else ""
    body_text = (
        f"{intro}{question_text}\n\n"
        "Choisis dans le menu ci-dessous, ou réponds-moi directement par écrit ou en note vocale :"
    )
    button_label = "Choisir la raison"
    footer_text = "Growth • Réponse simple en 1 clic"

    if flux == "ENTREE":
        sections = [
            {
                "title": "ARGENT REÇU (BOUTIQUE)",
                "rows": [
                    {
                        "id": "clarif_q_701",
                        "title": "Vente client",
                        "description": "Un client t'a payé une vente"
                    },
                    {
                        "id": "clarif_q_411",
                        "title": "Client paie sa dette",
                        "description": "Remboursement d'un crédit client"
                    },
                    {
                        "id": "clarif_q_706",
                        "title": "Service / Commission",
                        "description": "Prestation ou commission reçue"
                    },
                    {
                        "id": "clarif_q_601",
                        "title": "Retour fournisseur",
                        "description": "Un grossiste t'a remboursé"
                    },
                    {
                        "id": "clarif_q_585",
                        "title": "Mon propre transfert",
                        "description": "Transfert entre mes propres comptes"
                    }
                ]
            },
            {
                "title": "AUTRES ENTRÉES",
                "rows": [
                    {
                        "id": "clarif_q_104",
                        "title": "Argent personnel",
                        "description": "Famille, proche, hors boutique"
                    },
                    {
                        "id": "clarif_q_16",
                        "title": "Prêt / Tontine",
                        "description": "Argent prêté ou financement"
                    },
                    {
                        "id": "clarif_q_64",
                        "title": "Aide / Subvention",
                        "description": "Appui ou subvention reçue"
                    },
                    {
                        "id": "clarif_q_autre",
                        "title": "Autre (écrire moi-même)",
                        "description": "Écris ou dicte la raison toi-même"
                    },
                    {
                        "id": "clarif_q_nsp",
                        "title": "Je ne sais plus",
                        "description": "Passer sans bloquer"
                    }
                ]
            }
        ]
    else:
        sections = [
            {
                "title": "DÉPENSES DE LA BOUTIQUE",
                "rows": [
                    {
                        "id": "clarif_q_601",
                        "title": "Achat marchandises",
                        "description": "Stock ou paiement grossiste"
                    },
                    {
                        "id": "clarif_q_61",
                        "title": "Transport & Carburant",
                        "description": "Livraison, taxi, essence"
                    },
                    {
                        "id": "clarif_q_622",
                        "title": "Loyer de la boutique",
                        "description": "Loyer local, atelier ou magasin"
                    },
                    {
                        "id": "clarif_q_605",
                        "title": "Électricité, Eau, Box",
                        "description": "Senelec, Sen'Eau, internet"
                    },
                    {
                        "id": "clarif_q_66",
                        "title": "Salaires & Employés",
                        "description": "Paie vendeur, apprenti, journalier"
                    }
                ]
            },
            {
                "title": "PERSO & AUTRES SORTIES",
                "rows": [
                    {
                        "id": "clarif_q_104",
                        "title": "Dépense personnelle",
                        "description": "Popote, famille, maison, privé"
                    },
                    {
                        "id": "clarif_q_401",
                        "title": "Remboursement dette",
                        "description": "Paiement dette chez un fournisseur"
                    },
                    {
                        "id": "clarif_q_624",
                        "title": "Entretien & Réparation",
                        "description": "Dépannage matériel ou local"
                    },
                    {
                        "id": "clarif_q_autre",
                        "title": "Autre (écrire moi-même)",
                        "description": "Écris ou dicte la raison toi-même"
                    },
                    {
                        "id": "clarif_q_nsp",
                        "title": "Je ne sais plus",
                        "description": "Passer sans bloquer"
                    }
                ]
            }
        ]

    return header_text, body_text, button_label, sections, footer_text
