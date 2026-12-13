"""
Déploiement Modal.com serverless (GPU T4 auto-scalable) pour Growth PME Wolof :
- ASR : galsenai/whisper-large-v3-wo (float16 + sdpa)
- TTS : galsenai/xTTS-v2-wolof (inference_stream + latents en cache VRAM)
Déploiement :
  python -m modal deploy wolof_gpu_server/modal_app.py
"""

import io
import os
import subprocess
import sys
from typing import Optional

import modal

ASR_MODEL_ID = "galsenai/whisper-large-v3-wo"
ASR_PROCESSOR_ID = "openai/whisper-large-v3"
XTTS_GDRIVE_ID = "1jsGAMBo354uRhwVKNnuJpLtq2uJYcVHN"
XTTS_DIR = "/opt/xtts_wolof"
WOLOF_TTS_REPO = "/opt/Wolof-TTS"
XTTS_LIB_DIR = "/opt/Wolof-TTS/notebooks/Models/xTTS v2"


def _download_models():
    """Pré-télécharge Whisper Wolof + xTTS-v2-wolof directement dans l'image Modal."""
    import gdown
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

    os.environ["USE_TF"] = "0"
    os.environ["USE_TORCH"] = "1"
    os.environ["TRANSFORMERS_NO_TF"] = "1"

    AutoProcessor.from_pretrained(ASR_PROCESSOR_ID)
    AutoModelForSpeechSeq2Seq.from_pretrained(ASR_MODEL_ID)

    if not os.path.exists(WOLOF_TTS_REPO):
        subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/Galsenaicommunity/Wolof-TTS.git", WOLOF_TTS_REPO],
            check=True,
        )
    os.makedirs(XTTS_DIR, exist_ok=True)
    zip_path = "/tmp/galsenai-xtts-wo.zip"
    gdown.download(id=XTTS_GDRIVE_ID, output=zip_path, quiet=False)
    subprocess.run(["unzip", "-q", "-o", zip_path, "-d", XTTS_DIR], check=True)
    if os.path.exists(zip_path):
        os.remove(zip_path)


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "ffmpeg", "libsndfile1", "unzip")
    .uv_pip_install(
        "fastapi[standard]==0.115.6",
        "python-multipart==0.0.17",
        "torch==2.5.1",
        "torchaudio==2.5.1",
        "transformers==4.46.1",
        "accelerate==1.1.1",
        "soundfile==0.12.1",
        "scipy==1.14.1",
        "numpy==1.26.4",
        "sentencepiece==0.2.0",
        "gdown==5.2.0",
        "num2words==0.5.13",
        "unidecode==1.3.8",
        "bangla==0.0.2",
        "bnnumerizer==0.0.2",
        "gruut==2.4.0",
        "trainer==0.0.36",
        "coqpit==0.0.17",
    )
    .env(
        {
            "USE_TF": "0",
            "USE_TORCH": "1",
            "TRANSFORMERS_NO_TF": "1",
            "TF_CPP_MIN_LOG_LEVEL": "3",
            "HF_HOME": "/root/.cache/huggingface",
            "PYTHONPATH": XTTS_LIB_DIR,
        }
    )
    .run_function(_download_models)
)

app = modal.App("growth-wolof-voice")


def _find_xtts_file(root: str, candidates: list) -> Optional[str]:
    for dirpath, _, filenames in os.walk(root):
        for c in candidates:
            if c in filenames:
                return os.path.join(dirpath, c)
    return None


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
        import numpy as np
        import soundfile as sf
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor

        if XTTS_LIB_DIR not in sys.path:
            sys.path.insert(0, XTTS_LIB_DIR)
        from TTS.tts.configs.xtts_config import XttsConfig
        from TTS.tts.models.xtts import Xtts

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

        cfg_path = _find_xtts_file(XTTS_DIR, ["config.json"])
        ckpt_path = _find_xtts_file(XTTS_DIR, ["model.pth", "best_model.pth"])
        vocab_path = _find_xtts_file(XTTS_DIR, ["vocab.json"])
        spk_path = _find_xtts_file(XTTS_DIR, ["speakers_xtts.pth"])

        config = XttsConfig()
        config.load_json(cfg_path)
        self.xtts_model = Xtts.init_from_config(config)
        self.xtts_model.load_checkpoint(
            config,
            checkpoint_path=ckpt_path,
            vocab_path=vocab_path,
            speaker_file_path=spk_path,
            use_deepspeed=False,
        )
        self.xtts_model.to(self.device)
        self.xtts_model.eval()

        ref_wav = None
        for dirpath, _, filenames in os.walk(XTTS_DIR):
            for fn in filenames:
                if fn.lower().endswith(".wav"):
                    ref_wav = os.path.join(dirpath, fn)
                    break
            if ref_wav:
                break
        if not ref_wav:
            ref_wav = os.path.join(XTTS_DIR, "_default_ref.wav")
            sf.write(ref_wav, np.zeros(24000, dtype=np.float32), 24000)

        self.gpt_cond_latent, self.speaker_embedding = self.xtts_model.get_conditioning_latents(
            audio_path=[ref_wav],
            gpt_cond_len=self.xtts_model.config.gpt_cond_len,
            max_ref_length=self.xtts_model.config.max_ref_len,
            sound_norm_refs=self.xtts_model.config.sound_norm_refs,
        )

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

        short_txt = txt[:180].rsplit(" ", 1)[0] if len(txt) > 180 else txt
        with torch.inference_mode():
            chunks = self.xtts_model.inference_stream(
                text=short_txt,
                language="en",
                gpt_cond_latent=self.gpt_cond_latent,
                speaker_embedding=self.speaker_embedding,
                stream_chunk_size=20,
                temperature=0.7,
                speed=1.05,
                enable_text_splitting=True,
            )
            wav_parts = [ch.detach().float().cpu().numpy().squeeze() for ch in chunks]
        audio_arr = np.concatenate(wav_parts) if wav_parts else np.zeros(2400, dtype=np.float32)
        peak = float(np.max(np.abs(audio_arr))) if audio_arr.size else 0.0
        if peak > 1e-6:
            audio_arr = np.clip((audio_arr / peak) * 0.92, -1.0, 1.0)
        buf = io.BytesIO()
        sf.write(buf, audio_arr, 24000, format="WAV")
        return buf.getvalue()

    @modal.asgi_app()
    def web(self):
        import asyncio
        from fastapi import FastAPI, File, Header, HTTPException, UploadFile
        from fastapi.responses import Response
        from pydantic import BaseModel

        api = FastAPI(title="Growth Wolof Voice (Modal T4 + xTTS-v2-wolof)")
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
                "tts_model": "galsenai/xTTS-v2-wolof",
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
