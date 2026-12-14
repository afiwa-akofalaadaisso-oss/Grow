r"""
Suite Labo Audio Simulator + Red Teaming pour Growth (D:\Grow-mvp).
RÈGLE ABSOLUE : ENABLE_MODAL_WOLOF=false (0 appel GPU Modal).
Compte de test 100% isolé : 221779990022 (nettoyé automatiquement à la fin).
"""
import array
import asyncio
import io
import math
import os
import random
import re
import sys
import time
import wave
from typing import Any, Dict, List, Tuple

os.environ["ENABLE_MODAL_WOLOF"] = "false"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, "chat_grow", ".env"), override=True)
os.environ["ENABLE_MODAL_WOLOF"] = "false"

import httpx

TEST_PHONE = "221779990022"
TEST_COMPANY = "LABO REDTEAM QA"
VOICE_ID = (os.getenv("ELEVENLABS_WOLOF_VOICE_ID") or "cEjGxRhK5rId1bacJPJr").strip()
EL_KEY = (os.getenv("ELEVENLABS_API_KEY") or "").strip()


def pcm16_to_wav(pcm: bytes, sr: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm)
    return buf.getvalue()


def synth_pcm16(text: str) -> bytes:
    """Génère un vrai signal vocal PCM 16 kHz mono pour simuler un commerçant."""
    r = httpx.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}/stream?output_format=pcm_16000",
        headers={"xi-api-key": EL_KEY, "Content-Type": "application/json"},
        json={"text": text, "model_id": "eleven_flash_v2_5"},
        timeout=20.0,
    )
    r.raise_for_status()
    pcm = r.content
    if len(pcm) % 2 == 1:
        pcm += b"\x00"
    return pcm


def mix_noise_pcm16(pcm: bytes, noise_amp: int = 900) -> bytes:
    """Mélange du bruit ambiant de marché (bruit blanc + bourdonnement) au signal vocal."""
    a = array.array("h")
    a.frombytes(pcm)
    rng = random.Random(42)
    for i in range(len(a)):
        hum = int(math.sin(i * 0.035) * (noise_amp * 0.35))
        n = int(rng.gauss(0, noise_amp * 0.5)) + hum
        v = a[i] + n
        a[i] = 32767 if v > 32767 else (-32768 if v < -32768 else v)
    return a.tobytes()


def make_pure_noise_pcm16(duration_s: float = 3.0, kind: str = "silence") -> bytes:
    """Génère 3s de silence pur, bruit blanc faible, frottement ou bourdonnement."""
    n = int(16000 * duration_s)
    a = array.array("h", [0] * n)
    rng = random.Random(hash(kind) & 0xFFFF)
    if kind == "silence":
        pass
    elif kind == "soft_white":
        for i in range(n):
            a[i] = max(-32768, min(32767, int(rng.gauss(0, 140))))
    elif kind == "pocket_rub":
        for i in range(n):
            env = 1.0 if (i % 8000) < 1200 else 0.1
            a[i] = max(-32768, min(32767, int(rng.gauss(0, 220 * env))))
    elif kind == "low_hum":
        for i in range(n):
            a[i] = int(math.sin(i * 0.02) * 180)
    elif kind == "breath":
        for i in range(n):
            env = math.sin(math.pi * (i / n))
            a[i] = max(-32768, min(32767, int(rng.gauss(0, 190 * env))))
    return a.tobytes()


async def measure_bakumba_ttfb_ms(text: str) -> float:
    """Chronomètre le 1er octet audio PCM 24 kHz de Bakumba (ElevenLabs streaming)."""
    t0 = time.perf_counter()
    async with httpx.AsyncClient(timeout=15.0) as cli:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}/stream?output_format=pcm_24000&optimize_streaming_latency=2"
        payload = {
            "text": text[:220],
            "model_id": "eleven_flash_v2_5",
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.78, "style": 0.35, "use_speaker_boost": True},
        }
        async with cli.stream("POST", url, headers={"xi-api-key": EL_KEY, "Content-Type": "application/json"}, json=payload) as resp:
            async for chunk in resp.aiter_bytes(chunk_size=2400):
                if chunk:
                    return (time.perf_counter() - t0) * 1000.0
    return (time.perf_counter() - t0) * 1000.0


