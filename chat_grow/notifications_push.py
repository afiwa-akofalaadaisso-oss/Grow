"""
Centre de Notifications & Web Push Réel (VAPID RFC 8291 / RFC 8292) — Growth PME.

Centralise toutes les alertes (ruptures de stock, stock faible, dettes/créances/échéances,
Points Flash et encaissements Wave/Orange Money) et délivre des notifications Push natives
jusqu'à l'écran verrouillé du téléphone (Android Chrome, iPhone PWA iOS 16.4+, Desktop).
"""

import base64
import json
import os
import re
import struct
import time
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils as asym_utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

try:
    from zoneinfo import ZoneInfo
    _TZ_DAKAR = ZoneInfo("Africa/Dakar")
except Exception:
    _TZ_DAKAR = None

_VAPID_KEYS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".vapid_keys.json")
_VAPID_CACHE: Optional[Dict[str, str]] = None

KEY_NOTIFS_LOG = "pme_notifications_log"
KEY_NOTIFS_READ_IDS = "pme_notifications_read_ids"
KEY_PUSH_SUBS = "pme_push_subscriptions"
KEY_PUSHED_KEYS = "pme_notifications_pushed_keys"


def _now_dakar() -> datetime:
    if _TZ_DAKAR is not None:
        return datetime.now(_TZ_DAKAR)
    return datetime.utcnow()


def _clean_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) == 9 and digits.startswith(("70", "75", "76", "77", "78", "33")):
        return "221" + digits
    return digits


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    s = str(text or "").strip()
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def _fmt_fcfa(n: Any) -> str:
    try:
        v = int(round(float(n or 0)))
    except Exception:
        v = 0
    return f"{v:,}".replace(",", " ").replace("\xa0", " ")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return s[:48] or "item"


def get_or_create_vapid_keys() -> Dict[str, str]:
    """Charge ou génère une paire de clés ECDSA P-256 persistante pour Web Push VAPID."""
    global _VAPID_CACHE
    if _VAPID_CACHE:
        return _VAPID_CACHE

    env_pub = (os.getenv("GROWTH_VAPID_PUBLIC_KEY") or "").strip()
    env_priv = (os.getenv("GROWTH_VAPID_PRIVATE_KEY") or "").strip()
    env_sub = (os.getenv("GROWTH_VAPID_SUBJECT") or "mailto:notifications@growth-pme.sn").strip()

    if env_pub and env_priv:
        priv_pem = env_priv
        if "BEGIN" not in env_priv:
            # Support raw 32-byte URL-safe base64 private key
            raw_val = int.from_bytes(_b64u_decode(env_priv), "big")
            pk_obj = ec.derive_private_key(raw_val, ec.SECP256R1())
            priv_pem = pk_obj.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode("utf-8")
        _VAPID_CACHE = {
            "public_key": env_pub,
            "private_pem": priv_pem,
            "subject": env_sub,
        }
        return _VAPID_CACHE

    if os.path.exists(_VAPID_KEYS_FILE):
        try:
            with open(_VAPID_KEYS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict) and saved.get("public_key") and saved.get("private_pem"):
                _VAPID_CACHE = {
                    "public_key": saved["public_key"],
                    "private_pem": saved["private_pem"],
                    "subject": saved.get("subject") or env_sub,
                }
                return _VAPID_CACHE
        except Exception as e_load:
            print(f"[VAPID LOAD INFO] {e_load}")

    pk_obj = ec.generate_private_key(ec.SECP256R1())
    pub_raw = pk_obj.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    priv_pem = pk_obj.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    _VAPID_CACHE = {
        "public_key": _b64u_encode(pub_raw),
        "private_pem": priv_pem,
        "subject": env_sub,
    }
    try:
        with open(_VAPID_KEYS_FILE, "w", encoding="utf-8") as f:
            json.dump(_VAPID_CACHE, f, ensure_ascii=False, indent=2)
    except Exception as e_save:
        print(f"[VAPID SAVE INFO] {e_save}")
    return _VAPID_CACHE


def _build_vapid_jwt(endpoint: str, keys: Dict[str, str]) -> str:
    parsed = urlparse(endpoint)
    aud = f"{parsed.scheme}://{parsed.netloc}"
    now_ts = int(time.time())
    header = {"typ": "JWT", "alg": "ES256"}
    claims = {"aud": aud, "exp": now_ts + 43200, "sub": keys["subject"]}
    signing_input = (
        f"{_b64u_encode(json.dumps(header, separators=(',', ':')).encode('utf-8'))}."
        f"{_b64u_encode(json.dumps(claims, separators=(',', ':')).encode('utf-8'))}"
    ).encode("ascii")

    priv = serialization.load_pem_private_key(keys["private_pem"].encode("utf-8"), password=None)
    der_sig = priv.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r, s = asym_utils.decode_dss_signature(der_sig)
    raw_sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input.decode('ascii')}.{_b64u_encode(raw_sig)}"


