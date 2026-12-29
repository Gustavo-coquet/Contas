# Finanças do Ed. Brasília

## Testar no seu computador
1. Instale o Python (python.org).
2. Coloque o `dados_iniciais.json` na pasta do projeto e rode: `pip install -r requirements.txt`
3. `python criar_senhas.py` (cria a senha do síndico e a dos moradores)
4. `python app.py` e abra http://127.0.0.1:5000

## Guardar o código no GitHub
1. Em github.com, crie um repositório **Private** chamado `condominio`.
2. Use **uploading an existing file** e arraste o conteúdo desta pasta (inclusive as pastas `templates` e `static`).
3. Não envie `dados_iniciais.json`, `condominio.db` nem `.chave_secreta`: eles têm dados do prédio ou segredos.

## Colocar online (PythonAnywhere)
O GitHub guarda o código, mas não executa Python. Quem roda o site é o PythonAnywhere.
1. Crie uma conta em pythonanywhere.com.
2. Em **Consoles > Bash**: `git clone https://github.com/SEU_GITHUB/condominio.git`
   Como o repositório é privado, informe seu usuário e, no lugar da senha, um token criado em
   GitHub > Settings > Developer settings > Personal access tokens (só leitura deste repositório).
3. Em **Files**, entre na pasta `condominio` e envie o `dados_iniciais.json`.
4. No console:
   `cd condominio && python3 -m venv venv && venv/bin/pip install -r requirements.txt && venv/bin/python criar_senhas.py`
5. Em **Web > Add a new web app > Manual configuration**, escolha a versão do Python igual à de `python3 --version`.
6. Em **Virtualenv**, informe `/home/SEU_USUARIO/condominio/venv`
7. Abra o **WSGI configuration file**, apague tudo e cole:

       import sys
       sys.path.insert(0, "/home/SEU_USUARIO/condominio")
       from app import app as application

8. Ligue **Force HTTPS** e clique em **Reload**.
9. No plano gratuito, entre de tempos em tempos no painel para renovar o site.

Para atualizar depois: `cd condominio && git pull` e clique em **Reload**.

## Uso no dia a dia
- Clique no nome do mês (✎) para lançar contas e marcar quem pagou.
- **+ Abrir próximo mês** cria o mês seguinte.
- **Baixar Excel** serve de cópia de segurança. Faça uma por mês.

Os dados ficam em `condominio.db`. Ao atualizar o sistema, não apague esse arquivo.

## Regras (iguais às da planilha)
- Valor por apto = (luz + água + taxa) / 6. Despesa extra sai do caixa e não entra no rateio.
- Saldo = saldo inicial (R$ 4.682,83) + pagamentos recebidos − luz, água e extras.
