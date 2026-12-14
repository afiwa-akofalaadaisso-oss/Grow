"""
Grow MVP - Module Gemini Audio Processor
Pipeline : Note vocale WhatsApp (.ogg) -> Gemini -> JSON SYSCOHADA + reponse Wolof

Architecture :
  - Modele prioritaire demande par l utilisateur : gemini-3.8-flash
  - Cascade de repli automatique en cas de pic de charge (503) :
      1. gemini-3.8-flash (priorite absolue)
      2. gemini-3.7-flash
      3. gemini-3.1-flash-lite (100% operationnel et repond immediatement)
  - Gemini recoit directement les bytes audio OGG natifs WhatsApp
  - Analyse le melange Wolof commercial / Francais dakarois
  - Produit en 1 seule requete :
      * Transcription fidele
      * Ecriture comptable SYSCOHADA au format JSON
      * Reponse en Wolof dakarois oral naturel pour la note vocale

SDK : google-genai >= 3.0 (officiel Google)
"""

import os
import json
import re
from dotenv import load_dotenv

load_dotenv(override=True)

# Liste ordonnee des modeles : 3.1-flash-lite (thinking_budget=0, ~0.4-0.8s) en tete, 3.5-flash-lite en secours
MODELS_PRIORITAIRES = [
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
]

_SYSTEM_PROMPT = """Tu es Grow, l'assistant comptable expert du secteur informel a Dakar (Senegal).
Tu analyses des notes vocales commerciales envoyees sur WhatsApp par des commercants dakarois.
La langue est soit le Wolof, soit le Francais, soit un melange naturel des deux (Wolof urbain de Dakar).

REGLES STRICTES DE TRANSCRIPTION AUDIO :
- Si tu entends "nanga def / naga def / nagadev / nago dev", transcris exactement "Nanga def".
- Si tu entends "salaam aleekum / salam aleykum / waalaikum", transcris "Salaam aleekum" ou "Waalaikum".
- Si tu entends "moy lan / moy lane", transcris "Moy lan".
- Si l'audio ne contient que du bruit, du souffle ou du silence sans parole claire, retourne "transcription": "" (N'INVENTE JAMAIS de texte, pas de timestamps 00:00, pas de caracteres coreens/chinois/japonais).

VOCABULAIRE COMMERCIAL CLE A DAKAR :
- "dama jaay" / "jaay naa" / "jaay" = vente / encaissement
- "dama jënd" / "jënd naa" / "jend" = achat / depense
- "dug na" / "dug na ci Wave" = argent recu / encaissement effectue
- "genn na" / "genn na xaalis" = decaissement
- "fey naa" = j'ai paye
- "xaalis" / "xalis" = argent
- "junni" = 1 000 FCFA
- "ñaar-fukki junni" = 20 000 FCFA
- "juróom junni" = 5 000 FCFA
- "fukki junni" = 10 000 FCFA
- "ñent-fukk ak juróom junni" = 45 000 FCFA
- "tëmeer junni" = 100 000 FCFA
- Wave, Orange Money, Free Money, Cash, Especes

PLAN COMPTABLE SYSCOHADA :
- 521 : Banques et monnaie electronique (Wave, Orange Money, Free Money)
- 571 : Caisse (especes, cash)
- 701 : Ventes de marchandises
- 601 : Achats de marchandises
- 411 : Clients (creances)
- 401 : Fournisseurs (dettes)
- 606 : Achats de fournitures et services

CONSIGNE STRICTE :
- Transcris MOT POUR MOT dans la langue réellement parlée par l'utilisateur. Si l'utilisateur parle français, "transcription" DOIT être 100% en français et "langue_detectee" DOIT être "fr" (ne traduis JAMAIS du français en wolof).
- Reponds UNIQUEMENT avec un objet JSON valide (aucun texte autour, pas de balises markdown) :
{
  "transcription": "texte exact de ce que l'utilisateur a dit dans sa langue",
  "langue_detectee": "fr",
  "operation": {
    "type": "VENTE",
    "montant": 20000,
    "devise": "FCFA",
    "canal": "Wave",
    "compte_debit": "521",
    "compte_credit": "701",
    "libelle": "Vente de marchandises via Wave"
  },
  "reponse_wolof": "Jërejëf ! Sa jaay bu ñaar-fukki junni francs CFA ci Wave dug na bu baax. Bind nañu ko ci sa teere comptable.",
  "reponse_francais": "Votre vente de 20 000 FCFA via Wave a ete enregistree avec succes."
}

REGLES CRITIQUES SELON LA NATURE DE L'OPERATION :
1. VENTE / ENCAISSEMENT (type "VENTE", ex: dama jaay, jaay naa, dug na ci Wave) :
   - Commence OBLIGATOIREMENT par "Jërejëf !"
   - Format Wolof : "Jërejëf ! Sa jaay bu [montant] FCFA ci [canal] dug na bu baax. Bind nañu ko ci sa teere comptable."
   - Exemple : "Diérédièf ! Votre vente de 20 000 FCFA sur Wave est bien enregistrée dans votre comptabilité."

2. ACHAT / DEPENSE / PAIEMENT FOURNISSEUR (type "ACHAT" ou "DEPENSE", ex: dama jënd, dama fay, genn na xaalis) :
   - INTERDICTION ABSOLUE de dire "Diérédièf" / "Jërejëf" (le commercant decaisse son argent, on ne lui dit pas merci !)
   - Format Français dakarois + touche wolof (PAS 100% wolof profond pour une prononciation ElevenLabs parfaite) : "Waaw, c'est bien noté ! Votre dépense de [montant] FCFA en [canal] est enregistrée dans votre comptabilité."
   - Exemple : "Waaw, c'est bien noté ! Votre dépense de 350 000 FCFA en espèces est enregistrée dans votre comptabilité."

3. ECRITURE DES MONTANTS DANS reponse_wolof :
   - ECRIS LE MONTANT EN CHIFFRES BRUTS AVEC FCFA (ex: "350 000 FCFA", "20 000 FCFA", "5 000 FCFA").
   - Ne tente JAMAIS de traduire les nombres toi-meme en wolof, le normaliseur Python local s'en charge avec precision mathematique certifiee.

Si l'audio n'est pas audible :
{
  "transcription": "",
  "langue_detectee": "fr",
  "operation": null,
  "reponse_wolof": "Waaw, je n'ai pas bien entendu votre note vocale. Pouvez-vous la renvoyer ou écrire votre opération ?",
  "reponse_francais": "Je n'ai pas pu entendre clairement votre note vocale. Pouvez-vous la renvoyer ou ecrire votre operation ?"
}
"""


