from flask_login import UserMixin
from app.db_manager import get_db_manager
from app.secure_logging import app_logger

class User(UserMixin):
    def __init__(self, cpf, ra_nome):
        self.id = cpf
        self.cpf = cpf
        self.ra_nome = ra_nome
        
    def get_id(self):
        return self.cpf
        
    @staticmethod
    def authenticate(cpf, senha):
        """Autentica um usuário pelo CPF e senha"""
        try:
            db = get_db_manager()
            user_data = db.login(cpf, senha)
            
            if user_data:
                return User(user_data['cpf'], user_data['ra_nome'])
        except Exception as e:
            app_logger.error(f"Erro na autenticação do usuário {cpf}: {str(e)}")
        return None

def load_user(user_id_from_session):
    """Função para carregar um usuário pelo CPF usado como ID na sessão"""
    try:
        db = get_db_manager()
        user_data = db.get_user_by_cpf(user_id_from_session)
        
        if user_data:
            return User(user_data['cpf'], user_data['ra_nome'])
    except Exception as e:
        app_logger.error(f"Erro geral ao carregar usuário: {str(e)}")
    
    return None 