def _encrypt_web_push_aes128gcm(plaintext: bytes, p256dh_b64: str, auth_b64: str) -> bytes:
    """Chiffrement standard RFC 8291 (aes128gcm) pour Push API navigateur/mobile."""
    client_pub_bytes = _b64u_decode(p256dh_b64)
    auth_secret = _b64u_decode(auth_b64)
    client_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), client_pub_bytes)

    server_priv = ec.generate_private_key(ec.SECP256R1())
    server_pub_bytes = server_priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    shared_secret = server_priv.exchange(ec.ECDH(), client_pub)

    key_info = b"WebPush: info\x00" + client_pub_bytes + server_pub_bytes
    ikm = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=auth_secret,
        info=key_info,
    ).derive(shared_secret)

    salt = os.urandom(16)
    cek = HKDF(
        algorithm=hashes.SHA256(),
        length=16,
        salt=salt,
        info=b"Content-Encoding: aes128gcm\x00",
    ).derive(ikm)
    nonce = HKDF(
        algorithm=hashes.SHA256(),
        length=12,
        salt=salt,
        info=b"Content-Encoding: nonce\x00",
    ).derive(ikm)

    padded = plaintext + b"\x02"
    ciphertext = AESGCM(cek).encrypt(nonce, padded, None)
    header = salt + struct.pack("!I", 4096) + bytes([len(server_pub_bytes)]) + server_pub_bytes
    return header + ciphertext


async def envoyer_web_push_entreprise(
    clean_phone: str,
    payload: Dict[str, Any],
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
) -> Dict[str, int]:
    """Envoie une notification Push réelle à tous les téléphones abonnés de l'entreprise."""
    from chat_grow.database import is_external_outbound_blocked
    if is_external_outbound_blocked():
        return {"sent": 0, "failed": 0, "pruned": 0, "blocked_staging": True}
    clean_p = _clean_phone(clean_phone)
    stats = {"sent": 0, "failed": 0, "pruned": 0}
    if not clean_p:
        return stats

    ob = get_ob_fn(clean_p) or {}
    if ob.get("pme_push_enabled") is False:
        return stats
    subs = ob.get(KEY_PUSH_SUBS) if isinstance(ob.get(KEY_PUSH_SUBS), list) else []
    if not subs:
        return stats

    keys = get_or_create_vapid_keys()
    body_json = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    alive_subs = []
    pruned_any = False

    async with httpx.AsyncClient(timeout=8.0) as client:
        for sub in subs:
            if not isinstance(sub, dict):
                continue
            endpoint = str(sub.get("endpoint") or "").strip()
            k_obj = sub.get("keys") or {}
            p256dh = str(k_obj.get("p256dh") or "").strip()
            auth = str(k_obj.get("auth") or "").strip()
            if not endpoint or not p256dh or not auth:
                continue
            try:
                encrypted = _encrypt_web_push_aes128gcm(body_json, p256dh, auth)
                jwt_tok = _build_vapid_jwt(endpoint, keys)
                headers = {
                    "Authorization": f"vapid t={jwt_tok}, k={keys['public_key']}",
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": "86400",
                    "Urgency": "high",
                }
                resp = await client.post(endpoint, content=encrypted, headers=headers)
                if 200 <= resp.status_code < 300:
                    stats["sent"] += 1
                    alive_subs.append(sub)
                elif resp.status_code in (404, 410):
                    stats["pruned"] += 1
                    pruned_any = True
                else:
                    stats["failed"] += 1
                    alive_subs.append(sub)
                    print(f"[WEB PUSH HTTP {resp.status_code}] {endpoint[:48]} -> {resp.text[:120]}")
            except Exception as e_wp:
                stats["failed"] += 1
                alive_subs.append(sub)
                print(f"[WEB PUSH ERR] {e_wp}")

    if pruned_any:
        try:
            update_ob_fn(clean_p, KEY_PUSH_SUBS, alive_subs)
        except Exception:
            pass
    return stats


def enregistrer_abonnement_push(
    clean_phone: str,
    subscription: Dict[str, Any],
    user_agent: str,
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
) -> int:
    clean_p = _clean_phone(clean_phone)
    endpoint = str((subscription or {}).get("endpoint") or "").strip()
    k_obj = (subscription or {}).get("keys") or {}
    if not clean_p or not endpoint or not k_obj.get("p256dh") or not k_obj.get("auth"):
        return 0
    ob = get_ob_fn(clean_p) or {}
    subs = [s for s in (ob.get(KEY_PUSH_SUBS) or []) if isinstance(s, dict) and s.get("endpoint") != endpoint]
    subs.append({
        "endpoint": endpoint,
        "keys": {
            "p256dh": str(k_obj["p256dh"]),
            "auth": str(k_obj["auth"]),
        },
        "ua": str(user_agent or "")[:160],
        "updated_at": _now_dakar().isoformat(timespec="seconds"),
    })
    if len(subs) > 12:
        subs = subs[-12:]
    update_ob_fn(clean_p, KEY_PUSH_SUBS, subs)
    # Détacher ce même endpoint de tout autre ancien compte sur cet appareil (évite les push d'anciens comptes)
    try:
        states_path = os.path.join(os.path.dirname(__file__), "onboarding_states.json")
        if os.path.exists(states_path):
            with open(states_path, "r", encoding="utf-8") as f_st:
                all_st = json.load(f_st)
            for other_ph, other_ob in (all_st or {}).items():
                if _clean_phone(other_ph) == clean_p or not isinstance(other_ob, dict):
                    continue
                other_subs = other_ob.get(KEY_PUSH_SUBS)
                if isinstance(other_subs, list) and any(isinstance(s, dict) and s.get("endpoint") == endpoint for s in other_subs):
                    filtered = [s for s in other_subs if not (isinstance(s, dict) and s.get("endpoint") == endpoint)]
                    update_ob_fn(other_ph, KEY_PUSH_SUBS, filtered)
    except Exception:
        pass
    # Détacher ce même endpoint de tout autre ancien compte sur cet appareil (évite les push d'anciens comptes)
    try:
        states_path = os.path.join(os.path.dirname(__file__), "onboarding_states.json")
        if os.path.exists(states_path):
            with open(states_path, "r", encoding="utf-8") as f_st:
                all_st = json.load(f_st)
            for other_ph, other_ob in (all_st or {}).items():
                if _clean_phone(other_ph) == clean_p or not isinstance(other_ob, dict):
                    continue
                other_subs = other_ob.get(KEY_PUSH_SUBS)
                if isinstance(other_subs, list) and any(isinstance(s, dict) and s.get("endpoint") == endpoint for s in other_subs):
                    filtered = [s for s in other_subs if not (isinstance(s, dict) and s.get("endpoint") == endpoint)]
                    update_ob_fn(other_ph, KEY_PUSH_SUBS, filtered)
    except Exception:
        pass
    return len(subs)


