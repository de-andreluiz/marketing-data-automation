# Dockerfile

FROM python:3.10-slim

# Instalar dependências do sistema
RUN apt-get update && apt-get install -y \
    locales \
    tzdata \
    curl \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN echo "pt_BR.UTF-8 UTF-8" >> /etc/locale.gen && \
    locale-gen && \
    update-locale LANG=pt_BR.UTF-8 LC_ALL=pt_BR.UTF-8

ENV TZ=America/Sao_Paulo
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

ENV LANG pt_BR.UTF-8
ENV LC_ALL pt_BR.UTF-8
ENV PYTHONIOENCODING utf-8

WORKDIR /app

COPY requirements.txt .

RUN pip install --upgrade pip

RUN pip install --no-cache-dir -r requirements.txt

# Copiar todos os arquivos necessários
COPY app/ ./app/
COPY app.py .
COPY start.sh .
RUN chmod +x start.sh

COPY templates/ ./templates/
COPY static/ ./static/

RUN mkdir -p /app/logs
RUN chmod 755 /app/logs

RUN mkdir -p /app/thumbnail_cache
RUN chmod 777 /app/thumbnail_cache

RUN mkdir -p /mnt/repositorio

EXPOSE 5000

CMD ["/app/start.sh"]
