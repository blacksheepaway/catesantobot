"""CatesantoBot: envia o(s) santo(s) do dia ao grupo do Telegram.

Dados curados ficam em santos/MM/DD.json (imagens em santos/MM/img/). Se não
houver arquivo para o dia, usa a busca automática de santo.py.

Uso:
    python bot.py                    # envia o de hoje (America/Sao_Paulo)
    python bot.py --dry-run          # mostra o que seria enviado, sem enviar
    python bot.py --date 12-18       # simula/envia outro dia (MM-DD)
"""

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from urllib.parse import quote

import httpx
from dotenv import load_dotenv

from oracoes import montar_oracao
from santo import TZ_BRASILIA, buscar_santo_automatico, montar_legenda

BASE_DIR = Path(__file__).resolve().parent
SANTOS_DIR = BASE_DIR / "santos"
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096
PAUSA = 0.5
# Fotos do repositório público: o Telegram baixa direto do GitHub, sem upload da máquina do bot.
RAW_BASE = os.getenv("REPO_RAW_URL", "https://raw.githubusercontent.com/ramosdm1/catesantobot/main").rstrip("/")

log = logging.getLogger("catesantobot")

_TOKEN_RE = re.compile(r"bot\d+:[A-Za-z0-9_-]+")


class _FormatoSemToken(logging.Formatter):
    """Esconde o token do bot em qualquer linha de log (URLs, erros, tracebacks)."""

    def format(self, record: logging.LogRecord) -> str:
        return _TOKEN_RE.sub("bot<TOKEN>", super().format(record))


# ---------------------------------------------------------------- funções puras

def arquivo_do_dia(mm_dd: str, santos_dir: Path = SANTOS_DIR) -> Path | None:
    """Retorna santos/MM/DD.json se existir, senão None. `mm_dd` vem como "12-18"."""
    mes, dia = mm_dd.split("-")
    caminho = Path(santos_dir) / mes / f"{dia}.json"
    return caminho if caminho.is_file() else None


def carregar_dia(caminho: Path) -> list[dict]:
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return dados["santos"]


def montar_caption(santo: dict) -> str:
    """Texto + (se houver) linha em branco e '🙏 Padroeiro de: ...'."""
    texto = santo["texto"].strip()
    padroeiro = (santo.get("padroeiro") or "").strip()
    if padroeiro:
        texto += f"\n\n🙏 Padroeiro de: {padroeiro}"
    return texto


def planejar_envio(texto: str) -> tuple[str, str | None]:
    """Devolve (caption, mensagem_extra). Se o texto passa de 1024, a foto leva
    só a primeira linha e o texto completo vai em mensagem separada."""
    if len(texto) <= CAPTION_LIMIT:
        return texto, None
    return texto.splitlines()[0][:CAPTION_LIMIT], texto


def abertura(mm_dd: str, agora: datetime) -> str:
    return f"Bom dia, Catebunker.\nHoje, {agora.strftime('%d/%m/%Y')}, celebramos:"


def dividir_texto(texto: str, limite: int = TEXT_LIMIT) -> list[str]:
    partes, atual = [], ""
    for linha in texto.splitlines(keepends=True):
        while len(linha) > limite:
            if atual:
                partes.append(atual.strip())
                atual = ""
            partes.append(linha[:limite])
            linha = linha[limite:]
        if len(atual) + len(linha) > limite:
            partes.append(atual.strip())
            atual = ""
        atual += linha
    if atual.strip():
        partes.append(atual.strip())
    return partes or [texto]


# ---------------------------------------------------------------- Telegram

