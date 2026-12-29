"""Sistema de finanças do condomínio. Rode: python app.py"""
import io, json, os, secrets, sqlite3
from datetime import date
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from openpyxl import Workbook
from openpyxl.styles import Font
from werkzeug.security import check_password_hash

BASE = Path(__file__).resolve().parent
BANCO = Path(os.environ.get("CONDOMINIO_DB", BASE / "condominio.db"))
NOMES = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

def chave_secreta():
    arq = BASE / ".chave_secreta"
    if not arq.exists():
        arq.write_text(secrets.token_hex(32))
    return arq.read_text()

app = Flask(__name__)
app.secret_key = chave_secreta()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)

# ---------- banco de dados ----------
ESQUEMA = """
CREATE TABLE config (chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE meses (competencia TEXT PRIMARY KEY, luz REAL, agua REAL, extra REAL, consumo REAL,
  taxa REAL, obs TEXT DEFAULT '', conta_receita INTEGER DEFAULT 1, conta_despesa INTEGER DEFAULT 1);
CREATE TABLE pagamentos (competencia TEXT, apto TEXT, pago INTEGER DEFAULT 0, PRIMARY KEY (competencia, apto));
"""

def criar_banco():
    if BANCO.exists():
        return
    dados = json.loads((BASE / "dados_iniciais.json").read_text(encoding="utf-8"))
    con = sqlite3.connect(BANCO)
    con.executescript(ESQUEMA)
    for k in ("saldo_inicial", "predio", "pix"):
        con.execute("INSERT INTO config VALUES (?,?)", (k, str(dados[k])))
    for m in dados["meses"]:
        con.execute("""INSERT INTO meses (competencia,luz,agua,extra,consumo,taxa,conta_receita,conta_despesa)
                       VALUES (:competencia,:luz,:agua,:extra,:consumo,:taxa,:conta_receita,:conta_despesa)""", m)
        con.executemany("INSERT INTO pagamentos VALUES (?,?,?)",
                        [(m["competencia"], a, p) for a, p in m["pagos"].items()])
    con.commit()
    con.close()

def db():
    if "db" not in g:
        g.db = sqlite3.connect(BANCO)
        g.db.row_factory = sqlite3.Row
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
    meses = []
    for r in db().execute("SELECT * FROM meses ORDER BY competencia"):
        m = dict(r)
        m["pagos"] = pagos.get(m["competencia"], {})
        m["nome"] = f"{NOMES[int(m['competencia'][5:]) - 1]}/{m['competencia'][:4]}"
        m["venc"] = vencimento(m["competencia"])
        # Rateio = (luz + água + taxa) / nº de apartamentos. Despesa extra não entra no rateio.
        lancado = m["luz"] is not None or m["agua"] is not None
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

# ---------- acesso ----------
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
    configurado = bool(config("senha_sindico"))
    if request.method == "POST":
        senha = request.form.get("senha", "")
        for perfil in ("sindico", "morador"):
            h = config("senha_" + perfil)
            if h and check_password_hash(h, senha):
                session.clear()
                session["perfil"] = perfil
                return redirect(url_for("inicio"))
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
    saldo, pendentes = resumo(meses)
    anos = sorted({m["competencia"][:4] for m in meses}, reverse=True)
    ano = request.args.get("ano", anos[0])
    do_ano = [m for m in meses if m["competencia"].startswith(ano)]
    aptos = sorted({a for m in do_ano for a in m["pagos"]})
    maior = max([m["consumo"] or 0 for m in do_ano] + [1])
    return render_template("inicio.html", saldo=saldo, pendentes=pendentes, anos=anos, ano=ano,
                           meses=do_ano, aptos=aptos, maior=maior, hoje=date.today())

@app.route("/mes/<comp>", methods=["GET", "POST"])
@exige_login(sindico=True)
def mes(comp):
    m = next((x for x in carregar_meses() if x["competencia"] == comp), None)
    if not m:
        abort(404)
    if request.method == "POST":
        try:
            v = {k: ler_numero(request.form.get(k)) for k in ("luz", "agua", "extra", "consumo", "taxa")}
        except ValueError:
            flash("Valor inválido. Use só números, por exemplo 1.032,62")
            return redirect(url_for("mes", comp=comp))
        db().execute("UPDATE meses SET luz=:luz, agua=:agua, extra=:extra, consumo=:consumo, taxa=:taxa, obs=:obs "
                     "WHERE competencia=:c", {**v, "obs": request.form.get("obs", "")[:500], "c": comp})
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
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name=f"condominio_{date.today()}.xlsx")

criar_banco()

if __name__ == "__main__":
    app.run(debug=False)
