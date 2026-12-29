"""Define a senha do síndico. Rode: python criar_senhas.py"""
from getpass import getpass
from werkzeug.security import generate_password_hash
from app import Banco

def pedir(nome):
    while True:
        s = getpass(f"Senha do {nome} (mínimo 8 caracteres, não aparece na tela): ")
        if len(s) >= 8 and s == getpass("Repita a senha: "):
            return s
        print("Senha curta ou diferente. Tente de novo.")

senha = pedir("SÍNDICO (pode editar)")
con = Banco()
con.execute("INSERT INTO config VALUES (?,?) ON CONFLICT (chave) DO UPDATE SET valor=excluded.valor", ("senha_sindico", generate_password_hash(senha)))
con.commit()
print("Senha salva.")