class Telegram:
    def __init__(self, token: str, chat_id: str):
        api = os.getenv("TELEGRAM_API", "https://api.telegram.org").rstrip("/")  # sobrescrito só em testes
        self.base = f"{api}/bot{token}"
        self.chat_id = chat_id
        self.client = httpx.Client(timeout=60.0)

    def _checar(self, resp: httpx.Response) -> None:
        resp.raise_for_status()
        if not resp.json().get("ok"):
            raise RuntimeError(f"Telegram recusou o envio: {resp.text[:300]}")

    def mensagem(self, texto: str) -> None:
        for parte in dividir_texto(texto):
            resp = self.client.post(
                f"{self.base}/sendMessage",
                data={"chat_id": self.chat_id, "text": parte,
                      "disable_web_page_preview": "true"},
            )
            self._checar(resp)

    def foto_arquivo(self, caminho: Path, caption: str) -> None:
        with open(caminho, "rb") as f:
            resp = self.client.post(
                f"{self.base}/sendPhoto",
                data={"chat_id": self.chat_id, "caption": caption},
                files={"photo": (Path(caminho).name, f)},
            )
        self._checar(resp)

    def foto_do_repo(self, caminho: Path, caption: str) -> None:
        """Foto que mora no repositório: pede ao Telegram que baixe do GitHub (rápido, não depende do
        upload da máquina do bot). Se isso falhar, envia o arquivo local."""
        try:
            rel = Path(caminho).resolve().relative_to(BASE_DIR).as_posix()
        except ValueError:
            rel = None
        if rel and not os.getenv("TELEGRAM_API"):
            try:
                self.foto_url(f"{RAW_BASE}/{quote(rel)}", caption)
                return
            except Exception as exc:
                log.warning("Envio da foto por URL falhou (%s); enviando o arquivo.", exc)
        self.foto_arquivo(caminho, caption)

    def eh_admin(self, user_id: int) -> bool:
        """True se o usuário é dono ou administrador do chat. Em erro, False (nega por padrão)."""
        try:
            resp = self.client.get(f"{self.base}/getChatMember",
                                   params={"chat_id": self.chat_id, "user_id": user_id})
            resp.raise_for_status()
            dados = resp.json()
            return bool(dados.get("ok")) and dados["result"].get("status") in ("creator", "administrator")
        except Exception as exc:
            log.warning("Não consegui checar se %s é admin: %s", user_id, exc)
            return False

    def foto_url(self, url: str, caption: str) -> None:
        resp = self.client.post(
            f"{self.base}/sendPhoto",
            data={"chat_id": self.chat_id, "photo": url, "caption": caption},
        )
        self._checar(resp)


# ---------------------------------------------------------------- fluxos

def enviar_santo(tg: Telegram, caminho_img: Path | None, url_img: str | None, texto: str) -> None:
    """Envia foto + texto (com divisão se passar do limite). Em falha da foto,
    cai para texto puro. Levanta exceção só se o texto também falhar."""
    caption, extra = planejar_envio(texto)
    try:
        if caminho_img is not None:
            tg.foto_do_repo(caminho_img, caption)
        elif url_img:
            tg.foto_url(url_img, caption)
        else:
            raise FileNotFoundError("sem imagem")
        if extra:
            time.sleep(PAUSA)
            tg.mensagem(extra)
    except Exception as exc:
        log.warning("sendPhoto falhou (%s); enviando só o texto.", exc)
        tg.mensagem(texto)


def fluxo_curado(tg: Telegram | None, caminho: Path, mm_dd: str, agora: datetime, dry: bool) -> int:
    santos = carregar_dia(caminho)
    ab = abertura(mm_dd, agora)
    if dry:
        print(f"[abertura]\n{ab}\n")
        problemas = 0
        for i, s in enumerate(santos, 1):
            img = caminho.parent / s["imagem"]
            existe = img.is_file()
            texto = montar_caption(s)
            caption, extra = planejar_envio(texto)
            print(f"[santo {i}] {s['nome']}")
            print(f"  imagem: {img.relative_to(BASE_DIR) if img.is_relative_to(BASE_DIR) else img} "
                  f"({'OK' if existe else 'NÃO ENCONTRADA'})")
            print(f"  caption: {len(texto)} caracteres"
                  + (" -> excede 1024: foto com 1ª linha + mensagem separada" if extra else ""))
            print("  ---\n  " + texto.replace("\n", "\n  ") + "\n")
            problemas += 0 if existe else 1
        return 1 if problemas else 0

    tg.mensagem(ab)  # falha aqui => exceção => exit != 0
    ok = 0
    for s in santos:
        time.sleep(PAUSA)
        try:
            enviar_santo(tg, caminho.parent / s["imagem"], None, montar_caption(s))
            ok += 1
        except Exception:
            log.exception("Falha ao enviar %s", s.get("nome"))
    if ok == 0:
        log.error("Nenhum santo foi enviado.")
        return 1
    return 0


