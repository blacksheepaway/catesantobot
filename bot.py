"""CatesantoBot: envia o(s) santo(s) do dia ao grupo do Telegram.

Dados curados ficam em santos/MM-DD.json (imagens em santos/img/). Se não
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
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv

from santo import TZ_BRASILIA, buscar_santo_automatico, montar_legenda

BASE_DIR = Path(__file__).resolve().parent
SANTOS_DIR = BASE_DIR / "santos"
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096
PAUSA = 0.5

log = logging.getLogger("catesantobot")


# ---------------------------------------------------------------- funções puras

def arquivo_do_dia(mm_dd: str, santos_dir: Path = SANTOS_DIR) -> Path | None:
    """Retorna santos/MM-DD.json se existir, senão None."""
    caminho = Path(santos_dir) / f"{mm_dd}.json"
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
    return f"Bom dia!!!\nHoje, {agora.strftime('%d/%m/%Y')}, celebramos:"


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
        self.base = f"https://api.telegram.org/bot{token}"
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
            tg.foto_arquivo(caminho_img, caption)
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Envia o santo do dia ao Telegram.")
    ap.add_argument("--date", metavar="MM-DD", help="usar outro dia (teste)")
    ap.add_argument("--dry-run", action="store_true", help="não envia nada; só mostra")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    load_dotenv()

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
