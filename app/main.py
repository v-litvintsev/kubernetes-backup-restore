import os
import psycopg
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from control import fingerprint

app = FastAPI()


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/data")
def data():
    with psycopg.connect(host="db", dbname="lab", user="reader",
                         password=os.environ["READER"], connect_timeout=4) as db:
        return fingerprint(db.execute("SELECT id,label,cents FROM orders ORDER BY id"))


@app.get("/", response_class=HTMLResponse)
def index():
    d = data()
    return f"""<!doctype html><meta charset=utf-8><title>Контроль заказов</title>
    <style>body{{margin:10%;font:20px system-ui;color:#153352;background:#edf4fa}}
    article{{background:white;border-top:6px solid teal;padding:2em}}
    code{{overflow-wrap:anywhere;color:teal}}</style><article>
    {os.environ['NS']} / PostgreSQL 16<h1>Заказы · {d['count']}</h1>
    <p>Сумма в копейках · {d['total']}</p>SHA-256<p><code>{d['sha256']}</code></p>
    <a href="/data">Открыть JSON</a></article>"""
