"""
Microservice GPU Wolof (ASR + TTS GalsenAI publics) prêt à déployer sur Google Colab / RunPod / HF Spaces.
Endpoints exposés pour Growth PME :
- POST /asr : transcrit un audio (webm/ogg/mp4/wav) via galsenai/whisper-large-v3-wo
- POST /tts : synthétise une voix wolof naturelle via galsenai/wolof-tts (Parler-TTS)
"""

import asyncio
import io
import os
import subprocess
import traceback
from typing import Optional

os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_TORCH", "1")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

import numpy as np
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

_asr_model = None
_asr_processor = None
_tts_model = None
_tts_tokenizer = None
_tts_desc_inputs = None


def _check_auth(auth_header: Optional[str]) -> None:
    if not API_KEY:
        return
    token = (auth_header or "").replace("Bearer ", "").strip()
    if token != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def _decode_audio_16k(raw: bytes) -> np.ndarray:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "1", "-ar", "16000", "pipe:1"],
        input=raw,
        capture_output=True,
        check=True,
    )
    return np.frombuffer(proc.stdout, dtype=np.float32)


def _get_asr():
    global _asr_model, _asr_processor
    if _asr_model is None:
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        has_cuda = torch.cuda.is_available()
        if has_cuda:
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.benchmark = True
        dtype = torch.float16 if has_cuda else torch.float32
        device = "cuda:0" if has_cuda else "cpu"
        try:
            _asr_processor = AutoProcessor.from_pretrained(ASR_MODEL_ID)
        except Exception:
            _asr_processor = AutoProcessor.from_pretrained("openai/whisper-large-v3")
        try:
            _asr_model = AutoModelForSpeechSeq2Seq.from_pretrained(
                ASR_MODEL_ID, torch_dtype=dtype, attn_implementation="sdpa"
            ).to(device)
        except Exception:
            _asr_model = AutoModelForSpeechSeq2Seq.from_pretrained(ASR_MODEL_ID, torch_dtype=dtype).to(device)
        _asr_model.eval()
    return _asr_model, _asr_processor


def _get_tts():
    global _tts_model, _tts_tokenizer, _tts_desc_inputs
    if _tts_model is None:
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoTokenizer

        has_cuda = torch.cuda.is_available()
        device = "cuda:0" if has_cuda else "cpu"
        dtype = torch.float16 if has_cuda else torch.float32
        try:
            _tts_model = ParlerTTSForConditionalGeneration.from_pretrained(
                TTS_MODEL_ID, torch_dtype=dtype, attn_implementation="sdpa"
            ).to(device)
        except Exception:
            _tts_model = ParlerTTSForConditionalGeneration.from_pretrained(
                TTS_MODEL_ID, torch_dtype=dtype
            ).to(device)
        _tts_model.eval()
        _tts_tokenizer = AutoTokenizer.from_pretrained(TTS_MODEL_ID, use_fast=False)
        desc_name = getattr(_tts_model.config.text_encoder, "_name_or_path", None) or TTS_MODEL_ID
        try:
            desc_tok = AutoTokenizer.from_pretrained(desc_name, use_fast=False)
        except Exception:
            desc_tok = _tts_tokenizer
        _tts_desc_inputs = desc_tok(TTS_VOICE_DESC, return_tensors="pt").to(device)
    return _tts_model, _tts_tokenizer, _tts_desc_inputs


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
        "asr_loaded": _asr_model is not None,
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
    try:
        def _transcribe() -> str:
            model, processor = _get_asr()
            samples = _decode_audio_16k(raw)
            if samples.size == 0:
                return ""
            device = next(model.parameters()).device
            dtype = next(model.parameters()).dtype
            inputs = processor(samples, sampling_rate=16000, return_tensors="pt")
            input_features = inputs.input_features.to(device=device, dtype=dtype)
            with torch.inference_mode():
                predicted_ids = model.generate(input_features, num_beams=1, max_new_tokens=128)
            return processor.batch_decode(predicted_ids, skip_special_tokens=True)[0].strip()

        text = await asyncio.to_thread(_transcribe)
        return {"text": text}
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/tts")
async def tts(req: TtsRequest, authorization: Optional[str] = Header(None)):
    _check_auth(authorization)
    txt = str(req.text or "").strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Empty text")
    try:
        def _synth() -> bytes:
            model, tok, desc_inputs = _get_tts()
            device = next(model.parameters()).device
            short_txt = txt[:130].rsplit(" ", 1)[0] if len(txt) > 130 else txt
            prompt = tok(short_txt, return_tensors="pt").to(device)
            max_toks = min(max(len(short_txt) * 3, 120), 260)
            with torch.inference_mode():
                generation = model.generate(
                    input_ids=desc_inputs.input_ids,
                    attention_mask=desc_inputs.attention_mask,
                    prompt_input_ids=prompt.input_ids,
                    prompt_attention_mask=prompt.attention_mask,
                    max_new_tokens=max_toks,
                )
            audio_arr = generation.float().cpu().numpy().squeeze()
            peak = float(np.max(np.abs(audio_arr))) if audio_arr.size else 0.0
            if peak > 1e-6:
                audio_arr = np.clip((audio_arr / peak) * 0.92, -1.0, 1.0)
            buf = io.BytesIO()
            sf.write(buf, audio_arr, model.config.sampling_rate, format="WAV")
            return buf.getvalue()

        wav_bytes = await asyncio.to_thread(_synth)
        return Response(content=wav_bytes, media_type="audio/wav")
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
