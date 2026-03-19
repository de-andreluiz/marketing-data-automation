from flask import render_template, abort, send_file, request, redirect, url_for, flash, session, Response, g, jsonify
from flask_login import login_user, logout_user, login_required, current_user
import os
import datetime
import re
from forms import LoginForm, validate_path
from file_security import is_safe_path, safe_send_file, get_safe_file_path
from secure_logging import app_logger, security_logger, access_logger, log_request_info, log_security_event
from user_model import User
from utils import get_size_format, get_modified_time, fix_windows_filename, remove_surrogates, sanitize_filename
from thumbnail_manager import generate_video_thumbnail, generate_image_thumbnail
from config import REPO_DIR, VIDEO_EXTENSIONS, THUMBNAIL_CACHE_DIR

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

def logout():
    if current_user.is_authenticated:
        security_logger.info(f"Logout do usuário: {current_user.cpf} de {request.remote_addr}")
    
    logout_user()
    return redirect(url_for('login'))
        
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

def index():
    if current_user.is_authenticated:
        return redirect(url_for('files'))
    else:
        return redirect(url_for('login'))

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

def pagina_nao_encontrada(e):
    security_logger.info(f"Página não encontrada: {request.path} - IP: {request.remote_addr}")
    return render_template('erro.html', mensagem="Página não encontrada"), 404

def acesso_proibido(e):
    security_logger.warning(f"Acesso proibido: {request.path} - IP: {request.remote_addr} - Usuário: {current_user.username if current_user.is_authenticated else 'anônimo'}")
    return render_template('erro.html', mensagem="Acesso proibido"), 403

def erro_interno(e):
    security_logger.error(f"Erro interno do servidor: {request.path} - IP: {request.remote_addr} - Erro: {str(e)}")
    return render_template('erro.html', mensagem="Erro interno do servidor"), 500

def ratelimit_handler(e):
    security_logger.warning(f"Limite de taxa excedido: {request.path} - IP: {request.remote_addr} - User-Agent: {request.headers.get('User-Agent', 'Unknown')}")
    return render_template('erro.html', mensagem="Muitas tentativas. Por favor, tente novamente mais tarde."), 429

def favicon():
    try:
        return send_file('static/images/favicon.ico', mimetype='image/x-icon')
    except FileNotFoundError:
        return '', 404

def healthz():
    return jsonify({"status": "healthy"}), 200 