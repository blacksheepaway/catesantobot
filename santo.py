"""CatesantoBot: calendário litúrgico brasileiro + pesquisa diária de santos.

O calendário oficial/particular do Brasil é consultado primeiro via iCal do
Gcatholic. Se o dia não trouxer santo/memória, o bot consulta fontes católicas
online (Vatican News e resultados de busca) para identificar comemorações
tradicionais. A distinção entre celebração litúrgica e devoção tradicional é
mantida na mensagem.
"""

import asyncio
import html
import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, date
from html.parser import HTMLParser
from urllib.parse import quote_plus, urlparse
from zoneinfo import ZoneInfo

import httpx

TZ_BRASILIA = ZoneInfo("America/Sao_Paulo")
HEADERS = {
    "User-Agent": "CatesantoBot/1.0 (https://github.com/ramosdm1/catesantobot; tonyramosm@gmail.com)",
    "Api-User-Agent": "CatesantoBot/1.0 (https://github.com/ramosdm1/catesantobot; tonyramosm@gmail.com)",
    "Accept": "application/json,text/html,application/xml,text/calendar,*/*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
}

GCATHOLIC_ICAL = "https://gcatholic.org/calendar/ics/{year}-pt-BR.ics?v=3"
VATICAN_DAY = "https://www.vaticannews.va/pt/santo-do-dia/{month:02d}/{day:02d}.html"
WIKIPEDIA_API = "https://pt.wikipedia.org/w/api.php"

# Termos que representam o temporal do dia, não uma celebração de santo.
_TEMPORE = (
    "advento", "quaresma", "tempo comum", "tempo do natal", "oitava",
    "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
    "sexta-feira", "sábado", "domingo", "féria", "feria",
)


def _unescape_ical(value: str) -> str:
    return (value.replace("\\n", " ").replace("\\N", " ")
            .replace("\\,", ",").replace("\\;", ";").replace("\\", "").strip())


def _parse_ical_date(value: str):
    value = value.split(";", 1)[0]
    if ":" in value:
        value = value.split(":", 1)[1]
    value = value.strip()
    try:
        if len(value) >= 8:
            return datetime.strptime(value[:8], "%Y%m%d").date()
    except ValueError:
        pass
    return None


def _priority(summary: str, raw: str = "") -> int:
    text = (summary + " " + raw).lower()
    # Gcatholic utiliza S (solenidade), F (festa), M (memória), m (facultativa).
    if re.search(r"(?:^|[;:])\s*S\s*(?:[;:]|$)", raw):
        return 0
    if re.search(r"(?:^|[;:])\s*F\s*(?:[;:]|$)", raw):
        return 1
    if re.search(r"(?:^|[;:])\s*M\s*(?:[;:]|$)", raw):
        return 2
    if re.search(r"(?:^|[;:])\s*m\s*(?:[;:]|$)", raw):
        return 3
    if "solenidade" in text:
        return 0
    if "festa" in text:
        return 1
    if "memória obrigatória" in text or "memoria obrigatoria" in text:
        return 2
    if "memória facultativa" in text or "memoria facultativa" in text:
        return 3
    return 4


def _is_saint_event(summary: str) -> bool:
    s = summary.lower().strip()
    if not s or any(term in s for term in _TEMPORE):
        return False
    # Evita tratar o nome do tempo litúrgico como santo, mas aceita festas marianas.
    return any(word in s for word in (
        "são ", "santo ", "santa ", "santos ", "santas ", "nossa senhora",
        "bem-aventurad", "beato", "beata", "mártir", "martir", "apóstolo",
        "apostolo", "virgem", "doutor da igreja", "anjo", "anjos",
    ))


