"""
Déploiement Modal.com serverless (GPU T4 auto-scalable) pour Growth PME Wolof (ASR + TTS GalsenAI).
Déploiement :
  pip install modal
  modal setup
  modal deploy wolof_gpu_server/modal_app.py
"""

import io
import os
import subprocess
from typing import Optional

import modal

ASR_MODEL_ID = "galsenai/whisper-large-v3-wo"
ASR_PROCESSOR_ID = "openai/whisper-large-v3"
TTS_MODEL_ID = "galsenai/wolof-tts"
TTS_VOICE_DESC = (
    "A clear, natural Senegalese voice speaking at a moderate pace "
    "with very good audio quality and no background noise."
)


def _download_models():
    """Pré-télécharge tous les poids et tokenizers dans l'image Modal pour un cold start quasi instantané."""
    os.environ["USE_TF"] = "0"
    os.environ["USE_TORCH"] = "1"
    os.environ["TRANSFORMERS_NO_TF"] = "1"

    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, AutoTokenizer

    AutoProcessor.from_pretrained(ASR_PROCESSOR_ID)
    AutoModelForSpeechSeq2Seq.from_pretrained(ASR_MODEL_ID)

    tts_model = ParlerTTSForConditionalGeneration.from_pretrained(TTS_MODEL_ID)
    AutoTokenizer.from_pretrained(TTS_MODEL_ID, use_fast=False)
    desc_name = getattr(tts_model.config.text_encoder, "_name_or_path", None) or TTS_MODEL_ID
    try:
        AutoTokenizer.from_pretrained(desc_name, use_fast=False)
    except Exception:
        pass


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "ffmpeg", "libsndfile1")
    .uv_pip_install(
        "fastapi[standard]==0.115.6",
        "python-multipart==0.0.17",
        "torch==2.5.1",
        "torchaudio==2.5.1",
        "transformers==4.46.1",
        "accelerate==1.1.1",
        "soundfile==0.12.1",
        "numpy==1.26.4",
        "sentencepiece==0.2.0",
        "parler-tts @ git+https://github.com/huggingface/parler-tts.git",
    )
    .env(
        {
            "USE_TF": "0",
            "USE_TORCH": "1",
            "TRANSFORMERS_NO_TF": "1",
            "TF_CPP_MIN_LOG_LEVEL": "3",
            "HF_HOME": "/root/.cache/huggingface",
        }
    )
    .run_function(_download_models)
)

app = modal.App("growth-wolof-voice")


