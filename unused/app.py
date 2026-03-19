from flask import Flask, render_template, abort, send_file, request, redirect, url_for, flash, session, Response, g, jsonify
import os
import datetime
import unicodedata
import re
from unidecode import unidecode
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from forms import LoginForm, validate_path
from file_security import is_safe_path, safe_send_file, get_safe_file_path
from flask_talisman import Talisman
import chardet
import ftfy
from dotenv import load_dotenv
from secure_logging import app_logger, security_logger, access_logger, log_request_info, log_security_event, register_login_events
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from db_manager import db_manager
from user_model import User
import subprocess
import shutil
import hashlib

# Importações dos módulos que criamos
from config import *
import routes

load_dotenv()

app = Flask(__name__, template_folder='templates', static_folder='static')
app.secret_key = SECRET_KEY

app.config['JSON_AS_ASCII'] = JSON_AS_ASCII
app.config['PRESERVE_CONTEXT_ON_EXCEPTION'] = PRESERVE_CONTEXT_ON_EXCEPTION
    
csrf = CSRFProtect(app)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=RATE_LIMITS["default"],
    storage_uri="memory://",
    strategy="fixed-window"
)

blocked_ips = {}

VIDEO_EXTENSIONS = {'.mp4', '.webm', '.mov', '.m4v', '.avi', '.mkv', '.flv', '.wmv'}
THUMBNAIL_CACHE_DIR = '/tmp/thumbnail_cache'

if not os.path.exists(THUMBNAIL_CACHE_DIR):
    try:
        os.makedirs(THUMBNAIL_CACHE_DIR)
        app_logger.info(f"Diretório de cache de miniaturas criado em {THUMBNAIL_CACHE_DIR}")
    except OSError as e:
        app_logger.error(f"Erro ao criar diretório de cache de miniaturas {THUMBNAIL_CACHE_DIR}: {e}")
        THUMBNAIL_CACHE_DIR = None

def is_ffmpeg_available():
    """Verifica se o ffmpeg está disponível no PATH."""
    return shutil.which('ffmpeg') is not None

@app.before_request
def check_blocked_ip():
    """Verifica se o IP do usuário está bloqueado temporariamente"""
    ip = request.remote_addr
    now = datetime.datetime.now()
    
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

app.config['SESSION_COOKIE_SECURE'] = SESSION_COOKIE_SECURE
app.config['SESSION_COOKIE_HTTPONLY'] = SESSION_COOKIE_HTTPONLY
app.config['SESSION_COOKIE_SAMESITE'] = SESSION_COOKIE_SAMESITE

csp = {
    'default-src': '\'self\'',
    'img-src': ['\'self\'', 'data:'],
    'style-src': ['\'self\'', '\'unsafe-inline\'', 'cdnjs.cloudflare.com', 'https://vjs.zencdn.net'],
    'font-src': ['\'self\'', 'cdnjs.cloudflare.com', 'https://vjs.zencdn.net', 'data:'],
    'script-src': ['\'self\'', 'https://vjs.zencdn.net'],
}

talisman = Talisman(
    app,
    content_security_policy=CSP,
    content_security_policy_nonce_in=['script-src'],
    force_https=False if os.environ.get('FLASK_ENV') == 'development' else True,
    strict_transport_security=False if os.environ.get('FLASK_ENV') == 'development' else True,
    strict_transport_security_preload=False if os.environ.get('FLASK_ENV') == 'development' else True,
    strict_transport_security_max_age=31536000,
    session_cookie_secure=False if os.environ.get('FLASK_ENV') == 'development' else True,
    session_cookie_http_only=True,
    session_cookie_samesite='Lax',
    referrer_policy='strict-origin-when-cross-origin',
    frame_options='DENY',
    feature_policy={
        'geolocation': "'none'",
        'microphone': "'none'",
        'camera': "'none'",
        'fullscreen': '*'
    }
)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Por favor, faça login para acessar os arquivos.'

register_login_events(login_manager)

