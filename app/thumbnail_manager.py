import os
import json
import hashlib
import shutil
import subprocess
import threading
import time
from flask import send_file, abort, request
from app.secure_logging import app_logger
from app.file_security import safe_send_file
from app.config import (THUMBNAIL_CACHE_DIR, THUMBNAIL_SIZE,
                        THUMBNAIL_QUALITY, THUMBNAIL_CACHE_DAYS,
                        PREGENERATE_THUMBNAILS)

# Cache em memória para thumbnails frequentemente acessados
# Estrutura: {hash_path: {'data': bytes_data, 'last_access': timestamp, 'etag': etag}}
MEMORY_CACHE = {}
MEMORY_CACHE_SIZE = 100  # Número máximo de thumbnails em cache de memória
MEMORY_CACHE_LOCK = threading.Lock()

# Codecs que os navegadores conseguem decodificar nativamente na tag <video>
BROWSER_VIDEO_CODECS = {'h264', 'vp8', 'vp9', 'av1'}
BROWSER_AUDIO_CODECS = {'aac', 'mp3', 'opus', 'vorbis'}

# Cache em memória do resultado da checagem de compatibilidade (path -> bool)
VIDEO_COMPAT_CACHE = {}
VIDEO_COMPAT_CACHE_LOCK = threading.Lock()

def is_ffmpeg_available():
    """Verifica se o ffmpeg está disponível no PATH."""
    return shutil.which('ffmpeg') is not None

def is_video_playable_in_browser(file_path):
    """
    Verifica via ffprobe se os codecs de vídeo/áudio do arquivo são suportados
    nativamente pelo <video> do navegador. Em caso de dúvida (ffprobe ausente
    ou falha na análise), assume que é reproduzível para não bloquear o player.
    """
    cache_key = f"{file_path}:{os.path.getmtime(file_path) if os.path.exists(file_path) else 0}"
    with VIDEO_COMPAT_CACHE_LOCK:
        if cache_key in VIDEO_COMPAT_CACHE:
            return VIDEO_COMPAT_CACHE[cache_key]

    resultado = True
    if shutil.which('ffprobe'):
        try:
            cmd = [
                'ffprobe', '-v', 'error', '-print_format', 'json',
                '-show_entries', 'stream=codec_type,codec_name', file_path
            ]
            process = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=10)
            if process.returncode == 0 and process.stdout:
                streams = json.loads(process.stdout).get('streams', [])
                video_codecs = [s['codec_name'] for s in streams if s.get('codec_type') == 'video']
                audio_codecs = [s['codec_name'] for s in streams if s.get('codec_type') == 'audio']

                video_ok = all(c in BROWSER_VIDEO_CODECS for c in video_codecs) if video_codecs else False
                audio_ok = all(c in BROWSER_AUDIO_CODECS for c in audio_codecs) if audio_codecs else True
                resultado = video_ok and audio_ok
        except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError) as e:
            app_logger.warning(f"is_video_playable_in_browser: falha ao checar codecs de '{file_path}': {str(e)}")
        except Exception as e:
            app_logger.error(f"is_video_playable_in_browser: erro inesperado ao checar '{file_path}': {str(e)}")

    with VIDEO_COMPAT_CACHE_LOCK:
        VIDEO_COMPAT_CACHE[cache_key] = resultado
    return resultado

def get_cached_thumbnail_path(file_path, file_ext=None):
    """Gera o caminho para o thumbnail em cache baseado no caminho do arquivo."""
    path_hash = hashlib.md5(file_path.encode('utf-8')).hexdigest()
    extension = f"{file_ext}.jpg" if file_ext else ".jpg"
    cached_name = f"{path_hash}{extension}"
    return os.path.join(THUMBNAIL_CACHE_DIR, cached_name)

def add_to_memory_cache(path_hash, data, etag):
    """Adiciona um thumbnail ao cache em memória."""
    with MEMORY_CACHE_LOCK:
        # Se o cache estiver cheio, remover o item menos recentemente acessado
        if len(MEMORY_CACHE) >= MEMORY_CACHE_SIZE and path_hash not in MEMORY_CACHE:
            oldest_key = min(MEMORY_CACHE, key=lambda k: MEMORY_CACHE[k]['last_access'])
            MEMORY_CACHE.pop(oldest_key)
        
        MEMORY_CACHE[path_hash] = {
            'data': data,
            'last_access': time.time(),
            'etag': etag
        }

