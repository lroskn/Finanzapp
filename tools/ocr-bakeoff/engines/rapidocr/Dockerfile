# syntax=docker/dockerfile:1
#
# RapidOCR: die PP-OCR-Modelle als ONNX, ausgeführt von onnxruntime. Der
# Favorit vor der Messung, weil er die Erkennungsqualität der Paddle-Familie
# mitbringt, ohne das Paddle-Framework zu installieren — das ist der
# Unterschied zwischen ein paar hundert MB und mehreren GB.

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# opencv (Abhängigkeit von rapidocr) braucht libglib auch in der Headless-Variante.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
      fastapi==0.115.6 \
      "uvicorn[standard]==0.34.0" \
      python-multipart==0.0.20 \
      pillow==11.0.0 \
      rapidocr-onnxruntime==1.4.4

# rapidocr hängt an 'opencv-python' — der Variante mit Qt- und X11-Bindings.
# Die will in einem Server-Container niemand: sie zieht libxcb & Co. nach, ohne
# die schon der Import scheitert, und bringt Megabyte GUI-Code mit, der nie
# ausgeführt wird. Die Headless-Variante ist API-identisch.
RUN pip uninstall -y opencv-python \
 && pip install --no-cache-dir opencv-python-headless==4.10.0.84

WORKDIR /srv
COPY server.py ./

# Modelle beim Bauen in den Image-Cache ziehen, nicht beim ersten Aufruf. Sonst
# misst der Kaltstart einen Download und nicht das Laden der Modelle.
RUN python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR()"

EXPOSE 8080
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