@login_manager.user_loader
def load_user(user_id_from_session):
    """Carrega um usuário pelo CPF (usado como ID) para o Flask-Login"""
    try:
        user_data = db_manager.get_user_by_cpf(user_id_from_session)
        
        if user_data:
            user_id_for_object = user_data[0] 
            cpf_for_object = user_data[1]
            ra_nome_for_object = user_data[3] if len(user_data) > 3 else "Nome não disponível"
            
            return User(user_id_for_object, cpf_for_object, ra_nome_for_object)
    except Exception as e:
        app_logger.error(f"Erro geral ao carregar usuário: {str(e)}")
    
    return None

REPO_DIR = '/mnt/repositorio'

def get_size_format(size):
    """Formata o tamanho em bytes para um formato mais legível"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"

def get_modified_time(file_path):
    """Retorna a data de modificação formatada"""
    try:
        t = os.path.getmtime(file_path)
        return datetime.datetime.fromtimestamp(t).strftime('%d/%m/%Y %H:%M')
    except:
        return "Data desconhecida"

def detect_encoding(text_bytes):
    """Detecta a codificação de bytes usando chardet"""
    if not isinstance(text_bytes, bytes):
        text_bytes = text_bytes.encode('latin1', 'replace')
    
    result = chardet.detect(text_bytes)
    app_logger.debug(f"Detecção de codificação: {result}")
    
    return result['encoding'] if result['confidence'] > 0.7 else 'latin1'

def remove_surrogates(text):
    """Remove caracteres surrogates e garante UTF-8 válido"""
    if not isinstance(text, str) and not isinstance(text, bytes):
        return "???"
    
    try:
        if isinstance(text, bytes):
            try:
                encoding = detect_encoding(text)
                app_logger.debug(f"Codificação detectada: {encoding}")
                
                decoded = text.decode(encoding, 'replace')
                
                fixed = ftfy.fix_text(decoded)
                app_logger.debug(f"Texto corrigido com ftfy: {repr(fixed)}")
                return fixed
            except Exception as e:
                app_logger.error(f"Erro ao decodificar bytes: {str(e)}")
                return text.decode('latin1', 'replace')
        
        fixed = ftfy.fix_text(text)
        
        normalized = unicodedata.normalize('NFC', fixed)
        
        result = ''.join(c if not (0xD800 <= ord(c) <= 0xDFFF) else '?' for c in normalized)
        
        try:
            result.encode('utf-8', 'surrogatepass').decode('utf-8')
        except UnicodeError:
            result = result.encode('utf-8', 'replace').decode('utf-8')
        
        return result
    except Exception as e:
        app_logger.error(f"Erro ao remover surrogates: {str(e)}")
        try:
            if isinstance(text, bytes):
                return text.decode('latin1', 'replace')
            return text.encode('utf-8', 'replace').decode('utf-8')
        except:
            return "???"

def sanitize_filename(filename):
    """Sanitiza o nome do arquivo preservando acentos e caracteres especiais"""
    try:
        cleaned = remove_surrogates(filename)
        
        invalid_chars = r'[\\/:*?"<>|\x00-\x1F]'
        safe_filename = re.sub(invalid_chars, '_', cleaned)
        
        if not safe_filename.strip():
            return 'arquivo_sem_nome'
            
        return safe_filename
    except:
        safe_name = ''
        for char in filename:
            if ord(char) < 32 or char in '\\/:*?"<>|':
                safe_name += '_'
            else:
                safe_name += char
        
        if not safe_name.strip():
            return 'arquivo_sem_nome'
        
        return remove_surrogates(safe_name)

def fix_windows_filename(filename):
    """Tenta corrigir a codificação de nomes de arquivo no Windows"""
    try:
        if isinstance(filename, bytes):
            app_logger.debug(f"Nome do arquivo em bytes: {repr(filename)}")
        else:
            app_logger.debug(f"Nome do arquivo: {repr(filename)}")
    except Exception as e:
        app_logger.error(f"Erro ao logar nome do arquivo: {str(e)}")
    
    try:
        if isinstance(filename, bytes):
            encoding = detect_encoding(filename)
            try:
                decoded = filename.decode(encoding)
                if '?' not in decoded:
                    app_logger.debug(f"Decodificado com {encoding}: {repr(decoded)}")
                    return ftfy.fix_text(decoded)
            except UnicodeError:
                pass
                
        if isinstance(filename, str):
            try:
                filename.encode('utf-8').decode('utf-8')
                fixed = ftfy.fix_text(filename)
                if fixed != filename:
                    app_logger.debug(f"Corrigido com ftfy: {repr(fixed)}")
                    return fixed
                return filename
            except UnicodeError:
                pass
        
        for encoding_attempt in ['cp1252', 'latin1', 'iso-8859-1', 'cp850']:
            try:
                if isinstance(filename, bytes):
                    decoded = filename.decode(encoding_attempt)
                else:
                    bytes_version = filename.encode('latin1', 'replace')
                    decoded = bytes_version.decode(encoding_attempt, 'replace')
                
                app_logger.debug(f"Decodificado com {encoding_attempt}: {repr(decoded)}")
                
                if '?' not in decoded and decoded != filename:
                    return ftfy.fix_text(decoded)
            except UnicodeError as e:
                app_logger.debug(f"Erro ao decodificar com {encoding_attempt}: {str(e)}")
                continue
        
        try:
            if isinstance(filename, bytes):
                temp = filename.decode('latin1', 'replace')
            else:
                temp = filename
                
            normalized = unicodedata.normalize('NFC', temp)
            fixed = ftfy.fix_text(normalized)
            app_logger.debug(f"Normalizado e corrigido: {repr(fixed)}")
            return fixed
        except Exception as e:
            app_logger.error(f"Erro na normalização: {str(e)}")
        
        return remove_surrogates(filename)
    except Exception as e:
        app_logger.error(f"Erro ao corrigir nome de arquivo: {str(e)}")
        return filename

@app.route('/', methods=['GET', 'POST'])
@log_request_info
@limiter.limit("5 per minute, 20 per hour")
def login():
    if current_user.is_authenticated:
        return redirect(url_for('files'))
        
    form = LoginForm()
    erro = None
    
    if request.method == 'POST' and form.validate_on_submit():
        cpf_formatado = form.cpf.data
        senha = form.senha.data
        
        cpf_numeros = re.sub(r'[^0-9]', '', cpf_formatado)
        
        app_logger.info(f"Tentativa de login - CPF Formatado: {cpf_formatado}, CPF Apenas Números: {cpf_numeros} - Senha Fornecida (primeiros 3 chars): {senha[:3]}***")
        app_logger.debug(f"Tentativa de login - CPF Apenas Números para consulta: {cpf_numeros}")
        
        user = User.authenticate(cpf_numeros, senha)
        
        if user:
            key = f"failed_attempts_{request.remote_addr}"
            if key in session:
                session.pop(key, None)
                
            login_user(user)
            next_page = request.args.get('next')
            
            g.login_successful = True
            security_logger.info(f"Login bem-sucedido: CPF {cpf_numeros} de {request.remote_addr} - User-Agent: {request.headers.get('User-Agent', 'Unknown')}")
            
            if next_page:
                try:
                    validate_path(next_page)
                    if not next_page.startswith('/'):
                        next_page = '/' + next_page
                except Exception as e:
                    app_logger.error(f"Parâmetro next inválido: {next_page}, erro: {str(e)}")
                    security_logger.warning(f"Possível tentativa de redirecionamento malicioso: {next_page} - Usuário: {cpf_numeros} - IP: {request.remote_addr}")
                    next_page = None
            
            return redirect(next_page or url_for('files'))
        else:
            key = f"failed_attempts_{request.remote_addr}"
            session[key] = session.get(key, 0) + 1
            
            if session.get(key, 0) >= 3:
                import time
                time.sleep(2)
                
            erro = "CPF ou senha corporativa incorretos. Tente novamente."
            
            g.login_successful = False
            security_logger.warning(f"Falha de login: CPF {cpf_numeros} de {request.remote_addr} - User-Agent: {request.headers.get('User-Agent', 'Unknown')} - Tentativa {session.get(key, 0)}")
    elif request.method == 'POST':
        erro = "Dados de formulário inválidos. Verifique os campos e tente novamente."
            
    return render_template('login.html', form=form, erro=erro)

@app.route('/logout')
@login_required
@log_request_info
def logout():
    if current_user.is_authenticated:
        security_logger.info(f"Logout do usuário: {current_user.cpf} de {request.remote_addr}")
    
    logout_user()
    return redirect(url_for('login'))
        
@app.route('/files/', defaults={'subpath': ''})
@app.route('/files/<path:subpath>')
@login_required
@log_request_info
@limiter.limit("200 per hour, 50 per minute")
def files(subpath):
    try:
        path_para_checar_se_e_arquivo = get_safe_file_path(REPO_DIR, subpath)

        if subpath and path_para_checar_se_e_arquivo and os.path.isfile(path_para_checar_se_e_arquivo) and is_safe_path(REPO_DIR, path_para_checar_se_e_arquivo):
            app_logger.info(f"Rota /files: Tentando servir arquivo para download: {subpath}")
            return safe_send_file(REPO_DIR, subpath)
        
        app_logger.info(f"Rota /files: Servindo página base. Subpath: '{subpath}'. Carregamento de conteúdo via AJAX.")
        
        hora_atual = datetime.datetime.now().hour
        if 5 <= hora_atual < 12:
            saudacao = "Bom dia"
        elif 12 <= hora_atual < 18:
            saudacao = "Boa tarde"
        else:
            saudacao = "Boa noite"
            
        nome_usuario_formatado = current_user.ra_nome.title() if current_user.ra_nome else current_user.ra_nome

        return render_template('arquivos.html', 
                               usuario=nome_usuario_formatado, 
                               initial_path=subpath.strip('/') if subpath else '',
                               error_message=None,
                               saudacao=saudacao)
            
    except Exception as e:
        app_logger.error(f"Erro crítico na rota /files com subpath '{subpath}': {str(e)}")
        nome_usuario_erro = (current_user.ra_nome.title() 
                             if current_user.is_authenticated and current_user.ra_nome 
                             else (current_user.ra_nome if current_user.is_authenticated else "N/A"))

        return render_template('arquivos.html', 
                               usuario=nome_usuario_erro, 
                               initial_path=subpath.strip('/') if subpath else '', 
                               error_message=f"Erro ao processar a requisição: {str(e)}",
                               saudacao="Olá")

@app.route('/index')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('files'))
    else:
        return redirect(url_for('login'))

@app.errorhandler(404)
@log_request_info
@limiter.exempt
def pagina_nao_encontrada(e):
    security_logger.info(f"Página não encontrada: {request.path} - IP: {request.remote_addr}")
    return render_template('erro.html', mensagem="Página não encontrada"), 404

@app.errorhandler(403)
@log_request_info
@limiter.exempt
def acesso_proibido(e):
    security_logger.warning(f"Acesso proibido: {request.path} - IP: {request.remote_addr} - Usuário: {current_user.username if current_user.is_authenticated else 'anônimo'}")
    return render_template('erro.html', mensagem="Acesso proibido"), 403

@app.errorhandler(500)
@log_request_info
@limiter.exempt
def erro_interno(e):
    security_logger.error(f"Erro interno do servidor: {request.path} - IP: {request.remote_addr} - Erro: {str(e)}")
    return render_template('erro.html', mensagem="Erro interno do servidor"), 500

@app.errorhandler(429)
@log_request_info
def ratelimit_handler(e):
    security_logger.warning(f"Limite de taxa excedido: {request.path} - IP: {request.remote_addr} - User-Agent: {request.headers.get('User-Agent', 'Unknown')}")
    return render_template('erro.html', mensagem="Muitas tentativas. Por favor, tente novamente mais tarde."), 429

@app.route('/favicon.ico')
@limiter.exempt
def favicon():
    try:
        return send_file('static/images/favicon.ico', mimetype='image/x-icon')
    except FileNotFoundError:
        return '', 404

@app.route('/healthz')
@limiter.exempt
def healthz():
    return jsonify({"status": "healthy"}), 200

@app.route('/api/browse_path')
@login_required
@log_request_info
@limiter.limit("300 per hour, 100 per minute")
def api_browse_path():
    subpath = request.args.get('path', '')

    try:
        if subpath:
            validate_path(subpath)

        base_path = get_safe_file_path(REPO_DIR, subpath)
        if not base_path:
            app_logger.error(f"API: Caminho inseguro: {subpath}")
            return jsonify({"error": "Caminho inseguro", "items": [], "current_path": subpath, "parent_path": None}), 403

        if not os.path.exists(base_path):
            app_logger.error(f"API: Caminho não encontrado: {base_path}")
            return jsonify({"error": "Caminho não encontrado", "items": [], "current_path": subpath, "parent_path": None}), 404

        if not is_safe_path(REPO_DIR, base_path):
            app_logger.error(f"API: Tentativa de acesso a caminho fora do diretório base: {base_path}")
            return jsonify({"error": "Acesso proibido", "items": [], "current_path": subpath, "parent_path": None}), 403

        if os.path.isfile(base_path):
            app_logger.warning(f"API: Tentativa de listar um arquivo como diretório: {base_path}")
            return jsonify({"error": "Caminho é um arquivo, não um diretório", "items": [], "current_path": subpath, "parent_path": None}), 400

        items_data = []
        dir_items = os.listdir(base_path)

        for item_name_raw in dir_items:
            item_name = fix_windows_filename(item_name_raw)
            item_name = remove_surrogates(item_name)
            
            if item_name.lower() in ['thumbs.db', 'desktop.ini', 'thumbs.db:encryptable']:
                continue
            
            original_path_os = os.path.join(base_path, item_name_raw)
            
            current_api_path = subpath.strip('/')
            display_name = item_name 

            item_type = 'pasta' if os.path.isdir(original_path_os) else 'arquivo'
            item_icon = 'fa-folder text-warning' if item_type == 'pasta' else 'fa-file'
            
            path_for_next_action = ""
            thumbnail_url = None
            caminho_relativo_video = None
            
            if item_type == 'pasta':
                path_for_next_action = os.path.join(current_api_path, display_name).replace('\\', '/')
            else: 
                if current_api_path == '':
                    path_for_next_action = os.path.join('/files', display_name).replace('\\', '/')
                else:
                    path_for_next_action = os.path.join('/files', current_api_path, display_name).replace('\\', '/')
                
                if not path_for_next_action.startswith('/'):
                     path_for_next_action = '/' + path_for_next_action

                caminho_relativo_fs = os.path.join(current_api_path, display_name).replace('\\', '/')
                if current_api_path == '':
                    caminho_relativo_fs = display_name

                ext_lower = display_name.lower().split('.')[-1] if '.' in display_name else ''
                if f'.{ext_lower}' in VIDEO_EXTENSIONS:
                    caminho_relativo_video = caminho_relativo_fs
                
                if ext_lower in ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp']:
                    thumbnail_url = f"/api/thumbnail?path={caminho_relativo_fs}"

            item_entry = {
                'nome': display_name,
                'tipo': item_type,
                'icone': item_icon,
                'caminho_acao': path_for_next_action, 
                'caminho_relativo_video': caminho_relativo_video,
                'thumbnail_url': thumbnail_url,
                'tamanho': get_size_format(os.path.getsize(original_path_os)) if item_type == 'arquivo' else '-',
                'data': get_modified_time(original_path_os)
            }
            items_data.append(item_entry)

        items_data = sorted(items_data, key=lambda x: (0 if x['tipo'] == 'pasta' else 1, x['nome'].lower()))
        
        parent_api_path = None
        if subpath and subpath != '/':
            parent_api_path = os.path.dirname(subpath.strip('/')).replace('\\', '/')
            if parent_api_path == '.' or parent_api_path == subpath.strip('/'): 
                parent_api_path = ''
        elif subpath == '/':
            parent_api_path = ''

        return jsonify({
            "current_path": subpath if subpath else '', 
            "parent_path": parent_api_path, 
            "items": items_data
        })

    except Exception as e:
        app_logger.error(f"API: Erro ao processar caminho {subpath}: {str(e)}")
        return jsonify({"error": f"Erro interno ao processar o caminho: {str(e)}", "items": [], "current_path": subpath, "parent_path": None}), 500

@app.route('/api/video')
@login_required
@log_request_info
@limiter.limit("1000 per hour, 200 per minute")
def api_video():
    file_path_relative = request.args.get('path')
    if not file_path_relative:
        app_logger.error("API Vídeo: Parâmetro 'path' ausente.")
        return jsonify({"error": "Parâmetro 'path' ausente"}), 400

    try:
        full_file_path = get_safe_file_path(REPO_DIR, file_path_relative)

        if not full_file_path or not os.path.isfile(full_file_path):
            app_logger.error(f"API Vídeo: Arquivo não encontrado ou caminho inválido: Relativo='{file_path_relative}', Absoluto='{full_file_path}'")
            return jsonify({"error": "Arquivo não encontrado ou acesso negado"}), 404

        access_logger.info(f"Streaming de vídeo solicitado: Usuário '{current_user.cpf if current_user else 'N/A'}' acessando '{file_path_relative}'")
        
        return safe_send_file(REPO_DIR, file_path_relative, as_attachment=False)

    except Exception as e:
        app_logger.error(f"API Vídeo: Erro ao servir vídeo '{file_path_relative}': {str(e)}")
        return jsonify({"error": "Erro interno ao processar o vídeo"}), 500

@app.route('/api/image')
@login_required
@log_request_info
@limiter.limit("500 per hour, 100 per minute")
def api_image():
    """Serve imagens originais com controle de cache melhorado"""
    try:
        subpath = request.args.get('path', '')
        
        if not subpath:
            return "Caminho não especificado", 400
            
        validate_path(subpath)
        file_path = get_safe_file_path(REPO_DIR, subpath)
        
        if not file_path or not os.path.exists(file_path) or not is_safe_path(REPO_DIR, file_path):
            app_logger.warning(f"Imagem: Arquivo não encontrado ou inseguro: {subpath}")
            return "Arquivo não encontrado", 404
            
        if not os.path.isfile(file_path):
            app_logger.warning(f"Imagem: Caminho não é um arquivo: {subpath}")
            return "Caminho não é um arquivo", 400
            
        ext = subpath.lower().split('.')[-1] if '.' in subpath else ''
        if ext not in ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'svg', 'tiff']:
            app_logger.warning(f"Imagem: Arquivo não é uma imagem suportada: {subpath}")
            return "Arquivo não é uma imagem", 400
            
        app_logger.debug(f"Servindo imagem original: {subpath}")
        return safe_send_file(REPO_DIR, subpath, as_attachment=False, cache_timeout=3600)
        
    except Exception as e:
        app_logger.error(f"Erro ao servir imagem original {subpath}: {str(e)}")
        return "Erro interno", 500

@app.route('/api/thumbnail')
@login_required
@log_request_info
@limiter.limit("500 per hour, 100 per minute")
def api_thumbnail():
    file_path_query = request.args.get('path')
    if not file_path_query:
        app_logger.warning("api_thumbnail: Parâmetro 'path' ausente na requisição.")
        abort(400, "Parâmetro 'path' é obrigatório.")

    app_logger.info(f"api_thumbnail: Recebida solicitação para thumbnail do caminho: {file_path_query}")

    try:
        filename = os.path.basename(file_path_query)
        file_path = get_safe_file_path(REPO_DIR, file_path_query)

        if not file_path:
            app_logger.warning(f"api_thumbnail: Caminho inválido ou inseguro solicitado: {file_path_query}")
            abort(404, "Arquivo não encontrado ou acesso negado.")

        if not os.path.exists(file_path):
            app_logger.warning(f"api_thumbnail: Arquivo não existe no caminho físico: {file_path}")
            abort(404, "Arquivo não encontrado.")

        file_ext = os.path.splitext(filename)[1].lower()

        if file_ext in VIDEO_EXTENSIONS:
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
        
        app_logger.info(f"api_thumbnail: Gerando thumbnail para imagem '{filename}' usando PIL.")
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
            response.make_conditional(request)
            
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

    except FileNotFoundError:
        app_logger.warning(f"api_thumbnail: Arquivo não encontrado no sistema: {file_path_query}")
        abort(404, "Arquivo não encontrado.")
    except PermissionError:
        app_logger.error(f"api_thumbnail: Permissão negada ao acessar o arquivo: {file_path_query}")
        abort(403, "Permissão negada.")
    except Exception as e:
        app_logger.error(f"api_thumbnail: Erro inesperado: {str(e)} - Path: {file_path_query}")
        abort(500, f"Erro interno ao processar a solicitação de miniatura: {str(e)}")

# Registrar rotas
app.add_url_rule('/', 'login', routes.login, methods=['GET', 'POST'])
app.add_url_rule('/logout', 'logout', login_required(routes.logout))
app.add_url_rule('/files/', 'files', login_required(routes.files), defaults={'subpath': ''})
app.add_url_rule('/files/<path:subpath>', 'files_with_path', login_required(routes.files))
app.add_url_rule('/index', 'index', routes.index)

# Rotas de API
app.add_url_rule('/api/browse_path', 'api_browse_path', login_required(routes.api_browse_path))
app.add_url_rule('/api/video', 'api_video', login_required(routes.api_video))
app.add_url_rule('/api/image', 'api_image', login_required(routes.api_image))
app.add_url_rule('/api/thumbnail', 'api_thumbnail', login_required(routes.api_thumbnail))
app.add_url_rule('/favicon.ico', 'favicon', routes.favicon)
app.add_url_rule('/healthz', 'healthz', routes.healthz)

# Registrar manipuladores de erro
app.register_error_handler(404, routes.pagina_nao_encontrada)
app.register_error_handler(403, routes.acesso_proibido)
app.register_error_handler(500, routes.erro_interno)
app.register_error_handler(429, routes.ratelimit_handler)

# Aplicar limitadores de taxa às rotas específicas
limiter.limit(RATE_LIMITS['login'])(app.view_functions['login'])
limiter.limit(RATE_LIMITS['files'])(app.view_functions['files'])
limiter.limit(RATE_LIMITS['files'])(app.view_functions['files_with_path'])
limiter.limit(RATE_LIMITS['api_browse'])(app.view_functions['api_browse_path'])
limiter.limit(RATE_LIMITS['api_video'])(app.view_functions['api_video'])
limiter.limit(RATE_LIMITS['api_image'])(app.view_functions['api_image'])
limiter.limit(RATE_LIMITS['api_thumbnail'])(app.view_functions['api_thumbnail'])
limiter.exempt(app.view_functions['favicon'])
limiter.exempt(app.view_functions['healthz'])
limiter.exempt(app.view_functions['pagina_nao_encontrada'])
limiter.exempt(app.view_functions['acesso_proibido'])
limiter.exempt(app.view_functions['erro_interno'])

# Registrar função para logging de requisições
app.before_request(log_request_info)

if __name__ == '__main__':
    print("Iniciando aplicação Flask para visualizar o repositório...")
    app.run(host='0.0.0.0', port=5000, debug=True, threaded=True) 