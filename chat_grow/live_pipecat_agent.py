"""
Agent vocal temps réel unifié (Pipecat 1.18 + Silero VAD + STT parallèle + Gemini 2.5 Flash + Aiguilleur TTS Wolof/Français).
Exposé sur WebSocket /ws/live-voice dans main.py.
"""

import asyncio
import io
import json
import os
import re
import subprocess
import uuid
import wave
from typing import Optional

from fastapi import WebSocket

from chat_grow.voice_processor import (
    WOLOF_AUDIO_CACHE,
    detecter_langue_texte,
    generer_note_vocale_audio,
)
from chat_grow.wolof_voice import (
    est_message_wolof,
    modal_est_chaud,
    normaliser_montants_wolof,
    prechauffer_modal_wolof_sync,
    synthetiser_via_tts_wolof_externe,
)

_GREETING_PCM_CACHE: Dict[str, bytes] = {}

LIVE_SAMPLE_RATE_IN = 16000
LIVE_SAMPLE_RATE_OUT = 24000


def _pcm16_to_wav(pcm_bytes: bytes, sample_rate: int = LIVE_SAMPLE_RATE_IN) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _decode_to_pcm16(raw_bytes: bytes, target_sr: int = LIVE_SAMPLE_RATE_OUT) -> bytes:
    """Convertit WAV/MP3/OGG en PCM 16-bit mono uniforme pour le streaming WebSocket."""
    if not raw_bytes:
        return b""
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", "pipe:0",
                "-f", "s16le", "-acodec", "pcm_s16le",
                "-ac", "1", "-ar", str(target_sr), "pipe:1",
            ],
            input=raw_bytes,
            capture_output=True,
            check=True,
        )
        return proc.stdout
    except Exception as e:
        print(f"[PIPECAT PCM DECODE INFO] {e}")
        return b""


def _build_locked_system_prompt(company_name: str) -> str:
    try:
        from chat_grow.agent_tools import _build_live_app_map
        live_map = _build_live_app_map()
    except Exception:
        live_map = ""
    return (
        f"Tu es Growth, l'assistant comptable intelligent de {company_name or 'cette PME'} à Dakar (SYSCOHADA SMT).\n"
        "[RÈGLE LINGUISTIQUE ABSOLUE]\n"
        "1. Si l'utilisateur parle en wolof ou en franco-wolof (même 1 seul mot wolof comme bi, ci, laa, ñaata, amul, xaalis), "
        "tu DOIS répondre UNIQUEMENT en wolof dakarois naturel et fluide (AUCUNE phrase en français).\n"
        "2. ORTHOGRAPHE VOCALE WOLOF : Écris toujours le wolof avec l'orthographe standardisée (ë, é, à, ñ, ŋ — "
        "ex: jërëjëf, mëna, xaalis, ñëw, ñaata, tey) pour que galsenai/wolof-tts le prononce parfaitement.\n"
        "3. Si l'utilisateur parle 100 % en français, réponds en 100 % français naturel et professionnel.\n"
        "4. FORMAT LIVE : Réponds en 1 à 2 phrases très courtes maximum. Commence immédiatement par l'information utile.\n"
        "5. Pour toute opération ou question comptable/stock/caisse/carnet/reçu/avances/charges/immobilisations, appelle l'outil `executer_action_syscohada`.\n"
        "6. NAVIGATION APPLI GROWTH (5 onglets en bas : Chat, Carnets, Stock, Journal, États) : "
        "Stock -> bouton `Pesée ?` pour vente au kg/détail ; "
        "États (3 carrousels horizontaux à glisser) -> Rangée 1 `Trésorerie & Tiers` (bouton `+ Avance`, cartes Wave, Orange, Caisse, Frais, Clients, Dettes, Avances), "
        "Rangée 2 `Exploitation, EBE & Stock` (bouton `+ Charge`, cartes CA, EBE, Résultat, Valeur Ajoutée, Charges, Stock PDF/Excel), "
        "Rangée 3 `Immobilisations` (bouton `+ Ajouter`).\n"
        + (f"SCAN LIVE INTERFACE :\n{live_map}\n" if live_map else "")
    )


