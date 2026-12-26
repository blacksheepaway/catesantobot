"""Novenas e jaculatórias: dados, datas e montagem das mensagens (sem rede).

Novenas ficam em novenas/<id>.json (imagem em novenas/img/<id>.jpg). Cada uma guarda
só a data da FESTA; os 9 dias (festa-9 até festa-1) são calculados aqui, então virada
de mês e de ano funcionam, e as festas ligadas à Páscoa se movem sozinhas.

Jaculatórias ficam em jaculatorias/jaculatorias.json, agrupadas por tema, com duas
imagens por tema em jaculatorias/img/.
"""

import json
import random
import re
import unicodedata
from datetime import date, timedelta
from html import escape
from pathlib import Path

from oracoes import pascoa

BASE_DIR = Path(__file__).resolve().parent
NOVENAS_DIR = BASE_DIR / "novenas"
JACULATORIAS_PATH = BASE_DIR / "jaculatorias" / "jaculatorias.json"
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096
DIAS_DA_NOVENA = 9


# ---------------------------------------------------------------- datas

def _primeiro_domingo_a_partir(d: date) -> date:
    return d + timedelta(days=(6 - d.weekday()) % 7)


def festas_do_ano(regra: str, ano: int) -> list[date]:
    """Datas da festa naquele ano. Regras: 'MM-DD', 'pascoa+N', 'mensal:D', '2dom-out',
    'cristo-rei', 'sagrada-familia'."""
    if re.fullmatch(r"\d\d-\d\d", regra):
        mes, dia = (int(x) for x in regra.split("-"))
        return [date(ano, mes, dia)]
    m = re.fullmatch(r"pascoa([+-]\d+)", regra)
    if m:
        return [pascoa(ano) + timedelta(days=int(m.group(1)))]
    m = re.fullmatch(r"mensal:(\d+)", regra)
    if m:
        return [date(ano, mes, int(m.group(1))) for mes in range(1, 13)]
    if regra == "2dom-out":
        return [_primeiro_domingo_a_partir(date(ano, 10, 1)) + timedelta(days=7)]
    if regra == "cristo-rei":  # último domingo do ano litúrgico: uma semana antes do 1º do Advento
        return [_primeiro_domingo_a_partir(date(ano, 11, 27)) - timedelta(days=7)]
    if regra == "sagrada-familia":  # domingo na oitava do Natal; se o Natal é domingo, 30/12
        for d in range(26, 32):
            if date(ano, 12, d).weekday() == 6:
                return [date(ano, 12, d)]
        return [date(ano, 12, 30)]
    raise ValueError(f"regra de festa desconhecida: {regra!r}")


def _festas_proximas(regra: str, hoje: date) -> list[date]:
    festas = []
    # três anos: no fim de dezembro, a novena do 01/01 do ano que vem já começou e a próxima é a de daqui a dois
    for ano in (hoje.year, hoje.year + 1, hoje.year + 2):
        festas += festas_do_ano(regra, ano)
    return sorted(festas)


def situacao(regra: str, hoje: date) -> tuple[int, date] | None:
    """(número do dia, data da festa) se a novena é rezada em `hoje`; senão None."""
    for festa in _festas_proximas(regra, hoje):
        inicio = festa - timedelta(days=DIAS_DA_NOVENA)
        if inicio <= hoje <= festa - timedelta(days=1):
            return (hoje - inicio).days + 1, festa
    return None


def proximo_inicio(regra: str, hoje: date) -> tuple[date, date]:
    """(dia em que a próxima novena começa, festa), estritamente depois de `hoje`."""
    for festa in _festas_proximas(regra, hoje):
        inicio = festa - timedelta(days=DIAS_DA_NOVENA)
        if inicio > hoje:
            return inicio, festa
    raise ValueError("sem próxima novena")  # não acontece: sempre há festa no ano seguinte


# ---------------------------------------------------------------- dados

def carregar_novenas(pasta: Path = NOVENAS_DIR) -> dict[str, dict]:
    """{id: dados} de todas as novenas. O id é o nome do arquivo."""
    novenas = {}
    for arq in sorted(Path(pasta).glob("*.json")):
        dados = json.loads(arq.read_text(encoding="utf-8"))
        dados["id"] = arq.stem
        dados["imagem"] = Path(pasta) / "img" / f"{arq.stem}.jpg"
        novenas[arq.stem] = dados
    return novenas


