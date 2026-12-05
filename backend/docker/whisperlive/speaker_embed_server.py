"""Voice embedding service for DNA in-room speaker detection.

DNA decides who is speaking itself (see ``dna/in_room/speakers.py``); this
service only turns a few seconds of audio into the embedding vector those
decisions are made from. It runs from the same image as WhisperLive because
that image already carries torch and pyannote.audio.

    POST /embed   body: raw 16 kHz mono little-endian float32 PCM
                  -> {"embedding": [...]}   (unit length)
    GET  /health  -> {"status": "ok", "model": "..."}

Nothing is stored: audio is embedded in memory and dropped, and the embedding
goes back to the caller. Requests are not logged.
"""

import argparse
import os
import threading

import numpy as np
import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Request

SAMPLE_RATE = 16000
# Below this there is too little voice for a meaningful embedding.
MIN_SECONDS = 0.5
# A segment is a sentence or two; refuse anything implausibly large.
MAX_SECONDS = 60.0
MODEL_NAME = os.getenv(
    "SPEAKER_EMBEDDING_MODEL", "pyannote/wespeaker-voxceleb-resnet34-LM"
)

app = FastAPI(title="DNA speaker embedding", docs_url=None, redoc_url=None)
_inference = None
_lock = threading.Lock()


def _load():
    global _inference
    if _inference is None:
        from pyannote.audio import Inference, Model

        model = Model.from_pretrained(MODEL_NAME)
        _inference = Inference(model, window="whole", device=torch.device("cpu"))
    return _inference


@app.on_event("startup")
def _startup() -> None:
    _load()


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": MODEL_NAME}


@app.post("/embed")
async def embed(request: Request) -> dict:
    body = await request.body()
    if len(body) % 4:
        raise HTTPException(status_code=400, detail="Body must be float32 PCM.")
    audio = np.frombuffer(body, dtype="<f4")
    seconds = audio.size / SAMPLE_RATE
    if seconds < MIN_SECONDS:
        raise HTTPException(status_code=422, detail="Audio is too short to embed.")
    if seconds > MAX_SECONDS:
        raise HTTPException(status_code=413, detail="Audio is too long.")
    if not np.all(np.isfinite(audio)):
        raise HTTPException(status_code=400, detail="Audio contains invalid samples.")

    waveform = torch.from_numpy(audio.copy()).unsqueeze(0)
    with _lock:
        vector = np.asarray(
            _load()({"waveform": waveform, "sample_rate": SAMPLE_RATE})
        ).reshape(-1)
    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm == 0:
        raise HTTPException(status_code=422, detail="Audio could not be embedded.")
    return {"embedding": (vector / norm).astype(float).tolist()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=9100)
    args = parser.parse_args()
    # access_log off: one line per segment would be a timeline of who spoke.
    uvicorn.run(app, host=args.host, port=args.port, access_log=False)