async def run_pipecat_live_session(
    websocket: WebSocket,
    phone: str,
    session_id: str = "__new__",
) -> None:
    """Exécute une session vocale bidirectionnelle Pipecat sur WebSocket."""
    sid = f"sess_{uuid.uuid4().hex[:8]}" if session_id in ("__new__", "new", "") else session_id

    # IMPORTANT COÛT MODAL : Ne JAMAIS pré-chauffer Modal (/health) à l'ouverture du Live.
    # Un seul ping /health démarre le GPU T4 pour ~90s (60s boot + 30s idle) même si l'utilisateur parle français ou ne parle pas.
    # Modal est réveillé uniquement sur demande réelle en wolof.

    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams
    from pipecat.frames.frames import (
        Frame,
        InputAudioRawFrame,
        InterruptionFrame,
        LLMContextFrame,
        LLMFullResponseEndFrame,
        OutputAudioRawFrame,
        OutputTransportMessageFrame,
        TextFrame,
        TranscriptionFrame,
        TTSStartedFrame,
        TTSStoppedFrame,
        UserStartedSpeakingFrame,
        UserStoppedSpeakingFrame,
        VADUserStartedSpeakingFrame,
        VADUserStoppedSpeakingFrame,
    )
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.processors.aggregators.llm_context import LLMContext
    from pipecat.processors.audio.vad_processor import VADProcessor
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
    from pipecat.serializers.base_serializer import FrameSerializer
    from pipecat.transports.websocket.fastapi import (
        FastAPIWebsocketParams,
        FastAPIWebsocketTransport,
    )

    from chat_grow.gemini_audio_processor import get_gemini_client
    from chat_grow.main import (
        _append_app_chat_session_messages,
        _transcrire_audio_app,
        handle_incoming_message,
    )

    class RawAudioFrameSerializer(FrameSerializer):
        async def serialize(self, frame: Frame) -> str | bytes | None:
            if isinstance(frame, OutputAudioRawFrame):
                return frame.audio
            if isinstance(frame, OutputTransportMessageFrame):
                return json.dumps(frame.message)
            if isinstance(frame, InterruptionFrame):
                return json.dumps({"type": "barge_in"})
            if isinstance(frame, TTSStartedFrame):
                return json.dumps({"type": "state", "state": "speaking"})
            if isinstance(frame, TTSStoppedFrame):
                return json.dumps({"type": "state", "state": "listening"})
            return None

        async def deserialize(self, data: str | bytes) -> Frame | None:
            if isinstance(data, bytes) and len(data) > 0:
                return InputAudioRawFrame(
                    audio=data,
                    sample_rate=LIVE_SAMPLE_RATE_IN,
                    num_channels=1,
                )
            return None

    class GrowthSTTFrameProcessor(FrameProcessor):
        """Capture la parole délimitée par Silero VAD et lance la transcription parallèle FR+Wolof."""

        def __init__(self, llm_context: LLMContext):
            super().__init__()
            self._context = llm_context
            self._speaking = False
            self._pcm_buf = bytearray()
            self._last_user_text = ""

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)

            if isinstance(frame, (VADUserStartedSpeakingFrame, UserStartedSpeakingFrame)):
                self._speaking = True
                self._pcm_buf.clear()
                await self.push_frame(OutputTransportMessageFrame(message={"type": "vad", "event": "start"}))
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, InputAudioRawFrame):
                if self._speaking:
                    self._pcm_buf.extend(frame.audio)
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, (VADUserStoppedSpeakingFrame, UserStoppedSpeakingFrame)):
                self._speaking = False
                pcm = bytes(self._pcm_buf)
                self._pcm_buf.clear()
                await self.push_frame(OutputTransportMessageFrame(message={"type": "vad", "event": "stop", "bytes": len(pcm)}))
                await self.push_frame(frame, direction)
                if len(pcm) >= 6400:  # >= 0.2s à 16kHz mono 16-bit
                    from chat_grow.database import (
                        consommer_quota_vocal_mensuel,
                        obtenir_quota_vocal_mensuel,
                    )
                    q_cur = await asyncio.to_thread(obtenir_quota_vocal_mensuel, phone, 1500)
                    if q_cur.get("remaining", 0) <= 0:
                        await self.push_frame(OutputTransportMessageFrame(message={"type": "quota", **q_cur}))
                        await self.push_frame(
                            OutputTransportMessageFrame(
                                message={"type": "error", "message": "Quota mensuel de vocaux épuisé."}
                            )
                        )
                        return
                    wav_bytes = _pcm16_to_wav(pcm, LIVE_SAMPLE_RATE_IN)
                    txt = await _transcrire_audio_app(wav_bytes, "audio/wav")
                    print(f"[PIPECAT STT] ({phone}) : {txt!r}")
                    await self.push_frame(OutputTransportMessageFrame(message={"type": "stt", "text": txt}))
                    if txt:
                        duree_sec = len(pcm) / 32000.0
                        q_upd = await asyncio.to_thread(consommer_quota_vocal_mensuel, phone, duree_sec, 1500)
                        await self.push_frame(OutputTransportMessageFrame(message={"type": "quota", **q_upd}))
                        self._last_user_text = txt
                        self._context.add_message({"role": "user", "content": txt})
                        await self.push_frame(
                            LLMContextFrame(context=self._context),
                            FrameDirection.DOWNSTREAM,
                        )
                return

            await self.push_frame(frame, direction)

    class TTSRouterFrameProcessor(FrameProcessor):
        """Aiguilleur vocal intelligent : Wolof -> GalsenAI (WOLOF_TTS_URL + cache), Français -> ElevenLabs/Edge-TTS."""

        def __init__(self, stt_proc: GrowthSTTFrameProcessor):
            super().__init__()
            self._stt_proc = stt_proc
            self._buf = ""
            self._full_reply = ""
            self._interrupted = False
            self._turn_lang: Optional[str] = None
            self._turn_engine: Optional[str] = None  # "modal" ou "fallback" verrouillé pour toute la réponse

        def _reset_turn_voice(self) -> None:
            self._turn_lang = None
            self._turn_engine = None

        async def _emit_sentence_audio(self, sentence: str) -> None:
            clean_s = re.sub(r"[*_#`]", "", sentence or "").strip()
            if not clean_s or self._interrupted:
                return
            # Verrouiller LA MÊME langue et LE MÊME moteur vocal pour toute la réponse (jamais 2 voix mélangées)
            if self._turn_lang is None:
                ref_txt = f"{self._full_reply} {self._stt_proc._last_user_text}".strip()
                self._turn_lang = (
                    "wo"
                    if (detecter_langue_texte(clean_s) == "wo" or est_message_wolof(clean_s) or est_message_wolof(ref_txt))
                    else "fr"
                )
            lang = self._turn_lang
            _cache_key = f"{lang}:{clean_s}"
            pcm_cached = _GREETING_PCM_CACHE.get(_cache_key)
            if pcm_cached:
                await self.push_frame(OutputTransportMessageFrame(message={"type": "tts_pcm", "lang": lang, "bytes": len(pcm_cached)}))
                if not self._interrupted:
                    await self.push_frame(TTSStartedFrame())
                    chunk_sz = 3840
                    for i in range(0, len(pcm_cached), chunk_sz):
                        if self._interrupted:
                            break
                        await self.push_frame(
                            OutputAudioRawFrame(audio=pcm_cached[i : i + chunk_sz], sample_rate=LIVE_SAMPLE_RATE_OUT, num_channels=1)
                        )
                    await self.push_frame(TTSStoppedFrame())
                return
            raw_bytes: Optional[bytes] = None
            use_modal = (
                lang == "wo"
                and os.getenv("ELEVENLABS_WOLOF_FIRST", "").strip() != "1"
                and self._turn_engine != "fallback"
            )
            if use_modal:
                raw_bytes = WOLOF_AUDIO_CACHE.get(clean_s)
                if not raw_bytes:
                    if modal_est_chaud():
                        try:
                            tts_task = asyncio.create_task(asyncio.to_thread(synthetiser_via_tts_wolof_externe, clean_s))
                            raw_bytes = await asyncio.wait_for(asyncio.shield(tts_task), timeout=3.5)
                        except Exception:
                            raw_bytes = None
                        if raw_bytes:
                            WOLOF_AUDIO_CACHE.put(clean_s, raw_bytes)
                    else:
                        # Modal froid : réchauffer en arrière-plan pour le prochain tour wolof et répondre tout de suite via ElevenLabs (0s d'attente morte)
                        _wt = asyncio.create_task(asyncio.to_thread(prechauffer_modal_wolof_sync))
                        _wt.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
                        raw_bytes = None
                if raw_bytes:
                    self._turn_engine = "modal"
                else:
                    self._turn_engine = "fallback"
            if not raw_bytes:
                self._turn_engine = self._turn_engine or "fallback"
                fn = await generer_note_vocale_audio(
                    clean_s,
                    langue=lang,
                    format_audio="mp3",
                    prefer_fast_tts=True,
                    skip_external_wolof_tts=True,
                )
                if fn and os.path.exists(fn):
                    with open(fn, "rb") as f:
                        raw_bytes = f.read()
            if not raw_bytes or self._interrupted:
                return
            pcm = await asyncio.to_thread(_decode_to_pcm16, raw_bytes, LIVE_SAMPLE_RATE_OUT)
            if pcm and len(clean_s) <= 80 and len(_GREETING_PCM_CACHE) < 32:
                _GREETING_PCM_CACHE[_cache_key] = pcm
            await self.push_frame(OutputTransportMessageFrame(message={"type": "tts_pcm", "lang": lang, "bytes": len(pcm)}))
            if pcm and not self._interrupted:
                await self.push_frame(TTSStartedFrame())
                chunk_sz = 3840
                for i in range(0, len(pcm), chunk_sz):
                    if self._interrupted:
                        break
                    await self.push_frame(
                        OutputAudioRawFrame(
                            audio=pcm[i : i + chunk_sz],
                            sample_rate=LIVE_SAMPLE_RATE_OUT,
                            num_channels=1,
                        )
                    )
                await self.push_frame(TTSStoppedFrame())

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)

            if isinstance(frame, InterruptionFrame):
                self._interrupted = True
                self._buf = ""
                self._reset_turn_voice()
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, TextFrame):
                self._interrupted = False
                self._buf += frame.text
                self._full_reply += frame.text
                m = re.search(r"[.?!]\s+", self._buf)
                if m:
                    seg = self._buf[: m.end()].strip()
                    self._buf = self._buf[m.end() :]
                    await self._emit_sentence_audio(seg)
                return

            if isinstance(frame, LLMFullResponseEndFrame):
                rem = self._buf.strip()
                self._buf = ""
                if rem and not self._interrupted:
                    await self._emit_sentence_audio(rem)
                if self._full_reply.strip():
                    u_txt = self._stt_proc._last_user_text or "[Vocal Live]"
                    asyncio.create_task(
                        asyncio.to_thread(
                            _append_app_chat_session_messages,
                            phone,
                            sid,
                            u_txt,
                            self._full_reply.strip(),
                            None,
                            None,
                            None,
                        )
                    )
                self._full_reply = ""
                self._reset_turn_voice()
                await self.push_frame(frame, direction)
                return

            await self.push_frame(frame, direction)

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=RawAudioFrameSerializer(),
        ),
    )
    vad_proc = VADProcessor(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=0.5)))

    class GrowthLLMFrameProcessor(FrameProcessor):
        """Streame la réponse Gemini 2.5 Flash (ou exécute SYSCOHADA si question métier) avec support barge-in."""

        def __init__(self, stt_proc: GrowthSTTFrameProcessor):
            super().__init__()
            self._stt_proc = stt_proc
            self._interrupted = False

        async def process_frame(self, frame: Frame, direction: FrameDirection):
            await super().process_frame(frame, direction)

            if isinstance(frame, InterruptionFrame):
                self._interrupted = True
                await self.push_frame(frame, direction)
                return

            if isinstance(frame, LLMContextFrame):
                self._interrupted = False
                user_text = self._stt_proc._last_user_text.strip()
                if not user_text:
                    return
                await self.push_frame(OutputTransportMessageFrame(message={"type": "llm_start", "q": user_text}))
                # Fast-path UNIQUEMENT pour les salutations/remerciements purs (<= 6 mots sans demande métier).
                # Tout le reste passe par handle_incoming_message pour appliquer 100 % des règles Growth (Stock, Carnets, Journal, SYSCOHADA, interdiction bilan/liasse).
                _t_norm = re.sub(r"[^\w\sàâäéèêëîïôöùûüçñŋ'-]", "", user_text.lower()).strip()
                _t_norm = re.sub(r"\s+", " ", _t_norm)
                # Fast-path INSTANTANÉ (0.00s LLM) pour salutations / politesses pures
                _instant_reply: Optional[str] = None
                if re.fullmatch(r"(?:bonjour|salut|coucou|hello|hi)(?:\s+(?:growth|grow|ça va|comment vas[- ]tu))?", _t_norm):
                    _instant_reply = "Bonjour ! Je t'écoute, comment puis-je t'aider aujourd'hui ?"
                elif re.fullmatch(r"bonsoir(?:\s+(?:growth|grow|ça va))?", _t_norm):
                    _instant_reply = "Bonsoir ! Je t'écoute, comment puis-je t'aider ?"
                elif re.fullmatch(r"(?:ça va|comment vas[- ]tu|comment tu vas)(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Je vais très bien, merci ! Et toi, comment avance ton activité ?"
                elif re.fullmatch(r"(?:merci(?:\s+beaucoup)?|ok|d'accord)(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Avec plaisir ! Je reste à ton écoute."
                elif re.fullmatch(r"(?:as[- ]?)?salaa?m(?:ou)?(?:\s+al[ae][iy]?k[ou]+m)?(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Waalaykum salaam ! Nanga def ? Naka liggéey bi ?"
                elif re.fullmatch(r"waa?l[ae][iy]?k[ou]+m(?:\s+salaa?m)?(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Mangi fi rekk, sant Yàlla ! Naka liggéey bi ?"
                elif re.fullmatch(r"(?:na\s*nga\s*def|naga\s*def|nagadev|naka\s+(?:suba\s+si|ligg[ée]ey\s+bi))(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Mangi fi rekk, sant Yàlla ! Lan laa la mëna dimbali tey ?"
                elif re.fullmatch(r"(?:mangi\s+fi(?:\s+rekk)?|sant\s+y[àa]lla|alhamdulil+a+h[ai]*)(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Alhamdulilaahi ! Lan laa la mëna dimbali tey ?"
                elif re.fullmatch(r"(?:j[ëe]r[ëe]j[ëe]f|waaw|ba\s+beneen\s+yoon)(?:\s+(?:growth|grow))?", _t_norm):
                    _instant_reply = "Amul solo, jërëjëf ! Ba beneen yoon."

                if _instant_reply:
                    await self.push_frame(OutputTransportMessageFrame(message={"type": "llm_end", "text": _instant_reply}))
                    await self.push_frame(TextFrame(text=_instant_reply), FrameDirection.DOWNSTREAM)
                    await self.push_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
                    return

                is_pure_greeting = False
                if not is_pure_greeting:
                    try:
                        rep = await asyncio.wait_for(
                            handle_incoming_message(
                                phone, user_text, None, save_wa_history=False, app_session_id=sid
                            ),
                            timeout=20.0,
                        )
                    except Exception as e_hm:
                        print(f"[PIPECAT LLM ERR] {e_hm}")
                        rep = "Excuse-moi, je n'ai pas bien saisi. Peux-tu répéter ?"
                    if rep and not self._interrupted:
                        rep_clean = re.sub(r"\n\n📎\s*Justificatifs?.*", "", str(rep), flags=re.S).strip()
                        rep_clean = re.sub(r"https?://\S+", "dans l'application", rep_clean).strip()
                        await self.push_frame(OutputTransportMessageFrame(message={"type": "llm_end", "text": rep_clean}))
                        await self.push_frame(TextFrame(text=rep_clean), FrameDirection.DOWNSTREAM)
                        await self.push_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
                    return

                client = get_gemini_client()
                if not client:
                    return

                import queue as _qmod
                from google.genai import types as _gtypes
                q = _qmod.Queue()
                lang_msg = detecter_langue_texte(user_text)
                if lang_msg == "wo":
                    sys_prompt = _build_locked_system_prompt("Growth PME")
                else:
                    sys_prompt = (
                        "Tu es Growth, l'assistant comptable intelligent d'une PME à Dakar (SYSCOHADA SMT).\n"
                        "[MODE FRANÇAIS STRICT]\n"
                        "L'utilisateur t'a parlé en français. Réponds UNIQUEMENT en français naturel, "
                        "chaleureux et très court (1 à 2 phrases maximum, aucun mot wolof)."
                    )

                def _producer():
                    try:
                        for ch in client.models.generate_content_stream(
                            model="gemini-3.5-flash-lite",
                            contents=user_text,
                            config=_gtypes.GenerateContentConfig(
                                system_instruction=sys_prompt,
                                temperature=0.35,
                                max_output_tokens=180,
                            ),
                        ):
                            t = getattr(ch, "text", None) or ""
                            if t:
                                q.put(t)
                    except Exception as _eg:
                        print(f"[PIPECAT LLM ERR] {_eg}")
                        q.put(("ERR", str(_eg)))
                    finally:
                        q.put(None)

                asyncio.get_running_loop().run_in_executor(None, _producer)
                full_t = []
                while True:
                    piece = await asyncio.to_thread(q.get)
                    if piece is None or self._interrupted:
                        break
                    if isinstance(piece, tuple) and piece[0] == "ERR":
                        await self.push_frame(OutputTransportMessageFrame(message={"type": "error", "message": piece[1]}))
                        break
                    full_t.append(piece)
                    await self.push_frame(TextFrame(text=piece), FrameDirection.DOWNSTREAM)
                await self.push_frame(OutputTransportMessageFrame(message={"type": "llm_end", "text": "".join(full_t)}))
                if not self._interrupted:
                    await self.push_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
                return

            await self.push_frame(frame, direction)

    context = LLMContext(
        messages=[{"role": "system", "content": _build_locked_system_prompt("Growth PME")}],
    )
    stt_proc = GrowthSTTFrameProcessor(context)
    llm_proc = GrowthLLMFrameProcessor(stt_proc)
    tts_router = TTSRouterFrameProcessor(stt_proc)

    pipeline = Pipeline(
        [
            transport.input(),
            vad_proc,
            stt_proc,
            llm_proc,
            tts_router,
            transport.output(),
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            allow_interruptions=True,
            audio_in_sample_rate=LIVE_SAMPLE_RATE_IN,
            audio_out_sample_rate=LIVE_SAMPLE_RATE_OUT,
        ),
    )

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)