def em_andamento(novenas: dict[str, dict], hoje: date) -> list[tuple[dict, int, date]]:
    """Novenas rezadas hoje: (novena, dia, festa), as que terminam antes primeiro."""
    achadas = []
    for nov in novenas.values():
        s = situacao(nov["festa"], hoje)
        if s:
            achadas.append((nov, s[0], s[1]))
    return sorted(achadas, key=lambda t: (t[2], t[0]["nome"]))


def comecam_amanha(novenas: dict[str, dict], hoje: date) -> list[tuple[dict, int, date]]:
    amanha = hoje + timedelta(days=1)
    achadas = []
    for nov in novenas.values():
        s = situacao(nov["festa"], amanha)
        if s and s[0] == 1:
            achadas.append((nov, 1, s[1]))
    return sorted(achadas, key=lambda t: (t[2], t[0]["nome"]))


def resolver(nov: dict, hoje: date) -> tuple[int, date] | None:
    """Dia a enviar agora: o de hoje; se só começa amanhã, o 1º dia."""
    s = situacao(nov["festa"], hoje)
    if s:
        return s
    s = situacao(nov["festa"], hoje + timedelta(days=1))
    return s if s and s[0] == 1 else None


def proxima_novena(novenas: dict[str, dict], hoje: date) -> tuple[dict, date, date]:
    """A que começa mais cedo depois de hoje: (novena, início, festa)."""
    return min(((n, *proximo_inicio(n["festa"], hoje)) for n in novenas.values()),
               key=lambda t: (t[1], t[0]["nome"]))


# ---------------------------------------------------------------- mensagens de novena

_ORDINAL = ("primeiro|segundo|terceiro|quarto|quinto|sexto|s[eé]timo|oitavo|nono|"
            r"\d+[ºª°]?|dia\s*\d+")
_TITULO_SO_NUMERO = re.compile(rf"^(?:{_ORDINAL})(?:\s+dia)?(?:\s+da\s+novena)?\s*[.:–—-]?\s*$", re.IGNORECASE)
_NUMERO_NA_FRENTE = re.compile(r"^\d+\s*[.)]\s+")
# "1º dia — Título" na fonte: o número do dia já é escrito por nós
_DIA_NA_FRENTE = re.compile(rf"^(?:{_ORDINAL})(?:\s+dia)?\s*[:–—-]\s*", re.IGNORECASE)


def titulo_do_dia(n: int, titulo: str) -> str:
    """'5º dia — Título'. Se o título da fonte é só 'Quinto dia' ou 'Dia 5', fica '5º dia';
    um '3. ' na frente do título é descartado."""
    titulo = _DIA_NA_FRENTE.sub("", _NUMERO_NA_FRENTE.sub("", (titulo or "").strip()))
    if not titulo or _TITULO_SO_NUMERO.match(titulo):
        return f"{n}º dia"
    return f"{n}º dia — {titulo}"


def nome_para_card(nome: str) -> str:
    return nome.upper() if nome.lower().startswith("novena") else f"NOVENA — {nome}".upper()


def _faltam(festa: date, hoje: date) -> str:
    d = (festa - hoje).days
    return "a festa é amanhã" if d == 1 else f"faltam {d} dias"


def montar_card(nov: dict, dia: int, festa: date, hoje: date) -> str:
    """Legenda curta (HTML) da imagem: nome, progresso, título do dia e a festa."""
    barra = "●" * dia + "○" * (DIAS_DA_NOVENA - dia)
    titulo = titulo_do_dia(dia, nov["dias"][dia - 1]["titulo"])
    if len(titulo) > 200:
        titulo = titulo[:197].rstrip() + "…"
    return (f"<b>{escape(nome_para_card(nov['nome']))}</b>\n"
            f"Dia {dia} de {DIAS_DA_NOVENA}  {barra}\n"
            f"{escape(titulo)}\n"
            f"Festa: {festa.strftime('%d/%m')} · {_faltam(festa, hoje)}")


