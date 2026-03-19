"""
Ponto de entrada principal da aplicação Flask para visualização de repositório
"""

from app import app

if __name__ == '__main__':
    print("Iniciando aplicação Flask para visualização de repositório...")
    app.run(host='0.0.0.0', port=5000, debug=True, threaded=True) 