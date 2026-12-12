"""
Microservice GPU Wolof (ASR + TTS GalsenAI) prêt à déployer sur RunPod / Google Colab / HuggingFace Spaces.
Endpoints exposés pour Growth PME :
- POST /asr : transcrit un audio (webm/ogg/mp4/wav) via un modèle ASR Wolof (Whisper fine-tuné GalsenAI)
- POST /tts : synthétise une voix wolof naturelle via galsenai/xTTS-v2-wolof
"""

import io
import os
import tempfile
from typing import Optional

import torch
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

app = FastAPI(title="Growth Wolof GPU Voice Server (GalsenAI)")

API_KEY = (os.getenv("WOLOF_API_KEY") or "").strip()
ASR_MODEL_ID = os.getenv("WOLOF_ASR_MODEL", "galsenai/wolof-asr-whisper-small")
TTS_MODEL_ID = os.getenv("WOLOF_TTS_MODEL", "galsenai/xTTS-v2-wolof")
SPEAKER_WAV = os.getenv("WOLOF_SPEAKER_WAV", "").strip()

_asr_pipe = None
_tts_model = None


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
        device = 0 if torch.cuda.is_available() else -1
        _asr_pipe = pipeline("automatic-speech-recognition", model=ASR_MODEL_ID, device=device)
    return _asr_pipe


def _get_tts():
    global _tts_model
    if _tts_model is None:
        from TTS.api import TTS
        device = "cuda" if torch.cuda.is_available() else "cpu"
        _tts_model = TTS(TTS_MODEL_ID).to(device)
    return _tts_model


class TtsRequest(BaseModel):
    text: str
    language: str = "wo"


@app.on_event("startup")
async def _preload_models_bg():
    import asyncio
    async def _warm():
        try:
            await asyncio.to_thread(_get_asr)
            await asyncio.to_thread(_get_tts)
        except Exception as _e:
            print(f"[WARMUP INFO] {_e}")
    asyncio.create_task(_warm())


@app.get("/health")
def health():
    return {
        "status": "ok",
        "cuda": torch.cuda.is_available(),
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
        pipe = _get_asr()
        res = pipe(tmp_path)
        text = str((res or {}).get("text") or "").strip()
        return {"text": text}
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
    model = _get_tts()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        out_path = tmp.name
    try:
        kwargs = {"text": txt, "file_path": out_path, "language": req.language or "wo"}
        if SPEAKER_WAV and os.path.exists(SPEAKER_WAV):
            kwargs["speaker_wav"] = SPEAKER_WAV
        model.tts_to_file(**kwargs)
        with open(out_path, "rb") as f:
            wav_bytes = f.read()
        return Response(content=wav_bytes, media_type="audio/wav")
    finally:
        try:
            os.remove(out_path)
        except OSError:
            pass
