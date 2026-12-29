"""Sistema de finanças do condomínio. Rode: python app.py"""
import io, json, os, re, secrets, sqlite3, time
from datetime import date
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from openpyxl import Workbook
from openpyxl.styles import Font
from werkzeug.security import check_password_hash

BASE = Path(__file__).resolve().parent
BANCO = Path(os.environ.get("CONDOMINIO_DB", BASE / "condominio.db"))
URL_BANCO = os.environ.get("DATABASE_URL")  # Postgres (Neon); sem ela, usa SQLite local
NO_RENDER = bool(os.environ.get("RENDER"))
if NO_RENDER and not URL_BANCO:
    raise RuntimeError("Configure DATABASE_URL: o disco do Render é apagado a cada reinício.")
NOMES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]
LIMITE_CONSUMO = 90  # m³ de água por mês

def chave_secreta():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    arq = BASE / ".chave_secreta"
    if not arq.exists():
        arq.write_text(secrets.token_hex(32))
    return arq.read_text()

app = Flask(__name__)
app.secret_key = chave_secreta()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SECURE=NO_RENDER, MAX_CONTENT_LENGTH=200_000)

# ---------- banco de dados ----------
ESQUEMA = [
    "CREATE TABLE IF NOT EXISTS config (chave TEXT PRIMARY KEY, valor TEXT)",
    """CREATE TABLE IF NOT EXISTS meses (competencia TEXT PRIMARY KEY, luz DOUBLE PRECISION,
       agua DOUBLE PRECISION, extra DOUBLE PRECISION, consumo DOUBLE PRECISION, taxa DOUBLE PRECISION,
       obs TEXT DEFAULT '', conta_receita INTEGER DEFAULT 1, conta_despesa INTEGER DEFAULT 1)""",
    """CREATE TABLE IF NOT EXISTS pagamentos (competencia TEXT, apto TEXT, pago INTEGER DEFAULT 0,
       PRIMARY KEY (competencia, apto))""",
    """CREATE TABLE IF NOT EXISTS despesas (competencia TEXT, ordem INTEGER, descricao TEXT,
       valor DOUBLE PRECISION, PRIMARY KEY (competencia, ordem))""",
]

class Banco:
    """Mesmo código SQL para SQLite (no seu computador) e Postgres (online)."""
    def __init__(self):
        if URL_BANCO:
            import psycopg
            from psycopg.rows import dict_row
            self.con = psycopg.connect(URL_BANCO, row_factory=dict_row)
        else:
            self.con = sqlite3.connect(BANCO)
            self.con.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if URL_BANCO:
            sql = re.sub(r":(\w+)", r"%(\1)s", sql.replace("?", "%s"))
        cur = self.con.cursor()
        cur.execute(sql, params)
        return cur

    def executemany(self, sql, linhas):
        for linha in linhas:
            self.execute(sql, linha)

    def commit(self):
        self.con.commit()

    def close(self):
        self.con.close()

def migrar_extras(con):
    """Passa o antigo campo único 'extra' para a lista de despesas (roda uma vez só por mês)."""
    con.execute("""INSERT INTO despesas (competencia, ordem, descricao, valor)
                   SELECT competencia, 1, 'Despesa extra', extra FROM meses
                   WHERE extra IS NOT NULL AND extra <> 0
                   ON CONFLICT (competencia, ordem) DO NOTHING""")
    con.execute("UPDATE meses SET extra=NULL WHERE extra IS NOT NULL")

def importar(con, dados):
    """Carrega o dados_iniciais.json. Só grava no final, se tudo estiver certo."""
    for k in ("saldo_inicial", "predio", "pix"):
        con.execute("INSERT INTO config VALUES (?,?) ON CONFLICT (chave) DO UPDATE SET valor=excluded.valor",
                    (k, str(dados[k])))
    for m in dados["meses"]:
        con.execute("""INSERT INTO meses (competencia,luz,agua,extra,consumo,taxa,conta_receita,conta_despesa)
                       VALUES (:competencia,:luz,:agua,:extra,:consumo,:taxa,:conta_receita,:conta_despesa)""", m)
        con.executemany("INSERT INTO pagamentos VALUES (?,?,?)",
                        [(m["competencia"], a, p) for a, p in m["pagos"].items()])
    migrar_extras(con)
    con.commit()

def criar_banco():
    con = Banco()
    for sql in ESQUEMA:
        con.execute(sql)
    migrar_extras(con)
    con.commit()
    arq = BASE / "dados_iniciais.json"
    if arq.exists() and not con.execute("SELECT 1 FROM meses LIMIT 1").fetchone():
        importar(con, json.loads(arq.read_text(encoding="utf-8")))
    con.close()

def db():
    if "db" not in g:
        g.db = Banco()
    return g.db

@app.teardown_appcontext
def fechar(_):
    if "db" in g:
        g.pop("db").close()

def config(chave, padrao=""):
    r = db().execute("SELECT valor FROM config WHERE chave=?", (chave,)).fetchone()
    return r["valor"] if r else padrao

