# OXEN Marketing Data Automation

Aplicacao web em Flask para acesso seguro a um repositorio de arquivos SMB da empresa ficticia **OXEN**, com autenticacao via banco SQL Server, navegacao assíncrona (AJAX), streaming de video com suporte a `Range` e geracao/cache de miniaturas para imagens e videos.

O objetivo do projeto e oferecer uma camada de acesso controlado e performatico para consulta e download de arquivos corporativos, mantendo rastreabilidade por logs e controles basicos de seguranca (CSRF, rate limit, validacao de caminho, protecao de cookies e CSP).

## Arquitetura e Fluxo Tecnico

### Visao geral dos componentes

- `app.py`: ponto de entrada da execucao local; inicia o servidor Flask usando variaveis de ambiente.
- `app/__init__.py`: cria e configura a aplicacao Flask, middlewares, login manager, limiter, talisman, rotas e handlers.
- `app/config.py`: concentrador de configuracoes de runtime (repositorio, cache de thumbnail, CSP, limites por rota).
- `app/routes.py`: camada HTTP (paginas e APIs).
- `app/db_manager.py`: conexao SQL Server + autenticacao e cache de usuario.
- `app/file_security.py`: protecoes de path traversal e envio seguro de arquivos.
- `app/thumbnail_manager.py`: pipeline de miniaturas com cache em memoria/disco e fallback.
- `app/middleware.py`: bloqueio temporario por excesso de tentativas e logging de requisicoes.
- `start.sh`: bootstrap de container (diretorios, montagem SMB e inicializacao da aplicacao).

### Ordem de execucao (container)

1. `docker-compose.yml` sobe o servico e injeta variaveis via `.env`.
2. `start.sh` prepara cache/logs, valida `SMB_SERVER` e `SMB_SHARE`, monta o compartilhamento SMB em `/mnt/repositorio`.
3. `start.sh` executa `python app.py`.
4. `app.py` importa `app` (de `app/__init__.py`) e inicia o Flask.
5. `app/__init__.py` aplica configuracao, seguranca, limites e registra rotas.

### Fluxo de autenticacao

1. Cliente envia `POST /` com usuario e senha.
2. `app/routes.py::login()` sanitiza entrada e chama `get_db_manager().login(...)`.
3. `app/db_manager.py` consulta SQL Server via `pyodbc`.
4. Em sucesso, `Flask-Login` cria sessao autenticada e o usuario e redirecionado para `/files`.
5. Middlewares registram tentativa e aplicam bloqueio temporario por IP quando necessario.

### Fluxo de navegacao de arquivos

1. Front-end carrega `templates/arquivos.html`.
2. JavaScript chama `GET /api/browse_path?path=<subpath>`.
3. Backend valida caminho com `validate_path()` + `get_safe_file_path()` + `is_safe_path()`.
4. API lista conteudo de `/mnt/repositorio`, monta metadados (tipo, tamanho, data, acao) e retorna JSON.
5. Front-end renderiza lista/cards sem recarregar pagina.

### Fluxo de leitura, download e streaming

- **Download de arquivo**: rota `/files/<path>` valida acesso e usa `safe_send_file(...)`.
- **Imagem original**: `/api/image` com validacao de extensao e cache HTTP.
- **Video**: `/api/video` determina `mimetype` e usa envio com suporte a `Range`.
- **Conteudo Fancybox**: `/file_content/<path>` entrega view embutida para preview em modal.

### Fluxo de miniaturas e cache

1. Front-end solicita `/api/thumbnail?path=<arquivo>`.
2. Backend identifica tipo (imagem/video).
3. `thumbnail_manager` tenta cache em memoria.
4. Em cache miss, tenta cache em disco (`/app/thumbnail_cache`).
5. Se necessario, gera thumbnail:
   - video: `ffmpeg`
   - imagem: `Pillow`
6. Retorna resposta com `ETag` e `Cache-Control` para reduzir trafego em requisicoes futuras.

### Entradas e saidas de dados

- **Entradas**:
  - Credenciais do usuario (formulario de login)
  - Variaveis de ambiente (SMB, DB, Flask, logs)
  - Arquivos do share SMB montado
- **Saidas**:
  - HTML/CSS/JS para UI
  - JSON para navegacao de diretorios
  - Binarios de download/streaming
  - Logs de aplicacao, acesso e seguranca
  - Arquivos de miniatura em cache

## Tecnologias Utilizadas

- Python 3.10
- Flask
- Flask-Login
- Flask-WTF (CSRF)
- Flask-Limiter (rate limit)
- Flask-Talisman (headers de seguranca/CSP)
- PyODBC + ODBC Driver 17 for SQL Server
- Pillow (thumbnail de imagens)
- FFmpeg (thumbnail de videos)
- Docker e Docker Compose
- SMB/CIFS (montagem de compartilhamento)