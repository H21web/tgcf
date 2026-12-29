FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg mediainfo tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md ./
COPY tgcf ./tgcf
COPY streamlit_app.py ./
RUN pip install --upgrade pip && pip install .
RUN useradd --create-home tgcf && chown -R tgcf /app
USER tgcf
EXPOSE 8501
CMD ["tgcf-web"]
