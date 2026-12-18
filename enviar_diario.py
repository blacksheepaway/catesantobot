import asyncio
import logging
import os

import httpx
from dotenv import load_dotenv

from santo import buscar_santo_automatico, montar_legenda

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


async def main() -> None:
    token = os.getenv("BOT_TOKEN", "").strip()
    chat_id = os.getenv("GRUPO_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Configure BOT_TOKEN e GRUPO_CHAT_ID nas variáveis de ambiente.")

    item = await buscar_santo_automatico()
    legenda = montar_legenda(item)
    base_url = f"https://api.telegram.org/bot{token}"

    async with httpx.AsyncClient(timeout=40.0) as client:
        if item.get("imagem_url"):
            resposta = await client.post(
                f"{base_url}/sendPhoto",
                data={"chat_id": chat_id, "photo": item["imagem_url"], "caption": legenda},
            )
            # Se o Telegram não conseguir obter a imagem remota, envia ao menos o texto.
            if resposta.status_code == 200 and resposta.json().get("ok"):
                logging.info("Santo do dia enviado com imagem.")
                return
            logging.warning("Envio da imagem falhou; tentando enviar somente texto: %s", resposta.text[:500])

        resposta = await client.post(
            f"{base_url}/sendMessage",
            data={"chat_id": chat_id, "text": legenda},
        )
        resposta.raise_for_status()
        dados = resposta.json()
        if not dados.get("ok"):
            raise RuntimeError(f"Telegram recusou o envio: {dados}")
        logging.info("Santo do dia enviado em texto.")


if __name__ == "__main__":
    asyncio.run(main())
