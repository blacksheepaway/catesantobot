# CatesantoBot

Bot do Telegram que envia, todo dia às 07:00 (horário de Brasília), o(s) santo(s) do dia ao grupo.

## Como funciona

- Os santos curados ficam em pastas por mês: `santos/MM/DD.json` (por exemplo `santos/12/18.json`), com as imagens do mês em `santos/MM/img/`.
- `python bot.py` é o único ponto de entrada. Ele olha a data de hoje (fuso `America/Sao_Paulo`):
  - se existir `santos/MM/DD.json`, envia "Bom dia, Catebunker. Hoje, DD/MM/AAAA, celebramos:" e, em seguida, uma foto por santo (a imagem local é enviada ao Telegram) com o texto na legenda e, quando houver, a linha "🙏 Padroeiro de: ...";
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
2. Coloque as imagens (.jpg) em `santos/MM/img/` e aponte para elas no campo `imagem`. Reduza cada foto para no máximo 800 px de lado maior e qualidade 80 (`magick foto.jpg -resize "800x800>" -strip -quality 80 foto.jpg`); o teste recusa fotos acima de 200 KB ou de 800 px para o repositório não crescer demais.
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
- Precisa de uma máquina ligada o tempo todo (o GitHub Actions não serve para isso).
- Para o bot **ignorar** certas pessoas, coloque no `.env`: `IGNORAR_USUARIOS=123456789,@fulano` (IDs numéricos são o jeito estável; @usernames podem mudar). Quem está na lista não recebe conteúdo e não gasta a vez no rodízio. Se quiser que essa pessoa receba um aviso fixo, coloque `IGNORAR_RESPOSTA="texto do aviso"` no `.env`: o bot responde isso ao comando dela (no máximo uma vez por hora por pessoa) e, nos botões, mostra o texto numa janelinha que só ela vê. Sem essa linha, o bot fica calado. O ID aparece no log (`catesanto logs`) quando a pessoa manda um comando.
- Se o bot não responde no grupo, confira no @BotFather se o bot pode entrar em grupos. Comandos funcionam mesmo com o modo de privacidade ligado.

### Envio diário às 07:00

Com o bot ligado (`--serve`), ele mesmo envia o dia completo (abertura + todos os santos) todo dia às **07:00 de Brasília**. Isso substitui o agendamento do GitHub, que não chegou a disparar e não tem garantia de horário.

- Para mudar a hora, ou desligar, coloque no `.env`: `ENVIO_DIARIO=08:30` ou `ENVIO_DIARIO=off`.
- O dia enviado fica registrado em `envio.json` (ignorado pelo git): reiniciar o bot no mesmo dia não reenvia.
- Se o bot estiver desligado às 07:00 e voltar até 12:00, envia o atrasado. Depois do meio-dia, não envia.
- Ao ligar o bot pela primeira vez depois das 07:00, ele **não** dispara o post de hoje (para não surpreender o grupo); use `/allsaints`.
- Se o envio falhar, tenta de novo em 10 minutos.

### Comando `/allsaints` (só administradores)

`/allsaints` envia agora o dia completo, como o das 07:00 (abertura + todos os santos). Só funciona para **administradores do grupo** (donos, admins e admins anônimos). Quem não é admin recebe um aviso e nada é enviado. Não mexe no rodízio do `/santo`. Para aparecer no menu de comandos, cadastre `allsaints` e `santo` em @BotFather → `/setcommands`.

### Angelus às 06:00, 12:00 e 18:00

Com o bot ligado (`--serve`), ele também posta a oração do Angelus três vezes por dia (06:00, 12:00 e 18:00, horário de Brasília): uma foto da pintura *O Angelus*, de Millet (domínio público, arquivo em `angelus/angelus.jpg`), com a oração na legenda. O texto é o mesmo nos três horários; só o horário no título muda. Do Domingo de Páscoa ao Domingo de Pentecostes, o bot troca sozinho para o **Regina Caeli** (a data da Páscoa é calculada a cada ano). Os textos ficam em `oracoes.py`.

- Para mudar os horários ou desligar, coloque no `.env`: `ANGELUS=07:00,12:00,19:00` ou `ANGELUS=off`.
- Cada horário é enviado uma vez por dia (registro em `envio.json`); reiniciar o bot não reenvia.
- Se o bot estiver desligado na hora e voltar em até 30 minutos, envia o atrasado; depois disso, pula.
- Ao ligar o bot pela primeira vez, os horários de hoje que já passaram não são enviados.
- Se o envio falhar, tenta de novo em 10 minutos (dentro dos 30 minutos).

### Comando `/angelus` (só administradores)

`/angelus` envia a oração agora, com o horário atual no título. Só funciona para administradores do grupo; os outros recebem um aviso. Não atrapalha os envios agendados. Cadastre `angelus` em @BotFather → `/setcommands` para aparecer no menu.