# ---------- cálculos (as mesmas regras da planilha) ----------
def vencimento(comp):
    ano, mes = map(int, comp.split("-"))
    return date(ano + mes // 12, mes % 12 + 1, 5)

def carregar_meses():
    pagos = {}
    for p in db().execute("SELECT * FROM pagamentos ORDER BY apto"):
        pagos.setdefault(p["competencia"], {})[p["apto"]] = bool(p["pago"])
    despesas = {}
    for d in db().execute("SELECT * FROM despesas ORDER BY competencia, ordem"):
        despesas.setdefault(d["competencia"], []).append(dict(d))
    meses = []
    for r in db().execute("SELECT * FROM meses ORDER BY competencia"):
        m = dict(r)
        m["pagos"] = pagos.get(m["competencia"], {})
        m["nome"] = f"{NOMES[int(m['competencia'][5:]) - 1]}/{m['competencia'][:4]}"
        m["venc"] = vencimento(m["competencia"])
        # Rateio = (luz + água + taxa) / nº de apartamentos. Despesa extra não entra no rateio.
        lancado = m["luz"] is not None or m["agua"] is not None
        m["despesas"] = despesas.get(m["competencia"], [])
        m["extra"] = sum(d["valor"] for d in m["despesas"]) if m["despesas"] or lancado else None
        m["rateio"] = ((m["luz"] or 0) + (m["agua"] or 0) + (m["taxa"] or 0)) / len(m["pagos"]) if lancado and m["pagos"] else None
        m["qtd_pagos"] = sum(m["pagos"].values())
        m["receita"] = m["qtd_pagos"] * (m["rateio"] or 0)
        m["despesa"] = sum(m[k] or 0 for k in ("luz", "agua", "extra"))
        meses.append(m)
    return meses

def resumo(meses):
    saldo = float(config("saldo_inicial", "0"))
    for m in meses:
        saldo += m["receita"] * m["conta_receita"] - m["despesa"] * m["conta_despesa"]
        m["saldo"] = saldo if (m["conta_receita"] or m["conta_despesa"]) else None
    pendentes = [{"mes": m, "apto": a, "atrasado": m["venc"] < date.today()}
                 for m in meses if m["rateio"] is not None
                 for a, pago in m["pagos"].items() if not pago]
    return saldo, pendentes

@app.template_filter("reais")
def reais(v):
    if v is None:
        return "—"
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < -0.004 else "") + "R$ " + s

@app.template_filter("numero")
def numero(v):
    return "" if v is None else f"{v:.2f}".replace(".", ",")

def ler_numero(texto):
    texto = (texto or "").strip().replace("R$", "").replace(" ", "")
    if not texto:
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    v = float(texto)
    if not 0 <= v < 1e9:
        raise ValueError
    return v

def ler_despesas(form):
    lista = []
    for desc, texto in zip(form.getlist("desp_desc"), form.getlist("desp_valor")):
        desc, valor = desc.strip()[:200], ler_numero(texto)
        if valor is None:
            if desc:
                raise ValueError  # descrição sem valor
            continue
        lista.append((desc or "Despesa extra", valor))
    return lista

# ---------- acesso ----------
def senha_env(perfil):
    s = os.environ.get("SENHA_" + perfil.upper(), "")
    return s if len(s) >= 8 else ""

def confere(perfil, senha):
    if senha_env(perfil):
        return secrets.compare_digest(senha.encode(), senha_env(perfil).encode())
    h = config("senha_" + perfil)
    return bool(h) and check_password_hash(h, senha)

def exige_login(sindico=False):
    def deco(f):
        @wraps(f)
        def interno(*a, **kw):
            if "perfil" not in session:
                return redirect(url_for("entrar"))
            if sindico and session["perfil"] != "sindico":
                abort(403)
            return f(*a, **kw)
        return interno
    return deco

@app.before_request
def protege_formularios():
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("csrf", ""), session.get("csrf", "-")):
            abort(400)

@app.context_processor
def globais():
    session.setdefault("csrf", secrets.token_hex(16))
    return {"csrf": session["csrf"], "predio": config("predio"), "pix": config("pix"),
            "perfil": session.get("perfil")}

@app.route("/entrar", methods=["GET", "POST"])
def entrar():
    configurado = bool(senha_env("sindico") or config("senha_sindico"))
    if request.method == "POST":
        senha = request.form.get("senha", "")
        for perfil in ("sindico", "morador"):
            if confere(perfil, senha):
                session.clear()
                session["perfil"] = perfil
                return redirect(url_for("inicio"))
        time.sleep(1)  # atrasa tentativas de adivinhação
        flash("Senha incorreta.")
    return render_template("entrar.html", configurado=configurado)

@app.post("/sair")
def sair():
    session.clear()
    return redirect(url_for("entrar"))

