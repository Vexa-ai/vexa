# syntax=docker/dockerfile:1.27@sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e
# Transcription worker (GPU) — faster-whisper / CTranslate2 on CUDA. CTranslate2 ships its own
# CUDA support (no PyTorch); the cuda-cudnn runtime base provides the libs. Build context is the
# carve root (compose `context: ../..`) to match the other core services.
FROM nvidia/cuda:12.3.2-cudnn9-runtime-ubuntu22.04@sha256:fa44193567d1908f7ca1f3abf8623ce9c63bc8cba7bcfdb32702eb04d326f7a8

ENV DEBIAN_FRONTEND=noninteractive \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON=3.12 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PATH=/opt/venv/bin:$PATH \
    DEVICE=cuda

# `apt-get upgrade` takes Ubuntu's security updates since the base image was made, from Ubuntu's own
# archive only, so NVIDIA's packages stay as the base pins them.
# The base's own apt and GnuPG read the first package lists, so these come over https.
RUN sed -i 's|http://|https://|' /etc/apt/sources.list \
    && apt-get update -o Acquire::http::AllowRedirect=false \
    && apt-get upgrade -o Acquire::http::AllowRedirect=false -y --no-install-recommends \
         -o Dir::Etc::sourcelist=/etc/apt/sources.list -o Dir::Etc::sourceparts=/dev/null \
    && apt-get install -o Acquire::http::AllowRedirect=false -y --no-install-recommends \
        python3 python3-pip curl libsndfile1 ffmpeg \
    && rm -rf /var/lib/apt/lists/*
RUN pip3 install --no-cache-dir uv==0.13.4
# The cuda base ships system python 3.10, but faster-whisper's onnxruntime needs cp311+.
# uv fetches a managed CPython 3.12 (UV_PYTHON) and builds /opt/venv on it.
# uv installs the packages, so the pip inside its CPython is not needed.
RUN uv python install 3.12 \
    && rm -r "$(uv python find --managed-python 3.12 | xargs readlink -f | xargs dirname)"/../lib/python3.12/site-packages/pip*

WORKDIR /app

COPY meetings/transcription/pyproject.toml meetings/transcription/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

COPY meetings/transcription/vexa_transcription ./vexa_transcription
COPY meetings/shared/library/vexa_shared ./vexa_shared
RUN mkdir -p /app/models

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

EXPOSE 8000
CMD ["python", "-m", "vexa_transcription"]