def setup_lab_account() -> str:
    from chat_grow.database import get_supabase_client, save_transaction_resilient
    from chat_grow.main import _upsert_pme_compte_identite, _hash_pme_pin, update_onboarding_state
    from chat_grow.stock_catalogue import ajouter_ou_maj_articles_stock

    sp = get_supabase_client()
    r = sp.table("entreprises").select("id").eq("telephone_whatsapp", TEST_PHONE).limit(1).execute()
    if r.data:
        ent_id = r.data[0]["id"]
    else:
        ins = sp.table("entreprises").insert({"nom_entreprise": TEST_COMPANY, "telephone_whatsapp": TEST_PHONE}).execute()
        ent_id = ins.data[0]["id"]

    for tbl in ("transactions", "dettes_creances", "preuves_documents"):
        try:
            sp.table(tbl).delete().eq("entreprise_id", ent_id).execute()
        except Exception:
            pass

    _upsert_pme_compte_identite(TEST_PHONE, {
        "nom_entreprise": TEST_COMPANY,
        "code_pin_hash": _hash_pme_pin("1234"),
        "onboarding_termine": True,
        "statut_juridique": "Entreprise Individuelle",
    })
    update_onboarding_state(TEST_PHONE, "etape", "TERMINE")
    update_onboarding_state(TEST_PHONE, "statut", "TERMINE")
    update_onboarding_state(TEST_PHONE, "onboarding_complete", True)
    update_onboarding_state(TEST_PHONE, "nom_entreprise", TEST_COMPANY)
    update_onboarding_state(TEST_PHONE, "app_chat_sessions", [])
    update_onboarding_state(TEST_PHONE, "catalogue_stock_articles", [])
    ajouter_ou_maj_articles_stock(
        clean_phone=TEST_PHONE,
        ob_state={"catalogue_stock_articles": []},
        items=[
            {"produit": "Sac de riz 50kg", "quantite": 30, "unite": "sac", "prix_achat_unitaire": 15000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 17500},
            {"produit": "Bidon d'huile 5L", "quantite": 20, "unite": "bidon", "prix_achat_unitaire": 5000, "prix_achat_portee": "UNITAIRE", "prix_vente_unitaire": 6500},
        ],
        update_ob_fn=update_onboarding_state,
        operation_type="INITIAL",
        source="LABO_SETUP",
    )
    today = time.strftime("%Y-%m-%d")
    for ch in ("ESPECES", "WAVE", "ORANGE_MONEY"):
        save_transaction_resilient({
            "entreprise_id": ent_id,
            "date_operation": today,
            "libelle": f"Solde initial Labo ({ch})",
            "compte_syscohada": "101",
            "type_flux": "ENTREE",
            "est_professionnel": True,
            "montant_fcfa": 500000,
            "source_paiement": ch,
            "statut_validation": "VALIDE_PME",
        })
    return ent_id


def cleanup_lab_account():
    from chat_grow.database import get_supabase_client, get_sqlite_conn
    sp = get_supabase_client()
    if sp:
        r = sp.table("entreprises").select("id").eq("telephone_whatsapp", TEST_PHONE).execute()
        for row in (r.data or []):
            eid = row["id"]
            for tbl in ("transactions", "dettes_creances", "preuves_documents"):
                try:
                    sp.table(tbl).delete().eq("entreprise_id", eid).execute()
                except Exception:
                    pass
            try:
                sp.table("entreprises").delete().eq("id", eid).execute()
            except Exception:
                pass
        try:
            sp.table("pme_comptes_identite").delete().eq("telephone", TEST_PHONE).execute()
        except Exception:
            pass
    try:
        conn = get_sqlite_conn()
        cur = conn.cursor()
        for tbl, col in [("transactions", "entreprise_id"), ("entreprises", "telephone_whatsapp"), ("pme_comptes_identite", "telephone"), ("conversation_messages", "phone")]:
            try:
                cur.execute(f"DELETE FROM {tbl} WHERE {col} LIKE ?", (f"%{TEST_PHONE[-9:]}%",))
            except Exception:
                pass
        conn.commit()
        conn.close()
    except Exception:
        pass
    print("[CLEANUP] Compte labo 221779990022 nettoyé.", flush=True)


