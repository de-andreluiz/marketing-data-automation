import os
import re
import datetime
import mimetypes
from flask import render_template, abort, send_file, request, redirect, url_for, jsonify, g, session, current_app
from flask_login import login_user, logout_user, login_required, current_user
import threading

from app.config import REPO_DIR, VIDEO_EXTENSIONS, IMAGE_EXTENSIONS, AUDIO_EXTENSIONS, PDF_EXTENSIONS, VIDEO_MIMETYPES
from app.user_model import User
from app.forms import LoginForm, validate_path
from app.file_security import is_safe_path, safe_send_file, get_safe_file_path
from app.utils import get_size_format, get_modified_time, fix_windows_filename, remove_surrogates
from app.thumbnail_manager import generate_video_thumbnail, generate_image_thumbnail, pregenerate_thumbnails_for_directory, is_video_playable_in_browser
from app.secure_logging import app_logger, security_logger, access_logger
from app.db_manager import get_db_manager

# Cache para diretórios já navegados para reduzir requisições repetidas
# Estrutura: {caminho: {'items': items_data, 'timestamp': hora_do_cache}}
DIR_CACHE = {}
DIR_CACHE_TIMEOUT = 300  # 5 minutos em segundos
DIR_CACHE_LOCK = threading.Lock()

def _get_file_content_context(subpath):
    """Monta o contexto (tipo, vizinhos, URLs) usado pela página/JSON de visualização de arquivo."""
    safe_path = get_safe_file_path(REPO_DIR, subpath)
    if not safe_path or not os.path.isfile(safe_path) or not is_safe_path(REPO_DIR, safe_path):
        app_logger.error(f"FancyBox: Caminho inválido ou não é arquivo: {subpath}")
        abort(404)

    _, ext = os.path.splitext(subpath)
    ext_lower = ext.lower()

    file_type = "other"
    video_mimetype = None
    video_supported = True
    if ext_lower in VIDEO_EXTENSIONS:
        file_type = "video"
        video_mimetype = VIDEO_MIMETYPES.get(ext_lower, 'video/mp4')
        video_supported = is_video_playable_in_browser(safe_path)
    elif ext_lower in IMAGE_EXTENSIONS:
        file_type = "image"
    elif ext_lower in PDF_EXTENSIONS:
        file_type = "pdf"
    elif ext_lower in AUDIO_EXTENSIONS:
        file_type = "audio"

    # Calcula pasta pai, e arquivo anterior/próximo (mesma ordem exibida na grade)
    subpath_normalizado = subpath.replace('\\', '/').strip('/')
    parent_dir = os.path.dirname(subpath_normalizado)
    safe_parent_dir = get_safe_file_path(REPO_DIR, parent_dir) if parent_dir else REPO_DIR

    prev_path = None
    next_path = None
    if safe_parent_dir and os.path.isdir(safe_parent_dir):
        irmaos = sorted(
            (n for n in os.listdir(safe_parent_dir) if os.path.isfile(os.path.join(safe_parent_dir, n))),
            key=lambda n: n.lower()
        )
        nome_atual = os.path.basename(subpath_normalizado)
        if nome_atual in irmaos:
            idx = irmaos.index(nome_atual)
            if idx > 0:
                prev_path = (parent_dir + '/' + irmaos[idx - 1]) if parent_dir else irmaos[idx - 1]
            if idx < len(irmaos) - 1:
                next_path = (parent_dir + '/' + irmaos[idx + 1]) if parent_dir else irmaos[idx + 1]

    back_url = url_for('files_with_path', subpath=parent_dir) if parent_dir else url_for('files')

    return {
        'file_path': subpath,
        'file_type': file_type,
        'video_mimetype': video_mimetype,
        'video_supported': video_supported,
        'parent_dir': parent_dir,
        'prev_path': prev_path,
        'next_path': next_path,
        'back_url': back_url,
    }


@login_required
def file_content(subpath):
    """Rota para servir o conteúdo de um arquivo para o FancyBox."""
    try:
        ctx = _get_file_content_context(subpath)

        if request.args.get('format') == 'json':
            media_url = None
            if ctx['file_type'] == 'image':
                media_url = url_for('api_image', path=ctx['file_path'])
            elif ctx['file_type'] == 'video':
                media_url = url_for('api_video', path=ctx['file_path'])
            elif ctx['file_type'] == 'pdf':
                media_url = url_for('api_pdf', path=ctx['file_path'])
            elif ctx['file_type'] == 'audio':
                media_url = url_for('api_audio', path=ctx['file_path'])

            return jsonify({
                'file_name': ctx['file_path'].split('/')[-1],
                'file_type': ctx['file_type'],
                'video_mimetype': ctx['video_mimetype'],
                'video_supported': ctx['video_supported'],
                'media_url': media_url,
                'download_url': url_for('files_with_path', subpath=ctx['file_path']),
                'page_url': url_for('file_content', subpath=ctx['file_path']),
                'prev_url': url_for('file_content', subpath=ctx['prev_path']) if ctx['prev_path'] else None,
                'next_url': url_for('file_content', subpath=ctx['next_path']) if ctx['next_path'] else None,
                'back_url': ctx['back_url'],
            })

        return render_template('fancybox_content.html', REPO_DIR=REPO_DIR, **ctx)

    except Exception as e:
        app_logger.error(f"Erro ao servir conteúdo para FancyBox ({subpath}): {str(e)}")
        abort(500)