def get_from_memory_cache(path_hash):
    """Recupera um thumbnail do cache em memória."""
    with MEMORY_CACHE_LOCK:
        if path_hash in MEMORY_CACHE:
            MEMORY_CACHE[path_hash]['last_access'] = time.time()
            return MEMORY_CACHE[path_hash]
    return None

def clean_old_cache_files():
    """Remove arquivos de cache antigos (background task)."""
    if not THUMBNAIL_CACHE_DIR:
        return
    
    try:
        current_time = time.time()
        max_age = THUMBNAIL_CACHE_DAYS * 24 * 3600  # Dias para segundos
        
        for filename in os.listdir(THUMBNAIL_CACHE_DIR):
            file_path = os.path.join(THUMBNAIL_CACHE_DIR, filename)
            file_age = current_time - os.path.getmtime(file_path)
            
            if file_age > max_age:
                os.remove(file_path)
                app_logger.debug(f"Cache: Removido arquivo antigo: {filename}")
    except Exception as e:
        app_logger.error(f"Cache: Erro ao limpar arquivos de cache antigos: {str(e)}")

def generate_video_thumbnail(file_path, file_path_query, filename, file_ext):
    """Gera thumbnail para arquivos de vídeo usando ffmpeg"""
    if not THUMBNAIL_CACHE_DIR:
        app_logger.error("api_thumbnail: Diretório de cache de miniaturas não está configurado. Não é possível gerar thumbnail de vídeo.")
        abort(500, "Erro ao configurar cache de miniaturas de vídeo.")

    if not is_ffmpeg_available():
        app_logger.warning(f"api_thumbnail: ffmpeg não encontrado. Não é possível gerar thumbnail para vídeo: {filename}")
        abort(501, "ffmpeg não disponível para gerar miniatura de vídeo.")
    
    # Tentar obter do cache em memória primeiro
    path_hash = hashlib.md5(file_path.encode('utf-8')).hexdigest()
    cached_result = get_from_memory_cache(path_hash)
    if cached_result:
        if request.headers.get('If-None-Match') == cached_result['etag']:
            return '', 304  # Not Modified
        
        app_logger.debug(f"api_thumbnail: Servindo miniatura de vídeo do cache em memória: {path_hash}")
        from io import BytesIO
        memory_io = BytesIO(cached_result['data'])
        response = send_file(memory_io, mimetype='image/jpeg', as_attachment=False)
        response.set_etag(cached_result['etag'])
        response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
        return response

    # Verificar cache em disco
    cached_thumbnail_path = get_cached_thumbnail_path(file_path, file_ext)
    video_mtime = os.path.getmtime(file_path)

    if os.path.exists(cached_thumbnail_path):
        cache_mtime = os.path.getmtime(cached_thumbnail_path)
        if cache_mtime > video_mtime:
            # Carregar no cache de memória
            try:
                with open(cached_thumbnail_path, 'rb') as f:
                    thumbnail_data = f.read()
                    etag = hashlib.md5(thumbnail_data).hexdigest()
                    add_to_memory_cache(path_hash, thumbnail_data, etag)
                
                app_logger.debug(f"api_thumbnail: Carregado em cache de memória: {path_hash}")
                
                if request.headers.get('If-None-Match') == etag:
                    return '', 304  # Not Modified
                
                # Enviar arquivo diretamente do disco
                response = send_file(
                    cached_thumbnail_path,
                    mimetype='image/jpeg',
                    as_attachment=False
                )
                response.set_etag(etag)
                response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
                return response
                
            except Exception as e:
                app_logger.error(f"api_thumbnail: Erro ao carregar thumbnail em cache de memória: {str(e)}")
    
    # Gerar novo thumbnail (otimizado para ser mais rápido)
    cmd = [
        'ffmpeg',
        '-i', file_path,
        '-ss', '00:00:01',
        '-vframes', '1',
        '-vf', f'scale=-1:{THUMBNAIL_SIZE[1]}',
        '-q:v', '5',  # Qualidade um pouco menor para processamento mais rápido
        '-threads', '2',  # Usar múltiplas threads
        '-y',
        cached_thumbnail_path
    ]
    
    try:
        app_logger.debug(f"api_thumbnail: Executando ffmpeg para '{filename}'")
        process = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=15)

        if process.returncode == 0 and os.path.exists(cached_thumbnail_path):
            # Carregar no cache de memória
            try:
                with open(cached_thumbnail_path, 'rb') as f:
                    thumbnail_data = f.read()
                    etag = hashlib.md5(thumbnail_data).hexdigest()
                    add_to_memory_cache(path_hash, thumbnail_data, etag)
            except Exception as e:
                app_logger.error(f"api_thumbnail: Erro ao carregar thumbnail em cache de memória: {str(e)}")
            
            app_logger.info(f"api_thumbnail: Miniatura de vídeo gerada com sucesso para '{filename}'")
            
            # Enviar arquivo diretamente do disco
            response = send_file(
                cached_thumbnail_path,
                mimetype='image/jpeg',
                as_attachment=False
            )
            response.set_etag(etag)
            response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
            return response
            
        else:
            app_logger.error(f"api_thumbnail: Falha ao gerar miniatura de vídeo para '{filename}'. Tentando fallback.")
            cmd_fallback = [
                'ffmpeg', '-i', file_path, '-vframes', '1', '-vf', f'scale=-1:{THUMBNAIL_SIZE[1]}',
                '-q:v', '5', '-threads', '2', '-y', cached_thumbnail_path
            ]
            process_fallback = subprocess.run(cmd_fallback, capture_output=True, text=True, check=False, timeout=15)
            if process_fallback.returncode == 0 and os.path.exists(cached_thumbnail_path):
                # Adicionar ao cache em memória
                try:
                    with open(cached_thumbnail_path, 'rb') as f:
                        thumbnail_data = f.read()
                        etag = hashlib.md5(thumbnail_data).hexdigest()
                        add_to_memory_cache(path_hash, thumbnail_data, etag)
                except Exception as e:
                    app_logger.error(f"api_thumbnail: Erro ao carregar thumbnail em cache de memória: {str(e)}")
                
                app_logger.info(f"api_thumbnail: Miniatura de vídeo (fallback) gerada com sucesso para '{filename}'")
                
                # Enviar arquivo diretamente do disco
                response = send_file(
                    cached_thumbnail_path,
                    mimetype='image/jpeg',
                    as_attachment=False
                )
                response.set_etag(etag)
                response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
                return response
                
            else:
                app_logger.error(f"api_thumbnail: Falha no fallback ffmpeg para '{filename}'.")
                abort(500, "Erro ao gerar miniatura de vídeo.")

    except subprocess.TimeoutExpired:
        app_logger.error(f"api_thumbnail: Timeout ao gerar miniatura de vídeo para '{filename}' com ffmpeg.")
        abort(500, "Timeout ao gerar miniatura de vídeo.")
    except Exception as e_ffmpeg:
        app_logger.error(f"api_thumbnail: Exceção ao executar ffmpeg para '{filename}': {str(e_ffmpeg)}")
        abort(500, f"Erro inesperado ao gerar miniatura de vídeo: {str(e_ffmpeg)}")