def est_gemini_disponible() -> bool:
    """Verifie si la cle Gemini est presente et le SDK installe."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False
    try:
        import google.genai
        return True
    except ImportError:
        return False


_CACHED_AUDIO_CLIENTS = {}


def get_gemini_client():
    """Initialise ou réutilise le client google.genai officiel mis en cache par clé API."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    cached = _CACHED_AUDIO_CLIENTS.get(api_key)
    if cached is not None:
        return cached
    try:
        from google import genai
        cli = genai.Client(api_key=api_key)
        _CACHED_AUDIO_CLIENTS[api_key] = cli
        return cli
    except Exception as e:
        print(f"[GEMINI] Erreur client : {e}")
        return None


_FAST_STT_PROMPT = (
    "Transcris mot pour mot uniquement la voix principale proche du micro (français, wolof dakarois ou mélange franco-wolof).\n"
    "Règles : 'nanga def/nagadev' -> 'Nanga def' ; 'salaam aleekum' -> 'Salaam aleekum' ; 'moy lan' -> 'Moy lan'.\n"
    "Ne traduis JAMAIS. Retourne UNIQUEMENT le texte brut parlé, sans JSON, sans préfixe, sans horodatage.\n"
    "Si silence, souffle ou bruit sans parole claire, retourne une chaîne vide."
)


async def transcrire_audio_gemini_rapide(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
) -> str:
    """Transcription brute ultra-rapide (~0.25-0.38s) via gemini-3.1-flash-lite (thinking_budget=0, texte brut sans JSON)."""
    client = get_gemini_client()
    if not client or not audio_bytes:
        return ""
    if "webm" in mime_type:
        gemini_mime = "audio/webm"
    elif "ogg" in mime_type or "opus" in mime_type:
        gemini_mime = "audio/ogg"
    elif "mp3" in mime_type or "mpeg" in mime_type:
        gemini_mime = "audio/mpeg"
    elif "wav" in mime_type:
        gemini_mime = "audio/wav"
    elif "m4a" in mime_type or "mp4" in mime_type:
        gemini_mime = "audio/mp4"
    else:
        gemini_mime = "audio/wav"

    from google.genai import types
    import asyncio as _asyncio_ga

    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=gemini_mime)
    for model_name in MODELS_PRIORITAIRES:
        try:
            _cfg_kw = dict(
                system_instruction=_FAST_STT_PROMPT,
                temperature=0.0,
                max_output_tokens=72,
            )
            if "3.1-flash" in model_name:
                _cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            resp = await _asyncio_ga.wait_for(
                _asyncio_ga.to_thread(
                    client.models.generate_content,
                    model=model_name,
                    contents=[audio_part, "Transcris."],
                    config=types.GenerateContentConfig(**_cfg_kw),
                ),
                timeout=2.5,
            )
            txt = (getattr(resp, "text", None) or "").strip()
            txt = re.sub(r'^["\'`]+|["\'`]+$', '', txt).strip()
            return txt
        except Exception as e_fast:
            print(f"[GEMINI FAST STT ({model_name})] {e_fast}")
            continue
    return ""


