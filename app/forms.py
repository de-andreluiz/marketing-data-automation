from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired, Length, Regexp, ValidationError

class LoginForm(FlaskForm):
    cpf = StringField('Usuário', validators=[
        DataRequired(message="O campo usuário é obrigatório"),
        Length(min=1, max=50, message="O usuário deve ter entre 1 e 50 caracteres")
    ])
    senha = PasswordField('Senha', validators=[
        DataRequired(message="A senha é obrigatória"),
        Length(min=3, max=50, message="A senha deve ter entre 3 e 50 caracteres")
    ])
    submit = SubmitField('Entrar')

def validate_path(path):
    """Valida que um caminho não contém caracteres ou sequências perigosas"""
    if path is None:
        return True
        
    if '..' in path:
        raise ValidationError('Caminho inválido: não é permitido acessar diretórios pais')
    
    invalid_chars = ['~', '`', '|', '*', '<', '>', '^']
    for char in invalid_chars:
        if char in path:
            raise ValidationError(f'Caminho contém caracteres inválidos: {char}')
    
    risky_patterns = [';', '&&', '||', '`', '$', '$(', '${']
    for pattern in risky_patterns:
        if pattern in path:
            raise ValidationError(f'Caminho contém padrões de injeção: {pattern}')
    
    return True 