def supprimer_abonnement_push(
    clean_phone: str,
    endpoint: str,
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
) -> int:
    clean_p = _clean_phone(clean_phone)
    if not clean_p:
        return 0
    ob = get_ob_fn(clean_p) or {}
    subs = [s for s in (ob.get(KEY_PUSH_SUBS) or []) if isinstance(s, dict) and s.get("endpoint") != endpoint]
    update_ob_fn(clean_p, KEY_PUSH_SUBS, subs)
    return len(subs)


def enregistrer_notification_locale(
    clean_phone: str,
    notif: Dict[str, Any],
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
    dedup_key: str = "",
    dedup_seconds: int = 900,
) -> Optional[Dict[str, Any]]:
    """Enregistre une notification Growth persistante dans le dossier PME."""
    clean_p = _clean_phone(clean_phone)
    if not clean_p:
        return None
    ob = get_ob_fn(clean_p) or {}
    logs = [x for x in (ob.get(KEY_NOTIFS_LOG) or []) if isinstance(x, dict)]
    now_dt = _now_dakar()
    now_iso = now_dt.isoformat(timespec="seconds")
    now_ts = time.time()

    read_ids = set(str(x) for x in (ob.get(KEY_NOTIFS_READ_IDS) or []) if x)
    new_cat = str(notif.get("category") or "ALERTES").upper()
    new_title = str(notif.get("title") or "Notification Growth").strip()
    new_slug = f"{new_cat}:{_slug(new_title)}"

    if dedup_key:
        for old in logs[:25]:
            if old.get("dedup_key") == dedup_key:
                old_ts = float(old.get("ts") or 0)
                if (now_ts - old_ts) < dedup_seconds or str(old.get("id") or "") in read_ids:
                    return None

    # Si une notification identique (même catégorie + titre) a déjà été vue/lue, ne pas la renvoyer
    for old in logs:
        old_slug = f"{str(old.get('category') or 'ALERTES').upper()}:{_slug(str(old.get('title') or ''))}"
        if old_slug == new_slug and str(old.get("id") or "") in read_ids:
            return None

    # Remplacer toute ancienne occurrence identique au lieu d'empiler des doublons
    logs = [
        old for old in logs
        if f"{str(old.get('category') or 'ALERTES').upper()}:{_slug(str(old.get('title') or ''))}" != new_slug
        and (not dedup_key or old.get("dedup_key") != dedup_key)
    ]

    item = {
        "id": str(notif.get("id") or f"ntf_{uuid.uuid4().hex[:10]}"),
        "category": new_cat,
        "severity": str(notif.get("severity") or "INFO").upper(),
        "title": new_title,
        "body": str(notif.get("body") or "").strip(),
        "created_at": str(notif.get("created_at") or now_iso),
        "ts": now_ts,
        "dedup_key": dedup_key or "",
        "action": notif.get("action") if isinstance(notif.get("action"), dict) else None,
        "meta": notif.get("meta") if isinstance(notif.get("meta"), dict) else None,
    }
    logs.insert(0, item)
    logs = logs[:60]
    update_ob_fn(clean_p, KEY_NOTIFS_LOG, logs)
    return item


def construire_url_action_notification(clean_phone: str, action: Optional[Dict[str, Any]]) -> str:
    """Construit l'URL exacte de destination dans l'application pour une notification."""
    from urllib.parse import urlencode
    clean_p = _clean_phone(clean_phone)
    act = action if isinstance(action, dict) else {}
    view = str(act.get("view") or "notifications").strip().lower()
    params: Dict[str, str] = {}
    if clean_p:
        params["phone"] = clean_p
    params["view"] = view
    if view == "stock" and act.get("produit"):
        params["produit"] = str(act["produit"])
    elif view == "carnets":
        if act.get("tab"):
            params["tab"] = str(act["tab"])
        if act.get("focus_id"):
            params["id"] = str(act["focus_id"])
    elif view == "journal":
        if act.get("preset"):
            params["preset"] = str(act["preset"])
        if act.get("search"):
            params["search"] = str(act["search"])
    elif view == "etats" and act.get("focus"):
        params["focus"] = str(act["focus"])
    return f"/dashboard?{urlencode(params)}"