@app.cls(
    image=image,
    gpu="T4",
    scaledown_window=30,
    max_containers=5,
)
@modal.concurrent(max_inputs=4)
class WolofVoiceService:
    @modal.enter()
    def load_models(self):
        import torch
        from parler_tts import ParlerTTSForConditionalGeneration
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, AutoTokenizer

        if torch.cuda.is_available():
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.benchmark = True
            self.device = "cuda:0"
            self.dtype = torch.float16
        else:
            self.device = "cpu"
            self.dtype = torch.float32

        self.asr_processor = AutoProcessor.from_pretrained(ASR_PROCESSOR_ID)
        try:
            self.asr_model = AutoModelForSpeechSeq2Seq.from_pretrained(
                ASR_MODEL_ID, torch_dtype=self.dtype, attn_implementation="sdpa"
            ).to(self.device)
        except Exception:
            self.asr_model = AutoModelForSpeechSeq2Seq.from_pretrained(
                ASR_MODEL_ID, torch_dtype=self.dtype
            ).to(self.device)
        self.asr_model.eval()

        try:
            self.tts_model = ParlerTTSForConditionalGeneration.from_pretrained(
                TTS_MODEL_ID, torch_dtype=self.dtype, attn_implementation="sdpa"
            ).to(self.device)
        except Exception:
            self.tts_model = ParlerTTSForConditionalGeneration.from_pretrained(
                TTS_MODEL_ID, torch_dtype=self.dtype
            ).to(self.device)
        self.tts_model.eval()

        self.tts_tokenizer = AutoTokenizer.from_pretrained(TTS_MODEL_ID, use_fast=False)
        desc_name = getattr(self.tts_model.config.text_encoder, "_name_or_path", None) or TTS_MODEL_ID
        try:
            desc_tok = AutoTokenizer.from_pretrained(desc_name, use_fast=False)
        except Exception:
            desc_tok = self.tts_tokenizer
        self.desc_inputs = desc_tok(TTS_VOICE_DESC, return_tensors="pt").to(self.device)

    def _transcribe_sync(self, raw: bytes) -> str:
        import numpy as np
        import torch

        proc = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", "pipe:0",
                "-f", "f32le", "-acodec", "pcm_f32le",
                "-ac", "1", "-ar", "16000", "pipe:1",
            ],
            input=raw,
            capture_output=True,
            check=True,
        )
        samples = np.frombuffer(proc.stdout, dtype=np.float32)
        if samples.size == 0:
            return ""
        inputs = self.asr_processor(samples, sampling_rate=16000, return_tensors="pt")
        input_features = inputs.input_features.to(device=self.device, dtype=self.dtype)
        with torch.inference_mode():
            predicted_ids = self.asr_model.generate(
                input_features, num_beams=1, max_new_tokens=128
            )
        return self.asr_processor.batch_decode(predicted_ids, skip_special_tokens=True)[0].strip()

    def _synth_sync(self, txt: str) -> bytes:
        import numpy as np
        import soundfile as sf
        import torch

        short_txt = txt[:130].rsplit(" ", 1)[0] if len(txt) > 130 else txt
        prompt = self.tts_tokenizer(short_txt, return_tensors="pt").to(self.device)
        max_toks = min(max(len(short_txt) * 3, 120), 260)
        with torch.inference_mode():
            generation = self.tts_model.generate(
                input_ids=self.desc_inputs.input_ids,
                attention_mask=self.desc_inputs.attention_mask,
                prompt_input_ids=prompt.input_ids,
                prompt_attention_mask=prompt.attention_mask,
                max_new_tokens=max_toks,
            )
        audio_arr = generation.float().cpu().numpy().squeeze()
        peak = float(np.max(np.abs(audio_arr))) if audio_arr.size else 0.0
        if peak > 1e-6:
            audio_arr = np.clip((audio_arr / peak) * 0.92, -1.0, 1.0)
        buf = io.BytesIO()
        sf.write(buf, audio_arr, self.tts_model.config.sampling_rate, format="WAV")
        return buf.getvalue()

    @modal.asgi_app()
    def web(self):
        import asyncio
        from fastapi import FastAPI, File, Header, HTTPException, UploadFile
        from fastapi.responses import Response
        from pydantic import BaseModel

        api = FastAPI(title="Growth Wolof Voice (Modal T4)")
        api_key = (os.getenv("WOLOF_API_KEY") or "grow_wolof_secret_2026").strip()

        def _check_auth(auth_header: Optional[str]) -> None:
            if not api_key:
                return
            token = (auth_header or "").replace("Bearer ", "").strip()
            if token != api_key:
                raise HTTPException(status_code=401, detail="Invalid API key")

        class TtsRequest(BaseModel):
            text: str
            language: str = "wo"

        @api.get("/health")
        def health():
            return {
                "status": "ok",
                "provider": "modal",
                "gpu": "T4",
                "asr_model": ASR_MODEL_ID,
                "tts_model": TTS_MODEL_ID,
            }

        @api.post("/asr")
        async def asr(audio: UploadFile = File(...), authorization: Optional[str] = Header(None)):
            _check_auth(authorization)
            raw = await audio.read()
            if not raw:
                raise HTTPException(status_code=400, detail="Empty audio")
            text = await asyncio.to_thread(self._transcribe_sync, raw)
            return {"text": text}

        @api.post("/tts")
        async def tts(req: TtsRequest, authorization: Optional[str] = Header(None)):
            _check_auth(authorization)
            txt = str(req.text or "").strip()
            if not txt:
                raise HTTPException(status_code=400, detail="Empty text")
            wav_bytes = await asyncio.to_thread(self._synth_sync, txt)
            return Response(content=wav_bytes, media_type="audio/wav")

        return api
