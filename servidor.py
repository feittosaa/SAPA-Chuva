#!/usr/bin/env python3
"""
Monitor de enchente: Arduino (serial) -> Telegram, com cadastro por página web.

    python servidor.py              # com o Arduino conectado
    python servidor.py --simulado   # sem Arduino (para demonstração/testes)

Depois abra http://localhost:8000
"""

import argparse
import json
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).resolve().parent
ARQ_CONFIG = BASE / "config.json"
ARQ_INSCRITOS = BASE / "inscritos.json"

PADRAO = {
    "token": "",
    "porta": "auto",
    "baud": 9600,
    "cooldown_min": 10,          # mínimo entre dois avisos de MUDANÇA de estado
    "repetir_min": 60,           # lembrete do mesmo estado (só enquanto houver chuva)
    "leituras_para_confirmar": 3,
    "perigo_ignora_timer": True,
    "porta_web": 8000,
    # Calibração da boia: valor BRUTO lido com a boia vazia e com ela cheia.
    # O servidor recalcula o % a partir deles. Use null em "boia_vazio" para desligar
    # e mostrar o % que o próprio Arduino calcula.
    "boia_vazio": 312,
    "boia_cheio": 26,
}

GRAVIDADE = {"SEGURO": 0, "AVISO": 1, "ATENCAO": 2, "PERIGO": 3, "TRANSBORDAMENTO": 4}
MENSAGENS = {
    "SEGURO": "✅ Parou de chover. Rio em nível normal.",
    "AVISO": "🌧️ Começou a chover. Nível do rio ainda baixo ({pct}%).",
    "ATENCAO": "⚠️ ATENÇÃO: nível do rio MÉDIO ({pct}%). Monitore a situação.",
    "PERIGO": "🚨 PERIGO! Nível do rio ALTO ({pct}%). Proteja-se!",
    "TRANSBORDAMENTO": "🚨🌊 TRANSBORDAMENTO! O rio está transbordando ({pct}%). Procure um local seguro agora!",
}
# quando a situação melhora mas ainda chove (ex.: PERIGO -> AVISO)
MENSAGENS_MELHORA = {
    "AVISO": "🌦️ A situação melhorou, mas ainda está chovendo. Nível do rio baixo ({pct}%).",
    "ATENCAO": "🌦️ A situação melhorou: nível do rio MÉDIO ({pct}%). Continue atento.",
    "PERIGO": "⚠️ A situação melhorou, mas o nível do rio continua ALTO ({pct}%). Continue em alerta.",
}
# arquivos que a página pode pedir (lista fixa: nada fora dela é servido)
ARQUIVOS_ESTATICOS = {"logo.svg": "image/svg+xml", "logo.png": "image/png"}
RE_ESTADO = re.compile(r"\[\s*([A-Za-zÀ-ÿ]+)!?\s*\]")   # qualquer palavra entre colchetes
RE_PCT = re.compile(r"\((\d+)%\)")
RE_BOIA = re.compile(r"Boia:\s*(\d+)\s*\(\d+%\)")

cfg = dict(PADRAO)
modo_simulado = False
trava = threading.RLock()

# estado compartilhado
atual = {"estado": None, "pct": "?", "linha": "", "visto_em": 0.0, "erro": "", "desconhecido": ""}
inscritos = []          # [{chat_id, nome, ultimo_estado, ultimo_envio}]
convites = {}           # codigo -> nome (aguardando a pessoa tocar em Iniciar)
bot = {"usuario": "", "ok": False, "erro": ""}
sim = {"estado": "SEGURO"}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------- TELEGRAM -----------------------------------
def api(metodo, dados=None, timeout=15):
    url = f"https://api.telegram.org/bot{cfg['token']}/{metodo}"
    corpo = urllib.parse.urlencode(dados).encode() if dados else None
    with urllib.request.urlopen(urllib.request.Request(url, data=corpo), timeout=timeout) as r:
        return json.load(r)


def enviar(chat_id, texto):
    if not bot["ok"]:
        log(f"[sem telegram] para {chat_id}: {texto}")
        return True
    try:
        api("sendMessage", {"chat_id": chat_id, "text": texto})
        return True
    except Exception as e:
        log(f"[telegram] falha ao enviar para {chat_id}: {e}")
        return False


def texto_estado(estado, pct):
    return MENSAGENS[estado].format(pct=pct)


def texto_aviso(estado, pct, anterior):
    """Texto do aviso, levando em conta de onde o estado veio."""
    if estado in MENSAGENS_MELHORA and GRAVIDADE.get(anterior, -1) > GRAVIDADE[estado]:
        return MENSAGENS_MELHORA[estado].format(pct=pct)
    return texto_estado(estado, pct)


