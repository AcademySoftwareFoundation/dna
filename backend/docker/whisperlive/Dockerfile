# CPU-only WhisperLive for browser-extension transcription.
#
# ghcr.io/collabora/whisperlive-cpu is amd64-only; hwdsl2/whisper-live-server
# arm64 images crash loading CUDA libraries on Apple Silicon. This follows
# Collabora's docker/Dockerfile.cpu and builds natively on arm64 and amd64.

FROM python:3.10-bookworm

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    portaudio19-dev \
    git \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -U "pip>=24"

WORKDIR /app

RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

ARG WHISPERLIVE_REF=main
RUN git clone --depth 1 --branch "${WHISPERLIVE_REF}" https://github.com/collabora/WhisperLive.git /tmp/whisperlive \
    && cp -r /tmp/whisperlive/whisper_live /app/whisper_live \
    && cp /tmp/whisperlive/run_server.py /app/run_server.py \
    && pip install --no-cache-dir -r /tmp/whisperlive/requirements/server.txt \
    && rm -rf /tmp/whisperlive

# Speaker detection for in-room transcription ("Speaker 1", "Speaker 2").
# WhisperLive's diarizer needs pyannote.audio, which its server requirements
# leave out. torch is pinned to the CPU build installed above so pip does not
# swap in a CUDA build. The voice model is fetched here rather than on the
# first recording; it is a public model and needs no Hugging Face account.
# Build with --build-arg WHISPERLIVE_SPEAKER_DETECTION=false for a smaller
# image; DNA then labels every in-room segment "Speaker".
ARG WHISPERLIVE_SPEAKER_DETECTION=true
ARG WHISPERLIVE_SPEAKER_MODEL=pyannote/wespeaker-voxceleb-resnet34-LM
RUN if [ "${WHISPERLIVE_SPEAKER_DETECTION}" = "true" ]; then \
        pip freeze | grep -E "^torch==" > /tmp/torch-constraint.txt \
        && pip install --no-cache-dir -c /tmp/torch-constraint.txt \
            --extra-index-url https://download.pytorch.org/whl/cpu \
            pyannote.audio \
        && rm /tmp/torch-constraint.txt \
        && python -c "from pyannote.audio import Model; Model.from_pretrained('${WHISPERLIVE_SPEAKER_MODEL}')"; \
    fi

# Voice embedding service used by DNA's own speaker detection (see
# speaker_embed_server.py). Started as a second container from this image.
COPY speaker_embed_server.py /app/speaker_embed_server.py

EXPOSE 9090 9100

CMD ["python", "run_server.py", "--port", "9090", "--backend", "faster_whisper"]
