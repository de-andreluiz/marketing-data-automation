import logging
import logging.handlers
import os
import re
from datetime import datetime
import json
from functools import wraps

LOG_LEVEL = logging.INFO
MAX_LOG_SIZE_MB = 10
LOG_BACKUP_COUNT = 5

LOG_DIR = os.environ.get('LOG_DIR', './logs')
SECURITY_LOG_FILE = os.path.join(LOG_DIR, 'security.log')
ACCESS_LOG_FILE = os.path.join(LOG_DIR, 'access.log')
APP_LOG_FILE = os.path.join(LOG_DIR, 'app.log')

SENSITIVE_PATTERNS = {
    'senha': re.compile(r'"senha"\s*:\s*"[^"]*"', re.IGNORECASE),
    'password': re.compile(r'"password"\s*:\s*"[^"]*"', re.IGNORECASE),
    'token': re.compile(r'"token"\s*:\s*"[^"]*"', re.IGNORECASE),
    'authorization': re.compile(r'"authorization"\s*:\s*"[^"]*"', re.IGNORECASE),
    'cookie': re.compile(r'"cookie"\s*:\s*"[^"]*"', re.IGNORECASE),
    'passwd': re.compile(r'"passwd"\s*:\s*"[^"]*"', re.IGNORECASE)
}

ATTACK_PATTERNS = {
    'sql_injection': re.compile(r"(?:'\s*or\s*1=1|--|\bAND\b|\bOR\b|\bUNION\b|\bSELECT\b|\bDELETE\b|\bDROP\b|\bINSERT\b|\bEXEC\b|\bUPDATE\b|;|\b(cast|char|convert|concat)\b|\b(declare|create)\s+table)", re.IGNORECASE),
    'xss': re.compile(r"<script|javascript:|<iframe|<img[^>]+?on\w+|alert\s*\(|on\w+\s*=", re.IGNORECASE),
    'path_traversal': re.compile(r"(?:\.\.\/|\.\.\\|\.\./|\.\.\\\.\./|\.\.%2f)", re.IGNORECASE),
    'command_injection': re.compile(r"(?:;|\||\|\||&|&&|\$\(|\`)", re.IGNORECASE)
}

os.makedirs(LOG_DIR, exist_ok=True)

class SensitiveFilter(logging.Formatter):
    def __init__(self, fmt=None, datefmt=None, style='%'):
        super().__init__(fmt, datefmt, style)
    
    def mask_sensitive_data(self, record):
        if isinstance(record.msg, str):
            masked = record.msg
            for pattern_name, pattern in SENSITIVE_PATTERNS.items():
                masked = pattern.sub(f'"{pattern_name}":"***MASKED***"', masked)
            record.msg = masked
            
            if hasattr(record, 'args') and record.args:
                if isinstance(record.args, dict):
                    for key in record.args:
                        if isinstance(record.args[key], str):
                            if any(p.search(record.args[key]) for p in SENSITIVE_PATTERNS.values()):
                                record.args[key] = "***MASKED***"
        return record
    
    def format(self, record):
        record = self.mask_sensitive_data(record)
        return super().format(record)

def setup_loggers():
    app_logger = logging.getLogger('app')
    app_logger.setLevel(LOG_LEVEL)
    
    security_logger = logging.getLogger('security')
    security_logger.setLevel(logging.INFO)
    
    access_logger = logging.getLogger('access')
    access_logger.setLevel(logging.INFO)
    
    app_logger.handlers = []
    security_logger.handlers = []
    access_logger.handlers = []
    
    formatter = SensitiveFilter('%(asctime)s - [%(name)s] - %(levelname)s - %(message)s')
    
    app_handler = logging.handlers.RotatingFileHandler(
        APP_LOG_FILE, 
        maxBytes=MAX_LOG_SIZE_MB * 1024 * 1024, 
        backupCount=LOG_BACKUP_COUNT
    )
    app_handler.setFormatter(formatter)
    app_logger.addHandler(app_handler)
    
    security_handler = logging.handlers.RotatingFileHandler(
        SECURITY_LOG_FILE, 
        maxBytes=MAX_LOG_SIZE_MB * 1024 * 1024, 
        backupCount=LOG_BACKUP_COUNT
    )
    security_handler.setFormatter(formatter)
    security_logger.addHandler(security_handler)
    
    access_handler = logging.handlers.RotatingFileHandler(
        ACCESS_LOG_FILE, 
        maxBytes=MAX_LOG_SIZE_MB * 1024 * 1024, 
        backupCount=LOG_BACKUP_COUNT
    )
    access_handler.setFormatter(formatter)
    access_logger.addHandler(access_handler)
    
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    app_logger.addHandler(console)
    
    return app_logger, security_logger, access_logger

