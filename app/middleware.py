import datetime
from flask import render_template, request, session, current_app
from app.secure_logging import app_logger, security_logger, log_request_info

def check_blocked_ip():
    """Verifica se o IP do usuário está bloqueado temporariamente"""
    ip = request.remote_addr
    now = datetime.datetime.now()
    
    # Usar referência à variável global através do current_app
    if not hasattr(current_app, 'blocked_ips'):
        current_app.blocked_ips = {}
    
    blocked_ips = current_app.blocked_ips
    
    expired_ips = [blocked_ip for blocked_ip, expiry in blocked_ips.items() if expiry < now]
    for expired_ip in expired_ips:
        del blocked_ips[expired_ip]
    
    if ip in blocked_ips:
        minutes_left = int((blocked_ips[ip] - now).total_seconds() / 60) + 1
        security_logger.warning(f"Tentativa de acesso de IP bloqueado: {ip} - Bloqueio expira em {minutes_left} minutos")
        return render_template('erro.html', 
                              mensagem=f"Acesso temporariamente bloqueado devido a muitas tentativas de login malsucedidas. Tente novamente em {minutes_left} minutos."), 403
    
    key = f"failed_attempts_{ip}"
    if key in session and session[key] >= 10:
        block_duration = datetime.timedelta(minutes=15)
        blocked_ips[ip] = now + block_duration
        session.pop(key, None)
        security_logger.warning(f"IP bloqueado por excesso de tentativas: {ip} - Bloqueado por 15 minutos")
        return render_template('erro.html',
                             mensagem="Acesso temporariamente bloqueado devido a muitas tentativas de login malsucedidas. Tente novamente em 15 minutos."), 403

def log_request_middleware():
    """Wrapper simples para usar log_request_info como middleware"""
    # Esta função não faz nada, apenas serve como placeholder para o decorador
    pass

# Aplicar o decorador log_request_info à função placeholder
# Isso criará uma função decorada que pode ser usada como middleware
log_request_middleware = log_request_info(log_request_middleware)

def register_middleware(app, limiter):
    """Registra todos os middlewares da aplicação"""
    # Inicializar blocked_ips no app se não existir
    if not hasattr(app, 'blocked_ips'):
        app.blocked_ips = {}
    
    # Adicionar middleware para checagem de IP bloqueado
    app.before_request(check_blocked_ip)
    
    # Adicionar middleware para logging de requisições
    app.before_request(log_request_middleware)
    
    return app 