def _cortar(texto: str, limite: int) -> list[str]:
    partes, atual = [], ""
    for frase in re.split(r"(?<=[.!?])\s+|\n", texto):
        while len(frase) > limite:
            if atual:
                partes.append(atual)
                atual = ""
            partes.append(frase[:limite])
            frase = frase[limite:]
        if atual and len(atual) + 1 + len(frase) > limite:
            partes.append(atual)
            atual = ""
        atual = f"{atual} {frase}".strip()
    if atual:
        partes.append(atual)
    return partes


def _blocos(titulo_secao: str | None, texto: str) -> list[str]:
    """Parágrafos em HTML; um parágrafo maior que o limite é cortado em frases."""
    out = []
    if titulo_secao:
        out.append(f"<b>{escape(titulo_secao)}</b>")
    for par in re.split(r"\n\s*\n", texto.strip()):
        par = par.strip()
        if not par:
            continue
        if len(par) <= TEXT_LIMIT - 200:
            out.append(escape(par))
        else:
            out += [escape(p) for p in _cortar(par, TEXT_LIMIT - 200)]
    return out


def montar_oracao(nov: dict, dia: int) -> list[str]:
    """A oração completa do dia, sem cortar nada, em uma ou mais mensagens HTML (≤ 4096).
    Só divide quando passa do limite do Telegram, sempre entre parágrafos."""
    d = nov["dias"][dia - 1]
    blocos = []
    if (nov.get("abertura") or "").strip():
        blocos += _blocos("ORAÇÃO INICIAL", nov["abertura"])
    blocos += _blocos(titulo_do_dia(dia, d["titulo"]), d["texto"])
    if (nov.get("encerramento") or "").strip():
        blocos += _blocos("ORAÇÃO FINAL", nov["encerramento"])
    if dia < DIAS_DA_NOVENA:
        prox = titulo_do_dia(dia + 1, nov["dias"][dia]["titulo"])
        blocos.append(f"<i>Amanhã: {escape(prox)}</i>")
    else:
        blocos.append("<i>Fim da novena. Que Deus conceda as graças pedidas.</i>")
    mensagens, atual = [], ""
    for b in blocos:
        junto = f"{atual}\n\n{b}" if atual else b
        if atual and len(junto) > TEXT_LIMIT:
            mensagens.append(atual)
            atual = b
        else:
            atual = junto
    if atual:
        mensagens.append(atual)
    return mensagens


def montar_lista_novenas(andamento: list, amanha: list) -> tuple[str, list[dict]]:
    """Texto numerado + itens ({'id','rotulo'}) na mesma ordem."""
    itens, linhas = [], []
    for nov, dia, _ in andamento:
        itens.append({"id": nov["id"], "rotulo": nov["nome"]})
        linhas.append(f"{len(itens)} - {nov['nome']} ({dia}º dia)")
    for nov, dia, _ in amanha:
        itens.append({"id": nov["id"], "rotulo": nov["nome"]})
        linhas.append(f"{len(itens)} - {nov['nome']} (começa amanhã, {dia}º dia)")
    cab = "Novenas em andamento:" if andamento else "Nenhuma novena em andamento. Começa amanhã:"
    return (cab + "\n\n" + "\n".join(linhas) +
            "\n\nToque no botão ou responda esta mensagem com o número."), itens


def comecam_nos_proximos(novenas: dict[str, dict], hoje: date, dias: int) -> list[tuple[dict, date, date]]:
    """Novenas que começam entre amanhã e daqui a `dias` dias: (novena, início, festa), por data."""
    achadas = []
    for k in range(1, dias + 1):
        dia = hoje + timedelta(days=k)
        for nov in novenas.values():
            s = situacao(nov["festa"], dia)
            if s and s[0] == 1:
                achadas.append((nov, dia, s[1]))
    return sorted(achadas, key=lambda t: (t[1], t[0]["nome"]))


