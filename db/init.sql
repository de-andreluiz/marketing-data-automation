-- Executado automaticamente pelo container postgres na primeira subida
-- (banco já criado via POSTGRES_DB, aqui só criamos a tabela e um usuário de teste)

CREATE TABLE IF NOT EXISTS tableusers (
    usuario VARCHAR(50) PRIMARY KEY,
    senha VARCHAR(255) NOT NULL,
    ra_nome VARCHAR(255) NOT NULL
);

-- Senha 'teste123' já armazenada como hash bcrypt (nunca em texto puro —
-- o backend recusa login se a senha no banco não for um hash bcrypt válido)
INSERT INTO tableusers (usuario, senha, ra_nome)
VALUES ('12345678900', '$2b$12$XYTi/YxxxKM11WewYtTxWedyjOEWsgEG4WVj/nCe5JkqEdfGybMpu', 'Usuário Teste')
ON CONFLICT (usuario) DO NOTHING;