# ---------- páginas ----------
@app.route("/")
@exige_login()
def inicio():
    meses = carregar_meses()
    if not meses:
        return redirect(url_for("tela_importar"))
    saldo, pendentes = resumo(meses)
    anos = sorted({m["competencia"][:4] for m in meses}, reverse=True)
    ano = request.args.get("ano", anos[0])
    do_ano = [m for m in meses if m["competencia"].startswith(ano)]
    aptos = sorted({a for m in do_ano for a in m["pagos"]})
    maior = max([m["consumo"] or 0 for m in do_ano] + [LIMITE_CONSUMO])
    return render_template("inicio.html", saldo=saldo, pendentes=pendentes, anos=anos, ano=ano,
                           meses=do_ano, aptos=aptos, maior=maior, limite=LIMITE_CONSUMO,
                           hoje=date.today(),
                           atual=next((m for m in reversed(meses) if m["rateio"] is not None and m["luz"] is not None and m["agua"] is not None), None))

@app.route("/importar", methods=["GET", "POST"])
@exige_login()
def tela_importar():
    if carregar_meses():
        return redirect(url_for("inicio"))
    if request.method == "POST":
        if session["perfil"] != "sindico":
            abort(403)
        try:
            dados = json.load(request.files["arquivo"].stream)
            if not dados["meses"]:
                raise ValueError
            importar(db(), dados)
        except Exception:
            app.logger.exception("Falha ao importar")
            g.pop("db").close()  # descarta o que não foi confirmado
            flash("Não consegui ler esse arquivo. Envie o dados_iniciais.json.")
            return redirect(url_for("tela_importar"))
        flash("Dados importados.")
        return redirect(url_for("inicio"))
    return render_template("importar.html")

@app.route("/mes/<comp>", methods=["GET", "POST"])
@exige_login(sindico=True)
def mes(comp):
    m = next((x for x in carregar_meses() if x["competencia"] == comp), None)
    if not m:
        abort(404)
    if request.method == "POST":
        try:
            v = {k: ler_numero(request.form.get(k)) for k in ("luz", "agua", "consumo", "taxa")}
            extras = ler_despesas(request.form)
        except ValueError:
            flash("Valor inválido. Use só números, por exemplo 1.032,62. Nada foi salvo.")
            return redirect(url_for("mes", comp=comp))
        db().execute("UPDATE meses SET luz=:luz, agua=:agua, consumo=:consumo, taxa=:taxa, obs=:obs "
                     "WHERE competencia=:c", {**v, "obs": request.form.get("obs", "")[:500], "c": comp})
        db().execute("DELETE FROM despesas WHERE competencia=?", (comp,))
        db().executemany("INSERT INTO despesas VALUES (?,?,?,?)",
                         [(comp, i, desc, valor) for i, (desc, valor) in enumerate(extras, 1)])
        for apto in m["pagos"]:
            db().execute("UPDATE pagamentos SET pago=? WHERE competencia=? AND apto=?",
                         (int("pago_" + apto in request.form), comp, apto))
        db().commit()
        flash(f"{m['nome']} salvo.")
        return redirect(url_for("inicio", ano=comp[:4]))
    return render_template("mes.html", m=m)

@app.post("/novo-mes")
@exige_login(sindico=True)
def novo_mes():
    ultimo = carregar_meses()[-1]
    prox = vencimento(ultimo["competencia"]).strftime("%Y-%m")
    db().execute("INSERT INTO meses (competencia, taxa) VALUES (?,?)", (prox, ultimo["taxa"]))
    db().executemany("INSERT INTO pagamentos VALUES (?,?,0)", [(prox, a) for a in ultimo["pagos"]])
    db().commit()
    return redirect(url_for("mes", comp=prox))

@app.route("/exportar")
@exige_login(sindico=True)
def exportar():
    meses = carregar_meses()
    resumo(meses)
    aptos = sorted({a for m in meses for a in m["pagos"]})
    wb = Workbook()
    ws = wb.active
    ws.title = "Finanças"
    ws.append(["Mês", "Luz", "Água", "Extra", "Consumo m³", "Taxa", "Rateio", "Saldo", *aptos, "Observação"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for m in meses:
        ws.append([m["nome"], m["luz"], m["agua"], m["extra"], m["consumo"], m["taxa"], m["rateio"], m["saldo"],
                   *["Pago" if m["pagos"].get(a) else "X" for a in aptos], m["obs"]])
        if m["obs"] and m["obs"].startswith("="):
            ws.cell(ws.max_row, ws.max_column).data_type = "s"
        for col in (2, 3, 4, 6, 7, 8):
            ws.cell(ws.max_row, col).number_format = '"R$" #,##0.00'
    for letra in "ABCDEFGH":
        ws.column_dimensions[letra].width = 14
    wd = wb.create_sheet("Despesas extras")
    wd.append(["Mês", "Descrição", "Valor"])
    for c in wd[1]:
        c.font = Font(bold=True)
    for m in meses:
        for d in m["despesas"]:
            wd.append([m["nome"], d["descricao"], d["valor"]])
            wd.cell(wd.max_row, 2).data_type = "s"  # nunca tratar texto como fórmula
            wd.cell(wd.max_row, 3).number_format = '"R$" #,##0.00'
    wd.column_dimensions["A"].width = 12
    wd.column_dimensions["B"].width = 50
    wd.column_dimensions["C"].width = 16
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"condominio_{date.today()}.xlsx")

criar_banco()

if __name__ == "__main__":
    app.run(debug=False)
