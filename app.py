"""
Ponto de entrada principal da aplicação Flask para visualização de repositório
"""

import os
from app import app

if __name__ == '__main__':
    print("Iniciando aplicação Flask para visualização de repositório...")
    app.run(
        host=os.getenv('FLASK_RUN_HOST', '0.0.0.0'),
        port=int(os.getenv('FLASK_RUN_PORT', '5000')),
        debug=os.getenv('FLASK_DEBUG', 'true').lower() == 'true',
        threaded=True,
    )