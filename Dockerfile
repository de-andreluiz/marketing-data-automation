# Dockerfile

FROM python:3.10-slim

# Instalar dependências do sistema
RUN apt-get update && apt-get install -y \
    cifs-utils \
    smbclient \
    locales \
    tzdata \
    curl \
    gnupg2 \
    net-tools \
    iproute2 \
    iputils-ping \
    apt-transport-https \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

RUN apt-get update -y && \
    curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg && \
    chmod a+r /usr/share/keyrings/microsoft-prod.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/11/prod bullseye main" > /etc/apt/sources.list.d/mssql-release.list && \
    apt-get update -y && \
    ACCEPT_EULA=Y apt-get install -y msodbcsql17 unixodbc-dev && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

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
