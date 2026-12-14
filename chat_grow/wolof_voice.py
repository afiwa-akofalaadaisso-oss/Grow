"""
Adaptateur modulaire Wolof (ASR / Normalisation montants / TTS) pour Growth PME.
- Aucun modèle non-commercial en production (conforme licence commerciale).
- Branchement pluggable via variables d'environnement optionnelles :
  * GROWTH_WOLOF_ASR_URL / GROWTH_WOLOF_ASR_KEY (ex: serveur ASR wolof dédié sous licence commerciale)
  * GROWTH_WOLOF_TTS_URL / GROWTH_WOLOF_TTS_KEY (ex: serveur TTS wolof dédié sous licence commerciale)
- Repli automatique sur Gemini multimodal + ElevenLabs sans casser le moteur SYSCOHADA.
"""

import os
import re
import time
from typing import Any, Dict, Optional

import requests

_MODAL_LAST_OK_TS: float = 0.0


def is_modal_wolof_enabled() -> bool:
    """Interrupteur de sécurité coûts GPU Modal (désactivé par défaut : ENABLE_MODAL_WOLOF=false)."""
    return os.getenv("ENABLE_MODAL_WOLOF", "false").strip().lower() in ("1", "true", "oui", "yes")


def modal_est_chaud(max_age_sec: float = 28.0) -> bool:
    """Indique si le conteneur GPU Modal a répondu récemment sans le réveiller."""
    if not is_modal_wolof_enabled():
        return False
    return (time.time() - _MODAL_LAST_OK_TS) < float(max_age_sec)


def marquer_modal_chaud() -> None:
    global _MODAL_LAST_OK_TS
    _MODAL_LAST_OK_TS = time.time()


def prechauffer_modal_wolof_sync() -> bool:
    """Réveille Modal UNIQUEMENT si ENABLE_MODAL_WOLOF=true et qu'un vrai message wolof arrive."""
    if not is_modal_wolof_enabled():
        return False
    url = _get_wolof_tts_url() or _get_wolof_asr_url()
    if not url or not url.startswith("http"):
        return False
    try:
        base = url.rsplit("/", 1)[0]
        resp = _WOLOF_HTTP_SESSION.get(f"{base}/health", timeout=75)
        if resp.ok:
            marquer_modal_chaud()
            return True
    except Exception:
        pass
    return False

_WOLOF_MARKERS = frozenset({
    "dama", "jënd", "jend", "jaay", "xaalis", "xalis", "kassa",
    "bor", "fey", "fay", "naka", "tey", "ñaata", "naata", "niata",
    "waaw", "deedet", "déedéet", "jërëjëf", "jerejef", "sama", "suma", "sunu",
    "dugg", "genn", "génn", "junni", "juni", "téeméer", "temer", "dërëm", "derem",
    "nanga", "mangi", "mangui", "ndax", "ndakh", "amul", "bëgg", "mëna", "ñëw",
    "démb", "rekk", "ceeb", "diwlin", "suukar", "bindal", "dimbali", "liggéey",
})


def est_message_wolof(texte: str) -> bool:
    """Détecte si un texte contient du wolof commercial ou courant (mots entiers uniquement, zéro faux positif FR)."""
    mots = set(re.findall(r"[a-zàâäéèêëîïôöùûüçñŋ]+", str(texte or "").lower()))
    if not mots:
        return False
    return bool(mots.intersection(_WOLOF_MARKERS))


