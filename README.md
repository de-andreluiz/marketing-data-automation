# PoC de Gerenciamento de Arquivos em Rede

Uma Prova de Conceito (PoC) desenvolvida para portfólio: uma aplicação web demonstrativa para acesso a arquivos SMB por meio de uma interface com autenticação (modelo). A integração com banco e recursos de infraestrutura é descrita como exemplo, focando em arquitetura e UX, sem depender de um ambiente corporativo real.

## Funcionalidades

- Interface web moderna com navegação AJAX para arquivos em compartilhamento SMB
- Autenticação de usuários via banco de dados SQL Server
- Exibição do nome do usuário (RA_NOME) após login
- Navegação fluida sem recarregamento de página
- Preservação de caracteres acentuados nos nomes de arquivos
- Download de arquivos
- Interface responsiva com animações e transições suaves
- Breadcrumbs para navegação intuitiva
- Containerização com Docker
- Tratamento robusto de codificação para caracteres especiais

## Requisitos

- Docker e Docker Compose
- SQL Server acessível na rede
- Compartilhamento SMB acessível na rede
- Credenciais de acesso ao compartilhamento SMB e banco SQL Server

## Configuração

### 1. Configure as variáveis de ambiente

Crie um arquivo `.env` baseado no `.env.example`:

```bash
# Configurações para conexão SMB
SMB_SERVER=servidor.local
SMB_SHARE=Repositorio
SMB_USERNAME=seu_usuario
SMB_PASSWORD=sua_senha
SMB_DOMAIN=WORKGROUP

# Configurações para SQL Server
SQL_SERVER=seu_servidor_sql
SQL_DATABASE=seu_banco
SQL_USERNAME=usuario_sql
SQL_PASSWORD=senha_sql
SQL_DRIVER=ODBC Driver 17 for SQL Server
```

### 2. Estrutura do Banco de Dados

A aplicação requer uma tabela de usuários com a seguinte estrutura:

```sql
CREATE TABLE usuarios (
    USUARIO VARCHAR(50) PRIMARY KEY,  -- CPF do usuário
    SENHA VARCHAR(100) NOT NULL,      -- Senha em texto plano
    RA_NOME VARCHAR(255) NOT NULL     -- Nome completo do usuário
);

-- Exemplo de inserção
INSERT INTO usuarios (USUARIO, SENHA, RA_NOME) VALUES 
('12345678901', '123', 'João Silva'),
('98765432100', 'senha123', 'Maria Santos');
```

### 3. Build e execução com Docker Compose

```bash
# Construir a imagem
docker-compose build

# Iniciar o container
docker-compose up -d
```

Acesse o sistema em: http://localhost:5000

## Como Usar

1. **Login**: Use seu CPF (USUARIO) e senha cadastrados no banco SQL Server
2. **Navegação**: Após login, você verá seu nome (RA_NOME) exibido no cabeçalho
3. **Arquivos**: Navegue pelos arquivos usando a interface AJAX - a URL permanece `/files` durante toda a navegação
4. **Breadcrumbs**: Use os breadcrumbs para navegar rapidamente entre pastas
5. **Download**: Clique nos arquivos para baixá-los

## Estrutura do Projeto

```
.
├── app.py                # Aplicação principal Flask
├── db_manager.py         # Gerenciador de conexão SQL Server
├── user_model.py         # Modelo de usuário para Flask-Login
├── Dockerfile            # Configuração Docker com ODBC Driver 17
├── docker-compose.yml    # Configuração do ambiente Docker
├── start.sh              # Script para montagem SMB e inicialização
├── requirements.txt      # Dependências Python
├── static/               # Arquivos estáticos
│   └── style.css         # Estilos CSS com animações
└── templates/            # Templates HTML
    ├── login.html        # Página de login
    ├── arquivos.html     # Interface AJAX de arquivos
    └── erro.html         # Página de erro
```

## Recursos Técnicos

### Autenticação SQL Server
- Conexão via Microsoft ODBC Driver 17 for SQL Server
- Autenticação baseada em CPF (campo USUARIO)
- Exibição do nome completo (campo RA_NOME)
- Sessões seguras com Flask-Login

### Interface AJAX
- Navegação sem recarregamento de página
- URL fixa em `/files` durante navegação
- Carregamento dinâmico de conteúdo
- Spinner de carregamento e animações

### Animações e UX
- Transições suaves entre estados
- Animações fade-in para linhas da tabela
- Efeitos hover nos elementos interativos
- Breadcrumbs animados
- Spinner de carregamento estilizado

## Tratamento de Caracteres Especiais

O sistema implementa tratamento robusto para caracteres especiais:

1. **Múltiplas estratégias de codificação**: UTF-8, Latin1, CP1252
2. **Normalização Unicode**: NFC para manter acentos corretos
3. **Remoção segura de surrogates**: Sem perder acentuação
4. **Correção automática**: Para nomes de arquivos do Windows
5. **Cabeçalhos HTTP apropriados**: Codificação correta no navegador

## Solução de Problemas

### Erro de conexão SQL Server

```bash
# Verifique os logs do container
docker-compose logs

# Teste conectividade SQL Server
telnet seu_servidor_sql 1433
```

### Erro de conexão SMB

```bash
# Verificar montagem SMB no container
docker exec -it nome_do_container ls /mnt/share
```

### Problemas de autenticação

