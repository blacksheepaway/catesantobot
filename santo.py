import asyncio
import logging
import re
from datetime import date, datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

TZ_BRASILIA = ZoneInfo("America/Sao_Paulo")

HEADERS = {
    "User-Agent": "CatesantoBot/2.0 (Telegram bot)",
    "Accept": "text/calendar, application/json",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

# Calendário do Brasil em formato iCalendar.
# O feed é atualizado externamente; não existe lista fixa de santos neste arquivo.
CALENDARIO_URL = "https://gcatholic.org/calendar/ics/{ano}-pt-BR.ics?v=3"

# Fontes de pesquisa biográfica e imagens.
WIKIPEDIA_API = "https://pt.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

MAX_SANTOS = 3


def _desdobrar_ics(texto: str) -> list[str]:
    """Desdobra linhas iCalendar que continuam na linha seguinte."""
    linhas = texto.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    resultado = []
    for linha in linhas:
        if linha.startswith((" ", "\t")) and resultado:
            resultado[-1] += linha[1:]
        else:
            resultado.append(linha)
    return resultado


def _desescapar_ics(valor: str) -> str:
    return (
        valor.replace("\\n", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def _extrair_eventos_ics(texto: str, data_ref: date) -> list[dict]:
    """Lê os eventos do dia no feed iCalendar."""
    eventos = []
    atual = None

    for linha in _desdobrar_ics(texto):
        if linha == "BEGIN:VEVENT":
            atual = {}
            continue
        if linha == "END:VEVENT":
            if atual:
                eventos.append(atual)
            atual = None
            continue
        if atual is None or ":" not in linha:
            continue

        chave, valor = linha.split(":", 1)
        chave_base = chave.split(";", 1)[0].upper()
        if chave_base in {"DTSTART", "SUMMARY", "DESCRIPTION", "CATEGORIES"}:
            atual[chave_base] = _desescapar_ics(valor)

    do_dia = []
    for evento in eventos:
        inicio = evento.get("DTSTART", "")
        # Aceita DTSTART;VALUE=DATE:YYYYMMDD e DTSTART:YYYYMMDD...
        data_match = re.search(r"(\d{8})", inicio)
        if not data_match:
            continue
        try:
            data_evento = datetime.strptime(data_match.group(1), "%Y%m%d").date()
        except ValueError:
            continue
        if data_evento != data_ref:
            continue

        nome = (evento.get("SUMMARY") or "").strip()
        if not nome:
            continue

        descricao = (evento.get("DESCRIPTION") or "") + " " + (evento.get("CATEGORIES") or "")
        # Ignora o nome do dia/tempo litúrgico; mantém celebrações de santos e festas.
        nome_normalizado = nome.casefold()
        termos_de_dia = (
            "semana do", "domingo do", "segunda-feira", "terça-feira",
            "quarta-feira", "quinta-feira", "sexta-feira", "sábado do",
            "féria", "feria", "oitava do", "tempo comum",
        )
        if any(t in nome_normalizado for t in termos_de_dia):
            continue

        # Classificação litúrgica indicada no calendário: S, F, M, m.
        texto_busca = f"{nome} {descricao}".casefold()
        if re.search(r"(^|[\s|])s([.\s|]|$)|solenidade", texto_busca):
            prioridade = 0
        elif re.search(r"(^|[\s|])f([.\s|]|$)|festa", texto_busca):
            prioridade = 1
        elif re.search(r"(^|[\s|])m([.\s|]|$)|memória obrigatória|memoria obrigatoria", texto_busca):
            prioridade = 2
        elif re.search(r"memória facultativa|memoria facultativa", texto_busca):
            prioridade = 4
        else:
            prioridade = 3

        do_dia.append({
            "nome": nome,
            "prioridade": prioridade,
            "descricao_calendario": descricao.strip(),
        })

    # Remove duplicatas preservando a celebração de maior precedência.
    unicos = {}
    for evento in do_dia:
        chave = re.sub(r"\W+", "", evento["nome"].casefold())
        if chave not in unicos or evento["prioridade"] < unicos[chave]["prioridade"]:
            unicos[chave] = evento

    return sorted(unicos.values(), key=lambda e: (e["prioridade"], e["nome"]))


async def buscar_calendario(client: httpx.AsyncClient, data_ref: date) -> list[dict]:
    url = CALENDARIO_URL.format(ano=data_ref.year)
    resposta = await client.get(url)
    resposta.raise_for_status()
    return _extrair_eventos_ics(resposta.text, data_ref)


async def buscar_artigo_wikipedia(client: httpx.AsyncClient, nome: str) -> dict | None:
    """Pesquisa artigos em português e devolve resumo e imagem."""
    resposta = await client.get(
        WIKIPEDIA_API,
        params={
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "generator": "search",
            "gsrsearch": nome,
            "gsrlimit": "5",
            "gsrnamespace": "0",
            "prop": "extracts|pageimages",
            "exintro": "1",
            "explaintext": "1",
            "piprop": "original|thumbnail",
            "pithumbsize": "800",
        },
    )
    resposta.raise_for_status()
    paginas = resposta.json().get("query", {}).get("pages", [])

    # A busca já vem ordenada por relevância. Evita aceitar páginas sem resumo.
    for pagina in paginas:
        resumo = (pagina.get("extract") or "").strip()
        if resumo and pagina.get("title"):
            return {
                "title": pagina["title"],
                "extract": resumo,
                "imagem_url": (
                    (pagina.get("original") or {}).get("source")
                    or (pagina.get("thumbnail") or {}).get("source")
                ),
            }
    return None


async def pesquisar_dados_santo(client: httpx.AsyncClient, evento: dict) -> dict:
    nome = evento["nome"]
    resultado = {
        "nome": nome,
        "resumo": "Não foi possível localizar uma biografia confiável em português.",
        "imagem_url": None,
        "classificacao": evento["prioridade"],
    }

    try:
        artigo = await buscar_artigo_wikipedia(client, nome)
        if artigo:
            resultado["nome"] = artigo["title"]
            resumo = artigo["extract"]
            if len(resumo) > 650:
                resumo = resumo[:650].rsplit(" ", 1)[0] + "..."
            resultado["resumo"] = resumo
            resultado["imagem_url"] = artigo["imagem_url"]
    except (httpx.HTTPError, ValueError) as exc:
        logging.warning("Falha na pesquisa biográfica de %s: %s", nome, exc)

    return resultado


async def buscar_santo_automatico(data_ref: datetime | None = None) -> dict:
    """
    Consulta o calendário do Brasil para a data atual e pesquisa até três
    celebrações, priorizando solenidades, festas e memórias.
    """
    agora = data_ref or datetime.now(TZ_BRASILIA)
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=TZ_BRASILIA)
    data_dia = agora.astimezone(TZ_BRASILIA).date()

    registro = {
        "data": data_dia.strftime("%d/%m/%Y"),
        "celebracoes": [],
        # Campos mantidos para compatibilidade com o bot.py atual.
        "nome": "Celebrações do dia",
        "resumo": "",
        "imagem_url": None,
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers=HEADERS,
            follow_redirects=True,
        ) as client:
            eventos = await buscar_calendario(client, data_dia)

            if not eventos:
                registro["resumo"] = (
                    "O calendário consultado não retornou celebrações de santos "
                    "para esta data. Isso não significa que não existam devoções "
                    "ou celebrações locais."
                )
                return registro

            # Em dias com várias celebrações, prioriza a hierarquia litúrgica.
            selecionados = eventos[:MAX_SANTOS]

            tarefas = [
                pesquisar_dados_santo(client, evento)
                for evento in selecionados
            ]
            registro["celebracoes"] = await asyncio.gather(*tarefas)

            # Compatibilidade com bot.py: ele ainda pode usar estes três campos.
            if registro["celebracoes"]:
                registro["nome"] = " / ".join(
                    santo["nome"] for santo in registro["celebracoes"]
                )
                registro["resumo"] = "\\n\\n".join(
                    f"{santo['nome']}: {santo['resumo']}"
                    for santo in registro["celebracoes"]
                )
                registro["imagem_url"] = next(
                    (
                        santo["imagem_url"]
                        for santo in registro["celebracoes"]
                        if santo.get("imagem_url")
                    ),
                    None,
                )

    except httpx.HTTPStatusError as exc:
        logging.error(
            "Erro HTTP ao consultar calendário: %s",
            exc.response.status_code,
        )
        registro["resumo"] = (
            "Não consegui acessar o calendário litúrgico neste momento. "
            "Tentarei novamente na próxima execução."
        )
    except httpx.RequestError as exc:
        logging.error("Erro de conexão ao consultar calendário: %s", exc)
        registro["resumo"] = (
            "Não consegui conectar ao calendário litúrgico neste momento."
        )
    except Exception:
        logging.exception("Erro inesperado ao buscar as celebrações do dia.")
        registro["resumo"] = "Ocorreu um erro inesperado ao consultar as celebrações."

    return registro


def montar_legenda(item: dict) -> str:
    data_texto = item.get("data", "")
    celebracoes = item.get("celebracoes") or []

    partes = ["Bom dia!!!", ""]
    if data_texto:
        partes.extend([f"Hoje, {data_texto}, celebramos:", ""])

    if celebracoes:
        for indice, santo in enumerate(celebracoes, start=1):
            partes.append(f"{indice}. {santo['nome']}")
            partes.append(santo["resumo"])
            partes.append("")
    else:
        partes.extend([item.get("resumo", "Não foi possível consultar as celebrações de hoje."), ""])

    partes.append("Ah, só um lembrete: o sheep é um vagabundo")
    return "\n".join(partes).strip()[:1024]