def fluxo_automatico(tg: Telegram | None, agora: datetime, dry: bool) -> int:
    item = asyncio.run(buscar_santo_automatico(agora))
    legenda = montar_legenda(item)
    url = (item.get("imagem_url") or "").strip() or None
    if dry:
        caption, extra = planejar_envio(legenda)
        print("[busca automática]")
        print(f"  imagem_url: {url}")
        print(f"  texto: {len(legenda)} caracteres"
              + (" -> excede 1024: foto com 1ª linha + mensagem separada" if extra else ""))
        print("  ---\n  " + legenda.replace("\n", "\n  "))
        return 0
    enviar_santo(tg, None, url, legenda)
    return 0


# ---------------------------------------------------------------- comando /santo

COMANDOS = {"/santo", "/hoje", "/allsaints", "/angelus"}
COMANDOS_ADMIN = {"/allsaints", "/angelus"}
ESTADO_PATH = BASE_DIR / "estado.json"


def parse_comando(texto: str | None) -> str | None:
    """'/santo', '/santo@MeuBot args' -> '/santo'. Outra coisa -> None."""
    if not texto or not texto.startswith("/"):
        return None
    cmd = texto.split()[0].split("@")[0].lower()
    return cmd if cmd in COMANDOS else None


def proximo_indice(estado: dict, dia: str, total: int) -> int:
    """Devolve o índice do santo a enviar agora e avança o rodízio em `estado`.
    O estado guarda só o dia atual (os anteriores são descartados)."""
    idx = estado.get(dia, 0) % total
    estado.clear()
    estado[dia] = (idx + 1) % total
    return idx


def ler_estado(caminho: Path = ESTADO_PATH) -> dict:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gravar_estado(estado: dict, caminho: Path = ESTADO_PATH) -> None:
    caminho.write_text(json.dumps(estado), encoding="utf-8")


def responder_santo(tg: Telegram, agora: datetime, santos_dir: Path = SANTOS_DIR,
                    estado_path: Path = ESTADO_PATH) -> None:
    """Envia ao chat o PRÓXIMO santo do dia (rodízio). Sem arquivo do dia,
    cai na busca automática."""
    caminho = arquivo_do_dia(agora.strftime("%m-%d"), santos_dir)
    if caminho is None:
        item = asyncio.run(buscar_santo_automatico(agora))
        url = (item.get("imagem_url") or "").strip() or None
        enviar_santo(tg, None, url, montar_legenda(item))
        return
    santos = carregar_dia(caminho)
    estado = ler_estado(estado_path)
    idx = proximo_indice(estado, agora.strftime("%Y-%m-%d"), len(santos))
    santo = santos[idx]
    enviar_santo(tg, caminho.parent / santo["imagem"], None, montar_caption(santo))
    gravar_estado(estado, estado_path)


def parse_ignorados(texto: str | None) -> tuple[set[int], set[str]]:
    """'123, @fulano' -> ({123}, {'fulano'}). IDs numéricos são o jeito estável;
    @usernames podem ser trocados pela pessoa."""
    ids: set[int] = set()
    nomes: set[str] = set()
    for item in (texto or "").split(","):
        item = item.strip()
        if not item:
            continue
        if item.lstrip("-").isdigit():
            ids.add(int(item))
        elif item.lstrip("@"):
            nomes.add(item.lstrip("@").lower())
    return ids, nomes


def remetente_ignorado(msg: dict, ignorados: tuple[set[int], set[str]]) -> bool:
    de = msg.get("from") or {}
    ids, nomes = ignorados
    return de.get("id") in ids or (de.get("username") or "").lower() in nomes


def remetente_admin(tg: Telegram, msg: dict) -> bool:
    """Admin do grupo? Admin anônimo chega com sender_chat igual ao próprio grupo."""
    sc = msg.get("sender_chat") or {}
    if sc and str(sc.get("id")) == str(tg.chat_id):
        return True
    uid = (msg.get("from") or {}).get("id")
    return uid is not None and tg.eh_admin(uid)


def enviar_todos(tg: Telegram, agora: datetime) -> int:
    """Envia o dia completo (abertura + todos os santos), como o envio das 07:00.
    Não mexe no rodízio do /santo."""
    mm_dd = agora.strftime("%m-%d")
    caminho = arquivo_do_dia(mm_dd)
    if caminho:
        return fluxo_curado(tg, caminho, mm_dd, agora, False)
    return fluxo_automatico(tg, agora, False)


