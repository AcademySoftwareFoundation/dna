# WhisperLiveKit server for in-room transcription. Transcription and speaker
# labelling both run in this one server.
#
# Installed from PyPI rather than upstream's Dockerfile, whose default build
# is CUDA. By default torch comes from the CPU index, so the image also builds
# on Apple Silicon. For an NVIDIA GPU (Linux, with the NVIDIA container
# toolkit), build with
#
#   --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu128
#
# and run the container with --gpus all. The same GPU image falls back to CPU
# when it is run without a GPU.

FROM python:3.12-slim-bookworm

ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ffmpeg \
    libsndfile1 \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -U "pip>=24"

ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir torch torchaudio --index-url "${TORCH_INDEX}"

# faster-whisper loads the CUDA libraries itself, and does not look where the
# torch wheels put them. These directories do not exist in a CPU build.
ENV LD_LIBRARY_PATH=/usr/local/lib/python3.12/site-packages/nvidia/cublas/lib:/usr/local/lib/python3.12/site-packages/nvidia/cudnn/lib

# The diarization-sortformer extra adds NVIDIA NeMo, which the default
# speaker labelling backend needs.
ARG WHISPERLIVEKIT_VERSION=0.2.28
ARG WHISPERLIVEKIT_EXTRAS=diarization-sortformer
# NeMo is pinned because WhisperLiveKit does not pin it: NeMo 3.1.0 changed
# the streaming speaker labelling in a way WhisperLiveKit 0.2.28 fails on
# ("no attribute 'spkcache_compressed'"), a second into every recording.
# Raise the two versions together.
ARG NEMO_VERSION=3.0.0
RUN pip freeze | grep -E "^(torch|torchaudio)==" > /tmp/torch-constraint.txt \
    && echo "nemo-toolkit==${NEMO_VERSION}" >> /tmp/torch-constraint.txt \
    && pip install --no-cache-dir -c /tmp/torch-constraint.txt \
        --extra-index-url "${TORCH_INDEX}" \
        "whisperlivekit[${WHISPERLIVEKIT_EXTRAS}]==${WHISPERLIVEKIT_VERSION}"

EXPOSE 8000

ENTRYPOINT ["whisperlivekit-server", "--host", "0.0.0.0", "--port", "8000"]