def texto_situacao(estado, pct):
    """Como a situação aparece na mensagem de boas-vindas (sem 'parou de chover')."""
    if estado == "SEGURO":
        return "✅ Sem chuva, rio em nível normal."
    return texto_estado(estado, pct)


def salvar_inscritos():
    ARQ_INSCRITOS.write_text(json.dumps(inscritos, ensure_ascii=False, indent=1))


def cadastrar(chat_id, nome):
    with trava:
        existente = next((i for i in inscritos if i["chat_id"] == chat_id), None)
        if existente:
            existente["nome"] = nome
            salvar_inscritos()
            return False
        # a boas-vindas já informa a situação; só conta como aviso se estiver chovendo
        chovendo = atual["estado"] not in (None, "SEGURO")
        inscritos.append({"chat_id": chat_id, "nome": nome, "ultimo_estado": atual["estado"],
                          "ultimo_envio": time.time() if chovendo else 0})
        salvar_inscritos()
        return True


def remover(chat_id):
    with trava:
        inscritos[:] = [i for i in inscritos if i["chat_id"] != chat_id]
        salvar_inscritos()


def tratar_mensagem(chat, texto):
    chat_id = chat["id"]
    if texto.startswith("/start"):
        partes = texto.split(maxsplit=1)
        codigo = partes[1] if len(partes) > 1 else ""
        nome = convites.pop(codigo, None) or chat.get("first_name") or "sem nome"
        novo = cadastrar(chat_id, nome)
        log(f"[cadastro] {nome} ({'novo' if novo else 'já existia'})")
        resumo = "Ainda sem leituras do sensor."
        if atual["estado"]:
            resumo = "Situação agora: " + texto_situacao(atual["estado"], atual["pct"])
        enviar(chat_id, f"Olá, {nome}! Você será avisado pelo SAPA-Chuva quando começar a chover, "
                        f"quando a situação mudar e quando a chuva parar. Enquanto a chuva continuar, "
                        f"envio um lembrete a cada {cfg['repetir_min']} min.\n{resumo}\n"
                        "Envie /parar para deixar de receber.")
    elif texto.startswith("/parar"):
        remover(chat_id)
        enviar(chat_id, "Ok, você não receberá mais alertas. Envie /start para voltar.")
    else:
        enviar(chat_id, "Envie /start para receber alertas ou /parar para cancelar.")


def loop_telegram():
    offset = None
    while True:
        try:
            dados = {"timeout": 25}
            if offset:
                dados["offset"] = offset
            for u in api("getUpdates", dados, timeout=35).get("result", []):
                offset = u["update_id"] + 1
                m = u.get("message") or {}
                if m.get("chat", {}).get("id") is not None:
                    tratar_mensagem(m["chat"], (m.get("text") or "").strip())
        except Exception as e:
            log(f"[telegram] erro no getUpdates: {e}")
            time.sleep(5)


# ------------------------------ DESPACHO ------------------------------------
def despachar():
    """Decide o que cada inscrito deve receber agora.

    - Estado diferente do último avisado: envia (começou a chover, piorou,
      melhorou, parou), respeitando 'cooldown_min' entre avisos. PERIGO ignora o timer.
    - Sem chuva (SEGURO) e nada mudou: não envia nada.
    - Mesmo estado de chuva por mais de 'repetir_min': envia um lembrete.
    """
    estado = atual["estado"]
    if estado is None:
        return
    cooldown = cfg["cooldown_min"] * 60
    repetir = cfg["repetir_min"] * 60
    agora = time.time()
    with trava:
        for i in inscritos:
            ultimo = i["ultimo_estado"]
            if estado == ultimo:
                if estado != "SEGURO" and agora - i["ultimo_envio"] >= repetir:
                    if enviar(i["chat_id"], texto_estado(estado, atual["pct"])):
                        i["ultimo_envio"] = agora
                continue
            if ultimo is None and estado == "SEGURO":
                i["ultimo_estado"] = estado          # nunca houve chuva: nada a avisar
                continue
            livre = agora - i["ultimo_envio"] >= cooldown
            if livre or (estado in ("PERIGO", "TRANSBORDAMENTO") and cfg["perigo_ignora_timer"]):
                if enviar(i["chat_id"], texto_aviso(estado, atual["pct"], ultimo)):
                    i["ultimo_estado"], i["ultimo_envio"] = estado, agora
        salvar_inscritos()


def loop_relogio():
    while True:
        time.sleep(5)
        despachar()