def login():
    """Rota de login"""
    if current_user.is_authenticated:
        return redirect(url_for('files'))
        
    form = LoginForm()
    erro = None
    
    if request.method == 'POST' and form.validate_on_submit():
        cpf_formatado = form.cpf.data
        senha = form.senha.data
        
        cpf_numeros = re.sub(r'[^0-9]', '', cpf_formatado)
        
        app_logger.info(f"Tentativa de login para usuário: {cpf_numeros}")
        app_logger.debug(f"Tentativa de login - CPF Apenas Números para consulta: {cpf_numeros}")
        
        # Usar o db_manager diretamente
        db = get_db_manager()
        user_data = db.login(cpf_numeros, senha)
        
        if user_data:
            key = f"failed_attempts_{request.remote_addr}"
            if key in session:
                session.pop(key, None)
                
            user = User(user_data['cpf'], user_data['ra_nome'])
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

def logout():
    """Rota de logout"""
    if current_user.is_authenticated:
        security_logger.info(f"Logout do usuário: {current_user.cpf} de {request.remote_addr}")
        # Limpar cache do usuário quando faz logout
        db = get_db_manager()
        db.limpar_cache(current_user.cpf)
    
    logout_user()
    return redirect(url_for('login'))
        
def files(subpath):
    """Rota para visualização de arquivos"""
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

def index():
    """Rota index que redireciona para a página adequada"""
    if current_user.is_authenticated:
        return redirect(url_for('files'))
    else:
        return redirect(url_for('login'))

def get_from_dir_cache(path):
    """Recupera um diretório do cache"""
    with DIR_CACHE_LOCK:
        if path in DIR_CACHE:
            cache_entry = DIR_CACHE[path]
            cache_age = datetime.datetime.now() - cache_entry['timestamp']
            
            # Se o cache ainda é válido (menos de 5 minutos)
            if cache_age.total_seconds() < DIR_CACHE_TIMEOUT:
                app_logger.debug(f"Usando cache de diretório para: {path}")
                return cache_entry['items']
    return None

def add_to_dir_cache(path, items_data):
    """Adiciona um diretório ao cache"""
    with DIR_CACHE_LOCK:
        DIR_CACHE[path] = {
            'items': items_data,
            'timestamp': datetime.datetime.now()
        }
        app_logger.debug(f"Adicionado ao cache de diretório: {path}")

def api_browse_path():
    """API para navegação em diretórios"""
    subpath = request.args.get('path', '')

    try:
        if subpath:
            validate_path(subpath)

        # Verificar primeiro no cache de diretórios
        cached_items = get_from_dir_cache(subpath)
        if cached_items:
            app_logger.debug(f"API: Usando cache de diretório para: {subpath}")
            return jsonify({
                "current_path": subpath if subpath else '', 
                "parent_path": os.path.dirname(subpath.strip('/')).replace('\\', '/') if subpath and subpath != '/' else None,
                "items": cached_items
            })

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
                    # Definir thumbnail_url para vídeos para usar o endpoint /api/thumbnail
                    thumbnail_url = f"/api/thumbnail?path={caminho_relativo_fs}"
                elif ext_lower in ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp']: # Imagens estáticas
                    thumbnail_url = f"/api/thumbnail?path={caminho_relativo_fs}"
                # Para outros tipos de arquivo, thumbnail_url permanecerá None (ou como estava antes)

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
        
        # Adicionar ao cache
        add_to_dir_cache(subpath, items_data)
        
        parent_api_path = None
        if subpath and subpath != '/':
            parent_api_path = os.path.dirname(subpath.strip('/')).replace('\\', '/')
            if parent_api_path == '.' or parent_api_path == subpath.strip('/'): 
                parent_api_path = ''
        elif subpath == '/':
            parent_api_path = ''

        # Pré-gerar thumbnails em background se houver imagens no diretório
        try:
            pregenerate_thumbnails_for_directory(base_path, items_data)
        except Exception as e:
            app_logger.error(f"API: Erro ao pré-gerar thumbnails para {subpath}: {str(e)}")

        return jsonify({
            "current_path": subpath if subpath else '', 
            "parent_path": parent_api_path, 
            "items": items_data
        })

    except Exception as e:
        app_logger.error(f"API: Erro ao processar caminho {subpath}: {str(e)}")
        return jsonify({"error": f"Erro interno ao processar o caminho: {str(e)}", "items": [], "current_path": subpath, "parent_path": None}), 500

