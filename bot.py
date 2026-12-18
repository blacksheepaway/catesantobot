import logging
import os

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes

from santo import buscar_santo_automatico, montar_legenda

load_dotenv()
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)


async def enviar_santo(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    item = await buscar_santo_automatico()
    legenda = montar_legenda(item)
    imagem_url = item.get("imagem_url")

    if imagem_url:
        try:
            await context.bot.send_photo(chat_id=chat_id, photo=imagem_url, caption=legenda)
            return
        except Exception as exc:
            logging.warning("Não foi possível enviar a imagem por URL: %s", exc)

    await context.bot.send_message(chat_id=chat_id, text=legenda)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    mensagem = update.effective_message
    if mensagem:
        await mensagem.reply_text(
            "Bot ligado!\n"
            "Use /hoje para testar a mensagem agora.\n"
            "O envio automático diário às 07:00 (Brasília) é executado pelo GitHub Actions."
        )


async def hoje(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    mensagem = update.effective_message
    chat = update.effective_chat
    if not mensagem or not chat:
        return
    aviso = await mensagem.reply_text("Buscando o santo de hoje...")
    try:
        await enviar_santo(context, chat.id)
        await aviso.delete()
    except Exception:
        logging.exception("Erro ao executar /hoje")
        await aviso.edit_text("Não consegui buscar/enviar a mensagem agora. Confira o terminal para ver o erro.")


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN não foi encontrado. Confira o arquivo .env.")

    app = ApplicationBuilder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("hoje", hoje))

    print("Bot de testes ligado. Envie /hoje no Telegram. Ctrl+C para encerrar.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