app_logger, security_logger, access_logger = setup_loggers()

def detect_attacks(data):
    if not isinstance(data, str):
        return None
    
    for attack_type, pattern in ATTACK_PATTERNS.items():
        if pattern.search(data):
            return attack_type
    return None

def log_request_info(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        from flask import request, session, g
        
        try:
            log_data = {
                'timestamp': datetime.now().isoformat(),
                'endpoint': request.endpoint,
                'method': request.method,
                'path': request.path,
                'remote_addr': request.remote_addr,
                'user_agent': request.headers.get('User-Agent', 'Unknown'),
                'user_id': session.get('user_id', 'anonymous') if hasattr(session, 'get') else 'anonymous'
            }
            
            params_to_check = []
            if request.args:
                params_to_check.extend([(k, v) for k, v in request.args.items()])
            if request.form:
                params_to_check.extend([(k, v) for k, v in request.form.items() if k.lower() != 'senha' and k.lower() != 'password'])
            
            if request.is_json and request.json:
                for k, v in request.json.items():
                    if k.lower() not in ['senha', 'password']:
                        if isinstance(v, str):
                            params_to_check.append((k, v))
            
            attack_attempts = []
            for key, value in params_to_check:
                attack_type = detect_attacks(value)
                if attack_type:
                    attack_info = {
                        'type': attack_type,
                        'param': key,
                        'value_sample': value[:20] + '...' if len(value) > 20 else value
                    }
                    attack_attempts.append(attack_info)
                    
            if attack_attempts:
                log_data['attack_attempts'] = attack_attempts
                security_logger.warning(f"Possível ataque detectado: {json.dumps(log_data)}")
            
            access_logger.info(f"Request: {json.dumps(log_data)}")
            
            if request.endpoint == 'login' and request.method == 'POST':
                username = request.form.get('cpf', 'unknown')
                if hasattr(g, 'login_successful'):
                    if g.login_successful:
                        security_logger.info(f"Login bem-sucedido: {username} de {request.remote_addr}")
                    else:
                        security_logger.warning(f"Falha de login: {username} de {request.remote_addr}")
            
            return f(*args, **kwargs)
        except Exception as e:
            app_logger.exception(f"Erro ao processar requisição: {str(e)}")
            raise
        
    return decorated_function

def log_security_event(event_type, details, level='warning'):
    try:
        log_data = {
            'timestamp': datetime.now().isoformat(),
            'event_type': event_type,
            'details': details
        }
        
        if level == 'critical':
            security_logger.critical(json.dumps(log_data))
        elif level == 'error':
            security_logger.error(json.dumps(log_data))
        elif level == 'warning':
            security_logger.warning(json.dumps(log_data))
        else:
            security_logger.info(json.dumps(log_data))
    except Exception as e:
        app_logger.error(f"Erro ao registrar evento de segurança: {str(e)}")

def register_login_events(login_manager):
    """Registra eventos de login/logout usando signals do Flask-Login"""
    
    from flask_login import user_logged_in, user_logged_out
    
    @user_logged_in.connect
    def on_user_logged_in(sender, user, **kwargs):
        from flask import request
        security_logger.info(f"Usuário {user.username} logado com sucesso de {request.remote_addr}")
    
    @user_logged_out.connect
    def on_user_logged_out(sender, user, **kwargs):
        from flask import request
        if user:
            security_logger.info(f"Usuário {user.username} deslogado de {request.remote_addr}")
    
    return login_manager 