async def _calendario_brasil(client: httpx.AsyncClient, dia: date) -> list[dict]:
    url = GCATHOLIC_ICAL.format(year=dia.year)
    resposta = await client.get(url)
    resposta.raise_for_status()
    linhas = resposta.text.replace("\r\n ", "").replace("\n ", "").splitlines()
    eventos = []
    evento = None
    for linha in linhas:
        if linha == "BEGIN:VEVENT":
            evento = {"raw": []}
        elif linha == "END:VEVENT" and evento is not None:
            if evento.get("date") == dia and evento.get("summary"):
                nome = _unescape_ical(evento["summary"])
                if _is_saint_event(nome):
                    eventos.append({
                        "nome": nome,
                        "tipo": "oficial",
                        "prioridade": _priority(nome, " ".join(evento["raw"])),
                        "fonte": "Calendário litúrgico do Brasil (Gcatholic)",
                        "url": "https://gcatholic.org/calendar/",
                    })
            evento = None
        elif evento is not None:
            evento["raw"].append(linha)
            if linha.startswith("DTSTART"):
                evento["date"] = _parse_ical_date(linha.split(":", 1)[-1])
            elif linha.startswith("SUMMARY"):
                evento["summary"] = linha.split(":", 1)[-1]
    # Remove duplicatas preservando a prioridade mais alta.
    unicos = {}
    for item in eventos:
        chave = re.sub(r"\W+", " ", item["nome"].lower()).strip()
        if chave not in unicos or item["prioridade"] < unicos[chave]["prioridade"]:
            unicos[chave] = item
    return sorted(unicos.values(), key=lambda x: (x["prioridade"], x["nome"]))