async def enregistrer_et_pousser_notification(
    clean_phone: str,
    notif: Dict[str, Any],
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
    dedup_key: str = "",
    dedup_seconds: int = 900,
) -> Optional[Dict[str, Any]]:
    clean_p = _clean_phone(clean_phone)
    saved = enregistrer_notification_locale(
        clean_phone=clean_p,
        notif=notif,
        get_ob_fn=get_ob_fn,
        update_ob_fn=update_ob_fn,
        dedup_key=dedup_key,
        dedup_seconds=dedup_seconds,
    )
    if not saved:
        return None

    act = saved.get("action") if isinstance(saved.get("action"), dict) else None
    push_payload = {
        "title": saved["title"],
        "body": saved["body"][:200],
        "icon": "/static/grow_icon_squircle_hd.png?v=12",
        "badge": "/static/grow_icon_squircle.png?v=12",
        "tag": f"growth-{saved['category'].lower()}-{saved['id']}",
        "notif_id": saved["id"],
        "category": saved["category"],
        "action": act,
        "url": construire_url_action_notification(clean_p, act),
    }
    try:
        await envoyer_web_push_entreprise(clean_p, push_payload, get_ob_fn, update_ob_fn)
    except Exception as e_push:
        print(f"[PUSH DISPATCH INFO] {e_push}")
    return saved


def marquer_notifications_lues(
    clean_phone: str,
    ids: List[str],
    mark_all: bool,
    all_current_ids: List[str],
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
) -> List[str]:
    clean_p = _clean_phone(clean_phone)
    if not clean_p:
        return []
    ob = get_ob_fn(clean_p) or {}
    cur = [str(x) for x in (ob.get(KEY_NOTIFS_READ_IDS) or []) if x]
    cur_set = set(cur)
    targets = all_current_ids if mark_all else ids
    for tid in targets:
        if tid:
            cur_set.add(str(tid))
    merged = list(cur_set)[-200:]
    update_ob_fn(clean_p, KEY_NOTIFS_READ_IDS, merged)
    return merged