def tratar_update(tg: Telegram, update: dict, agora: datetime | None = None,
                  ignorados: tuple[set[int], set[str]] = (set(), set())) -> bool:
    """Processa um update do Telegram. True se respondeu a um comando válido
    vindo do grupo configurado; outros chats e usuários ignorados não recebem
    resposta (e não avançam o rodízio)."""
    msg = update.get("message") or {}
    if not parse_comando(msg.get("text")):
        return False
    if str((msg.get("chat") or {}).get("id")) != str(tg.chat_id):
        log.info("Comando ignorado de outro chat: %s", (msg.get("chat") or {}).get("id"))
        return False
    de = msg.get("from") or {}
    quem = f"{de.get('first_name', '?')} (@{de.get('username', '-')}, id {de.get('id', '?')})"
    if remetente_ignorado(msg, ignorados):
        log.info("Comando de %s ignorado (lista IGNORAR_USUARIOS).", quem)
        return False
    cmd = parse_comando(msg.get("text"))
    agora = agora or datetime.now(TZ_BRASILIA)
    if cmd in COMANDOS_ADMIN:
        if not remetente_admin(tg, msg):
            log.info("%s de %s negado: não é admin.", cmd, quem)
            tg.mensagem("Só administradores do grupo podem usar esse comando.")
            return False
        if cmd == "/angelus":
            log.info("%s de %s (admin): enviando a oração agora.", cmd, quem)
            enviar_angelus(tg, agora, agora.time().replace(second=0, microsecond=0))
            return True
        log.info("%s de %s (admin): enviando o dia completo.", cmd, quem)
        enviar_todos(tg, agora)
        return True
    log.info("Comando %s de %s", cmd, quem)
    responder_santo(tg, agora)
    return True


# ---------------------------------------------------------------- envio diário (07:00)

ENVIO_PATH = BASE_DIR / "envio.json"
HORA_PADRAO = "07:00"
JANELA_FIM = dtime(12, 0)  # depois disso, um dia perdido não é mais enviado (evita post fora de hora)


def parse_horario(texto: str | None) -> dtime | None:
    """'07:00' -> time(7, 0). 'off' desliga o envio diário (None). Valor inválido -> 07:00."""
    t = (texto or HORA_PADRAO).strip().lower()
    if t in ("off", "0", "nao", "não", "false", "no"):
        return None
    try:
        h, m = t.split(":")
        return dtime(int(h), int(m))
    except ValueError:
        log.warning("ENVIO_DIARIO inválido (%r); usando %s.", texto, HORA_PADRAO)
        return parse_horario(HORA_PADRAO)


def deve_enviar_agora(agora: datetime, horario: dtime | None, ultimo: str | None) -> bool:
    """Já passou da hora, ainda dentro da janela, e o dia de hoje ainda não foi enviado."""
    if horario is None:
        return False
    return ultimo != agora.date().isoformat() and horario <= agora.time() < JANELA_FIM


def ler_envio(caminho: Path = ENVIO_PATH) -> dict:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def gravar_envio(dados: dict, caminho: Path = ENVIO_PATH) -> None:
    """Atualiza o arquivo sem apagar as outras chaves (saints e Angelus dividem o envio.json)."""
    caminho.write_text(json.dumps({**ler_envio(caminho), **dados}), encoding="utf-8")


def preparar_envio_diario(agora: datetime, horario: dtime | None, caminho: Path = ENVIO_PATH) -> None:
    """Na primeira execução (sem envio.json) depois da hora, considera o dia de hoje
    como resolvido: ligar o bot não deve disparar um post surpresa."""
    if horario is not None and not caminho.exists() and agora.time() >= horario:
        gravar_envio({"ultimo": agora.date().isoformat()}, caminho)
        log.info("Primeira execução depois das %s: o de hoje não será enviado (use /allsaints).",
                 horario.strftime("%H:%M"))


def checar_envio_diario(tg: Telegram, agora: datetime, horario: dtime | None, tentativa: dict,
                        caminho: Path = ENVIO_PATH) -> bool:
    """Envia o dia completo uma vez por dia, a partir de `horario`. Em falha, tenta de novo em 10 min."""
    if not deve_enviar_agora(agora, horario, ler_envio(caminho).get("ultimo")):
        return False
    if agora < tentativa.get("proxima", agora):
        return False
    try:
        rc = enviar_todos(tg, agora)
    except Exception:
        log.exception("Falha no envio diário")
        rc = 1
    if rc == 0:
        gravar_envio({"ultimo": agora.date().isoformat()}, caminho)
        log.info("Envio diário concluído.")
        return True
    tentativa["proxima"] = agora + timedelta(minutes=10)
    log.warning("Envio diário falhou; nova tentativa em 10 minutos.")
    return False