# ------------------------------- LEITURA ------------------------------------
def calibrar(linha):
    """Recalcula o % da boia a partir do valor bruto e reescreve a linha com ele.

    O Arduino calcula o % com uma calibração que não bate com a boia real (no mínimo
    ela marcava ~25%). Estados continuam sendo os que o Arduino decidiu."""
    vazio, cheio = cfg.get("boia_vazio"), cfg.get("boia_cheio")
    m = RE_BOIA.search(linha)
    if not m or not isinstance(vazio, (int, float)) or not isinstance(cheio, (int, float)) or vazio == cheio:
        return linha
    pct = round((int(m.group(1)) - vazio) * 100 / (cheio - vazio))
    pct = max(0, min(100, pct))
    return RE_BOIA.sub(lambda mm: f"Boia: {mm.group(1)} ({pct}%)", linha, count=1)


def normalizar(nome):
    """'Atenção' -> 'ATENCAO' (o Arduino pode mandar com ou sem acento)."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return sem_acento.upper()


def interpretar(linha):
    m = RE_ESTADO.search(linha)
    if not m:
        return None, None
    nome = normalizar(m.group(1))
    if nome not in GRAVIDADE:
        # nunca fica mudo: registra e mostra na página em vez de usar um estado antigo
        with trava:
            if atual["desconhecido"] != nome:
                log(f"[serial] estado desconhecido '{nome}' (não alerta): {linha}")
            atual["desconhecido"] = nome
        return None, None
    with trava:
        atual["desconhecido"] = ""
    p = RE_PCT.search(linha)
    return nome, (p.group(1) if p else "?")


class Leitor:
    """Confirma uma mudança de estado só depois de N leituras iguais."""

    def __init__(self):
        self.candidato, self.contagem = None, 0

    def processar(self, linha):
        linha = calibrar(linha)
        with trava:
            atual["linha"], atual["visto_em"], atual["erro"] = linha, time.time(), ""
        estado, pct = interpretar(linha)
        if estado is None:
            return
        self.contagem = self.contagem + 1 if estado == self.candidato else 1
        self.candidato = estado
        if self.contagem >= cfg["leituras_para_confirmar"]:
            with trava:
                mudou = estado != atual["estado"]
                atual["estado"], atual["pct"] = estado, pct
            if mudou:
                log(f"[estado] {estado} ({pct}%)")
                despachar()


def achar_porta():
    if cfg["porta"] != "auto":
        return cfg["porta"]
    from serial.tools import list_ports
    portas = list(list_ports.comports())
    for p in portas:
        desc = f"{p.description} {p.manufacturer}".lower()
        if p.vid in (0x1A86, 0x2341, 0x0403, 0x10C4) or any(k in desc for k in ("arduino", "ch340", "usb serial")):
            return p.device
    if portas:
        return portas[0].device
    raise RuntimeError("nenhuma porta serial encontrada (Arduino conectado?)")


def loop_serial(leitor):
    import serial
    while True:
        try:
            porta = achar_porta()
            with serial.Serial(porta, cfg["baud"], timeout=2) as s:
                log(f"[serial] lendo {porta}")
                time.sleep(2)  # o Arduino reinicia ao abrir a porta
                while True:
                    linha = s.readline().decode("utf-8", errors="ignore").strip()
                    if linha:
                        leitor.processar(linha)
        except Exception as e:
            with trava:
                atual["erro"] = str(e)
            log(f"[serial] {e}. Nova tentativa em 5 s")
            time.sleep(5)


def loop_simulado(leitor):
    while True:
        e = sim["estado"]
        nivel = {"SEGURO": 0, "AVISO": 10, "ATENCAO": 55, "PERIGO": 85, "TRANSBORDAMENTO": 95}[e]
        v, c = cfg.get("boia_vazio"), cfg.get("boia_cheio")
        bruto = round(v + (c - v) * nivel / 100) if isinstance(v, (int, float)) and isinstance(c, (int, float)) else nivel * 4
        leitor.processar(f"[ {e} ] simulado | Chuva: {'NAO' if e == 'SEGURO' else 'SIM'} | Boia: {bruto} ({nivel}%)")
        time.sleep(0.6)


# --------------------------------- WEB --------------------------------------
def gerar_qr(texto):
    import io
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue()


def foto():
    with trava:
        agora = time.time()
        repetir = cfg["repetir_min"] * 60
        return {
            "modo": "simulado" if modo_simulado else "arduino",
            "estado": atual["estado"], "pct": atual["pct"], "linha": atual["linha"],
            "sem_dados": bool(atual["visto_em"]) and agora - atual["visto_em"] > 10 or not atual["visto_em"],
            "erro": atual["erro"], "estado_desconhecido": atual["desconhecido"],
            "bot": bot["usuario"], "telegram_ok": bot["ok"], "bot_erro": bot["erro"],
            "link_bot": f"https://t.me/{bot['usuario']}" if bot["ok"] else "",
            "cooldown_min": cfg["cooldown_min"], "repetir_min": cfg["repetir_min"],
            "inscritos": [{"chat_id": i["chat_id"], "nome": i["nome"],
                           "ultimo_estado": i["ultimo_estado"],
                           "lembrete_em": (max(0, int(i["ultimo_envio"] + repetir - agora))
                                           if i["ultimo_estado"] not in (None, "SEGURO") else None)}
                          for i in inscritos],
        }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def responder(self, codigo, corpo, tipo="application/json"):
        dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo + "; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        self.end_headers()
        self.wfile.write(dados)

    def do_GET(self):
        if self.path == "/api/estado":
            self.responder(200, foto())
        elif self.path in ("/", "/index.html"):
            self.responder(200, (BASE / "web" / "index.html").read_bytes(), "text/html")
        elif self.path.startswith("/api/qr.svg"):
            if not bot["ok"]:
                return self.responder(503, {"erro": "Telegram não configurado (token)."})
            consulta = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            codigo = (consulta.get("codigo") or [""])[0]
            link = f"https://t.me/{bot['usuario']}"
            if codigo in convites:          # só códigos que o servidor emitiu
                link += f"?start={codigo}"
            try:
                self.responder(200, gerar_qr(link), "image/svg+xml")
            except ImportError:
                self.responder(503, {"erro": "Falta o pacote qrcode (pip install -r requirements.txt)."})
        elif self.path.lstrip("/") in ARQUIVOS_ESTATICOS:
            nome = self.path.lstrip("/")
            self.responder(200, (BASE / "web" / nome).read_bytes(), ARQUIVOS_ESTATICOS[nome])
        else:
            self.responder(404, {"erro": "não encontrado"})

    def do_POST(self):
        tam = int(self.headers.get("Content-Length") or 0)
        try:
            dados = json.loads(self.rfile.read(tam) or b"{}")
        except ValueError:
            return self.responder(400, {"erro": "JSON inválido"})

        if self.path == "/api/cadastrar":
            nome = str(dados.get("nome", "")).strip()[:40]
            if not nome:
                return self.responder(400, {"erro": "Informe o nome."})
            if not bot["ok"]:
                return self.responder(503, {"erro": "Telegram não configurado (token)."})
            codigo = secrets.token_urlsafe(8)
            convites[codigo] = nome
            return self.responder(200, {"link": f"https://t.me/{bot['usuario']}?start={codigo}",
                                        "codigo": codigo})
        if self.path == "/api/remover":
            remover(dados.get("chat_id"))
            return self.responder(200, {"ok": True})
        if self.path == "/api/simular" and modo_simulado:
            if dados.get("estado") in GRAVIDADE:
                sim["estado"] = dados["estado"]
            return self.responder(200, {"ok": True})
        self.responder(404, {"erro": "não encontrado"})


# -------------------------------- PRINCIPAL ---------------------------------
def carregar():
    if ARQ_CONFIG.exists():
        cfg.update(json.loads(ARQ_CONFIG.read_text()))
    if ARQ_INSCRITOS.exists():
        inscritos.extend(json.loads(ARQ_INSCRITOS.read_text()))


def main():
    global modo_simulado
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulado", action="store_true", help="não usa o Arduino")
    ap.add_argument("--porta", help="ex.: COM3 ou /dev/ttyUSB0 (padrão: automática)")
    ap.add_argument("--aberto", action="store_true", help="aceita acessos de outros dispositivos da rede")
    args = ap.parse_args()
    modo_simulado = args.simulado
    carregar()
    if args.porta:
        cfg["porta"] = args.porta

    token = cfg["token"]
    if token and not token.startswith("COLE"):
        try:
            bot["usuario"] = api("getMe")["result"]["username"]
            bot["ok"] = True
            log(f"[telegram] bot @{bot['usuario']} conectado")
            threading.Thread(target=loop_telegram, daemon=True).start()
        except urllib.error.HTTPError as e:
            bot["erro"] = ("O Telegram recusou o token (erro %s). Confira se ele foi copiado inteiro "
                           "para config.json." % e.code)
            log(f"[telegram] {bot['erro']}")
        except Exception as e:
            bot["erro"] = "Não foi possível falar com o Telegram. Verifique a internet."
            log(f"[telegram] {bot['erro']} ({e})")
    else:
        bot["erro"] = "Token não preenchido em config.json (campo \"token\"). Salve o arquivo e reinicie."
        log(f"[telegram] {bot['erro']}")

    leitor = Leitor()
    if modo_simulado:
        threading.Thread(target=loop_simulado, args=(leitor,), daemon=True).start()
    else:
        threading.Thread(target=loop_serial, args=(leitor,), daemon=True).start()
    threading.Thread(target=loop_relogio, daemon=True).start()

    host = "0.0.0.0" if args.aberto else "127.0.0.1"
    srv = ThreadingHTTPServer((host, cfg["porta_web"]), Handler)
    log(f"Abra http://localhost:{cfg['porta_web']}  (Ctrl+C para sair)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
