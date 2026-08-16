#!/bin/bash
set -e

echo "Iniciando aplicação Flask..."

# Verificar diretório de cache de miniaturas
echo "Verificando diretório de cache..."
if [ ! -d /app/thumbnail_cache ]; then
    mkdir -p /app/thumbnail_cache
    chmod 777 /app/thumbnail_cache
fi

# Limpar cache antigo
echo "Limpando cache antigo..."
find /app/thumbnail_cache -type f -mtime +30 -delete

# Verificar diretório de logs
echo "Verificando diretório de logs..."
if [ ! -d /app/logs ]; then
    mkdir -p /app/logs
    chmod 755 /app/logs
fi

# Verificar diretório da aplicação
echo "Verificando estrutura da aplicação..."
if [ ! -d /app/app ]; then
    echo "ERRO: Diretório /app/app não encontrado!"
    exit 1
fi

# Verificar diretório do repositório de arquivos (montado via volume local em dev)
echo "Verificando diretório do repositório de arquivos..."
if [ ! -d /mnt/repositorio ]; then
    echo "ERRO: /mnt/repositorio não encontrado! Verifique o volume montado no docker-compose.yml."
    exit 1
fi

# Iniciar aplicação
echo "Iniciando aplicação Flask..."
cd /app && python app.py