def generate_image_thumbnail(file_path, filename):
    """Gera thumbnail para arquivos de imagem usando PIL com suporte a cache"""
    if not THUMBNAIL_CACHE_DIR:
        app_logger.error("api_thumbnail: Diretório de cache de miniaturas não está configurado.")
        abort(500, "Erro ao configurar cache de miniaturas.")

    # Tentar obter do cache em memória primeiro
    path_hash = hashlib.md5(file_path.encode('utf-8')).hexdigest()
    cached_result = get_from_memory_cache(path_hash)
    if cached_result:
        if request.headers.get('If-None-Match') == cached_result['etag']:
            return '', 304  # Not Modified
        
        app_logger.debug(f"api_thumbnail: Servindo miniatura de imagem do cache em memória: {path_hash}")
        from io import BytesIO
        memory_io = BytesIO(cached_result['data'])
        response = send_file(memory_io, mimetype='image/jpeg', as_attachment=False)
        response.set_etag(cached_result['etag'])
        response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
        return response

    # Verificar cache em disco
    cached_thumbnail_path = get_cached_thumbnail_path(file_path)
    image_mtime = os.path.getmtime(file_path)

    if os.path.exists(cached_thumbnail_path):
        cache_mtime = os.path.getmtime(cached_thumbnail_path)
        if cache_mtime > image_mtime:
            # Carregar no cache de memória
            try:
                with open(cached_thumbnail_path, 'rb') as f:
                    thumbnail_data = f.read()
                    etag = hashlib.md5(thumbnail_data).hexdigest()
                    add_to_memory_cache(path_hash, thumbnail_data, etag)
                
                app_logger.debug(f"api_thumbnail: Carregado em cache de memória: {path_hash}")
                
                if request.headers.get('If-None-Match') == etag:
                    return '', 304  # Not Modified
                
                # Enviar arquivo diretamente do disco
                response = send_file(
                    cached_thumbnail_path,
                    mimetype='image/jpeg',
                    as_attachment=False
                )
                response.set_etag(etag)
                response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
                return response
                
            except Exception as e:
                app_logger.error(f"api_thumbnail: Erro ao carregar thumbnail em cache de memória: {str(e)}")

    try:
        from PIL import Image, UnidentifiedImageError, ExifTags
        img = Image.open(file_path)

        try:
            for orientation in ExifTags.TAGS.keys():
                if ExifTags.TAGS[orientation] == 'Orientation':
                    break
            exif = dict(img._getexif().items()) if img._getexif() else {}

            if orientation in exif:
                if exif[orientation] == 3:
                    img = img.rotate(180, expand=True)
                elif exif[orientation] == 6:
                    img = img.rotate(270, expand=True)
                elif exif[orientation] == 8:
                    img = img.rotate(90, expand=True)
        except (AttributeError, KeyError, IndexError, TypeError):
            app_logger.debug(f"api_thumbnail: Sem dados EXIF de orientação ou erro ao processá-los para {filename}.")
            pass

        img.thumbnail(THUMBNAIL_SIZE, Image.LANCZOS)  # LANCZOS é mais rápido e de boa qualidade
        
        # Salvar em disco primeiro
        if img.mode == 'RGBA' or img.mode == 'P':
            img = img.convert('RGB')
        img.save(cached_thumbnail_path, 'JPEG', quality=THUMBNAIL_QUALITY, optimize=True)
        
        # Carregar em memória
        with open(cached_thumbnail_path, 'rb') as f:
            thumbnail_data = f.read()
            etag = hashlib.md5(thumbnail_data).hexdigest()
            add_to_memory_cache(path_hash, thumbnail_data, etag)
        
        app_logger.info(f"api_thumbnail: Miniatura de imagem gerada e cacheada com sucesso para {filename}.")
        
        # Enviar arquivo diretamente do disco
        response = send_file(
            cached_thumbnail_path,
            mimetype='image/jpeg',
            as_attachment=False
        )
        response.set_etag(etag)
        response.headers['Cache-Control'] = f'public, max-age={3600*24*7}'
        return response

    except UnidentifiedImageError:
        app_logger.warning(f"api_thumbnail: PIL não conseguiu identificar o arquivo de imagem: {filename}.")
        abort(415, "Formato de imagem não suportado para miniatura.")
    except ImportError:
        app_logger.error("api_thumbnail: Pillow (PIL) não está instalado. Não é possível gerar miniaturas de imagem.")
        abort(501, "Biblioteca de imagem não disponível para gerar miniatura.")
    except Exception as e_pil:
        app_logger.error(f"api_thumbnail: Erro ao gerar miniatura de imagem com PIL para {filename}: {str(e_pil)}")
        abort(500, f"Erro ao processar imagem para miniatura: {str(e_pil)}")