class _VaticanParser(HTMLParser):
    """Extrai títulos e parágrafos da página diária do Vatican News."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.heading = None
        self.capture = None
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h2", "h3"):
            self.capture = "heading"
            self.buffer = []
        elif tag == "p":
            self.capture = "paragraph"
            self.buffer = []

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if self.capture == "heading" and tag in ("h2", "h3"):
            value = " ".join(" ".join(self.buffer).split())
            if value:
                self.heading = value
            self.capture = None
        elif self.capture == "paragraph" and tag == "p":
            value = " ".join(" ".join(self.buffer).split())
            if self.heading and len(value) > 45:
                self.items.append((self.heading, value))
                self.heading = None
            self.capture = None


async def _vatican_fallback(client: httpx.AsyncClient, dia: date) -> list[dict]:
    url = VATICAN_DAY.format(month=dia.month, day=dia.day)
    resposta = await client.get(url)
    resposta.raise_for_status()
    parser = _VaticanParser()
    parser.feed(resposta.text)
    resultados = []
    for nome, resumo in parser.items:
        # O Vatican News também contém títulos de navegação como "Busca".
        # Só aceitamos títulos que identifiquem claramente uma figura religiosa.
        nome_limpo = nome.strip()
        if not re.match(
            r"^(?:S\.?\s|São\s|Santo\s|Santa\s|Nossa Senhora\s)",
            nome_limpo,
            flags=re.I,
        ):
            continue
        if len(nome_limpo) < 5 or len(nome_limpo) > 100:
            continue
        resultados.append({
            "nome": nome,
            "resumo": resumo,
            "tipo": "tradicional",
            "prioridade": 10,
            "fonte": "Vatican News",
            "url": url,
        })
    return resultados


async def _buscar_na_web(client: httpx.AsyncClient, dia: date) -> list[dict]:
    """Pesquisa somente em fontes católicas conhecidas; descarta notícias genéricas."""
    dominios_confiaveis = (
        "vaticannews.va", "cancaonova.com", "acidigital.com", "cnbb.org.br",
    )
    consultas = [
        f'("{dia.day} de {_mes_pt(dia.month)}" OR "{dia.day} de dezembro") santos site:vaticannews.va OR site:cancaonova.com OR site:acidigital.com',
        f'"santo do dia" "{dia.day} de {_mes_pt(dia.month)}" site:vaticannews.va OR site:cancaonova.com OR site:acidigital.com',
    ]
    resultados = []
    padroes = [
        r"Nossa Senhora do [ÓO]", r"São [A-ZÁÉÍÓÚÂÊÔÃÕÇ][^,.;:!?]{2,55}",
        r"Santa [A-ZÁÉÍÓÚÂÊÔÃÕÇ][^,.;:!?]{2,55}",
        r"Santo [A-ZÁÉÍÓÚÂÊÔÃÕÇ][^,.;:!?]{2,55}",
    ]
    for consulta in consultas:
        url = "https://www.bing.com/search?format=rss&q=" + quote_plus(consulta)
        try:
            resposta = await client.get(url, headers={"Accept": "application/rss+xml,application/xml"})
            resposta.raise_for_status()
            raiz = ET.fromstring(resposta.text)
            for entrada in raiz.findall(".//item"):
                titulo = entrada.findtext("title") or ""
                descricao = entrada.findtext("description") or ""
                link = entrada.findtext("link") or ""
                host = (urlparse(link).hostname or "").lower()
                if not any(host == d or host.endswith("." + d) for d in dominios_confiaveis):
                    continue
                texto = html.unescape(titulo + " " + descricao)
                for padrao in padroes:
                    for nome in re.findall(padrao, texto, flags=re.I):
                        nome = nome.strip()
                        # Evita capturar frases longas ou títulos jornalísticos.
                        if len(nome) > 75 or re.search(r"(morto|morta|assassin|emboscada|tiros|polícia|policia|acidente|busca)", nome, re.I):
                            continue
                        chave = nome.casefold()
                        if any(chave == x["nome"].casefold() for x in resultados):
                            continue
                        resultados.append({
                            "nome": nome,
                            "resumo": "",
                            "tipo": "tradicional",
                            "prioridade": 20,
                            "fonte": urlparse(link).hostname,
                            "url": link,
                        })
        except (httpx.HTTPError, ET.ParseError) as exc:
            logging.warning("Falha na pesquisa web complementar: %s", exc)
            continue
    return resultados


def _mes_pt(mes: int) -> str:
    return ("janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split())[mes - 1]


def _candidatos_busca_wiki(nome: str) -> list[str]:
    limpo = html.unescape(nome).strip()
    sem_cargo = re.split(r",|\s+-\s+", limpo, maxsplit=1)[0].strip()

    cargo = ""
    if "," in limpo:
        cargo = limpo.split(",", 1)[1].strip()

    sem_prefixo = re.sub(
        r"^(?:S\.?|São|Santo|Santa|Santos|Santas|Beato|Beata|Bem-aventurado|Bem-aventurada)\s+",
        "",
        sem_cargo,
        flags=re.IGNORECASE,
    ).strip()

    candidatos = [
        sem_cargo,
        sem_prefixo,
        f"{cargo} {sem_prefixo}".strip() if cargo and sem_prefixo else "",
        limpo,
    ]

    if re.search(r"nossa senhora do [óo]", limpo, flags=re.IGNORECASE):
        candidatos.append("Expectação do Parto de Maria")

    saida: list[str] = []
    vistos: set[str] = set()
    for c in candidatos:
        c_norm = re.sub(r"\s+", " ", c).strip()
        chave = c_norm.casefold()
        if c_norm and chave not in vistos:
            vistos.add(chave)
            saida.append(c_norm)
    return saida


async def _completar_dados(client: httpx.AsyncClient, item: dict) -> dict:
    """Obtém resumo/imagem da Wikipédia sem substituir uma biografia católica válida."""
    nome = item["nome"]
    resumo_original = (item.get("resumo") or "").strip()
    candidatos = _candidatos_busca_wiki(nome)
    palavras_chave = [
        p
        for p in re.findall(r"[\wÀ-ÿ]+", " ".join(candidatos).casefold())
        if len(p) > 3 and p not in {"bispo", "profeta", "mártir", "martir", "tours"}
    ]

    try:
        for termo in candidatos:
            resposta = await client.get(
                WIKIPEDIA_API,
                params={
                    "action": "query",
                    "format": "json",
                    "list": "search",
                    "srsearch": termo,
                    "srlimit": 5,
                },
            )
            resposta.raise_for_status()
            artigos = resposta.json().get("query", {}).get("search", [])

            for artigo in artigos:
                titulo = artigo.get("title", "")
                if not titulo:
                    continue
                titulo_cf = titulo.casefold()
                if palavras_chave and not any(p in titulo_cf for p in palavras_chave):
                    continue

                pagina = await client.get(
                    WIKIPEDIA_API,
                    params={
                        "action": "query",
                        "format": "json",
                        "prop": "extracts|pageimages",
                        "exintro": 1,
                        "explaintext": 1,
                        "piprop": "original|thumbnail",
                        "pithumbsize": 900,
                        "redirects": 1,
                        "titles": titulo,
                    },
                )
                pagina.raise_for_status()
                paginas = pagina.json().get("query", {}).get("pages", {})
                for dados in paginas.values():
                    resumo_wiki = (dados.get("extract") or "").strip()
                    imagem = (dados.get("original") or {}).get("source") or (
                        dados.get("thumbnail") or {}
                    ).get("source")
                    if imagem and not item.get("imagem_url"):
                        item["imagem_url"] = imagem
                    if resumo_wiki and len(resumo_wiki) > 50 and not resumo_original:
                        item["resumo"] = (
                            resumo_wiki[:650].rsplit(" ", 1)[0]
                            + ("..." if len(resumo_wiki) > 650 else "")
                        )
                    if item.get("imagem_url"):
                        return item
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logging.warning("Não foi possível completar dados de %s: %s", nome, exc)

    if not item.get("resumo"):
        item["resumo"] = "Não foi possível obter uma biografia adicional em fonte confiável."
    return item


def _deduplicar(items: list[dict]) -> list[dict]:
    saida, vistos = [], set()
    for item in items:
        chave = re.sub(r"\W+", " ", item["nome"].lower()).strip()
        if chave and chave not in vistos:
            vistos.add(chave)
            saida.append(item)
    return saida


async def buscar_santo_automatico(data_ref: datetime | None = None) -> dict:
    """Retorna até três celebrações oficiais; se não houver, até três tradicionais."""
    data_ref = data_ref or datetime.now(TZ_BRASILIA)
    dia = data_ref.date()
    resultado = {
        "nome": "Celebrações do dia",
        "resumo": "",
        "imagem_url": None,
        "celebracoes": [],
        "data": dia.strftime("%d/%m/%Y"),
        "categoria": "tradicional",
    }
    try:
        async with httpx.AsyncClient(timeout=30, headers=HEADERS, follow_redirects=True) as client:
            oficiais = []
            try:
                oficiais = await _calendario_brasil(client, dia)
            except httpx.HTTPError as exc:
                logging.warning("Falha no calendário brasileiro: %s", exc)

            if oficiais:
                escolhidos = oficiais[:3]
                resultado["categoria"] = "oficial"
            else:
                # Sem memória de santo no calendário brasileiro: consultar o santoral tradicional.
                tradicionais = []
                try:
                    tradicionais.extend(await _vatican_fallback(client, dia))
                except httpx.HTTPError as exc:
                    logging.warning("Falha ao consultar Vatican News: %s", exc)
                try:
                    tradicionais.extend(await _buscar_na_web(client, dia))
                except httpx.HTTPError as exc:
                    logging.warning("Falha na pesquisa complementar: %s", exc)
                escolhidos = _deduplicar(tradicionais)[:3]
                resultado["categoria"] = "tradicional"

            completos = []
            for item in escolhidos:
                completos.append(await _completar_dados(client, item))
            resultado["celebracoes"] = completos
            if completos:
                resultado["nome"] = completos[0]["nome"]
                resultado["resumo"] = completos[0]["resumo"]
                resultado["imagem_url"] = next((x.get("imagem_url") for x in completos if x.get("imagem_url")), None)
            else:
                resultado["resumo"] = (
                    "Não foram encontradas celebrações de santos no calendário brasileiro nem "
                    "registros tradicionais suficientes nas fontes consultadas para esta data."
                )
    except Exception:
        logging.exception("Falha geral ao pesquisar as celebrações de %s", dia)
        resultado["resumo"] = "Não foi possível consultar as fontes online neste momento."
    return resultado


def montar_legenda(item: dict) -> str:
    """Monta uma legenda compatível com o bot antigo e lista até três nomes."""
    data_txt = item.get("data")
    celebracoes = item.get("celebracoes") or []
    linhas = ["Bom dia!!!", ""]
    if data_txt:
        linhas.extend([f"Hoje, {data_txt}, celebramos:", ""])
    if celebracoes:
        if item.get("categoria") == "oficial":
            linhas.append("Celebrações do calendário litúrgico do Brasil:")
        else:
            linhas.append("Santos e devoções tradicionalmente associados a esta data (não necessariamente celebrações oficiais no Brasil):")
        linhas.append("")
        for indice, santo in enumerate(celebracoes[:3], 1):
            linhas.append(f"{indice}. {santo['nome']}")
            if santo.get("resumo"):
                linhas.append(santo["resumo"])
            if santo.get("fonte"):
                linhas.append(f"Fonte: {santo['fonte']}")
            linhas.append("")
    else:
        linhas.extend([item.get("resumo", ""), ""])
    linhas.append("Ah, lembrete: O Sheep é um vagabundo")
    return "\n".join(linhas)