def normaliser_montants_wolof(texte: str) -> str:
    """
    Enrichit les expressions numériques wolof courantes en FCFA pour fiabiliser l'extraction comptable :
    - 'dërëm' / 'derem' : unité x 5 FCFA (ex: '100 dërëm' -> 500 FCFA, '500 dërëm' -> 2 500 FCFA)
    - 'junni' : 1 000 FCFA (ex: '2 junni' / 'ñaari junni' -> 2 000 FCFA)
    """
    s = str(texte or "")
    if not s.strip():
        return s

    # 1) Dizaines de milliers et centaines de milliers en wolof AVANT "fukki junni" (évite ñaar-fukki -> ñaar-10000)
    mots_nb = {
        "benn": 1, "ben": 1,
        "ñaar": 2, "ñaari": 2, "naar": 2, "naari": 2,
        "ñett": 3, "ñetti": 3, "nett": 3, "netti": 3,
        "ñeent": 4, "ñeenti": 4, "ñent": 4, "ñenti": 4, "nent": 4, "nenti": 4,
        "juróom": 5, "juróomi": 5, "juroom": 5, "juroomi": 5,
        "fukk": 10, "fukki": 10,
    }
    _dizaines_junni = [
        (r"\bjur[oó]om[\s-]+(?:ñ|n)ee?nt[\s-]+fukki?\s+junn?i\b", 90000),
        (r"\bjur[oó]om[\s-]+(?:ñ|n)ett[\s-]+fukki?\s+junn?i\b", 80000),
        (r"\bjur[oó]om[\s-]+(?:ñ|n)aar[\s-]+fukki?\s+junn?i\b", 70000),
        (r"\bjur[oó]om[\s-]+benn?[\s-]+fukki?\s+junn?i\b", 60000),
        (r"\bjur[oó]om[\s-]+fukki?\s+junn?i\b", 50000),
        (r"\b(?:ñ|n)ee?nt[\s-]+fukki?\s+junn?i\b", 40000),
        (r"\b(?:(?:ñ|n)ett[\s-]+fukki?|fanweeri?)\s+junn?i\b", 30000),
        (r"\b(?:ñ|n)aar[\s-]+fukki?\s+junn?i\b", 20000),
        (r"\b(?:t[eé]em[eé]eri?|temeri?)\s+junn?i\b", 100000),
    ]
    for pat_dj, val_dj in _dizaines_junni:
        s = re.sub(pat_dj, f"{val_dj} FCFA", s, flags=re.IGNORECASE)

    # 2) Centaines de dërëm en toutes lettres (ex: "juroom teemeeri derem" = 500 x 5 = 2500 FCFA)
    def _rep_teemeer_derem(m: re.Match) -> str:
        mult_w = (m.group(1) or "").strip().lower()
        mult = mots_nb.get(mult_w, 1) if mult_w else 1
        return f"{mult * 100 * 5} FCFA"

    s = re.sub(
        r"\b(?:(benn|ben|ñaari?|naari?|ñetti?|netti?|ñee?nti?|nenti?|jur[oó]omi?)\s+)?(?:t[eé]em[eé]eri?|temeri?)\s+d[eë]r[eë]m\b",
        _rep_teemeer_derem,
        s,
        flags=re.IGNORECASE,
    )

    # 3) Expressions simples : "ñaari junni", "ñetti junni", "juroomi junni", "fukki junni"
    def _rep_mot_junni(m: re.Match) -> str:
        w = m.group(1).lower()
        val = mots_nb.get(w, 0)
        return f"{val * 1000} FCFA" if val > 0 else m.group(0)

    s = re.sub(
        r"\b(benn|ben|ñaari?|naari?|ñetti?|netti?|ñee?nti?|nenti?|jur[oó]omi?|fukki?)\s+junn?i\b",
        _rep_mot_junni,
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\b(\d+)\s+junn?i\b",
        lambda m: f"{int(m.group(1)) * 1000} FCFA",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\b(\d+)\s+d[eë]r[eë]m\b",
        lambda m: f"{int(m.group(1)) * 5} FCFA",
        s,
        flags=re.IGNORECASE,
    )
    # 4) Français courant du marché : "15 mille" -> "15000 FCFA"
    s = re.sub(
        r"\b(\d{1,4})\s+mille\b(?:\s*(?:francs?|fcfa|f\b))?",
        lambda m: f"{int(m.group(1)) * 1000} FCFA",
        s,
        flags=re.IGNORECASE,
    )
    return s


def _get_wolof_asr_url() -> str:
    if not is_modal_wolof_enabled():
        return ""
    return (os.getenv("GROWTH_WOLOF_ASR_URL") or os.getenv("WOLOF_ASR_URL") or "").strip()


def _get_wolof_tts_url() -> str:
    if not is_modal_wolof_enabled():
        return ""
    return (os.getenv("GROWTH_WOLOF_TTS_URL") or os.getenv("WOLOF_TTS_URL") or "").strip()


_WOLOF_HTTP_SESSION = requests.Session()


def transcrire_via_asr_wolof_externe(media_bytes: bytes, mime: str = "audio/webm") -> Optional[str]:
    """Appelle un endpoint ASR Wolof externe si configuré (GROWTH_WOLOF_ASR_URL / WOLOF_ASR_URL)."""
    url = _get_wolof_asr_url()
    if not url or not media_bytes:
        return None
    api_key = (os.getenv("GROWTH_WOLOF_ASR_KEY") or os.getenv("WOLOF_API_KEY") or "").strip()
    headers = {"ngrok-skip-browser-warning": "1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        m_low = (mime or "").lower()
        ext = "wav" if "wav" in m_low else ("ogg" if "ogg" in m_low else ("mp4" if "mp4" in m_low else "webm"))
        resp = _WOLOF_HTTP_SESSION.post(
            url,
            headers=headers,
            files={"audio": (f"voice.{ext}", media_bytes, mime or "audio/webm")},
            timeout=75,
        )
        if resp.ok:
            marquer_modal_chaud()
            data = resp.json()
            txt = str(data.get("text") or data.get("transcription") or "").strip()
            if txt:
                return normaliser_montants_wolof(txt)
    except Exception as e_asr:
        print(f"[WOLOF ASR INFO] {e_asr}")
    return None


def synthetiser_via_tts_wolof_externe(texte: str) -> Optional[bytes]:
    """Appelle un endpoint TTS Wolof externe si configuré (GROWTH_WOLOF_TTS_URL / WOLOF_TTS_URL)."""
    url = _get_wolof_tts_url()
    if not url or not str(texte or "").strip():
        return None
    api_key = (os.getenv("GROWTH_WOLOF_TTS_KEY") or os.getenv("WOLOF_API_KEY") or "").strip()
    headers = {"ngrok-skip-browser-warning": "1"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        resp = _WOLOF_HTTP_SESSION.post(
            url,
            headers=headers,
            json={"text": str(texte)[:180], "language": "wo"},
            timeout=75,
        )
        if resp.ok:
            marquer_modal_chaud()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "application/json" in ctype:
                import base64
                b64 = (resp.json() or {}).get("audio_base64") or ""
                if b64:
                    return base64.b64decode(b64)
            elif resp.content and len(resp.content) > 200:
                return resp.content
    except Exception as e_tts:
        print(f"[WOLOF TTS INFO] {e_tts}")
    return None


def statut_module_wolof() -> Dict[str, Any]:
    """Retourne l'état du module Wolof pluggable dans Growth."""
    return {
        "moteur_compta": "SYSCOHADA déterministe Growth",
        "comprehension_wolof_gemini": True,
        "normalisation_montants_wolof": True,
        "asr_externe_configure": bool(_get_wolof_asr_url()),
        "tts_externe_configure": bool(_get_wolof_tts_url()),
    }