def collecter_notifications_pme(
    sp: Any,
    clean_phone: str,
    ent: Optional[Dict[str, Any]],
    ob_state: Optional[Dict[str, Any]],
    stock_articles: Optional[List[Dict[str, Any]]] = None,
    txs_rows: Optional[List[Dict[str, Any]]] = None,
    dettes_rows: Optional[List[Dict[str, Any]]] = None,
    treso_detail: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Agrège toutes les notifications de la PME sans encombrer les onglets Stock / Carnets :
    - STOCK : ruptures (<= 0) et stock faible (<= seuil_alerte)
    - DETTES : échéances dépassées, Jour J, proches (<= 3 j) et créances/dettes ouvertes
    - FLASH : Points Flash 3h / Soir / Matinal (+ Point Flash Live du jour si activité sans cron encore passé)
    - PAIEMENT / ALERTES : encaissements Wave/OM & alertes conservées dans pme_notifications_log
    """
    clean_p = _clean_phone(clean_phone)
    ob = ob_state if isinstance(ob_state, dict) else {}
    ent_id = (ent or {}).get("id")
    now_dt = _now_dakar()
    today_dt = now_dt.date()
    today_iso = today_dt.strftime("%Y-%m-%d")

    items: List[Dict[str, Any]] = []
    seen_ids = set()

    # 1. ALERTES STOCK (RUPTURES & STOCK FAIBLE)
    articles = stock_articles if isinstance(stock_articles, list) else []
    for art in articles:
        if not isinstance(art, dict):
            continue
        nom = str(art.get("produit") or "").strip()
        if not nom or art.get("actif") is False:
            continue
        try:
            qty = float(art.get("quantite") or 0)
        except Exception:
            qty = 0.0
        try:
            seuil = float(art.get("seuil_alerte") if art.get("seuil_alerte") is not None else 3)
        except Exception:
            seuil = 3.0
        unite = str(art.get("unite") or "u").strip()
        qty_str = str(int(qty)) if qty.is_integer() else f"{qty:.2f}".rstrip("0").rstrip(".")

        if qty <= 0:
            nid = f"live_stk_rup_{_slug(nom)}"
            seen_ids.add(nid)
            items.append({
                "id": nid,
                "category": "STOCK",
                "severity": "CRITICAL",
                "title": f"Rupture de stock : {nom}",
                "body": f"Quantité à {qty_str} {unite}. Réapprovisionnement urgent conseillé.",
                "created_at": str(art.get("updated_at") or now_dt.isoformat(timespec="seconds")),
                "ts": now_dt.timestamp() - 10,
                "live": True,
                "action": {"view": "stock", "label": "Voir Stock", "produit": nom},
            })
        elif qty <= seuil:
            nid = f"live_stk_low_{_slug(nom)}"
            seen_ids.add(nid)
            seuil_s = str(int(seuil)) if seuil.is_integer() else str(seuil)
            items.append({
                "id": nid,
                "category": "STOCK",
                "severity": "WARNING",
                "title": f"Stock faible : {nom}",
                "body": f"Il reste {qty_str} {unite} (seuil d'alerte : {seuil_s} {unite}).",
                "created_at": str(art.get("updated_at") or now_dt.isoformat(timespec="seconds")),
                "ts": now_dt.timestamp() - 20,
                "live": True,
                "action": {"view": "stock", "label": "Voir Stock", "produit": nom},
            })

    # 2. ALERTES DETTES, CRÉANCES & ÉCHÉANCES
    if dettes_rows is None and sp and ent_id:
        try:
            dettes_rows = (
                sp.table("dettes_creances")
                .select("id, type, tiers_nom, montant_initial_fcfa, montant_restant_fcfa, date_echeance, statut, notes, created_at")
                .eq("entreprise_id", ent_id)
                .order("created_at", desc=True)
                .execute()
                .data
                or []
            )
        except Exception:
            dettes_rows = []

    for row in (dettes_rows or []):
        if not isinstance(row, dict):
            continue
        statut = str(row.get("statut") or "").upper()
        if statut in ("SOLDE", "ANNULE", "IRRECOUVRABLE"):
            continue
        try:
            restant = int(round(float(row.get("montant_restant_fcfa") or 0)))
        except Exception:
            restant = 0
        if restant <= 0:
            continue

        did = str(row.get("id") or "")
        tiers = str(row.get("tiers_nom") or "Tiers").strip()
        typ = str(row.get("type") or "CREANCE_CLIENT").upper()
        is_dette = typ == "DETTE_FOURNISSEUR"
        kind_lbl = "Dette fournisseur" if is_dette else "Créance client"
        carnet_tab = "fournisseurs" if is_dette else "clients"
        ech_str = str(row.get("date_echeance") or "").strip()[:10]
        created_iso = str(row.get("created_at") or today_iso)

        if len(ech_str) == 10:
            try:
                ech_dt = date.fromisoformat(ech_str)
                diff_days = (ech_dt - today_dt).days
                ech_fr = f"{ech_str[8:10]}/{ech_str[5:7]}/{ech_str[0:4]}"
                if diff_days < 0:
                    retard_j = abs(diff_days)
                    nid = f"live_det_over_{did}"
                    seen_ids.add(nid)
                    items.append({
                        "id": nid,
                        "category": "DETTES",
                        "severity": "CRITICAL",
                        "title": f"Échéance dépassée ({retard_j} j) • {tiers}",
                        "body": f"{kind_lbl} de {_fmt_fcfa(restant)} FCFA échue le {ech_fr}.",
                        "created_at": created_iso,
                        "ts": now_dt.timestamp() - 5,
                        "live": True,
                        "action": {"view": "carnets", "tab": carnet_tab, "focus_id": did, "label": "Ouvrir Carnets"},
                    })
                elif diff_days == 0:
                    nid = f"live_det_today_{did}_{today_iso}"
                    seen_ids.add(nid)
                    items.append({
                        "id": nid,
                        "category": "DETTES",
                        "severity": "CRITICAL",
                        "title": f"Échéance aujourd'hui • {tiers}",
                        "body": f"{kind_lbl} de {_fmt_fcfa(restant)} FCFA à régler aujourd'hui ({ech_fr}).",
                        "created_at": created_iso,
                        "ts": now_dt.timestamp() - 8,
                        "live": True,
                        "action": {"view": "carnets", "tab": carnet_tab, "focus_id": did, "label": "Ouvrir Carnets"},
                    })
                elif diff_days <= 3:
                    nid = f"live_det_soon_{did}"
                    seen_ids.add(nid)
                    items.append({
                        "id": nid,
                        "category": "DETTES",
                        "severity": "WARNING",
                        "title": f"Échéance dans {diff_days} j • {tiers}",
                        "body": f"{kind_lbl} de {_fmt_fcfa(restant)} FCFA prévue le {ech_fr}.",
                        "created_at": created_iso,
                        "ts": now_dt.timestamp() - 30,
                        "live": True,
                        "action": {"view": "carnets", "tab": carnet_tab, "focus_id": did, "label": "Ouvrir Carnets"},
                    })
                else:
                    # Créance/Dette planifiée > 3j : suivie mais visible dans filtre Dettes/Échéances si souhaité
                    nid = f"live_det_open_{did}"
                    seen_ids.add(nid)
                    items.append({
                        "id": nid,
                        "category": "DETTES",
                        "severity": "INFO",
                        "title": f"{kind_lbl} suivie • {tiers}",
                        "body": f"Reste à régler : {_fmt_fcfa(restant)} FCFA (échéance le {ech_fr}).",
                        "created_at": created_iso,
                        "ts": now_dt.timestamp() - 120,
                        "live": True,
                        "action": {"view": "carnets", "tab": carnet_tab, "focus_id": did, "label": "Ouvrir Carnets"},
                    })
                continue
            except Exception:
                pass

        # Sans date d'échéance précise : alerte de rappel en cours
        nid = f"live_det_nodate_{did}"
        seen_ids.add(nid)
        items.append({
            "id": nid,
            "category": "DETTES",
            "severity": "WARNING",
            "title": f"{kind_lbl} sans échéance • {tiers}",
            "body": f"{_fmt_fcfa(restant)} FCFA en cours. Ajoutez un dernier délai pour recevoir le rappel Jour J.",
            "created_at": created_iso,
            "ts": now_dt.timestamp() - 60,
            "live": True,
            "action": {"view": "carnets", "tab": carnet_tab, "focus_id": did, "label": "Ouvrir Carnets"},
        })

    # 2b. RAPPELS PIÈCES JUSTIFICATIVES MANQUANTES (TOUS LES 8 PILIERS SAUF ENCAISSEMENTS/VENTES 7xx, 631 AUTO ET PATRIMOINE)
    if isinstance(txs_rows, list):
        for tx in txs_rows:
            if not isinstance(tx, dict):
                continue
            tf_tx = str(tx.get("type_flux") or "").upper()
            cpt_tx = str(tx.get("compte_syscohada") or "").strip()
            stat_tx = str(tx.get("statut_validation") or "").upper()
            src_u = str(tx.get("source_paiement") or "").upper()
            justif_tx = str(tx.get("justificatif_url") or tx.get("preuve_url") or "").strip()
            if justif_tx or src_u in ("PATRIMOINE", "INVENTAIRE"):
                continue
            # Exclure uniquement les encaissements / ventes (7xx) et les commissions auto 631
            if cpt_tx.startswith("7") or cpt_tx.startswith("631"):
                continue
            if tf_tx == "ENTREE" and (not cpt_tx or cpt_tx in ("701", "706")):
                continue
            is_immo_tx = cpt_tx.startswith("2")
            needs_rappel = (
                stat_tx == "EN_ATTENTE_PREUVE"
                or tf_tx == "SORTIE"
                or cpt_tx.startswith(("6", "2", "4", "1", "5"))
            )
            if not needs_rappel:
                continue
            tx_id = str(tx.get("id") or "").strip()
            if not tx_id:
                continue
            nid = f"live_justif_dep_{tx_id}"
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
            if is_immo_tx:
                kind_op = "Immobilisation"
            elif cpt_tx.startswith("601") or cpt_tx.startswith("311"):
                kind_op = "Achat / Stock"
            elif cpt_tx.startswith("585"):
                kind_op = "Virement / Retrait"
            elif cpt_tx.startswith("4"):
                kind_op = "Carnet / Tiers"
            elif cpt_tx.startswith("104"):
                kind_op = "Prélèvement"
            else:
                kind_op = "Dépense"
            lib_tx = str(tx.get("libelle") or kind_op).strip()
            try:
                mnt_tx = int(round(float(tx.get("montant_fcfa") or 0)))
            except Exception:
                mnt_tx = 0
            src_tx = str(tx.get("source_paiement") or "Espèces").replace("_", " ").strip()
            dt_raw = str(tx.get("date_operation") or tx.get("created_at") or today_iso)[:10]
            dt_fr = f"{dt_raw[8:10]}/{dt_raw[5:7]}/{dt_raw[0:4]}" if len(dt_raw) == 10 else dt_raw
            items.append({
                "id": nid,
                "category": "RAPPEL",
                "severity": "WARNING",
                "title": f"Justificatif manquant • {lib_tx}",
                "body": (
                    f"{kind_op} ({cpt_tx or 'SMT'}) de {_fmt_fcfa(mnt_tx)} FCFA ({src_tx}) du {dt_fr} sans pièce justificative.\n"
                    "Ajoutez la photo du reçu, ticket ou facture (obligatoire pour votre comptabilité — aucun reçu n'est généré par Growth)."
                ),
                "created_at": str(tx.get("created_at") or now_dt.isoformat(timespec="seconds")),
                "ts": now_dt.timestamp() - 15,
                "live": True,
                "action": {
                    "type": "UPLOAD_JUSTIFICATIF_DEPENSE",
                    "tx_id": tx_id,
                    "libelle": lib_tx,
                    "montant_fcfa": mnt_tx,
                    "source": src_tx,
                    "date": dt_fr,
                    "compte": cpt_tx,
                    "view": "journal",
                    "label": "Ajouter justificatif",
                },
            })

    # 3. NOTIFICATIONS STORED (POINTS FLASH, ENCAISSEMENTS WAVE/OM, RELANCES)
    logs = ob.get(KEY_NOTIFS_LOG) if isinstance(ob.get(KEY_NOTIFS_LOG), list) else []
    has_flash_today = False
    for lg in logs:
        if not isinstance(lg, dict):
            continue
        lid = str(lg.get("id") or "")
        if not lid or lid in seen_ids:
            continue
        if "(Simulation)" in str(lg.get("title") or "") and not lg.get("is_test"):
            continue
        cat = str(lg.get("category") or "ALERTES").upper()
        c_at = str(lg.get("created_at") or "")
        if cat in ("FLASH", "POINT_FLASH") and c_at.startswith(today_iso):
            has_flash_today = True
        norm_cat = "FLASH" if cat in ("FLASH", "POINT_FLASH") else (
            "DETTES" if cat in ("DETTE_CREANCE", "ECHEANCE", "DETTES") else (
                "RAPPEL" if cat in ("RAPPEL", "RAPPELS", "JUSTIFICATIF") else (
                    "STOCK" if cat == "STOCK" else (
                        "ACTUALISATION" if cat == "ACTUALISATION" else "PAIEMENT"
                    )
                )
            )
        )
        # Stock & Dettes sont gérés en direct par les sections 1 et 2 : ne pas réafficher d'anciens logs résolus ou doublons
        if norm_cat == "STOCK" and stock_articles is not None:
            continue
        if norm_cat == "DETTES" and dettes_rows is not None:
            continue
        seen_ids.add(lid)
        items.append({
            "id": lid,
            "category": norm_cat,
            "severity": str(lg.get("severity") or "INFO").upper(),
            "title": str(lg.get("title") or "Notification Growth"),
            "body": str(lg.get("body") or ""),
            "created_at": c_at or now_dt.isoformat(timespec="seconds"),
            "ts": float(lg.get("ts") or 0),
            "live": False,
            "action": lg.get("action"),
        })

    # 4. POINT FLASH LIVE DU JOUR (si activité aujourd'hui et aucun Point Flash horaire encore archivé aujourd'hui)
    if not has_flash_today and isinstance(txs_rows, list):
        txs_jour = [
            t for t in txs_rows
            if isinstance(t, dict) and str(t.get("date_operation") or t.get("created_at") or "").startswith(today_iso)
        ]
        if txs_jour:
            ventes_j = 0
            dep_j = 0
            for t in txs_jour:
                tf = str(t.get("type_flux") or "").upper()
                mnt = int(round(float(t.get("montant_fcfa") or 0)))
                if tf == "ENTREE":
                    ventes_j += mnt
                elif tf == "SORTIE":
                    dep_j += mnt
            tot_treso = int(round(float((treso_detail or {}).get("total_tresorerie") or 0)))
            hm_now = now_dt.strftime("%H:%M")
            flash_id = f"live_flash_{today_iso}"
            if flash_id not in seen_ids:
                seen_ids.add(flash_id)
                items.append({
                    "id": flash_id,
                    "category": "FLASH",
                    "severity": "INFO",
                    "title": f"Point Flash en cours ({hm_now})",
                    "body": (
                        f"{len(txs_jour)} opération(s) aujourd'hui • Entrées : {_fmt_fcfa(ventes_j)} FCFA • "
                        f"Sorties : {_fmt_fcfa(dep_j)} FCFA • Trésorerie totale : {_fmt_fcfa(tot_treso)} FCFA."
                    ),
                    "created_at": now_dt.isoformat(timespec="seconds"),
                    "ts": now_dt.timestamp() - 40,
                    "live": True,
                    "action": {"view": "journal", "preset": "today", "label": "Voir Journal"},
                })

    # 5. ALERTES FRAUDE / SÉCURITÉ SI PRÉSENTES
    fraudes = (ent or {}).get("fraude_alertes") or ob.get("fraude_alertes") or []
    if isinstance(fraudes, list):
        for idx_f, f_it in enumerate(fraudes[:5]):
            msg_f = f_it.get("message") if isinstance(f_it, dict) else str(f_it or "")
            msg_f = str(msg_f or "").strip()
            if not msg_f:
                continue
            fid = f"live_sec_{idx_f}_{_slug(msg_f[:24])}"
            if fid not in seen_ids:
                seen_ids.add(fid)
                items.append({
                    "id": fid,
                    "category": "PAIEMENT",
                    "severity": "CRITICAL",
                    "title": "Alerte Sécurité / Anti-fraude",
                    "body": msg_f,
                    "created_at": now_dt.isoformat(timespec="seconds"),
                    "ts": now_dt.timestamp() - 2,
                    "live": True,
                    "action": {"view": "etats", "label": "Voir États"},
                })

    # 6. RAPPELS JUSTIFICATIFS OBLIGATOIRES MANQUANTS
    if isinstance(txs_rows, list):
        for t in txs_rows:
            if not isinstance(t, dict):
                continue
            st_v = str(t.get("statut_validation") or "").upper()
            if st_v not in ("EN_ATTENTE_PREUVE", "EN_ATTENTE_JUSTIFICATIF"):
                continue
            src_r = str(t.get("source_paiement") or "").upper()
            if src_r in ("PATRIMOINE", "INVENTAIRE"):
                continue
            tid_r = str(t.get("id") or "")
            nid_r = f"live_rappel_justif_{tid_r or len(items)}"
            if nid_r in seen_ids:
                continue
            seen_ids.add(nid_r)
            lib_r = str(t.get("libelle") or "Opération").strip()
            lib_short = (lib_r[:46] + "…") if len(lib_r) > 46 else lib_r
            mnt_r = int(round(float(t.get("montant_fcfa") or 0)))
            dt_r_raw = str(t.get("date_operation") or t.get("created_at") or today_iso)[:10]
            dt_r_fr = f"{dt_r_raw[8:10]}/{dt_r_raw[5:7]}/{dt_r_raw[0:4]}" if len(dt_r_raw) == 10 else dt_r_raw
            items.append({
                "id": nid_r,
                "category": "RAPPEL",
                "severity": "WARNING",
                "title": f"Justificatif obligatoire • {lib_short}",
                "body": f"Opération de {_fmt_fcfa(mnt_r)} FCFA ({src_r.replace('_', ' ') or 'Caisse'}) du {dt_r_fr} en attente de photo ou facture PDF.",
                "created_at": str(t.get("created_at") or t.get("date_operation") or now_dt.isoformat(timespec="seconds")),
                "ts": now_dt.timestamp() - 12,
                "live": True,
                "action": {
                    "type": "UPLOAD_JUSTIFICATIF_DEPENSE",
                    "tx_id": tid_r,
                    "libelle": lib_r,
                    "montant_fcfa": mnt_r,
                    "source": src_r.replace("_", " ") or "Caisse",
                    "date": dt_r_fr,
                    "view": "journal",
                    "label": "Ajouter justificatif",
                },
            })

    # Dédoublonnage strict : une seule notification par (catégorie, sujet)
    dedup_by_subject: Dict[str, Dict[str, Any]] = {}
    for it in items:
        if it.get("category") == "RAPPEL" and str(it.get("id") or "").startswith("live_"):
            subj_key = str(it.get("id"))
        else:
            subj_key = f"{it.get('category', 'PAIEMENT')}:{_slug(str(it.get('title') or ''))}"
        prev = dedup_by_subject.get(subj_key)
        if prev is None or float(it.get("ts") or 0) > float(prev.get("ts") or 0):
            dedup_by_subject[subj_key] = it
    items = list(dedup_by_subject.values())

    # Tri : critiques en premier, puis chronologique décroissant
    sev_rank = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}
    items.sort(key=lambda x: (sev_rank.get(x.get("severity", "INFO"), 2), -float(x.get("ts") or 0)))

    read_ids = set(str(x) for x in (ob.get(KEY_NOTIFS_READ_IDS) or []) if x)
    unread_count = 0
    counts_by_cat = {"ALL": len(items), "STOCK": 0, "DETTES": 0, "RAPPEL": 0, "FLASH": 0, "PAIEMENT": 0, "ACTUALISATION": 0}
    for it in items:
        c = it.get("category", "PAIEMENT")
        if c in counts_by_cat:
            counts_by_cat[c] += 1
        is_read = it["id"] in read_ids
        it["is_read"] = is_read
        if not is_read:
            unread_count += 1

    push_subs = [s for s in (ob.get(KEY_PUSH_SUBS) or []) if isinstance(s, dict) and s.get("endpoint")]
    return {
        "ok": True,
        "unread_count": unread_count,
        "counts_by_cat": counts_by_cat,
        "items": items[:80],
        "push_subscriptions_count": len(push_subs),
    }


async def pousser_nouvelles_alertes_live(
    sp: Any,
    clean_phone: str,
    ent: Dict[str, Any],
    ob_state: Dict[str, Any],
    stock_articles: List[Dict[str, Any]],
    get_ob_fn: Callable[[str], dict],
    update_ob_fn: Callable[[str, str, Any], Any],
) -> int:
    """
    Si l'utilisateur a activé le Push téléphone, pousse automatiquement toute nouvelle alerte critique
    (rupture de stock / échéance Jour J ou retard) non encore poussée aujourd'hui.
    """
    clean_p = _clean_phone(clean_phone)
    subs = [s for s in (ob_state.get(KEY_PUSH_SUBS) or []) if isinstance(s, dict) and s.get("endpoint")]
    if not clean_p or not subs:
        return 0

    today_iso = _now_dakar().strftime("%Y-%m-%d")
    now_ts = time.time()
    pushed_map = ob_state.get(KEY_PUSHED_KEYS) if isinstance(ob_state.get(KEY_PUSHED_KEYS), dict) else {}
    # Conserver les timestamps récents (dernières 48h) pour relancer tant que non cliqué dans l'app
    pushed_recent: Dict[str, Any] = {}
    for k, v in pushed_map.items():
        if isinstance(v, (int, float)) and (now_ts - float(v)) < 172800:
            pushed_recent[k] = float(v)
        elif isinstance(v, str) and v.startswith(today_iso):
            pushed_recent[k] = now_ts - 600.0

    data = collecter_notifications_pme(sp, clean_p, ent, ob_state, stock_articles=stock_articles)
    sent_total = 0
    changed = False

    for it in data.get("items", []):
        if it.get("is_read"):
            continue
        if it.get("severity") not in ("CRITICAL", "WARNING"):
            continue
        if it.get("category") not in ("STOCK", "DETTES", "RAPPEL", "FLASH"):
            continue
        nid = str(it.get("id") or "")
        if not nid:
            continue
        act = it.get("action") if isinstance(it.get("action"), dict) else None
        # Ne jamais envoyer de push automatique GROWTH pour les pièces justificatives manquantes
        # (seul le comptable via Question PME envoie ces notifications push).
        if nid.startswith(("live_justif_dep_", "live_rappel_justif_")) or (act and act.get("type") == "UPLOAD_JUSTIFICATIF_DEPENSE"):
            continue
        if "(Simulation)" in str(it.get("title") or ""):
            continue
        last_ts = pushed_recent.get(nid)
        # Relance des notifications non vues toutes les 3 heures (10800s)
        if isinstance(last_ts, (int, float)) and (now_ts - float(last_ts)) < 10800:
            continue
        payload = {
            "title": it["title"],
            "body": it["body"][:200],
            "icon": "/static/grow_icon_squircle_hd.png?v=12",
            "badge": "/static/grow_icon_squircle.png?v=12",
            "tag": f"growth-{it['category'].lower()}-{nid}",
            "notif_id": nid,
            "category": it["category"],
            "action": act,
            "url": construire_url_action_notification(clean_p, act),
        }
        res_p = await envoyer_web_push_entreprise(clean_p, payload, get_ob_fn, update_ob_fn)
        pushed_recent[nid] = now_ts
        changed = True
        sent_total += res_p.get("sent", 0)
        if sent_total >= 3:
            break

    if changed:
        try:
            update_ob_fn(clean_p, KEY_PUSHED_KEYS, pushed_recent)
        except Exception:
            pass
    return sent_total
