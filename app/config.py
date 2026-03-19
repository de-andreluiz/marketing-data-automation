import os
from dotenv import load_dotenv

load_dotenv()

# Configurações de diretórios e arquivos
REPO_DIR = '/mnt/repositorio'
VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.m4v', '.avi', '.mkv', '.flv', '.wmv'}
THUMBNAIL_CACHE_DIR = '/app/thumbnail_cache'  # Diretório mais permanente dentro do container

# Configurações de thumbnails
THUMBNAIL_SIZE = (200, 200)  # Tamanho padrão de thumbnails
THUMBNAIL_QUALITY = 85  # Qualidade JPEG (0-100)
THUMBNAIL_CACHE_DAYS = 30  # Dias para manter thumbnails em cache
PREGENERATE_THUMBNAILS = False  # Se True, gera thumbnails em background quando diretório é acessado

if not os.path.exists(THUMBNAIL_CACHE_DIR):
    try:
        os.makedirs(THUMBNAIL_CACHE_DIR)
    except OSError:
        THUMBNAIL_CACHE_DIR = None

# Configurações de limitação de taxa
RATE_LIMITS = {
    "default": ["200 per day", "50 per hour"],
    "login": "5 per minute, 20 per hour",
    "files": "200 per hour, 50 per minute",
    "api_browse": "300 per hour, 100 per minute",
    "api_video": "1000 per hour, 200 per minute",
    "api_image": "500 per hour, 100 per minute",
    "api_thumbnail": "500 per hour, 100 per minute"
}

def get_csp_config():
    """Retorna a configuração do Content Security Policy - TEMPORARIAMENTE MUITO PERMISSIVA PARA TESTE"""
    return {
        'default-src': ["*", "'unsafe-inline'", "'unsafe-eval'", 'data:', 'blob:'],
        # 'img-src': ["*", 'data:'],
        # 'style-src': ["*", "'unsafe-inline'"],
        # 'font-src': ["*", 'data:'],
        # 'script-src': ["*", "'unsafe-inline'", "'unsafe-eval'"], 
        # 'media-src': ["*", 'blob:', 'data:'],
        # 'worker-src': ["*", 'blob:'],
        # 'frame-src': ["*"],
        # 'connect-src': ["*"]
    }

def get_feature_policy():
    """Retorna a configuração da Feature Policy"""
    return {
        'geolocation': "'none'",
        'microphone': "'none'",
        'camera': "'none'",
        'fullscreen': '*'
    }

def configure_app(app):
    """Aplica configurações ao objeto Flask"""
    # Chave secreta
    app.secret_key = os.environ.get('SECRET_KEY')
    
    # Configurações gerais
    app.config['JSON_AS_ASCII'] = False
    app.config['PRESERVE_CONTEXT_ON_EXCEPTION'] = False
    
    # Configurações de segurança de cookies
    app.config['SESSION_COOKIE_SECURE'] = True
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    
    # Configuração de ambiente
    app.config['ENV'] = os.environ.get('FLASK_ENV', 'production')
    
    return app 