# Finanças do Ed. Brasília

## Testar no seu computador
1. Instale o Python (python.org).
2. Coloque o `dados_iniciais.json` na pasta do projeto e rode: `pip install -r requirements.txt`
3. `python criar_senhas.py` (cria a senha do síndico)
4. `python app.py` e abra http://127.0.0.1:5000

## Colocar online (Render + Neon, como no Ensalamento)
1. Em neon.tech, crie um projeto chamado `contas` e copie a **connection string**.
2. Em dashboard.render.com: **New + > Blueprint** e escolha o repositório `Contas`.
3. Preencha:
   - `DATABASE_URL`: a connection string do Neon
   - `SENHA_SINDICO`: senha de quem edita (mínimo 8 caracteres)
4. Quando o status virar **Live**, abra o endereço, entre com a senha do síndico e
   envie o `dados_iniciais.json` (só na primeira vez).

No plano gratuito o site dorme sem uso, e o primeiro acesso demora um pouco.

## Uso no dia a dia
- Qualquer pessoa com o endereço consulta sem senha. Para editar, clique em **Administrador**.
- Clique no nome do mês (✎) para lançar contas e marcar quem pagou.
- **+ Abrir próximo mês** cria o mês seguinte.
- **Baixar Excel** serve de cópia de segurança. Faça uma por mês.

Online, os dados ficam no Neon. No seu computador, no arquivo `condominio.db`.

## Regras (iguais às da planilha)
- Valor por apto = (luz + água + taxa) / 6. Cada mês aceita várias despesas extras; elas saem do caixa e não entram no rateio.
- Saldo = saldo inicial + pagamentos recebidos − luz, água e extras.
