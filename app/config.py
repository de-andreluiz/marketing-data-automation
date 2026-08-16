import os
from dotenv import load_dotenv

load_dotenv()

# Configurações de diretórios e arquivos
REPO_DIR = '/mnt/repositorio'
VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.m4v', '.avi', '.mkv', '.flv', '.wmv'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}
AUDIO_EXTENSIONS = {'.mp3'}
PDF_EXTENSIONS = {'.pdf'}

# Mimetype real de cada container de vídeo, usado na tag <source> do player
# (o navegador rejeita a reprodução se o type declarado não bater com o formato real)
VIDEO_MIMETYPES = {
    '.mp4': 'video/mp4',
    '.m4v': 'video/mp4',
    '.webm': 'video/webm',
    '.mov': 'video/quicktime',
    '.avi': 'video/x-msvideo',
    '.mkv': 'video/x-matroska',
    '.flv': 'video/x-flv',
    '.wmv': 'video/x-ms-wmv',
}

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
    """
    Retorna a configuração do Content Security Policy.

    Restrita à própria origem por padrão, com exceções pontuais só para os
    recursos externos que a aplicação realmente carrega (Font Awesome via
    cdnjs, Fancybox via jsdelivr). 'unsafe-inline' em script/style ainda é
    necessário porque a aplicação usa <script>/<style> inline nos templates;
    'unsafe-eval' e o curinga '*' foram removidos por não serem usados.
    """
    return {
        'default-src': ["'self'"],
        'script-src': ["'self'", "'unsafe-inline'", "https://cdn.jsdelivr.net"],
        'style-src': ["'self'", "'unsafe-inline'", "https://cdnjs.cloudflare.com", "https://cdn.jsdelivr.net"],
        'font-src': ["'self'", "https://cdnjs.cloudflare.com"],
        'img-src': ["'self'", "data:"],
        'media-src': ["'self'"],
        'connect-src': ["'self'"],
        'frame-src': ["'self'"],
        'object-src': ["'none'"],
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
    
    # Configuração de ambiente
    app.config['ENV'] = os.environ.get('FLASK_ENV', 'production')

    # Configurações de segurança de cookies
    app.config['SESSION_COOKIE_SECURE'] = app.config['ENV'] != 'development'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    
    return app 