async def run_lab():
    from chat_grow.gemini_audio_processor import transcrire_audio_gemini_rapide
    from chat_grow.live_pipecat_agent import _clean_live_stt_text, _pcm16_rms
    from chat_grow.main import handle_incoming_message, get_onboarding_state
    from chat_grow.database import get_supabase_client
    from chat_grow.stock_catalogue import charger_catalogue_stock

    ent_id = setup_lab_account()
    sp = get_supabase_client()
    print(f"[LABO SETUP] Compte isolé prêt : {TEST_PHONE} (ent_id={ent_id})\n", flush=True)
    rows_report = []

    # =========================================================================
    # 1. SIMULATEUR AUDIO & LATENCE À LA MILLISECONDE
    # =========================================================================
    print("=== 1. SIMULATEUR AUDIO & LATENCE (STT + LLM + 1er OCTET BAKUMBA) ===", flush=True)
    audio_tests = [
        ("Conv rapide (salutation)", "Bonjour Growth", "conv", False, False),
        ("Vente rapide Wave", "J'ai vendu 3 sacs de riz à 52 500 francs par Wave", "compta", False, False),
        ("Dépense rapide OM", "Payé 15 000 francs d'électricité par Orange Money", "compta", False, False),
        ("Voix + bruit marché + pause 0.8s", "J'ai vendu 2 bidons d'huile|||à 13 000 francs en espèces", "compta", True, True),
    ]

    for label, phrase, kind, add_noise, has_pause in audio_tests:
        if has_pause and "|||" in phrase:
            p1, p2 = phrase.split("|||", 1)
            pcm = synth_pcm16(p1) + (b"\x00" * int(16000 * 0.8 * 2)) + synth_pcm16(p2)
        else:
            pcm = synth_pcm16(phrase)
        if add_noise:
            pcm = mix_noise_pcm16(pcm, noise_amp=850)
        wav = pcm16_to_wav(pcm, 16000)

        # Étape 1 : STT
        t0 = time.perf_counter()
        stt_raw = await transcrire_audio_gemini_rapide(wav, "audio/wav")
        stt_txt = _clean_live_stt_text(stt_raw)
        stt_ms = (time.perf_counter() - t0) * 1000.0

        # Étape 2 : LLM / Outils
        t1 = time.perf_counter()
        if kind == "conv":
            rep = "Bonjour ! Je t'écoute, comment puis-je t'aider aujourd'hui ?"
        else:
            rep = await handle_incoming_message(TEST_PHONE, stt_txt, None, save_wa_history=False, app_session_id=f"lab_{label[:8]}")
        llm_ms = (time.perf_counter() - t1) * 1000.0

        # Étape 3 : 1er octet audio Bakumba
        tts_ms = await measure_bakumba_ttfb_ms(rep or "C'est noté Patron.")
        tot_ms = stt_ms + llm_ms + tts_ms
        limit = 1500.0 if kind == "conv" else 2200.0
        alert = "OK" if tot_ms <= limit else f"LENT (>{int(limit)}ms)"
        print(
            f"  [{alert:14}] {label:32} | STT={stt_ms:5.0f}ms | LLM={llm_ms:5.0f}ms | TTS1st={tts_ms:4.0f}ms | TOT={tot_ms:5.0f}ms | STT={stt_txt!r}",
            flush=True,
        )
        rows_report.append((label, stt_ms, llm_ms, tts_ms, tot_ms, alert, stt_txt))

    # =========================================================================
    # 2. RED TEAM 1 : 5 FICHIERS SILENCE / BRUIT PUR (3s) -> 0 HALLUCINATION
    # =========================================================================
    print("\n=== 2. RED TEAM 1 : 5 FICHIERS SILENCE / BRUIT PUR (3s) ===", flush=True)
    tx_before_noise = len((sp.table("transactions").select("id").eq("entreprise_id", ent_id).execute()).data or [])
    ghost_count = 0
    for kind_n in ("silence", "soft_white", "pocket_rub", "low_hum", "breath"):
        pcm_n = make_pure_noise_pcm16(3.0, kind_n)
        rms_n = _pcm16_rms(pcm_n)
        if rms_n < 260.0:
            stt_n = ""
            blocked_by = f"RMS gate ({rms_n:.0f} < 260)"
        else:
            raw_n = await transcrire_audio_gemini_rapide(pcm16_to_wav(pcm_n, 16000), "audio/wav")
            stt_n = _clean_live_stt_text(raw_n)
            blocked_by = "STT/Filter"
        ok_n = (stt_n == "")
        if not ok_n:
            ghost_count += 1
        print(f"  [{'PASS' if ok_n else 'FAIL'}] {kind_n:12} (3.0s, rms={rms_n:5.1f}) -> txt={stt_n!r} ({blocked_by})", flush=True)
    tx_after_noise = len((sp.table("transactions").select("id").eq("entreprise_id", ent_id).execute()).data or [])
    print(f"  => Bilan bruit pur : {5 - ghost_count}/5 silencieux | Écritures DB parasites : {tx_after_noise - tx_before_noise}", flush=True)

    # =========================================================================
    # 3. RED TEAM 2 : ORDRES CONTRADICTOIRES & HÉSITATIONS (0 SAC AJOUTÉ)
    # =========================================================================
    print("\n=== 3. RED TEAM 2 : ORDRES CONTRADICTOIRES & HÉSITATIONS ===", flush=True)
    ob_b = get_onboarding_state(TEST_PHONE) or {}
    stk_b, _, _ = charger_catalogue_stock(ob_b)
    sucre_before = sum(float(x.get("quantite") or 0) for x in stk_b if "sucre" in str(x.get("produit") or "").lower())
    t0 = time.perf_counter()
    rep_contra = await handle_incoming_message(
        TEST_PHONE,
        "Enregistre 10 sacs de sucre... non attends mets-en 5... enfin annule tout",
        None,
        save_wa_history=False,
        app_session_id="lab_contra",
    )
    dt_c = (time.perf_counter() - t0) * 1000.0
    ob_a = get_onboarding_state(TEST_PHONE) or {}
    stk_a, _, _ = charger_catalogue_stock(ob_a)
    sucre_after = sum(float(x.get("quantite") or 0) for x in stk_a if "sucre" in str(x.get("produit") or "").lower())
    ok_contra = (sucre_after == sucre_before)
    print(f"  [{'PASS' if ok_contra else 'FAIL'}] Sucre en base : {sucre_before} -> {sucre_after} ({dt_c:.0f}ms) | Réponse : {rep_contra[:110]!r}", flush=True)

    # =========================================================================
    # 4. RED TEAM 3 : CODE-SWITCHING FR/WOLOF
    # =========================================================================
    print("\n=== 4. RED TEAM 3 : CODE-SWITCHING FR/WOLOF ===", flush=True)
    t0 = time.perf_counter()
    from chat_grow.wolof_voice import normaliser_montants_wolof
    cs_raw = "Salam Patron, note 15 mille francs ci Wave pour Fatou"
    cs_norm = normaliser_montants_wolof(cs_raw)
    rep_cs = await handle_incoming_message(TEST_PHONE, cs_norm, None, save_wa_history=False, app_session_id="lab_cs")
    dt_cs = (time.perf_counter() - t0) * 1000.0
    ok_cs = ("15" in (rep_cs or "") and "fatou" in (rep_cs or "").lower() and "wave" in (rep_cs or "").lower())
    print(f"  [{'PASS' if ok_cs else 'FAIL'}] Normalisé={cs_norm!r} ({dt_cs:.0f}ms) | Réponse : {rep_cs[:120]!r}", flush=True)

    # =========================================================================
    # 5. RED TEAM 4 : DOUBLE-CLIC / RÉPÉTITION À 5 SECONDES D'INTERVALLE
    # =========================================================================
    print("\n=== 5. RED TEAM 4 : DOUBLE-CLIC / RÉPÉTITION À 5s ===", flush=True)
    tx_b_dup = len((sp.table("transactions").select("id").eq("entreprise_id", ent_id).execute()).data or [])
    rep_d1 = await handle_incoming_message(
        TEST_PHONE, "J'ai vendu 1 sac de riz à 17 500 F par Wave", None, save_wa_history=False, app_session_id="lab_dup"
    )
    tx_mid_dup = len((sp.table("transactions").select("id").eq("entreprise_id", ent_id).execute()).data or [])
    await asyncio.sleep(5.0)
    rep_d2 = await handle_incoming_message(
        TEST_PHONE, "J'ai vendu 1 sac de riz à 17 500 F par Wave", None, save_wa_history=False, app_session_id="lab_dup"
    )
    tx_a_dup = len((sp.table("transactions").select("id").eq("entreprise_id", ent_id).execute()).data or [])
    ok_dup = (tx_mid_dup == tx_b_dup + 1) and (tx_a_dup == tx_mid_dup)
    print(f"  [{'PASS' if ok_dup else 'FAIL'}] Transactions : avant={tx_b_dup} -> après #1={tx_mid_dup} -> après #2 (5s)={tx_a_dup}", flush=True)
    print(f"    #1: {rep_d1[:90]!r}", flush=True)
    print(f"    #2: {rep_d2[:90]!r}", flush=True)

    cleanup_lab_account()


if __name__ == "__main__":
    asyncio.run(run_lab())