## Novenas e jaculatórias

Tudo sob demanda: o bot não posta novena nem jaculatória sozinho. Os comandos valem para qualquer pessoa do grupo (menos quem está em `IGNORAR_USUARIOS`).

### `/novena`

Cada novena guarda só a data da **festa**; o bot calcula os 9 dias (do 9º dia antes até o dia anterior à festa), então virada de mês e de ano funcionam, e as festas ligadas à Páscoa (Divina Misericórdia, Pentecostes, Santíssima Trindade, Corpus Christi, Sagrado Coração) se movem sozinhas a cada ano. O Menino Jesus de Praga é mensal (novena do dia 16 ao 24, festa no dia 25).

- **Uma novena em andamento:** o bot envia direto.
- **Várias (ou uma que começa amanhã):** o bot manda uma lista numerada (`1 - Novena de Natal (5º dia)`) com um botão por novena. Toque no botão ou **responda a lista com o número**. Depois que o bot reinicia, listas antigas expiram (ele avisa).
- **Nenhuma:** diz qual é a próxima e quando começa.

Cada dia chega em duas mensagens: o **cartão** (imagem com `Dia 5 de 9  ●●●●●○○○○`, o título do dia e a festa) e, em resposta a ele, a **oração completa do dia** (oração inicial, texto do dia, oração final e a prévia de amanhã). Nenhum texto é cortado; só é dividido em mais de uma mensagem se passar do limite de 4096 caracteres do Telegram.

Os dados ficam em `novenas/<id>.json`, com a imagem em `novenas/img/<id>.jpg`:

```json
{
  "nome": "Novena de Natal",
  "festa": "12-25",
  "abertura": "oração inicial (opcional)",
  "encerramento": "oração final (opcional)",
  "dias": [{"titulo": "A espera do Messias", "texto": "..."}],
  "fonte": "https://...",
  "traducao": false
}
```

`festa` aceita `MM-DD`, `pascoa+N` (dias depois da Páscoa), `mensal:D`, `2dom-out`, `cristo-rei` e `sagrada-familia`. Para incluir uma novena nova: crie o JSON (9 dias), a imagem JPEG (até 800 px e 200 KB) com o mesmo nome e rode `python -m pytest -q`.

### `/novenas`

Só informa, sem mandar oração: as novenas **em andamento** (com o dia e a data da festa) e as que **começam nos próximos 10 dias**. `/novenas 30` olha mais longe (até 60 dias). Cada novena em andamento ganha um botão que envia a oração do dia.

### `/jaculatoria` e `/jaculatorias`

- `/jaculatoria` sorteia uma jaculatória, com uma imagem do tema dela. As últimas 20 não se repetem.
- `/jaculatoria <palavras>` busca (sem diferenciar acentos nem maiúsculas): uma só resposta vem direto; várias viram uma lista numerada com botões, e dá para responder com o número.
- `/jaculatorias` mostra os temas em botões; cada toque sorteia uma jaculatória daquele tema (duas imagens por tema, sorteadas).

Os textos ficam em `jaculatorias/jaculatorias.json` e as imagens em `jaculatorias/img/`. As últimas sorteadas ficam em `recentes.json` (ignorado pelo git).

Cadastre no @BotFather → `/setcommands` para aparecerem no menu: `novena`, `novenas`, `jaculatoria` e `jaculatorias`.

## Mensagens fixas (`/capela`, `/bemvindo`, `/arquivo`...)

Cada arquivo `mensagens/<nome>.txt` vira o comando `/<nome>`, que responde com o texto do arquivo. O nome usa só letras minúsculas sem acento, números e `_`. Comandos que o bot já tem (como `/santo`) não podem ser substituídos. Editar ou criar um arquivo vale na hora, sem reiniciar.

A pasta `mensagens/` fica **fora do git**: o repositório é público e esses textos costumam ter links de convite.

## Envio manual pelo GitHub

1. Envie o projeto para um repositório GitHub. Não envie o arquivo `.env`.
2. Em **Settings → Secrets and variables → Actions**, crie os Repository secrets `BOT_TOKEN` e `GRUPO_CHAT_ID` (ID numérico do grupo).
3. Na aba **Actions**, habilite os workflows e use **Run workflow** em **Enviar santo do dia** quando quiser enviar o dia à mão.

Não há mais agendamento nesse workflow; o envio diário é do bot ligado (veja acima).

## Observações

- A busca automática não equivale a um calendário litúrgico oficial e pode listar devoções diferentes das adotadas pela sua comunidade; por isso vale curar os dias em `santos/`.
- Não publique o token do bot. Mantenha o `.env` fora do GitHub e use os Secrets do repositório.