def montar_panorama(andamento: list, proximas: list, hoje: date, dias: int) -> str:
    """Texto do /novenas: o que está em andamento e o que começa nos próximos `dias` dias."""
    partes = []
    if andamento:
        partes.append("📿 Novenas em andamento:\n" + "\n".join(
            f"• {n['nome']}: {dia}º dia (festa {festa.strftime('%d/%m')})" for n, dia, festa in andamento))
    else:
        partes.append("📿 Nenhuma novena em andamento hoje.")
    if proximas:
        linhas = []
        for n, inicio, festa in proximas:
            d = (inicio - hoje).days
            quando = "amanhã" if d == 1 else f"{inicio.strftime('%d/%m')}, em {d} dias"
            linhas.append(f"• {n['nome']}: começa {quando} (festa {festa.strftime('%d/%m')})")
        partes.append(f"🗓️ Começam nos próximos {dias} dias:\n" + "\n".join(linhas))
    else:
        partes.append(f"🗓️ Nenhuma novena começa nos próximos {dias} dias.")
    return "\n\n".join(partes)


def texto_sem_novena(proxima: tuple[dict, date, date], hoje: date) -> str:
    nov, inicio, festa = proxima
    d = (inicio - hoje).days
    quando = "amanhã" if d == 1 else f"em {d} dias, em {inicio.strftime('%d/%m')}"
    return (f"Nenhuma novena em andamento hoje.\nA próxima: {nov['nome']}, começa {quando} "
            f"(festa em {festa.strftime('%d/%m')}).")


# ---------------------------------------------------------------- jaculatórias

def sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").lower()


def carregar_jaculatorias(caminho: Path = JACULATORIAS_PATH) -> dict:
    """{'temas': {id: {id, nome, imagens:[Path], itens:[{id,texto,tema}]}}, 'por_id': {id: item}}"""
    bruto = json.loads(Path(caminho).read_text(encoding="utf-8"))
    temas, por_id = {}, {}
    for t in bruto["temas"]:
        itens = [{**j, "tema": t["id"]} for j in t["jaculatorias"]]
        temas[t["id"]] = {"id": t["id"], "nome": t["nome"],
                          "imagens": [Path(caminho).parent / p for p in t["imagens"]], "itens": itens}
        por_id.update({j["id"]: j for j in itens})
    return {"temas": temas, "por_id": por_id}


def escolher(candidatas: list[dict], recentes: list[str], rng=random) -> dict:
    """Sorteia uma que não saiu há pouco. Se todas saíram, só evita a última."""
    livres = [j for j in candidatas if j["id"] not in recentes]
    if not livres:
        livres = [j for j in candidatas if j["id"] != (recentes[-1] if recentes else None)] or candidatas
    return rng.choice(livres)


def lembrar(recentes: list[str], jac_id: str, total: int) -> list[str]:
    """Guarda as últimas sorteadas (até 20, ou metade do total se for menos)."""
    limite = max(1, min(20, total // 2))
    return ([i for i in recentes if i != jac_id] + [jac_id])[-limite:]


def buscar(dados: dict, consulta: str) -> list[dict]:
    """Jaculatórias cujo texto ou tema contém todas as palavras (sem acento, sem maiúsculas)."""
    palavras = sem_acento(consulta).split()
    if not palavras:
        return []
    achadas = []
    for j in dados["por_id"].values():
        palheiro = sem_acento(j["texto"] + " " + dados["temas"][j["tema"]]["nome"])
        if all(p in palheiro for p in palavras):
            achadas.append(j)
    return achadas


def montar_legenda_jaculatoria(dados: dict, j: dict) -> str:
    return f"🙏 {dados['temas'][j['tema']]['nome']}\n\n{j['texto']}"


def montar_lista_jaculatorias(achadas: list[dict], consulta: str, maximo: int = 12) -> tuple[str, list[dict]]:
    itens = achadas[:maximo]
    linhas = [f"{i} - {j['texto']}" for i, j in enumerate(itens, 1)]
    resto = len(achadas) - len(itens)
    texto = (f"Achei {len(achadas)} jaculatórias com “{consulta.strip()}”:\n\n" + "\n\n".join(linhas) +
             (f"\n\n…e mais {resto}. Refine a busca para ver as outras." if resto > 0 else "") +
             "\n\nToque no número ou responda esta mensagem com ele.")
    return texto, itens
