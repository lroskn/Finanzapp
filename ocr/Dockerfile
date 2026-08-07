# syntax=docker/dockerfile:1
#
# Der OCR-Service. Getrennt vom App-Image, weil Torch rund 2 GB wiegt und in
# den Abhängigkeiten der FastAPI-Anwendung nichts verloren hat.
#
# Engine ist docTR — gewählt nach Messung, nicht nach Einschätzung:
# 18 von 19 Preiszeilen gegen 14 (RapidOCR, PaddleOCR) und 9 (Tesseract).
# Das Messgerüst liegt unter tools/ocr-bakeoff/ und bleibt lauffähig.

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DOCTR_CACHE_DIR=/opt/doctr-cache

# libglib: opencv-python-headless verzichtet auf die GUI-Bindings, braucht
# libglib aber weiterhin — ohne das scheitert schon der Import mit einem
# Linker-Fehler, der nach einem Python-Problem aussieht.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

# Torch ausdrücklich aus dem CPU-Index und VOR doctr. Der Standard-Wheel von
# PyPI bringt die kompletten CUDA-Bibliotheken mit — rund 2 GB, die auf diesem
# Host ohne GPU nie angefasst werden. Würde python-doctr[torch] die Auflösung
# machen, landeten sie im Image.
RUN pip install --no-cache-dir \
      --index-url https://download.pytorch.org/whl/cpu \
      torch==2.5.1 torchvision==0.20.1

RUN pip install --no-cache-dir \
      fastapi==0.115.6 \
      "uvicorn[standard]==0.34.0" \
      python-multipart==0.0.20 \
      pillow==11.0.0 \
      python-doctr==0.10.0

# doctr hängt an 'opencv-python' — der Variante mit Qt- und X11-Bindings, die in
# einem Server-Container nichts verloren hat. Die Reihenfolge ist wesentlich:
# beide Varianten installieren in dasselbe Paketverzeichnis 'cv2', ein
# nachgelagertes uninstall der GUI-Variante nimmt also auch die headless mit.
# Erst entfernen, dann headless installieren.
RUN pip uninstall -y opencv-python opencv-contrib-python \
 && pip install --no-cache-dir opencv-python-headless==4.10.0.84 \
 && python -c "import cv2; print('cv2', cv2.__version__)"

# Nicht als root. Feste UID wie im App-Image, damit Rechte über Rebuilds
# stabil bleiben.
RUN groupadd --gid 1000 app \
 && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash app

WORKDIR /srv
COPY --chown=app:app preprocess.py server.py ./

# Gewichte beim Bauen holen, damit der Kaltstart kein Herunterladen misst, und
# dem Dienstbenutzer geben — zur Laufzeit ist der Cache nur lesbar nötig.
RUN python -c "from doctr.models import ocr_predictor; ocr_predictor(pretrained=True)" \
 && chown -R app:app /opt/doctr-cache

USER app
EXPOSE 8080

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
