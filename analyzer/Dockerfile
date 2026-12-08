FROM python:3.11-slim-bookworm@sha256:2333bd330d12de02514770b3585cad313644316047cdee24a7acfdece6de6efb
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/state/cache/hf TORCH_HOME=/state/cache/torch \
    ANALYZER_STATE=/state LIBRARY_ROOT=/library
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY analyzer ./analyzer
USER 1000:1000
EXPOSE 4535
CMD ["python", "-m", "analyzer.service"]
