# CatesantoBot

O projeto tem dois modos de uso:

- `python bot.py`: liga o bot localmente para testar `/start` e `/hoje`.
- GitHub Actions: executa `enviar_diario.py` uma vez por dia, às 07:00 no horário de Brasília.

## Testar no computador

1. Instale Python 3.12 ou superior.
2. Abra um terminal na pasta do projeto.
3. Instale as dependências: `pip install -r requirements.txt`.
4. Crie um arquivo `.env` usando `.env.example` como modelo e preencha `BOT_TOKEN` e `GRUPO_CHAT_ID`.
5. Execute `python bot.py`.
6. No Telegram, envie `/hoje` ao bot.

O computador precisa ficar ligado enquanto você testa o comando. Para parar o bot, use `Ctrl+C` no terminal.

## Configurar o envio automático pelo GitHub

1. Envie os arquivos do projeto para um repositório GitHub. Não envie o arquivo `.env`.
2. No repositório, abra **Settings → Secrets and variables → Actions**.
3. Crie dois Repository secrets com estes nomes exatos:
   - `BOT_TOKEN`: token do bot do Telegram.
   - `GRUPO_CHAT_ID`: ID numérico do grupo que receberá a mensagem.
4. Na aba **Actions**, habilite os workflows, se o GitHub solicitar.
5. Abra o workflow **Enviar santo do dia** e use **Run workflow** para fazer um teste manual.

O agendamento está configurado para 10:00 UTC, que corresponde a 07:00 em Brasília. O GitHub pode iniciar tarefas agendadas alguns minutos depois do horário previsto.

## Observações

- O envio automático usa a API do Telegram e envia a imagem diretamente pela URL fornecida pela Wikipédia. Não precisa de pasta local de imagens.
- O comando `/hoje` funciona quando `bot.py` está em execução no seu computador.
- A busca atual continua usando a página da data na Wikipédia e tenta identificar um santo no texto. Isso não equivale a um calendário litúrgico oficial e pode selecionar uma celebração diferente da adotada pela sua comunidade.
- Não publique o token do bot. Mantenha `.env` fora do GitHub e use os Secrets do repositório.
