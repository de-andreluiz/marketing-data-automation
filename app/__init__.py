# Pacote da aplicação Flask para visualização de repositório
# Este arquivo define a pasta app como um pacote Python

import mimetypes
from flask import Flask
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect
from flask_talisman import Talisman
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

# Garante o mimetype correto para .webp (algumas instalações Python não o reconhecem)
mimetypes.add_type('image/webp', '.webp')

# Inicialização das instâncias necessárias
app = Flask(__name__, template_folder='../templates', static_folder='../static')
csrf = CSRFProtect(app)
login_manager = LoginManager()
limiter = Limiter(
    get_remote_address,
    app=app,
    storage_uri="memory://",
    strategy="fixed-window"
)

# Importar configurações e aplicá-las ao app
from app.config import configure_app
configure_app(app)

# Configuração do login manager
from app.user_model import User, load_user
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Por favor, faça login para acessar os arquivos.'

# Aumentar tempo da sessão para reduzir consultas ao banco de dados
app.config['PERMANENT_SESSION_LIFETIME'] = 3600  # 1 hora
app.config['REMEMBER_COOKIE_DURATION'] = 3600   # 1 hora

# Configuração do Talisman (CSP)
from app.config import get_csp_config, get_feature_policy
talisman = Talisman(
    app,
    content_security_policy=get_csp_config(),
    # content_security_policy_nonce_in=['script-src', 'style-src'], # TEMPORARIAMENTE DESABILITADO PARA TESTE
    force_https=False if app.config.get('ENV') == 'development' else True,
    strict_transport_security=False if app.config.get('ENV') == 'development' else True,
    strict_transport_security_preload=False if app.config.get('ENV') == 'development' else True,
    strict_transport_security_max_age=31536000,
    session_cookie_secure=False if app.config.get('ENV') == 'development' else True,
    session_cookie_http_only=True,
    session_cookie_samesite='Lax',
    referrer_policy='strict-origin-when-cross-origin',
    frame_options='DENY',
    feature_policy=get_feature_policy()
)

# Importar demais módulos da aplicação
from app.routes import register_routes, register_error_handlers
from app.middleware import register_middleware

# Registrar o callback de carregamento de usuário
login_manager.user_loader(load_user)

# Registrar rotas, manipuladores de erros e middleware
register_routes(app, login_manager, limiter)
register_error_handlers(app)
register_middleware(app, limiter) 