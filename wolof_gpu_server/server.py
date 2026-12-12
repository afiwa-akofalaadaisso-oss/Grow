"""
Microservice GPU Wolof (ASR + TTS GalsenAI publics) prêt à déployer sur Google Colab / RunPod / HF Spaces.
Endpoints exposés pour Growth PME :
- POST /asr : transcrit un audio (webm/ogg/mp4/wav) via galsenai/whisper-large-v3-wo
- POST /tts : synthétise une voix wolof naturelle via galsenai/wolof-tts (Parler-TTS)
"""

import asyncio
import io
import os
import tempfile
import traceback
from typing import Optional

import soundfile as sf
import torch
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

app = FastAPI(title="Growth Wolof GPU Voice Server (GalsenAI)")

API_KEY = (os.getenv("WOLOF_API_KEY") or "").strip()
ASR_MODEL_ID = os.getenv("WOLOF_ASR_MODEL", "galsenai/whisper-large-v3-wo")
TTS_MODEL_ID = os.getenv("WOLOF_TTS_MODEL", "galsenai/wolof-tts")
TTS_VOICE_DESC = os.getenv(
    "WOLOF_TTS_DESCRIPTION",
    "A clear, natural Senegalese voice speaking at a moderate pace with very good audio quality and no background noise.",
)

_asr_pipe = None
_tts_model = None
_tts_tokenizer = None
_tts_desc_tokenizer = None


def _check_auth(auth_header: Optional[str]) -> None:
    if not API_KEY:
        return
    token = (auth_header or "").replace("Bearer ", "").strip()
    if token != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def _get_asr():
    global _asr_pipe
    if _asr_pipe is None:
        from transformers import pipeline
        has_cuda = torch.cuda.is_available()
        _asr_pipe = pipeline(
            "automatic-speech-recognition",
            model=ASR_MODEL_ID,
            device=0 if has_cuda else -1,
            torch_dtype=torch.float16 if has_cuda else torch.float32,
        )
    return _asr_pipe


def _get_tts():
    global _tts_model, _tts_tokenizer, _tts_desc_tokenizer
    if _tts_model is None:
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer

        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        _tts_model = ParlerTTSForConditionalGeneration.from_pretrained(TTS_MODEL_ID).to(device)
        _tts_tokenizer = AutoTokenizer.from_pretrained(TTS_MODEL_ID)
        desc_name = getattr(_tts_model.config.text_encoder, "_name_or_path", None) or TTS_MODEL_ID
        try:
            _tts_desc_tokenizer = AutoTokenizer.from_pretrained(desc_name)
        except Exception:
            _tts_desc_tokenizer = _tts_tokenizer
    return _tts_model, _tts_tokenizer, _tts_desc_tokenizer


class TtsRequest(BaseModel):
    text: str
    language: str = "wo"


@app.on_event("startup")
async def _preload_models_bg():
    async def _warm():
        try:
            await asyncio.to_thread(_get_asr)
            await asyncio.to_thread(_get_tts)
            print("[WARMUP] ASR & TTS GalsenAI prets sur GPU.", flush=True)
        except Exception as _e:
            print(f"[WARMUP INFO] {_e}", flush=True)
            traceback.print_exc()

    asyncio.create_task(_warm())


@app.get("/health")
def health():
    return {
        "status": "ok",
        "cuda": torch.cuda.is_available(),
        "asr_loaded": _asr_pipe is not None,
        "tts_loaded": _tts_model is not None,
        "asr_model": ASR_MODEL_ID,
        "tts_model": TTS_MODEL_ID,
    }


@app.post("/asr")
async def asr(audio: UploadFile = File(...), authorization: Optional[str] = Header(None)):
    _check_auth(authorization)
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty audio")
    suffix = os.path.splitext(audio.filename or "voice.webm")[1] or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = tmp.name
    try:
        pipe = await asyncio.to_thread(_get_asr)
        res = await asyncio.to_thread(pipe, tmp_path)
        text = str((res or {}).get("text") or "").strip()
        return {"text": text}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


@app.post("/tts")
async def tts(req: TtsRequest, authorization: Optional[str] = Header(None)):
    _check_auth(authorization)
    txt = str(req.text or "").strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Empty text")
    try:
        def _synth() -> bytes:
            model, tok, desc_tok = _get_tts()
            device = next(model.parameters()).device
            input_ids = desc_tok(TTS_VOICE_DESC, return_tensors="pt").input_ids.to(device)
            prompt_ids = tok(txt, return_tensors="pt").input_ids.to(device)
            with torch.no_grad():
                generation = model.generate(input_ids=input_ids, prompt_input_ids=prompt_ids)
            audio_arr = generation.cpu().numpy().squeeze()
            buf = io.BytesIO()
            sf.write(buf, audio_arr, model.config.sampling_rate, format="WAV")
            return buf.getvalue()

        wav_bytes = await asyncio.to_thread(_synth)
        return Response(content=wav_bytes, media_type="audio/wav")
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
