# OXEN Marketing Data Automation

Aplicacao web em Flask para acesso seguro a um repositorio de arquivos da empresa ficticia **OXEN**, com autenticacao via banco PostgreSQL, navegacao assíncrona (AJAX), visualizacao embutida de imagens/videos/PDF/audio com navegacao entre arquivos, streaming de video com suporte a `Range` e geracao/cache de miniaturas.

O objetivo do projeto e oferecer uma camada de acesso controlado e performatico para consulta e download de arquivos corporativos, mantendo rastreabilidade por logs e controles basicos de seguranca (CSRF, rate limit, validacao de caminho, protecao de cookies e CSP).

A aplicacao le os arquivos de `REPO_DIR` (`/mnt/repositorio` dentro do container), que e populado via volume do Docker Compose — pode ser uma pasta local (uso local/dev, atraves da variavel `REPO_LOCAL_PATH` no `.env`) ou qualquer outro caminho que o host ja tenha montado (ex.: um compartilhamento SMB montado no host). A aplicacao em si nao faz mais a montagem CIFS — isso ficou fora do escopo deste projeto.

## Arquitetura e Fluxo Tecnico

### Visao geral dos componentes

- `app.py`: ponto de entrada da execucao local; inicia o servidor Flask usando variaveis de ambiente.
- `app/__init__.py`: cria e configura a aplicacao Flask, middlewares, login manager, limiter, talisman, rotas e handlers.
- `app/config.py`: concentrador de configuracoes de runtime (repositorio, extensoes suportadas por tipo, mimetypes de video, cache de thumbnail, CSP, limites por rota).
- `app/routes.py`: camada HTTP (paginas e APIs).
- `app/db_manager.py`: conexao PostgreSQL (`psycopg2`) + autenticacao e cache de usuario.
- `app/file_security.py`: protecoes de path traversal e envio seguro de arquivos.
- `app/thumbnail_manager.py`: pipeline de miniaturas com cache em memoria/disco e fallback, alem da checagem de compatibilidade de codec de video via `ffprobe`.
- `app/middleware.py`: bloqueio temporario por excesso de tentativas e logging de requisicoes.
- `start.sh`: bootstrap de container (diretorios, cache e inicializacao da aplicacao).

### Ordem de execucao (container)

1. `docker-compose.yml` sobe os servicos `postgres` e `repositorio`, injetando variaveis via `.env`.
2. O servico `repositorio` so inicia apos o Postgres reportar saudavel (`depends_on: condition: service_healthy`).
3. `start.sh` prepara cache/logs e valida que `/mnt/repositorio` esta montado (via volume, SMB ou pasta local dependendo do ambiente).
4. `start.sh` executa `python app.py`.
5. `app.py` importa `app` (de `app/__init__.py`) e inicia o Flask.
6. `app/__init__.py` aplica configuracao, seguranca, limites e registra rotas.

Nenhum servico tem `restart` automatico configurado: em ambiente local nada sobe sozinho apos reiniciar a maquina, apenas via `docker compose up` manual.

### Fluxo de autenticacao

1. Cliente envia `POST /` com usuario e senha.
2. `app/routes.py::login()` sanitiza entrada e chama `get_db_manager().login(...)`.
3. `app/db_manager.py` consulta PostgreSQL via `psycopg2` (tabela `tableusers`).
4. Em sucesso, `Flask-Login` cria sessao autenticada e o usuario e redirecionado para `/files`.
5. Middlewares registram tentativa e aplicam bloqueio temporario por IP quando necessario.
6. Em `FLASK_ENV=development` o cookie de sessao nao exige HTTPS (`SESSION_COOKIE_SECURE=False`), permitindo teste local via `http://localhost`.

### Fluxo de navegacao de arquivos

1. Front-end carrega `templates/arquivos.html`.
2. JavaScript chama `GET /api/browse_path?path=<subpath>` (resultado cacheado em memoria por 5 minutos por diretorio).
3. Backend valida caminho com `validate_path()` + `get_safe_file_path()` + `is_safe_path()`.
4. API lista conteudo de `REPO_DIR`, monta metadados (tipo, tamanho, data, acao, thumbnail) e retorna JSON.
5. Front-end renderiza lista/cards sem recarregar pagina. Na visualizacao em lista, imagens e videos mostram a miniatura real na coluna de tipo; os demais tipos mostram um icone por categoria.

### Fluxo de visualizacao de arquivo (`/file_content/<path>`)

Cada arquivo clicavel abre uma pagina de visualizacao dedicada (usada tanto dentro do modal Fancybox quanto acessada diretamente):

- **Imagens** (`.jpg .jpeg .png .gif .bmp .webp`): exibidas via `/api/image`.
- **Video** (`.mp4 .webm .mov .m4v .avi .mkv .flv .wmv`): exibido via `/api/video`, com o `mimetype` real do container declarado na tag `<source>` (mapa `VIDEO_MIMETYPES`). Antes de reproduzir, o backend roda `ffprobe` (com cache em memoria) para checar se os codecs de audio/video sao suportados nativamente pelo navegador (H.264/VP8/VP9/AV1 + AAC/MP3/Opus/Vorbis); se nao forem, mostra uma mensagem explicativa com botao de download em vez de tentar tocar.
- **PDF** (`.pdf`): exibido embutido via `/api/pdf` (iframe, `Content-Disposition: inline`).
- **Audio** (`.mp3`): exibido via player `<audio>` usando `/api/audio`, com suporte a `Range` para seek.
- **Outros tipos**: aparecem normalmente na listagem, sem preview — apenas download.

A pagina de visualizacao tambem oferece:
- Navegacao entre arquivos anterior/proximo da mesma pasta (setas na tela, teclado `←`/`→`) via troca AJAX (`?format=json`) com efeito de crossfade, sem recarregar a pagina.
- Tecla `Esc` e botao "Voltar para a pasta" fecham o modal Fancybox (quando embutido em iframe) ou navegam para a pasta (quando acessado direto).
- Botao de download (icone) e animacao leve de entrada ao abrir a midia.

### Fluxo de leitura, download e streaming

- **Download de arquivo**: rota `/files/<path>` valida acesso e usa `safe_send_file(...)`.
- **Imagem original**: `/api/image` com validacao de extensao e cache HTTP.
- **Video**: `/api/video` usa o mimetype real do container e suporte a `Range` para streaming.
- **PDF**: `/api/pdf` serve o arquivo inline (nao forca download).
- **Audio**: `/api/audio` serve o mp3 inline com suporte a `Range`.
- **Conteudo do visualizador**: `/file_content/<path>` entrega a view embutida para preview (imagem, video, pdf, audio ou mensagem de "sem preview"); aceita `?format=json` para navegacao via AJAX.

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
  - Variaveis de ambiente (banco, repositorio, Flask, logs)
  - Arquivos do repositorio montado
- **Saidas**:
  - HTML/CSS/JS para UI
  - JSON para navegacao de diretorios e visualizacao de arquivo
  - Binarios de download/streaming (imagem, video, pdf, audio)
  - Logs de aplicacao, acesso e seguranca
  - Arquivos de miniatura em cache

## Tecnologias Utilizadas

- Python 3.10
- Flask
- Flask-Login
- Flask-WTF (CSRF)
- Flask-Limiter (rate limit)
- Flask-Talisman (headers de seguranca/CSP)
- psycopg2 + PostgreSQL
- Pillow (thumbnail de imagens)
- FFmpeg / ffprobe (thumbnail de video e checagem de compatibilidade de codec)
- Docker e Docker Compose
