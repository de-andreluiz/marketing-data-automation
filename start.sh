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

# Otimização de sistema de arquivos para cache
echo "Otimizando sistema de arquivos para cache..."
if mount | grep -q "/app/thumbnail_cache"; then
    echo "Cache montado em tmpfs... configurando..."
    # Configurar filesystem para performance
    echo 2048 > /proc/sys/vm/dirty_writeback_centisecs
    echo 60 > /proc/sys/vm/dirty_ratio
    echo 20 > /proc/sys/vm/dirty_background_ratio
fi

# Montar compartilhamento SMB
echo "Montando compartilhamento SMB..."
if [ -z "$SMB_SERVER" ] || [ -z "$SMB_SHARE" ]; then
    echo "ERRO: Variáveis de ambiente SMB_SERVER ou SMB_SHARE não definidas!"
    exit 1
fi

SMB_MOUNT_OPTIONS="username=$SMB_USERNAME,password=$SMB_PASSWORD,domain=$SMB_DOMAIN,iocharset=utf8,file_mode=0777,dir_mode=0777"

# Criar ponto de montagem se não existir
if [ ! -d /mnt/repositorio ]; then
    mkdir -p /mnt/repositorio
fi

# Tentar montar o compartilhamento SMB
echo "Tentando montar $SMB_SERVER/$SMB_SHARE em /mnt/repositorio..."
mount -t cifs //$SMB_SERVER/$SMB_SHARE /mnt/repositorio -o $SMB_MOUNT_OPTIONS

# Verificar se a montagem foi bem-sucedida
if [ $? -ne 0 ]; then
    echo "ERRO: Falha ao montar compartilhamento SMB!"
    exit 1
fi

echo "Compartilhamento montado com sucesso em /mnt/repositorio"

# Pre-caching de arquivos comuns
echo "Pré-carregando arquivos comuns..."
find /mnt/repositorio -type f -name "*.jpg" -o -name "*.jpeg" -o -name "*.png" -mtime -1 | head -n 50 > /tmp/files_to_cache.txt
cat /tmp/files_to_cache.txt | xargs -n1 cat > /dev/null 2>&1 &

# Iniciar aplicação
echo "Iniciando aplicação Flask..."
cd /app && python app.py