def api_video():
    """API para streaming de vídeos"""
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

        # Usa o mapa de mimetypes reais por extensão (mimetypes.guess_type não conhece
        # todos os formatos, ex: .mkv, e isso faz o navegador rejeitar a reprodução)
        ext_lower = os.path.splitext(file_path_relative)[1].lower()
        mimetype = VIDEO_MIMETYPES.get(ext_lower, 'video/mp4')
        app_logger.info(f"API Vídeo: Servindo '{file_path_relative}' com mimetype '{mimetype}'")

        response = safe_send_file(
            repo_dir=REPO_DIR, 
            relative_path=file_path_relative, 
            as_attachment=False, 
            mimetype=mimetype
        )
        
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Range'
        response.headers['Accept-Ranges'] = 'bytes'
        
        return response

    except Exception as e:
        app_logger.error(f"API Vídeo: Erro ao servir vídeo '{file_path_relative}': {str(e)}")
        return jsonify({"error": "Erro interno ao processar o vídeo"}), 500

def api_image():
    """API para servir imagens com cache melhorado"""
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
        response = safe_send_file(repo_dir=REPO_DIR, relative_path=subpath, as_attachment=False, mimetype=f"image/{ext}")
        response.headers['Cache-Control'] = 'public, max-age=3600'
        return response
        
    except Exception as e:
        app_logger.error(f"Erro ao servir imagem original {subpath}: {str(e)}")
        return "Erro interno", 500

def api_pdf():
    """API para servir PDFs para visualização embutida (sem forçar download)"""
    try:
        subpath = request.args.get('path', '')

        if not subpath:
            return "Caminho não especificado", 400

        validate_path(subpath)
        file_path = get_safe_file_path(REPO_DIR, subpath)

        if not file_path or not os.path.exists(file_path) or not is_safe_path(REPO_DIR, file_path):
            app_logger.warning(f"PDF: Arquivo não encontrado ou inseguro: {subpath}")
            return "Arquivo não encontrado", 404

        if not os.path.isfile(file_path):
            return "Caminho não é um arquivo", 400

        ext = subpath.lower().split('.')[-1] if '.' in subpath else ''
        if ext != 'pdf':
            app_logger.warning(f"PDF: Arquivo não é um PDF: {subpath}")
            return "Arquivo não é um PDF", 400

        response = safe_send_file(repo_dir=REPO_DIR, relative_path=subpath, as_attachment=False, mimetype='application/pdf')
        response.headers['Cache-Control'] = 'public, max-age=3600'
        return response

    except Exception as e:
        app_logger.error(f"Erro ao servir PDF {subpath}: {str(e)}")
        return "Erro interno", 500

def api_audio():
    """API para servir áudio (mp3) com suporte a Range para seek"""
    file_path_relative = request.args.get('path')
    if not file_path_relative:
        return jsonify({"error": "Parâmetro 'path' ausente"}), 400

    try:
        full_file_path = get_safe_file_path(REPO_DIR, file_path_relative)

        if not full_file_path or not os.path.isfile(full_file_path):
            app_logger.error(f"API Áudio: Arquivo não encontrado ou caminho inválido: {file_path_relative}")
            return jsonify({"error": "Arquivo não encontrado ou acesso negado"}), 404

        ext = file_path_relative.lower().split('.')[-1] if '.' in file_path_relative else ''
        if ext != 'mp3':
            return jsonify({"error": "Arquivo não é um áudio suportado"}), 400

        access_logger.info(f"Streaming de áudio solicitado: Usuário '{current_user.cpf if current_user else 'N/A'}' acessando '{file_path_relative}'")

        response = safe_send_file(
            repo_dir=REPO_DIR,
            relative_path=file_path_relative,
            as_attachment=False,
            mimetype='audio/mpeg'
        )
        response.headers['Accept-Ranges'] = 'bytes'
        return response

    except Exception as e:
        app_logger.error(f"API Áudio: Erro ao servir áudio '{file_path_relative}': {str(e)}")
        return jsonify({"error": "Erro interno ao processar o áudio"}), 500

