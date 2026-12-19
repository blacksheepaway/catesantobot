# CatesantoBot

Bot do Telegram que envia, todo dia às 07:00 (horário de Brasília), o(s) santo(s) do dia ao grupo.

## Como funciona

- Os santos curados ficam em pastas por mês: `santos/MM/DD.json` (por exemplo `santos/12/18.json`), com as imagens do mês em `santos/MM/img/`.
- `python bot.py` é o único ponto de entrada. Ele olha a data de hoje (fuso `America/Sao_Paulo`):
  - se existir `santos/MM/DD.json`, envia "Bom dia!!! Hoje, DD/MM/AAAA, celebramos:" e, em seguida, uma foto por santo (a imagem local é enviada ao Telegram) com o texto na legenda e, quando houver, a linha "🙏 Padroeiro de: ...";
  - se não existir arquivo para o dia, usa a busca automática de `santo.py` (calendário litúrgico + fontes católicas) e envia uma única mensagem.
- Se a legenda passar de 1024 caracteres (limite do Telegram), a foto vai só com a primeira linha e o texto completo segue em mensagem separada.
- Se o envio de uma foto falhar, o texto daquele santo é enviado como mensagem comum e o bot continua. Se a abertura falhar, ou nenhum santo for enviado, o programa termina com erro e a Action fica vermelha.

## Formato do arquivo do dia

```json
{
  "santos": [
    {
      "nome": "São Fulano",
      "imagem": "img/18-fulano.jpg",
      "texto": "Três a cinco linhas sobre o santo, já em português.",
      "padroeiro": "dos exemplos (opcional)"
    }
  ]
}
```

`imagem` é o caminho relativo à pasta do mês (`santos/MM/`). `padroeiro` é opcional.

## Adicionar um novo dia

1. Crie `santos/MM/DD.json` seguindo o formato acima (a pasta do mês é `01` a `12`).
2. Coloque as imagens (.jpg) em `santos/MM/img/` e aponte para elas no campo `imagem`. Reduza cada foto para no máximo 1280 px de lado maior e qualidade 85 (`magick foto.jpg -resize "1280x1280>" -strip -quality 85 foto.jpg`); o teste recusa fotos acima de 800 KB para o repositório não crescer demais.
3. Valide: `python -m pytest -q` e `python bot.py --dry-run --date MM-DD`.

## Testar no computador

1. Instale Python 3.12 ou superior e as dependências: `pip install -r requirements.txt` (para os testes, `pip install -r requirements-dev.txt`).
2. Crie um `.env` a partir de `.env.example` com `BOT_TOKEN` e `GRUPO_CHAT_ID` (não é necessário para `--dry-run`).
3. Comandos:
   - `python bot.py --dry-run`: mostra tudo o que seria enviado (confere se cada imagem existe e o tamanho da legenda), sem enviar nada;
   - `python bot.py --dry-run --date 12-18`: o mesmo para outro dia;
   - `python bot.py`: envia de verdade o santo de hoje;
   - `python bot.py --date 12-18`: envia de verdade o santo de outro dia.

## Comando `/santo` no grupo

`python bot.py --serve` deixa o bot ligado e escutando o grupo (`GRUPO_CHAT_ID`). Quando alguém manda `/santo` (ou `/hoje`), ele responde com **um** santo do dia, e a cada novo `/santo` vem o próximo da lista, em rodízio. Os santos já estão prontos nos arquivos `santos/MM/DD.json`, então a resposta é imediata. Mensagens de outros chats são ignoradas.

- O rodízio é guardado em `estado.json` (ignorado pelo git) e recomeça a cada dia.
- Precisa de uma máquina ligada o tempo todo (o GitHub Actions não serve para isso). O envio das 07:00 continua independente, pelo Actions.
- Para o bot **ignorar** certas pessoas, coloque no `.env`: `IGNORAR_USUARIOS=123456789,@fulano` (IDs numéricos são o jeito estável; @usernames podem mudar). Quem está na lista não recebe resposta e não gasta a vez no rodízio. O ID aparece no log (`catesanto logs`) quando a pessoa manda um comando.
- Se o bot não responde no grupo, confira no @BotFather se o bot pode entrar em grupos. Comandos funcionam mesmo com o modo de privacidade ligado.

## Envio automático pelo GitHub

1. Envie o projeto para um repositório GitHub. Não envie o arquivo `.env`.
2. Em **Settings → Secrets and variables → Actions**, crie os Repository secrets `BOT_TOKEN` e `GRUPO_CHAT_ID` (ID numérico do grupo).
3. Na aba **Actions**, habilite os workflows e use **Run workflow** em **Enviar santo do dia** para um teste manual.

O agendamento é às 10:00 UTC (07:00 em Brasília); o GitHub pode atrasar alguns minutos.

## Observações

- A busca automática não equivale a um calendário litúrgico oficial e pode listar devoções diferentes das adotadas pela sua comunidade; por isso vale curar os dias em `santos/`.
- Não publique o token do bot. Mantenha o `.env` fora do GitHub e use os Secrets do repositório.
