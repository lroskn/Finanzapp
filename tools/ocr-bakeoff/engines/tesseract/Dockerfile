# syntax=docker/dockerfile:1
#
# Basislinie. Tesseract ist hier nicht Kandidat, sondern Maßstab: wenn ein
# neuronaler Erkenner die klassische Zeichenerkennung auf zerknitterten
# Thermobons nicht deutlich schlägt, ist er seine 2–4 GB nicht wert.
#
# Kein Orientierungserkenner (OSD) nötig: das Harness dreht das Bild selbst in
# alle vier rechten Winkel, jede Engine bekommt dieselben vier Chancen.

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# tesseract-ocr-deu ist der Punkt: das englische Standardmodell verliest
# Umlaute und die deutschen Abkürzungen auf Bons systematisch.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-deu \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
      fastapi==0.115.6 \
      "uvicorn[standard]==0.34.0" \
      python-multipart==0.0.20 \
      pytesseract==0.3.13 \
      pillow==11.0.0

WORKDIR /srv
COPY server.py ./

EXPOSE 8080
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
