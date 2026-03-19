import os
import hashlib
import shutil
import subprocess
from flask import send_file, abort
from secure_logging import app_logger
from file_security import safe_send_file
from config import THUMBNAIL_CACHE_DIR

def is_ffmpeg_available():
    """Verifica se o ffmpeg está disponível no PATH."""
    return shutil.which('ffmpeg') is not None

def generate_video_thumbnail(file_path, file_path_query, filename, file_ext):
    """Gera thumbnail para arquivos de vídeo usando ffmpeg"""
    if not THUMBNAIL_CACHE_DIR:
        app_logger.error("api_thumbnail: Diretório de cache de miniaturas não está configurado. Não é possível gerar thumbnail de vídeo.")
        abort(500, "Erro ao configurar cache de miniaturas de vídeo.")

    if not is_ffmpeg_available():
        app_logger.warning(f"api_thumbnail: ffmpeg não encontrado. Não é possível gerar thumbnail para vídeo: {filename}")
        abort(501, "ffmpeg não disponível para gerar miniatura de vídeo.")

    path_hash = hashlib.md5(file_path.encode('utf-8')).hexdigest()
    cached_thumbnail_name = f"{path_hash}{file_ext}.jpg"
    cached_thumbnail_path = os.path.join(THUMBNAIL_CACHE_DIR, cached_thumbnail_name)
    
    app_logger.info(f"api_thumbnail: Processando vídeo '{filename}'. Cache path: {cached_thumbnail_path}")

    video_mtime = os.path.getmtime(file_path)

    if os.path.exists(cached_thumbnail_path):
        cache_mtime = os.path.getmtime(cached_thumbnail_path)
        if cache_mtime > video_mtime:
            app_logger.info(f"api_thumbnail: Servindo miniatura de vídeo do cache: {cached_thumbnail_path}")
            return safe_send_file(cached_thumbnail_path, mimetype='image/jpeg', cache_timeout=3600*24*7)

    cmd = [
        'ffmpeg',
        '-i', file_path,
        '-ss', '00:00:01',
        '-vframes', '1',
        '-vf', 'scale=-1:200',
        '-q:v', '3',
        '-y',
        cached_thumbnail_path
    ]
    
    try:
        app_logger.info(f"api_thumbnail: Executando ffmpeg para '{filename}': {' '.join(cmd)}")
        process = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)

        if process.returncode == 0 and os.path.exists(cached_thumbnail_path):
            app_logger.info(f"api_thumbnail: Miniatura de vídeo gerada com sucesso para '{filename}' em '{cached_thumbnail_path}'")
            return safe_send_file(cached_thumbnail_path, mimetype='image/jpeg', cache_timeout=3600*24*7)
        else:
            app_logger.error(f"api_thumbnail: Falha ao gerar miniatura de vídeo para '{filename}'. ffmpeg stderr: {process.stderr}")
            cmd_fallback = [
                'ffmpeg', '-i', file_path, '-vframes', '1', '-vf', 'scale=-1:200',
                '-q:v', '3', '-y', cached_thumbnail_path
            ]
            app_logger.info(f"api_thumbnail: Tentativa de fallback ffmpeg (frame 0) para '{filename}': {' '.join(cmd_fallback)}")
            process_fallback = subprocess.run(cmd_fallback, capture_output=True, text=True, check=False, timeout=30)
            if process_fallback.returncode == 0 and os.path.exists(cached_thumbnail_path):
                app_logger.info(f"api_thumbnail: Miniatura de vídeo (fallback frame 0) gerada com sucesso para '{filename}'")
                return safe_send_file(cached_thumbnail_path, mimetype='image/jpeg', cache_timeout=3600*24*7)
            else:
                app_logger.error(f"api_thumbnail: Falha no fallback ffmpeg para '{filename}'. ffmpeg stderr: {process_fallback.stderr}")
                abort(500, "Erro ao gerar miniatura de vídeo.")

    except subprocess.TimeoutExpired:
        app_logger.error(f"api_thumbnail: Timeout ao gerar miniatura de vídeo para '{filename}' com ffmpeg.")
        abort(500, "Timeout ao gerar miniatura de vídeo.")
    except Exception as e_ffmpeg:
        app_logger.error(f"api_thumbnail: Exceção ao executar ffmpeg para '{filename}': {str(e_ffmpeg)}")
        abort(500, f"Erro inesperado ao gerar miniatura de vídeo: {str(e_ffmpeg)}")

def generate_image_thumbnail(file_path, filename):
    """Gera thumbnail para arquivos de imagem usando PIL"""
    try:
        from PIL import Image, UnidentifiedImageError, ExifTags
        img = Image.open(file_path)

        try:
            for orientation in ExifTags.TAGS.keys():
                if ExifTags.TAGS[orientation] == 'Orientation':
                    break
            exif = dict(img._getexif().items())

            if exif[orientation] == 3:
                img = img.rotate(180, expand=True)
            elif exif[orientation] == 6:
                img = img.rotate(270, expand=True)
            elif exif[orientation] == 8:
                img = img.rotate(90, expand=True)
        except (AttributeError, KeyError, IndexError, TypeError):
            app_logger.debug(f"api_thumbnail: Sem dados EXIF de orientação ou erro ao processá-los para {filename}.")
            pass

        img.thumbnail((200, 200))
        
        import io
        img_io = io.BytesIO()
        
        if img.mode == 'RGBA' or img.mode == 'P':
                img = img.convert('RGB')
        img.save(img_io, 'JPEG', quality=85)
        img_io.seek(0)
        
        app_logger.info(f"api_thumbnail: Miniatura de imagem gerada com sucesso para {filename}.")
        
        response = send_file(img_io, mimetype='image/jpeg', as_attachment=False, download_name=f"thumb_{filename}")
        response.cache_control.max_age = 3600*24*7
        
        etag_hash = hashlib.md5(img_io.getvalue()).hexdigest()
        response.set_etag(etag_hash)
        
        return response

    except UnidentifiedImageError:
        app_logger.warning(f"api_thumbnail: PIL não conseguiu identificar o arquivo de imagem: {filename}. Servindo arquivo original se for seguro.")
        abort(415, "Formato de imagem não suportado para miniatura.")
    except ImportError:
        app_logger.error("api_thumbnail: Pillow (PIL) não está instalado. Não é possível gerar miniaturas de imagem.")
        abort(501, "Biblioteca de imagem não disponível para gerar miniatura.")
    except Exception as e_pil:
        app_logger.error(f"api_thumbnail: Erro ao gerar miniatura de imagem com PIL para {filename}: {str(e_pil)}")
        abort(500, f"Erro ao processar imagem para miniatura: {str(e_pil)}") 