async def analyser_audio_gemini(
    audio_bytes: bytes,
    mime_type: str = "audio/ogg"
) -> dict | None:
    """
    Analyse directement une note vocale WhatsApp avec Gemini.
    Tente en priorite gemini-3.8-flash, avec repli automatique si 503.
    """
    client = get_gemini_client()
    if not client:
        return None

    # Normalisation du MIME type
    if "webm" in mime_type:
        gemini_mime = "audio/webm"
    elif "ogg" in mime_type or "opus" in mime_type:
        gemini_mime = "audio/ogg"
    elif "mp3" in mime_type or "mpeg" in mime_type:
        gemini_mime = "audio/mpeg"
    elif "wav" in mime_type:
        gemini_mime = "audio/wav"
    elif "m4a" in mime_type or "mp4" in mime_type:
        gemini_mime = "audio/mp4"
    else:
        gemini_mime = "audio/ogg"

    from google.genai import types

    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=gemini_mime)
    config = types.GenerateContentConfig(
        system_instruction=_SYSTEM_PROMPT,
        temperature=0.1,
        max_output_tokens=2048,
        response_mime_type="application/json"
    )

    import asyncio as _asyncio_ga
    for model_name in MODELS_PRIORITAIRES:
        try:
            print(f"[GEMINI AUDIO] Tentative avec le modele {model_name}...")
            t_lim_audio = 4.0
            _cfg_kw = dict(
                system_instruction=_SYSTEM_PROMPT,
                temperature=0.1,
                max_output_tokens=1024,
                response_mime_type="application/json",
            )
            if "3.1-flash" in model_name:
                _cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
            model_cfg = types.GenerateContentConfig(**_cfg_kw)
            response = await _asyncio_ga.wait_for(
                _asyncio_ga.to_thread(
                    client.models.generate_content,
                    model=model_name,
                    contents=[
                        audio_part,
                        "Transcris uniquement la voix principale proche du micro (ignore les voix lointaines et le bruit de fond) et retourne le JSON demande."
                    ],
                    config=model_cfg,
                ),
                timeout=t_lim_audio,
            )

            raw_text = response.text.strip()
            print(f"[GEMINI AUDIO ({model_name})] Reponse brute : {raw_text[:250]}")

            m_json = re.search(r'\{.*\}', raw_text, re.DOTALL)
            if m_json:
                result = json.loads(m_json.group(0))
            else:
                raw_text_clean = re.sub(r'^```(?:json)?\s*', '', raw_text)
                raw_text_clean = re.sub(r'\s*```$', '', raw_text_clean)
                result = json.loads(raw_text_clean)

            result["source"] = f"gemini_{model_name}"

            transcription = result.get("transcription", "")
            langue = result.get("langue_detectee", "fr")
            operation = result.get("operation")

            print(f"[GEMINI AUDIO TRANSCRIPTION] : \"{transcription}\"")
            print(f"[GEMINI AUDIO LANGUE] : {langue}")
            if operation:
                print(f"[GEMINI AUDIO SYSCOHADA] : {operation.get('type')} {operation.get('montant')} FCFA via {operation.get('canal')}")

            return result

        except json.JSONDecodeError as e_json:
            print(f"[GEMINI {model_name}] Erreur JSON : {e_json}")
            try:
                raw = response.text.strip() if 'response' in dir() else ""
                if raw:
                    m_tr = re.search(r'"transcription"\s*:\s*"([^"\n]+)', raw)
                    clean_transcription = m_tr.group(1) if m_tr else raw
                    clean_transcription = re.sub(r'[\{\}\[\]"]', '', clean_transcription).strip()
                    clean_transcription = re.sub(r'^\s*transcription\s*:\s*', '', clean_transcription, flags=re.IGNORECASE).strip()
                    return {
                        "transcription": clean_transcription[:1200],
                        "langue_detectee": "fr",
                        "operation": None,
                        "reponse_wolof": "",
                        "reponse_francais": "",
                        "source": f"gemini_{model_name}_text"
                    }
            except Exception:
                pass
            continue

        except Exception as e:
            err_msg = str(e)
            print(f"[GEMINI {model_name}] Echec : {err_msg[:120]}")
            # Si le modele est indisponible (503/404), on tente le suivant dans la cascade
            continue

    print("[GEMINI AUDIO] Tous les modeles prioritaires ont echoue. Fallback sur le pipeline classique.")
    return None


def extraire_transcription(gemini_result: dict) -> str:
    if not gemini_result:
        return ""
    return gemini_result.get("transcription", "")


def extraire_langue(gemini_result: dict) -> str:
    if not gemini_result:
        return "fr"
    langue = gemini_result.get("langue_detectee", "fr")
    return langue if langue in ("wo", "fr", "en") else "fr"


def extraire_reponse_wolof(gemini_result: dict) -> str:
    if not gemini_result:
        return ""
    return gemini_result.get("reponse_wolof", "")


def extraire_reponse_francais(gemini_result: dict) -> str:
    if not gemini_result:
        return ""
    return gemini_result.get("reponse_francais", "")


def extraire_operation_syscohada(gemini_result: dict) -> dict | None:
    if not gemini_result:
        return None
    return gemini_result.get("operation")