1. Verifique se o usuário existe na tabela com CPF correto
2. Confirme as credenciais do SQL Server no `.env`
3. Teste a conexão SQL Server externamente

### Problemas com caracteres especiais

1. Verifique codificação UTF-8 no navegador
2. Examine logs para erros específicos: `docker-compose logs`
3. Para erros persistentes, renomeie arquivos problemáticos no SMB

## Desenvolvimento

Para desenvolvimento local:

```bash
# Instalar dependências
pip install -r requirements.txt

# Configurar variáveis de ambiente
cp .env.example .env

# Executar aplicação
python app.py
```

## Segurança

⚠️ **Importante para Produção:**

- Implementar HTTPS
- Hash das senhas no banco de dados
- Validação de entrada rigorosa
- Rate limiting para login
- Logs de auditoria
- Integração com Active Directory/LDAP

## Dependências Principais

- **Flask**: Framework web
- **Flask-Login**: Gerenciamento de sessões
- **pyodbc**: Conectividade SQL Server
- **Microsoft ODBC Driver 17**: Driver SQL Server
- **Docker**: Containerização

# Aplicação Flask para Visualização de Repositório

Esta aplicação permite visualizar e fazer download de arquivos e diretórios de um repositório com controle de acesso via login.

## Sistema de Cache de Thumbnails Otimizado

A aplicação conta com um sistema avançado de cache para thumbnails de imagens e vídeos, garantindo performance e responsividade:

- **Cache em memória**: Thumbnails mais acessados são mantidos em memória para acesso ultra-rápido
- **Cache em disco**: Miniaturas persistentes entre reinicializações do container
- **ETag e controle de cache HTTP**: Suporte para cache no navegador e respostas 304 Not Modified
- **Pré-geração em background**: Thumbnails são gerados automaticamente enquanto o usuário navega
- **Limpeza automática**: Thumbnails antigos são removidos para economizar espaço
- **Otimização de processamento**: Uso de algoritmos otimizados para geração mais rápida
- **Multithreading**: Processamento não-bloqueante para melhor experiência do usuário
- **Cache tmpfs**: Armazenamento de cache em memória RAM via tmpfs para acesso ultra-rápido

### Configurações Disponíveis

```python
# Em config.py
THUMBNAIL_CACHE_DIR = '/app/thumbnail_cache'  # Diretório de cache persistente
THUMBNAIL_SIZE = (200, 200)                   # Tamanho padrão de thumbnails
THUMBNAIL_QUALITY = 85                        # Qualidade JPEG (0-100)
THUMBNAIL_CACHE_DAYS = 30                     # Dias para manter thumbnails em cache
PREGENERATE_THUMBNAILS = True                 # Gera thumbnails em background
```

### Estratégia de Cache Multi-Camada

O sistema implementa várias camadas de cache para otimizar a performance:

1. **Cache Browser**: Uso de ETag e controle de cache no navegador
2. **Cache em memória**: Armazenamento dos thumbnails mais acessados diretamente na RAM da aplicação
3. **Cache tmpfs**: Volume Docker montado em memória RAM para acesso rápido a thumbnails
4. **Cache em disco**: Persistência de thumbnails entre reinicializações
5. **Cache de navegação**: Resultados de listagem de diretórios são cacheados para reduzir consultas repetidas
6. **Cache de usuário**: Dados de usuário são armazenados em cache para reduzir consultas ao banco de dados

### Streaming de Vídeo Otimizado

O sistema inclui uma implementação otimizada de streaming de vídeo:

- **Chunking inteligente**: Tamanho de chunks otimizado para reduzir número de requisições
- **Cabeçalhos de cache**: Configuração adequada para permitir cache no navegador
- **Suporte a Range**: Implementação eficiente de requisições de intervalo (HTTP Range)
- **ETag**: Geração de ETag baseado no conteúdo para validação de cache

### Otimização Docker

O container Docker foi otimizado para melhor performance:

- **Volume tmpfs**: Cache de thumbnails armazenado em RAM
- **Limite de recursos**: Configuração apropriada de memória e CPU
- **Volumes otimizados**: Uso de flag `:delegated` para melhor performance em montagens

## Estrutura Modular do Projeto

A aplicação está dividida nos seguintes módulos:

- **app_modular.py**: Arquivo principal da aplicação que configura o Flask e registra rotas
- **routes.py**: Contém todas as funções de manipulação das rotas
- **config.py**: Configurações globais da aplicação
- **utils.py**: Funções utilitárias para manipulação de arquivos e formatação
- **thumbnail_manager.py**: Funções para geração de miniaturas de imagens e vídeos
- **file_security.py**: Funções de segurança para manipulação de arquivos
- **user_model.py**: Modelo do usuário para autenticação
- **db_manager.py**: Gerenciamento de conexões com o banco de dados
- **secure_logging.py**: Configuração de logs de segurança e aplicação

## Como Usar a Versão Modular

Para usar a versão modular em vez da versão monolítica (arquivo app.py):

1. Execute a aplicação modular:

```
python app_modular.py
```

## Vantagens da Versão Modular

- **Melhor organização do código**: Cada arquivo tem uma responsabilidade específica
- **Manutenção mais fácil**: É mais fácil localizar e corrigir problemas
- **Testabilidade**: Facilita a escrita de testes unitários
- **Escalabilidade**: Novas funcionalidades podem ser adicionadas em módulos específicos
- **Colaboração**: Múltiplos desenvolvedores podem trabalhar em diferentes módulos simultaneamente 