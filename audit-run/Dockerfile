FROM python:3.11-slim

# Asennetaan git ja ssh, joita tarvitaan repositorion kloonaamiseen ja pushaamiseen
RUN apt-get update && apt-get install -y git openssh-client && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Kopioidaan ja asennetaan riippuvuudet
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Kopioidaan suoritettava koodi
COPY main.py .

CMD ["python", "main.py"]