def api_thumbnail():
    """API para gerar e servir miniaturas"""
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
            return generate_video_thumbnail(file_path, file_path_query, filename, file_ext)
        
        return generate_image_thumbnail(file_path, filename)

    except FileNotFoundError:
        app_logger.warning(f"api_thumbnail: Arquivo não encontrado no sistema: {file_path_query}")
        abort(404, "Arquivo não encontrado.")
    except PermissionError:
        app_logger.error(f"api_thumbnail: Permissão negada ao acessar o arquivo: {file_path_query}")
        abort(403, "Permissão negada.")
    except Exception as e:
        app_logger.error(f"api_thumbnail: Erro inesperado: {str(e)} - Path: {file_path_query}")
        abort(500, f"Erro interno ao processar a solicitação de miniatura: {str(e)}")

def favicon():
    """Rota para servir o favicon"""
    try:
        return send_file('static/images/favicon.ico', mimetype='image/x-icon')
    except FileNotFoundError:
        return '', 404

def healthz():
    """Rota para verificação de saúde da aplicação"""
    return jsonify({"status": "healthy"}), 200

def pagina_nao_encontrada(e):
    """Handler para erro 404"""
    security_logger.info(f"Página não encontrada: {request.path} - IP: {request.remote_addr}")
    return render_template('erro.html', mensagem="Página não encontrada"), 404

def acesso_proibido(e):
    """Handler para erro 403"""
    security_logger.warning(f"Acesso proibido: {request.path} - IP: {request.remote_addr} - Usuário: {current_user.username if current_user.is_authenticated else 'anônimo'}")
    return render_template('erro.html', mensagem="Acesso proibido"), 403

def erro_interno(e):
    """Handler para erro 500"""
    security_logger.error(f"Erro interno do servidor: {request.path} - IP: {request.remote_addr} - Erro: {str(e)}")
    return render_template('erro.html', mensagem="Erro interno do servidor"), 500

def ratelimit_handler(e):
    """Handler para erro de rate limit"""
    security_logger.warning(f"Limite de taxa excedido: {request.path} - IP: {request.remote_addr} - User-Agent: {request.headers.get('User-Agent', 'Unknown')}")
    return render_template('erro.html', mensagem="Muitas tentativas. Por favor, tente novamente mais tarde."), 429

def register_routes(app, login_manager, limiter):
    """Registra todas as rotas da aplicação"""
    # Rotas principais
    app.add_url_rule('/', 'login', login, methods=['GET', 'POST'])
    app.add_url_rule('/logout', 'logout', login_required(logout))
    app.add_url_rule('/files/', 'files', login_required(files), defaults={'subpath': ''})
    app.add_url_rule('/files/<path:subpath>', 'files_with_path', login_required(files))
    app.add_url_rule('/index', 'index', index)
    app.add_url_rule('/file_content/<path:subpath>', 'file_content', file_content)
    
    # Rotas de API
    app.add_url_rule('/api/browse_path', 'api_browse_path', login_required(api_browse_path))
    app.add_url_rule('/api/video', 'api_video', login_required(api_video))
    app.add_url_rule('/api/image', 'api_image', login_required(api_image))
    app.add_url_rule('/api/pdf', 'api_pdf', login_required(api_pdf))
    app.add_url_rule('/api/audio', 'api_audio', login_required(api_audio))
    app.add_url_rule('/api/thumbnail', 'api_thumbnail', login_required(api_thumbnail))
    app.add_url_rule('/favicon.ico', 'favicon', favicon)
    app.add_url_rule('/healthz', 'healthz', healthz)
    
    # Aplicar limites de taxa às rotas
    from app.config import RATE_LIMITS
    limiter.limit(RATE_LIMITS['login'])(app.view_functions['login'])
    limiter.limit(RATE_LIMITS['files'])(app.view_functions['files'])
    limiter.limit(RATE_LIMITS['files'])(app.view_functions['files_with_path'])
    limiter.limit(RATE_LIMITS['api_browse'])(app.view_functions['api_browse_path'])
    limiter.limit(RATE_LIMITS['api_video'])(app.view_functions['api_video'])
    limiter.limit(RATE_LIMITS['api_image'])(app.view_functions['api_image'])
    limiter.limit(RATE_LIMITS['api_image'])(app.view_functions['api_pdf'])
    limiter.limit(RATE_LIMITS['api_video'])(app.view_functions['api_audio'])
    limiter.limit(RATE_LIMITS['api_thumbnail'])(app.view_functions['api_thumbnail'])
    limiter.exempt(app.view_functions['favicon'])
    limiter.exempt(app.view_functions['healthz'])
    
    return app

def register_error_handlers(app):
    """Registra handlers de erro da aplicação"""
    app.register_error_handler(404, pagina_nao_encontrada)
    app.register_error_handler(403, acesso_proibido)
    app.register_error_handler(500, erro_interno)
    app.register_error_handler(429, ratelimit_handler)
    
    return app 