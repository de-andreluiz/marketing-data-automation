import os
import bcrypt
import pyodbc
import re
from dotenv import load_dotenv
from app.secure_logging import app_logger
import threading
from datetime import datetime, timedelta
from flask import current_app
from werkzeug.local import LocalProxy

load_dotenv()

# Cache de usuários para reduzir consultas ao banco de dados
# Chave: CPF, Valor: {'user_data': dados_do_usuario, 'timestamp': hora_do_cache}
USER_CACHE = {}
USER_CACHE_TIMEOUT = 600  # 10 minutos em segundos (aumentado para reduzir consultas)

class DatabaseManager:
    def __init__(self):
        self._connection = None
        self._lock = threading.Lock()
        app_logger.info("db_manager: Tentando conectar ao banco de dados...")
        self.connect()

    def connect(self):
        """Estabelece conexão com o banco de dados SQL Server"""
        with self._lock:
            try:
                server = os.environ.get('DB_SERVER')
                database = os.environ.get('DB_NAME')
                username = os.environ.get('DB_USERNAME')
                password = os.environ.get('DB_PASSWORD')
                driver = os.environ.get('DB_DRIVER', '{ODBC Driver 17 for SQL Server}')
                
                if not all([server, database, username, password, driver]):
                    app_logger.error("db_manager.connect: Variáveis de ambiente do banco de dados não configuradas completamente. Verifique DB_SERVER, DB_NAME, DB_USERNAME, DB_PASSWORD.")
                    return

                app_logger.info(f"db_manager.connect: Conectando com DB_SERVER: {server}, DB_NAME: {database}, DB_USERNAME: {username}, Driver: {driver}")
                
                connection_string = f'DRIVER={driver};SERVER={server};DATABASE={database};UID={username};PWD={password};TrustServerCertificate=yes;MARS_Connection=yes;'
                
                self._connection = pyodbc.connect(connection_string)
                self._connection.autocommit = True
                app_logger.info("db_manager.connect: Conexão com o banco de dados SQL Server estabelecida com SUCESSO (autocommit=True).")
            except pyodbc.Error as ex:
                sqlstate = ex.args[0]
                app_logger.error(f"db_manager.connect: ERRO de PyODBC ao conectar ao banco de dados: SQLSTATE-{sqlstate} - {ex}")
            except Exception as e:
                app_logger.error(f"db_manager.connect: ERRO GERAL ao conectar ao banco de dados: {str(e)}")

    def get_connection(self):
        """Retorna uma conexão ativa com o banco de dados"""
        if self._connection is None:
            self.connect()
        return self._connection
        
    def get_cursor(self):
        """Retorna um cursor para executar comandos SQL"""
        conn = self.get_connection()
        if conn:
            return conn.cursor()
        return None

    def close(self):
        """Fecha a conexão com o banco de dados"""
        with self._lock:
            if self.get_cursor():
                self.get_cursor().close()
                app_logger.info("db_manager.close: Cursor fechado.")
            if self._connection:
                self._connection.close()
                app_logger.info("db_manager.close: Conexão com o banco de dados fechada.")

    def login(self, cpf, senha):
        """
        Realiza o login de um usuário
        
        Args:
            cpf (str): CPF do usuário
            senha (str): Senha do usuário
            
        Returns:
            dict: Dados do usuário ou None
        """
        try:
            user_data = self.get_user_by_cpf(cpf)
            
            if not user_data:
                app_logger.warning(f"db_manager.login: Usuário '{cpf}' não encontrado")
                return None
                
            # Verificar se a senha está correta diretamente
            if user_data['senha'] == senha:
                app_logger.info(f"db_manager.login: Autenticação bem-sucedida para usuário '{cpf}'")
                return user_data
            else:
                app_logger.warning(f"db_manager.login: Senha incorreta para usuário '{cpf}'")
                return None
        except Exception as e:
            app_logger.error(f"db_manager.login: ERRO ao autenticar usuário '{cpf}': {str(e)}")
            return None

    def get_user_by_cpf(self, cpf):
        """
        Obtém um usuário pelo CPF.
        
        Args:
            cpf (str): CPF do usuário
            
        Returns:
            dict: Dados do usuário ou None
        """
        # Verificar cache primeiro
        if cpf in USER_CACHE:
            cache_entry = USER_CACHE[cpf]
            cache_age = datetime.now() - cache_entry['timestamp']
            
            # Se o cache ainda é válido
            if cache_age.total_seconds() < USER_CACHE_TIMEOUT:
                app_logger.debug(f"db_manager.get_user_by_cpf: Usando usuário em cache para CPF '{cpf}'")
                return cache_entry['user_data']
        
        # Cache não disponível, buscar no banco de dados
        if not self._connection:
            app_logger.error("db_manager.get_user_by_cpf: Nenhuma conexão ativa com o banco de dados.")
            return None
            
        try:
            cursor = self.get_cursor()
            if not cursor:
                app_logger.error("db_manager.get_user_by_cpf: Não foi possível obter um cursor para o banco de dados.")
                return None
            
            query = "SELECT USUARIO, USUARIO, SENHA, RA_NOME FROM tableUsers WHERE TRIM(USUARIO) = ?"
            app_logger.info(f"db_manager.get_user_by_cpf: Executando consulta: {query} com CPF: '{cpf}'")
            cursor.execute(query, (cpf,))
            row = cursor.fetchone()
            
            if row:
                usuario_db = row[0].strip() if row[0] else None
                cpf_db = row[1].strip() if row[1] else None
                senha_db = row[2].strip() if row[2] else None
                nome_db = row[3].strip() if row[3] else None
                
                # Armazenar no cache
                user_data = {
                    'cpf': cpf_db,
                    'senha': senha_db,
                    'usuario': usuario_db,
                    'ra_nome': nome_db
                }
                
                USER_CACHE[cpf] = {
                    'user_data': user_data,
                    'timestamp': datetime.now()
                }
                
                app_logger.info(f"db_manager.get_user_by_cpf: Usuário encontrado no BD para CPF '{cpf}'. USUARIO_DB='{usuario_db}'")
                return user_data
            else:
                app_logger.warning(f"db_manager.get_user_by_cpf: Usuário NÃO encontrado no BD para CPF '{cpf}'.")
                return None
        except pyodbc.Error as ex:
            sqlstate = ex.args[0]
            app_logger.error(f"db_manager.get_user_by_cpf: ERRO de PyODBC ao buscar usuário: SQLSTATE-{sqlstate} - {ex}")
            return None
        except Exception as e:
            app_logger.error(f"db_manager.get_user_by_cpf: ERRO GERAL ao buscar usuário no BD: {str(e)}")
            return None

    def verify_password(self, provided_password, stored_password):
        """Verifica se a senha fornecida corresponde à senha armazenada (hash)"""
        app_logger.debug(f"db_manager.verify_password: Verificando senha. Fornecida (primeiros 3): {provided_password[:3]}***, Armazenada (tipo): {type(stored_password)}, Armazenada (valor): {str(stored_password)[:30]}...")
        try:
            if isinstance(stored_password, str):
                app_logger.debug("db_manager.verify_password: Senha armazenada é string.")
                if not stored_password.startswith('$2b$'):
                    app_logger.warning("db_manager.verify_password: Senha armazenada não é hash bcrypt. Comparando diretamente.")
                    match = (provided_password == stored_password)
                    app_logger.info(f"db_manager.verify_password: Comparação direta resultado: {match}")
                    return match
                stored_password_bytes = stored_password.encode('utf-8')
                app_logger.debug("db_manager.verify_password: Senha armazenada (string hash) convertida para bytes.")
            elif isinstance(stored_password, bytes):
                app_logger.debug("db_manager.verify_password: Senha armazenada já é bytes.")
                stored_password_bytes = stored_password
                if not stored_password_bytes.startswith(b'$2b$'):
                    app_logger.warning("db_manager.verify_password: Senha armazenada (bytes) não parece ser hash bcrypt. Tentando decodificar e comparar.")
                    try:
                        match = (provided_password == stored_password_bytes.decode('utf-8'))
                        app_logger.info(f"db_manager.verify_password: Comparação direta (bytes decodificados) resultado: {match}")
                        return match
                    except UnicodeDecodeError:
                        app_logger.error("db_manager.verify_password: Erro ao decodificar senha em bytes para comparação direta.")
                        return False
            else:
                app_logger.error(f"db_manager.verify_password: Tipo de senha armazenada inesperado: {type(stored_password)}")
                return False
            
            app_logger.debug(f"db_manager.verify_password: Tentando bcrypt.checkpw com senha fornecida e hash bytes: {stored_password_bytes}")
            check_result = bcrypt.checkpw(provided_password.encode('utf-8'), stored_password_bytes)
            app_logger.info(f"db_manager.verify_password: Resultado de bcrypt.checkpw: {check_result}")
            return check_result
        except Exception as e:
            app_logger.error(f"db_manager.verify_password: ERRO ao verificar senha: {str(e)}")
            return False

    def limpar_cache(self, cpf=None):
        """
        Limpa o cache de usuários
        
        Args:
            cpf (str, optional): CPF específico para limpar do cache. Se None, limpa todo o cache.
        """
        if cpf:
            if cpf in USER_CACHE:
                del USER_CACHE[cpf]
                app_logger.debug(f"db_manager.limpar_cache: Cache removido para CPF '{cpf}'")
        else:
            USER_CACHE.clear()
            app_logger.debug("db_manager.limpar_cache: Cache completo de usuários limpo")
    
    def limpar_cache_antigo(self):
        """Remove entradas antigas do cache"""
        agora = datetime.now()
        to_remove = []
        
        for cpf, cache_entry in USER_CACHE.items():
            cache_age = agora - cache_entry['timestamp']
            if cache_age.total_seconds() >= USER_CACHE_TIMEOUT:
                to_remove.append(cpf)
                
        for cpf in to_remove:
            del USER_CACHE[cpf]
            
        if to_remove:
            app_logger.debug(f"db_manager.limpar_cache_antigo: Removidas {len(to_remove)} entradas antigas do cache")

# Instância singleton do gerenciador de DB
_db_instance = None

def get_db_manager():
    """Retorna a instância do gerenciador de banco de dados"""
    global _db_instance
    if _db_instance is None:
        _db_instance = DatabaseManager()
    return _db_instance

# Inicializar tarefa de limpeza periódica do cache
import time

def _cache_cleanup_task():
    """Tarefa em background para limpar entradas antigas do cache periodicamente"""
    while True:
        time.sleep(60)  # Verifica a cada minuto
        try:
            db_manager = get_db_manager()
            db_manager.limpar_cache_antigo()
        except Exception as e:
            app_logger.error(f"Erro na tarefa de limpeza de cache: {str(e)}")

# Iniciar a tarefa de limpeza em uma thread separada
cleanup_thread = threading.Thread(target=_cache_cleanup_task, daemon=True)
cleanup_thread.start()

# Criar um LocalProxy para acesso ao banco de dados via current_app
db = LocalProxy(get_db_manager) 