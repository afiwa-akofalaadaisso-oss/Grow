# Growth — Image Docker Officielle SaaS Production (24h/24 - 7j/7)
# Conforme pour Render.com, Railway.app, Fly.io, AWS ECS ou VPS Linux

FROM python:3.11-slim-bookworm

# Éviter l'écriture de bytecode et forcer le flush stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PORT=8000
ENV TZ=Africa/Dakar

# Installation des dépendances système (ffmpeg audio + bibliothèques Pango/Cairo/GDK-PixBuf pour WeasyPrint HTML->PDF)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    curl \
    tzdata \
    fonts-dejavu-core \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libpangocairo-1.0-0 \
    libcairo2 \
    libgdk-pixbuf2.0-0 \
    libffi-dev \
    shared-mime-info \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copie et installation des dépendances Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copie du code source complet
COPY . .

# Exposition du port HTTP
EXPOSE 8000

# Commande de démarrage avec support dynamique du port Cloud ($PORT)
# 1 worker async FastAPI/Uvicorn : garantit l'unicité des verrous médias, buffers d'albums (Recto+Verso, NINEA+RCCM, MacroDroid), déduplication WhatsApp et tâches planifiées
CMD ["sh", "-c", "python -m uvicorn chat_grow.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]

