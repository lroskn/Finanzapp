# syntax=docker/dockerfile:1
#
# PaddleOCR mit dem vollen Paddle-Framework. Dieselben PP-OCR-Modelle wie
# RapidOCR, aber über die Original-Laufzeit statt über onnxruntime. Die
# interessante Frage ist deshalb nicht "erkennt es besser?", sondern ob die
# Original-Laufzeit ihre Größe gegenüber dem ONNX-Export rechtfertigt.
#
# Vorgeschichte, damit sie niemand zweimal durchläuft: paddlepaddle 2.6.2
# segfaultet auf diesem Host bereits bei 'import paddle' — unter Python 3.12
# wie unter 3.11, mit numpy<2 wie mit numpy 2, und nicht mangels AVX (der
# i3-9100 hat avx und avx2). Deshalb die 3.x-Reihe, die eine andere API hat.
#
# Und: paddleocr 3.x lädt seine Modelle über paddlex, dessen OCR-Abhängigkeiten
# in einem Extra stecken. Ohne "paddlex[ocr]" baut das Image durch und stirbt
# erst beim ersten Konstruktoraufruf zur Laufzeit.

FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    OMP_NUM_THREADS=4

# libgl1 gehört hier dazu, anders als bei den übrigen Kandidaten: paddlex prüft
# seine OCR-Extras über die Importierbarkeit von opencv-contrib-python, also der
# Variante mit GUI-Bindings. Sie gegen opencv-python-headless zu tauschen — wie
# bei rapidocr und docTR — lässt den Konstruktor mit "requires additional
# dependencies" abbrechen. Das Bild wird dadurch größer, und das ist eine
# Eigenschaft des Kandidaten, keine Nachlässigkeit hier.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 libgl1 \
 && rm -rf /var/lib/apt/lists/*

# setuptools ausdrücklich: paddle importiert es zur Laufzeit
# (paddle.utils.cpp_extension), und seit Python 3.12 ist es in den slim-Images
# nicht mehr vorinstalliert.
RUN pip install --no-cache-dir \
      fastapi==0.115.6 \
      "uvicorn[standard]==0.34.0" \
      python-multipart==0.0.20 \
      pillow==11.0.0 \
      setuptools \
      paddlepaddle==3.0.0 \
      paddleocr==3.0.0 \
      "paddlex[ocr]==3.0.0"

WORKDIR /srv
COPY server.py ./

# Modelle beim Bauen holen, damit der gemessene Kaltstart das Laden misst und
# nicht einen Download.
RUN python -c "from paddleocr import PaddleOCR; PaddleOCR(lang='german', use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=True)"

EXPOSE 8080
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
