import os
import re
import logging
import hashlib
from pathlib import Path
from werkzeug.utils import secure_filename
from flask import abort, send_file, request, Response

logger = logging.getLogger(__name__)

def is_safe_path(base_path, requested_path, follow_symlinks=True):
    """
    Verifica se o caminho requisitado está dentro do diretório base permitido
    
    Args:
        base_path (str): O caminho base que é considerado seguro
        requested_path (str): O caminho requisitado para acessar
        follow_symlinks (bool): Se deve seguir links simbólicos ao verificar caminhos
        
    Returns:
        bool: True se o caminho é seguro, False caso contrário
    """
    base_path = os.path.abspath(os.path.realpath(base_path))
    requested_path = os.path.abspath(os.path.realpath(requested_path))
    
    try:
        base = Path(base_path)
        requested = Path(requested_path)
        
        return base == requested or base in requested.parents
    except ValueError:
        return False
    except Exception as e:
        logger.error(f"Erro ao verificar segurança de caminho: {str(e)}")
        return False

def get_safe_file_path(base_dir, requested_path):
    """
    Constrói e valida um caminho seguro para acesso a arquivos
    
    Args:
        base_dir (str): Diretório base seguro
        requested_path (str): Caminho requisitado pelo usuário
        
    Returns:
        str: Caminho absoluto seguro ou None se o caminho for inválido
    """
    try:

        if '..' in requested_path:
            logger.warning(f"Tentativa de path traversal detectada: {requested_path}")
            return None
            
        clean_path = os.path.normpath(requested_path.replace('\\', '/'))
        
        full_path = os.path.join(base_dir, clean_path)
        
        full_path = os.path.normpath(full_path)
        
        if not os.path.exists(full_path):
            logger.warning(f"Caminho não existe: {full_path}")
            return None
            
        if not is_safe_path(base_dir, full_path):
            logger.warning(f"Caminho fora do diretório base: {full_path}")
            return None
            
        return full_path
    except Exception as e:
        logger.error(f"Erro ao obter caminho seguro: {str(e)}")
        return None

def safe_send_file(repo_dir=None, relative_path=None, absolute_path=None, as_attachment=True, cache_timeout=None, mimetype=None):
    """
    Envia um arquivo garantindo que o caminho é seguro
    
    Pode ser chamado de duas formas:
    1. safe_send_file(repo_dir, relative_path, as_attachment=True/False)
    2. safe_send_file(absolute_path=path_to_file, as_attachment=True/False)
    """
    try:
        # Compatibilidade com chamadas antigas
        if repo_dir and relative_path and not absolute_path:
            file_path = get_safe_file_path(repo_dir, relative_path)
        else:
            file_path = absolute_path if absolute_path else get_safe_file_path(repo_dir, relative_path)
        
        if not file_path:
            logger.warning(f"Arquivo não encontrado: repo_dir={repo_dir}, relative_path={relative_path}, absolute_path={absolute_path}")
            abort(404)
            
        if not os.path.exists(file_path):
            logger.warning(f"Arquivo não existe fisicamente: {file_path}")
            abort(404)
            
        if not (os.path.isfile(file_path) and is_safe_path(repo_dir if repo_dir else os.path.dirname(file_path), file_path)):
            logger.warning(f"Tentativa de acesso a arquivo não autorizado: {file_path}")
            abort(403, "Acesso não autorizado a este arquivo.")
        
        filename = os.path.basename(file_path)
        
        # Processamento especial para streaming de vídeo
        if request and request.headers.get('Range') and mimetype and mimetype.startswith('video'):
            # Implementação otimizada de streaming parcial para vídeos
            return send_chunked_file(file_path, mimetype)
            
        # Opções adicionais para o send_file
        send_file_options = {
            'as_attachment': as_attachment
        }
        
        # Adicionar mimetype se fornecido
        if mimetype:
            send_file_options['mimetype'] = mimetype
            
        # Adicionar cache_timeout se fornecido
        if cache_timeout:
            send_file_options['cache_timeout'] = cache_timeout
            
        # Adicionar o nome do arquivo se for download
        if as_attachment:
            send_file_options['download_name'] = filename
            
        return send_file(file_path, **send_file_options)
            
    except Exception as e:
        logger.error(f"Erro ao enviar arquivo {file_path if 'file_path' in locals() else 'desconhecido'}: {str(e)}")
        abort(500, f"Erro ao processar arquivo: {str(e)}")

def send_chunked_file(file_path, mimetype):
    """
    Implementação otimizada de streaming parcial para vídeos e áudios
    com chunks maiores e melhores cabeçalhos de cache
    """
    import hashlib
    from flask import Response, request
    
    file_size = os.path.getsize(file_path)
    range_header = request.headers.get('Range', None)
    
    if not range_header:
        # Se não há cabeçalho Range, enviar o arquivo completo com cabeçalhos de cache
        response = send_file(
            file_path, 
            mimetype=mimetype,
            as_attachment=False
        )
        response.headers['Accept-Ranges'] = 'bytes'
        response.headers['Content-Length'] = file_size
        response.headers['Cache-Control'] = 'public, max-age=3600'
        return response
        
    # Parse do cabeçalho Range
    byte_start, byte_end = parse_range_header(range_header, file_size)
    byte_range = byte_end - byte_start + 1
    
    # Leitura e envio do chunk solicitado
    with open(file_path, 'rb') as f:
        f.seek(byte_start)
        data = f.read(byte_range)
        
    response = Response(
        data,
        206,
        mimetype=mimetype,
        direct_passthrough=True
    )
    
    response.headers['Content-Range'] = f'bytes {byte_start}-{byte_end}/{file_size}'
    response.headers['Accept-Ranges'] = 'bytes'
    response.headers['Content-Length'] = str(byte_range)
    response.headers['Cache-Control'] = 'public, max-age=3600'
    response.headers['ETag'] = generate_etag(file_path)
    
    return response

def parse_range_header(range_header, file_size):
    """Parse o cabeçalho HTTP Range para streaming parcial"""
    # Tamanho máximo de chunk para envio - 2MB para melhor desempenho
    MAX_CHUNK_SIZE = 2 * 1024 * 1024
    
    try:
        range_match = re.match(r'bytes=(\d+)-(\d*)', range_header)
        if not range_match:
            return 0, file_size - 1
            
        byte_start = int(range_match.group(1))
        
        # Se o fim não for especificado, usar o chunk máximo ou fim do arquivo
        if range_match.group(2):
            byte_end = min(int(range_match.group(2)), file_size - 1)
        else:
            byte_end = min(byte_start + MAX_CHUNK_SIZE - 1, file_size - 1)
            
        return byte_start, byte_end
    except:
        return 0, file_size - 1
        
def generate_etag(file_path):
    """Gera um ETag para o arquivo baseado no caminho e data de modificação"""
    last_modified = os.path.getmtime(file_path)
    return hashlib.md5(f"{file_path}:{last_modified}".encode()).hexdigest() 