# ---------------------------------------------------------------- Angelus (06:00, 12:00, 18:00)

ANGELUS_IMG = BASE_DIR / "angelus" / "angelus.jpg"
ANGELUS_PADRAO = "06:00,12:00,18:00"
ANGELUS_ATRASO = timedelta(minutes=30)  # um horário perdido ainda é enviado até 30 min depois


def parse_horarios(texto: str | None) -> list[dtime]:
    """06:00,12:00,18:00 -> [time...]. off desliga (lista vazia). Entradas inválidas são puladas."""
    t = (texto or ANGELUS_PADRAO).strip().lower()
    if t in ("off", "0", "nao", "não", "false", "no"):
        return []
    horarios = set()
    for parte in t.split(","):
        try:
            h, m = parte.strip().split(":")
            horarios.add(dtime(int(h), int(m)))
        except ValueError:
            log.warning("ANGELUS: horário inválido %r ignorado.", parte)
    return sorted(horarios)


def angelus_devido(agora: datetime, horario: dtime, enviados: dict) -> bool:
    """Já passou da hora, ainda dentro dos 30 min de tolerância, e ainda não enviado hoje."""
    inicio = datetime.combine(agora.date(), horario, tzinfo=agora.tzinfo)
    chave = horario.strftime("%H:%M")
    return enviados.get(chave) != agora.date().isoformat() and inicio <= agora < inicio + ANGELUS_ATRASO


def preparar_angelus(agora: datetime, horarios: list[dtime], caminho: Path = ENVIO_PATH) -> None:
    """Na primeira execução com o Angelus ligado, os horários de hoje que já passaram
    contam como resolvidos: ligar ou atualizar o bot não deve disparar oração fora de hora."""
    if not horarios or "angelus" in ler_envio(caminho):
        return
    passados = {h.strftime("%H:%M"): agora.date().isoformat() for h in horarios if h <= agora.time()}
    gravar_envio({"angelus": passados}, caminho)
    if passados:
        log.info("Primeira execução do Angelus: %s de hoje já passou(aram) e não será(ão) enviado(s).",
                 ", ".join(passados))


def enviar_angelus(tg: Telegram, agora: datetime, horario: dtime, img: Path = ANGELUS_IMG) -> int:
    """Foto da pintura de Millet com a oração na legenda. 0 se enviou."""
    nome, texto = montar_oracao(agora.date(), horario)
    if len(texto) > CAPTION_LIMIT:
        log.error("Texto do %s tem %d caracteres (limite %d).", nome, len(texto), CAPTION_LIMIT)
        return 1
    try:
        tg.foto_do_repo(img, texto)
    except Exception as exc:
        log.warning("Foto do Angelus falhou (%s); enviando só o texto.", exc)
        tg.mensagem(texto)  # a oração vale mais que a pintura
    return 0


def checar_angelus(tg: Telegram, agora: datetime, horarios: list[dtime], tentativa: dict,
                   caminho: Path = ENVIO_PATH, img: Path = ANGELUS_IMG) -> int:
    """Envia cada horário devido, uma vez por dia. Em falha, tenta de novo em 10 min (dentro da tolerância).
    Devolve quantos foram enviados agora."""
    enviados = ler_envio(caminho).get("angelus", {})
    feitos = 0
    for horario in horarios:
        chave = horario.strftime("%H:%M")
        if not angelus_devido(agora, horario, enviados):
            continue
        if agora < tentativa.get(chave, agora):
            continue
        try:
            rc = enviar_angelus(tg, agora, horario, img)
        except Exception:
            log.exception("Falha no envio do Angelus das %s", chave)
            rc = 1
        if rc == 0:
            enviados[chave] = agora.date().isoformat()
            gravar_envio({"angelus": enviados}, caminho)
            log.info("Angelus das %s enviado.", chave)
            feitos += 1
        else:
            tentativa[chave] = agora + timedelta(minutes=10)
            log.warning("Angelus das %s falhou; nova tentativa em 10 minutos.", chave)
    return feitos


