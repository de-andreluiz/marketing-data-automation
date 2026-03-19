import os
from dotenv import load_dotenv

load_dotenv()

REPO_DIR = '/mnt/repositorio'
VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.m4v', '.avi', '.mkv', '.flv', '.wmv'}
THUMBNAIL_CACHE_DIR = '/tmp/thumbnail_cache'

if not os.path.exists(THUMBNAIL_CACHE_DIR):
    try:
        os.makedirs(THUMBNAIL_CACHE_DIR)
    except OSError:
        THUMBNAIL_CACHE_DIR = None

# Configurações para Flask
SECRET_KEY = os.environ.get('SECRET_KEY')
JSON_AS_ASCII = False
PRESERVE_CONTEXT_ON_EXCEPTION = False

# Configurações de segurança
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'

# Configurações CSP
CSP = {
    'default-src': "'self'",
    'img-src': ["'self'", 'data:'],
    'style-src': ["'self'", "'unsafe-inline'", 'cdnjs.cloudflare.com', 'https://vjs.zencdn.net'],
    'font-src': ["'self'", 'cdnjs.cloudflare.com', 'https://vjs.zencdn.net', 'data:'],
    'script-src': ["'self'", 'https://vjs.zencdn.net'],
}

# Configurações do limitador de taxa
RATE_LIMITS = {
    "default": ["200 per day", "50 per hour"],
    "login": "5 per minute, 20 per hour",
    "files": "200 per hour, 50 per minute",
    "api_browse": "300 per hour, 100 per minute",
    "api_video": "1000 per hour, 200 per minute",
    "api_image": "500 per hour, 100 per minute",
    "api_thumbnail": "500 per hour, 100 per minute"
} 