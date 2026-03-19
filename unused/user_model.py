from flask_login import UserMixin
from db_manager import db_manager
from secure_logging import app_logger

class User(UserMixin):
    def __init__(self, id, cpf, ra_nome, password=None):
        self.id = id
        self.cpf = cpf
        self.ra_nome = ra_nome
        self.password = password
    
    @staticmethod
    def get_by_cpf(cpf):
        """Busca um usuário pelo CPF no banco de dados"""
        user_data = db_manager.get_user_by_cpf(cpf)
        if user_data:
            user_id = user_data[0]
            retrieved_cpf = user_data[1]
            stored_password_hash = user_data[2]
            ra_nome = user_data[3] if len(user_data) > 3 else "Nome não disponível"
            
            return User(user_id, retrieved_cpf, ra_nome, stored_password_hash)
        return None
    
    @staticmethod
    def authenticate(cpf_numeros, provided_password):
        """Autentica um usuário com CPF (apenas números) e senha"""
        user = User.get_by_cpf(cpf_numeros)
        if user:
            app_logger.info(f"Autenticação para CPF (apenas números): {cpf_numeros} - Senha Fornecida (primeiros 3 chars): {provided_password[:3]}*** - Hash Esperado do DB: {user.password}")
            if db_manager.verify_password(provided_password, user.password):
                return user
            else:
                app_logger.warning(f"Falha na verificação de senha para CPF: {cpf_numeros}")
        else:
            app_logger.warning(f"Usuário não encontrado para CPF (apenas números): {cpf_numeros}")
        return None 