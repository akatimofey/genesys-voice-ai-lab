FROM python:3.12.16-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
    libc-bin=2.41-12+deb13u6 libc6=2.41-12+deb13u6 \
    libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
    openssl-provider-legacy=3.5.10-1~deb13u1 libzstd1=1.5.7+dfsg-1+deb13u1 \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.lock .
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock \
 && python -m pip uninstall -y pip

COPY src/ src/
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["python", "-m", "voice_ai_lab"]
CMD ["--config", "/etc/voice-ai-lab/active.toml", "--bind", "0.0.0.0", "--container-local"]