def servir(tg: Telegram) -> int:
    """Long polling: fica ligado e responde /santo no grupo. Ctrl+C para sair."""
    tg.client.post(f"{tg.base}/deleteWebhook")  # getUpdates não funciona com webhook ativo
    r = tg.client.get(f"{tg.base}/getUpdates", params={"offset": -1, "timeout": 0}).json()
    offset = (r["result"][-1]["update_id"] + 1) if r.get("result") else None  # ignora o que ficou pendente
    ignorados = parse_ignorados(os.getenv("IGNORAR_USUARIOS"))
    if ignorados[0] or ignorados[1]:
        log.info("Ignorando %d usuário(s) da lista IGNORAR_USUARIOS.", len(ignorados[0]) + len(ignorados[1]))
    horario = parse_horario(os.getenv("ENVIO_DIARIO"))
    log.info("Envio diário: %s.", horario.strftime("%H:%M") + " (America/Sao_Paulo)" if horario else "desligado")
    preparar_envio_diario(datetime.now(TZ_BRASILIA), horario)
    tentativa: dict = {}
    angelus = parse_horarios(os.getenv("ANGELUS"))
    log.info("Angelus: %s.", ", ".join(h.strftime("%H:%M") for h in angelus) or "desligado")
    preparar_angelus(datetime.now(TZ_BRASILIA), angelus)
    tentativa_angelus: dict = {}
    log.info("Ouvindo /santo no chat %s. Ctrl+C para parar.", tg.chat_id)
    while True:
        try:
            agora = datetime.now(TZ_BRASILIA)
            checar_envio_diario(tg, agora, horario, tentativa)
            checar_angelus(tg, agora, angelus, tentativa_angelus)
            params = {"timeout": 30, "allowed_updates": json.dumps(["message"])}
            if offset is not None:
                params["offset"] = offset
            resp = tg.client.get(f"{tg.base}/getUpdates", params=params, timeout=45.0)
            resp.raise_for_status()
            for upd in resp.json().get("result", []):
                offset = upd["update_id"] + 1
                try:
                    tratar_update(tg, upd, ignorados=ignorados)
                except Exception:
                    log.exception("Falha ao responder o comando")
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            log.warning("Erro no polling (%s); tentando de novo em 5s.", exc)
            time.sleep(5)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Envia o santo do dia ao Telegram.")
    ap.add_argument("--date", metavar="MM-DD", help="usar outro dia (teste)")
    ap.add_argument("--dry-run", action="store_true", help="não envia nada; só mostra")
    ap.add_argument("--serve", action="store_true",
                    help="fica ligado e responde /santo no grupo (rodízio dos santos do dia)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO)
    for h in logging.getLogger().handlers:
        h.setFormatter(_FormatoSemToken("%(asctime)s - %(levelname)s - %(message)s"))
    # httpx registra cada URL em INFO, e a URL do Telegram contém o token do bot.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv()

    if args.serve:
        token = os.getenv("BOT_TOKEN", "").strip()
        chat_id = os.getenv("GRUPO_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("Configure BOT_TOKEN e GRUPO_CHAT_ID (variáveis de ambiente ou .env).", file=sys.stderr)
            return 2
        return servir(Telegram(token, chat_id))

    agora = datetime.now(TZ_BRASILIA)
    if args.date:
        try:
            mes, dia = (int(x) for x in args.date.split("-"))
            agora = agora.replace(month=mes, day=dia)
        except ValueError:
            print("--date deve ser MM-DD (ex.: 12-18)", file=sys.stderr)
            return 2
    mm_dd = agora.strftime("%m-%d")

    tg = None
    if not args.dry_run:
        token = os.getenv("BOT_TOKEN", "").strip()
        chat_id = os.getenv("GRUPO_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("Configure BOT_TOKEN e GRUPO_CHAT_ID (variáveis de ambiente ou .env).", file=sys.stderr)
            return 2
        tg = Telegram(token, chat_id)

    caminho = arquivo_do_dia(mm_dd)
    try:
        if caminho:
            log.info("Usando %s", caminho.name)
            return fluxo_curado(tg, caminho, mm_dd, agora, args.dry_run)
        log.info("Sem santos/%s.json; usando busca automática.", mm_dd)
        return fluxo_automatico(tg, agora, args.dry_run)
    except Exception:
        log.exception("Falha no envio")
        return 1


if __name__ == "__main__":
    sys.exit(main())