# Função para pré-gerar thumbnails em background quando diretório é acessado
def pregenerate_thumbnails_for_directory(directory_path, file_list):
    """Pré-gera thumbnails para um diretório em background"""
    if not PREGENERATE_THUMBNAILS:
        return
    
    def worker():
        try:
            from PIL import Image
            for item in file_list:
                if 'thumbnail_url' in item:
                    file_path = os.path.join(directory_path, item['nome'])
                    cached_path = get_cached_thumbnail_path(file_path)
                    
                    # Verificar se já existe em cache
                    if not os.path.exists(cached_path):
                        try:
                            img = Image.open(file_path)
                            img.thumbnail(THUMBNAIL_SIZE, Image.LANCZOS)
                            if img.mode == 'RGBA' or img.mode == 'P':
                                img = img.convert('RGB')
                            img.save(cached_path, 'JPEG', quality=THUMBNAIL_QUALITY, optimize=True)
                            app_logger.debug(f"Cache: Pré-gerado thumbnail para {item['nome']}")
                        except Exception:
                            pass
        except Exception as e:
            app_logger.error(f"Cache: Erro ao pré-gerar thumbnails: {str(e)}")
    
    # Executar em uma thread separada para não bloquear a resposta
    threading.Thread(target=worker).start()

# Iniciar limpeza de cache em background
threading.Thread(target=clean_old_cache_files, daemon=True).start() 