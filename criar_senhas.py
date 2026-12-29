"""Define as senhas de acesso. Rode: python criar_senhas.py"""
import sqlite3
from getpass import getpass
from werkzeug.security import generate_password_hash
from app import BANCO

def pedir(nome):
    while True:
        s = getpass(f"Senha do {nome} (mínimo 8 caracteres, não aparece na tela): ")
        if len(s) >= 8 and s == getpass("Repita a senha: "):
            return s
        print("Senha curta ou diferente. Tente de novo.")

sindico = pedir("SÍNDICO (pode editar)")
while True:
    morador = pedir("MORADOR (só consulta)")
    if morador != sindico:
        break
    print("As duas senhas precisam ser diferentes.")
con = sqlite3.connect(BANCO)
for chave, senha in (("senha_sindico", sindico), ("senha_morador", morador)):
    con.execute("INSERT OR REPLACE INTO config VALUES (?,?)", (chave, generate_password_hash(senha)))
con.commit()
print("Senhas salvas.")
