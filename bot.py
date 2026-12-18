import asyncio
import os
import time
from datetime import datetime
from pathlib import Path

import requests

from santo import TZ_BRASILIA, buscar_santo_automatico

TELEGRAM_CAPTION_LIMIT = 1024
TELEGRAM_TEXT_LIMIT = 4096


def _load_dotenv() -> None:
    env_path = Path(__file__).with_name(".env")
    if not env_path.exists():
        return
    for linha in env_path.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(
            chave.strip(),
            valor.strip().strip('"').strip("'"),
        )


def _split_text(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > limit:
            if current:
                chunks.append(current.strip())
                current = ""
            while len(line) > limit:
                chunks.append(line[:limit].strip())
                line = line[limit:]
        current += line
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _send_message(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for part in _split_text(text, TELEGRAM_TEXT_LIMIT):
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": part,
                "disable_web_page_preview": True,
            },
            timeout=30,
        )
        resp.raise_for_status()
        time.sleep(0.3)


def _send_photo(token: str, chat_id: str, photo_url: str, caption: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    resp = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "photo": photo_url,
            "caption": caption,
        },
        timeout=60,
    )
    resp.raise_for_status()


def _format_santo(idx: int, santo: dict) -> tuple[str, str]:
    nome = (santo.get("nome") or "Celebração").strip()
    resumo = (
        santo.get("resumo")
        or "Não foi possível obter uma biografia adicional em fonte confiável."
    ).strip()
    fonte = (santo.get("fonte") or "").strip()

    header = f"{idx}. {nome}"
    fonte_line = f"Fonte: {fonte}" if fonte else "Fonte:"
    full_text = f"{header}\n{resumo}\n{fonte_line}".strip()
    short_caption = f"{header}\n{fonte_line}".strip()
    return full_text, short_caption


def run() -> None:
    _load_dotenv()

    token = os.environ["BOT_TOKEN"].strip()
    chat_id = os.environ["GRUPO_CHAT_ID"].strip()

    agora = datetime.now(TZ_BRASILIA)
    resultado = asyncio.run(buscar_santo_automatico(agora))

    data_txt = resultado.get("data") or agora.strftime("%d/%m/%Y")
    categoria = resultado.get("categoria")
    celebracoes = (resultado.get("celebracoes") or [])[:3]

    if categoria == "oficial":
        subtitulo = "Celebrações do calendário litúrgico do Brasil:"
    else:
        subtitulo = (
            "Santos e devoções tradicionalmente associados a esta data "
            "(não necessariamente celebrações oficiais no Brasil):"
        )

    # 1. Mensagem de abertura
    abertura = f"Bom dia!!!\nHoje, {data_txt}, celebramos:\n{subtitulo}"
    _send_message(token, chat_id, abertura)
    time.sleep(0.4)

    # 2. Uma mensagem por santo (imagem + texto quando houver)
    if celebracoes:
        for idx, santo in enumerate(celebracoes, start=1):
            full_text, short_caption = _format_santo(idx, santo)
            imagem_url = (santo.get("imagem_url") or "").strip()

            if imagem_url:
                try:
                    if len(full_text) <= TELEGRAM_CAPTION_LIMIT:
                        _send_photo(token, chat_id, imagem_url, full_text)
                    else:
                        _send_photo(
                            token,
                            chat_id,
                            imagem_url,
                            short_caption[:TELEGRAM_CAPTION_LIMIT],
                        )
                        time.sleep(0.3)
                        _send_message(token, chat_id, full_text)
                except Exception:
                    # Se o Telegram rejeitar a URL (ex.: bloqueio/formato), envia só o texto.
                    _send_message(token, chat_id, full_text)
            else:
                _send_message(token, chat_id, full_text)

            time.sleep(0.5)
    else:
        _send_message(
            token,
            chat_id,
            resultado.get("resumo")
            or "Não foram encontradas celebrações para esta data.",
        )

    # 3. Mensagem final separada
    _send_message(token, chat_id, "Ah, lembrete: O Sheep é um vagabundo")


if __name__ == "__main__":
    run()