"""Testes das novenas e das jaculatórias (dados reais, datas, mensagens e comandos).

Rodam com `python -m pytest -q`.
"""
import random
import re
import struct
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402
import devocoes  # noqa: E402

LIMITE_FOTO = 200 * 1024
LADO_MAX = 800
AGORA = datetime(2026, 12, 20, 10, 0, tzinfo=bot.TZ_BRASILIA)


def dimensoes_jpeg(caminho: Path) -> tuple[int, int]:
    dados = caminho.read_bytes()
    assert dados[:2] == b"\xff\xd8", f"{caminho.name} não é JPEG"
    i = 2
    while i < len(dados):
        marcador = dados[i + 1]
        tam = struct.unpack(">H", dados[i + 2:i + 4])[0]
        if 0xC0 <= marcador <= 0xCF and marcador not in (0xC4, 0xC8, 0xCC):
            alt, larg = struct.unpack(">HH", dados[i + 5:i + 9])
            return larg, alt
        i += 2 + tam
    raise AssertionError("sem SOF")


# ---------------------------------------------------------- dados reais

def test_novenas_reais_validas():
    novenas = devocoes.carregar_novenas()
    assert len(novenas) == 41
    for nid, nov in novenas.items():
        assert set(nov) >= {"nome", "festa", "dias", "fonte", "traducao", "abertura", "encerramento"}, nid
        assert len(nov["dias"]) == 9, nid
        assert nov["fonte"].startswith("http"), nid
        assert isinstance(nov["traducao"], bool)
        devocoes.festas_do_ano(nov["festa"], 2026)  # regra reconhecida
        img = nov["imagem"]
        assert img.is_file(), f"{nid}: imagem ausente"
        assert img.stat().st_size <= LIMITE_FOTO, f"{img.name}: {img.stat().st_size // 1024} KB"
        assert max(dimensoes_jpeg(img)) <= LADO_MAX, img.name
        for dia in range(1, 10):
            assert nov["dias"][dia - 1]["texto"].strip(), (nid, dia)
            partes = devocoes.montar_oracao(nov, dia)
            assert partes and all(len(p) <= devocoes.TEXT_LIMIT for p in partes), (nid, dia)
            card = devocoes.montar_card(nov, dia, date(2026, 12, 25), date(2026, 12, 24))
            assert len(card) <= devocoes.CAPTION_LIMIT, (nid, dia)


def test_nenhum_dia_e_cortado_nas_novenas_reais():
    """O texto de cada dia aparece inteiro nas mensagens (só muda o escape de &, < e >)."""
    from html import escape
    for nov in devocoes.carregar_novenas().values():
        for dia in (1, 5, 9):
            tudo = "\n".join(devocoes.montar_oracao(nov, dia))
            for par in re.split(r"\n\s*\n", nov["dias"][dia - 1]["texto"].strip()):
                assert escape(par.strip()) in tudo, (nov["nome"], dia)


def test_jaculatorias_reais_validas():
    dados = devocoes.carregar_jaculatorias()
    assert len(dados["temas"]) == 10
    ids = [j["id"] for j in dados["por_id"].values()]
    assert len(ids) == len(set(ids)) and len(ids) >= 60
    textos = [j["texto"] for j in dados["por_id"].values()]
    assert len(textos) == len(set(textos))
    for tema in dados["temas"].values():
        assert len(tema["imagens"]) == 2 and tema["imagens"][0] != tema["imagens"][1]
        for img in tema["imagens"]:
            assert img.is_file(), img
            assert img.stat().st_size <= LIMITE_FOTO, img.name
            assert max(dimensoes_jpeg(img)) <= LADO_MAX, img.name
        assert tema["itens"], tema["id"]
    for t in textos:
        assert 0 < len(t) < 400
        assert "indulg" not in t.lower()
        assert not re.search(r"\b(Te|ti|teu|tua)\b", t), t  # tratamento sempre "vós"
        assert len(devocoes.montar_legenda_jaculatoria(dados, dados["por_id"]["jesus-1"])) <= devocoes.CAPTION_LIMIT


def test_callback_data_cabe_no_limite_do_telegram():
    for nid in devocoes.carregar_novenas():
        assert len(f"nv:{nid}".encode()) <= 64, nid


# ---------------------------------------------------------- datas

def test_festas_moveis_de_2026():
    assert devocoes.festas_do_ano("pascoa+7", 2026) == [date(2026, 4, 12)]     # Divina Misericórdia
    assert devocoes.festas_do_ano("pascoa+49", 2026) == [date(2026, 5, 24)]    # Pentecostes
    assert devocoes.festas_do_ano("pascoa+60", 2026) == [date(2026, 6, 4)]     # Corpus Christi (quinta)
    assert devocoes.festas_do_ano("cristo-rei", 2026) == [date(2026, 11, 22)]
    assert devocoes.festas_do_ano("2dom-out", 2026) == [date(2026, 10, 11)]    # Círio de Nazaré
    assert devocoes.festas_do_ano("sagrada-familia", 2026) == [date(2026, 12, 27)]
    assert devocoes.festas_do_ano("sagrada-familia", 2027) == [date(2027, 12, 26)]
    assert devocoes.festas_do_ano("sagrada-familia", 2022) == [date(2022, 12, 30)]  # Natal no domingo
    assert len(devocoes.festas_do_ano("mensal:25", 2026)) == 12
    with pytest.raises(ValueError):
        devocoes.festas_do_ano("quando-der", 2026)


def test_novena_atravessa_virada_de_ano():
    r = "01-01"  # Santa Maria, Mãe de Deus: 23/12 a 31/12
    assert devocoes.situacao(r, date(2026, 12, 22)) is None
    assert devocoes.situacao(r, date(2026, 12, 23)) == (1, date(2027, 1, 1))
    assert devocoes.situacao(r, date(2026, 12, 31)) == (9, date(2027, 1, 1))
    assert devocoes.situacao(r, date(2027, 1, 1)) is None


def test_novena_atravessa_virada_de_mes():
    r = "05-13"  # Fátima: 04/05 a 12/05
    assert devocoes.situacao(r, date(2026, 5, 3)) is None
    assert devocoes.situacao(r, date(2026, 5, 4)) == (1, date(2026, 5, 13))
    assert devocoes.situacao(r, date(2026, 5, 12)) == (9, date(2026, 5, 13))
    r = "04-12"  # festa no começo do mês: novena começa no mês anterior
    assert devocoes.situacao(r, date(2026, 4, 3)) == (1, date(2026, 4, 12))
    assert devocoes.situacao("03-02", date(2026, 2, 21)) == (1, date(2026, 3, 2))  # fev/mar


def test_novena_movel_acompanha_a_pascoa():
    assert devocoes.situacao("pascoa+7", date(2026, 4, 3)) == (1, date(2026, 4, 12))    # sexta-feira santa
    assert devocoes.situacao("pascoa+7", date(2027, 3, 26)) == (1, date(2027, 4, 4))    # Páscoa 2027: 28/03


def test_novena_mensal_do_menino_jesus_de_praga():
    assert devocoes.situacao("mensal:25", date(2026, 7, 16)) == (1, date(2026, 7, 25))
    assert devocoes.situacao("mensal:25", date(2026, 7, 25)) is None
    assert devocoes.situacao("mensal:25", date(2026, 12, 20)) == (5, date(2026, 12, 25))


def test_em_andamento_e_comecam_amanha():
    novenas = devocoes.carregar_novenas()
    hoje = date(2026, 12, 20)
    nomes = [(n["id"], dia) for n, dia, _ in devocoes.em_andamento(novenas, hoje)]
    assert ("novena-de-natal", 5) in nomes and ("sagrada-familia", 3) in nomes
    assert [n["id"] for n, *_ in devocoes.comecam_amanha(novenas, date(2026, 12, 22))] == ["santa-maria-mae-de-deus"]
    assert devocoes.comecam_amanha(novenas, hoje) == []


def test_proxima_novena():
    novenas = devocoes.carregar_novenas()
    nov, inicio, festa = devocoes.proxima_novena(novenas, date(2027, 1, 5))
    assert inicio > date(2027, 1, 5) and festa - inicio == (festa - inicio).__class__(days=9)
    assert nov["id"] == "nossa-senhora-de-lourdes" or inicio < date(2027, 2, 3)


# ---------------------------------------------------------- mensagens

def test_titulo_do_dia():
    f = devocoes.titulo_do_dia
    assert f(5, "Quinto dia") == "5º dia"
    assert f(5, "5º Dia da Novena") == "5º dia"
    assert f(1, "Primeiro Dia") == "1º dia"
    assert f(3, "3. Maria, Mãe atenta e orante") == "3º dia — Maria, Mãe atenta e orante"
    assert f(7, "Almas que veneram a Misericórdia") == "7º dia — Almas que veneram a Misericórdia"
    assert f(2, "") == "2º dia"


def test_card_formato():
    nov = {"nome": "Novena de Natal", "dias": [{"titulo": "A espera", "texto": "x"}] * 9}
    card = devocoes.montar_card(nov, 5, date(2026, 12, 25), date(2026, 12, 20))
    assert card == ("<b>NOVENA DE NATAL</b>\nDia 5 de 9  ●●●●●○○○○\n5º dia — A espera\nFesta: 25/12 · faltam 5 dias")
    outra = devocoes.montar_card({**nov, "nome": "Nossa Senhora de Fátima"}, 9, date(2026, 5, 13), date(2026, 5, 12))
    assert outra.startswith("<b>NOVENA — NOSSA SENHORA DE FÁTIMA</b>") and outra.endswith("a festa é amanhã")


def test_oracao_estrutura_e_amanha():
    nov = {"nome": "X", "abertura": "Abre", "encerramento": "Fecha",
           "dias": [{"titulo": f"T{i}", "texto": f"Texto {i} <b> & fim"} for i in range(1, 10)]}
    (msg,) = devocoes.montar_oracao(nov, 2)
    assert msg.index("ORAÇÃO INICIAL") < msg.index("2º dia — T2") < msg.index("ORAÇÃO FINAL") < msg.index("Amanhã: 3º dia — T3")
    assert "Texto 2 &lt;b&gt; &amp; fim" in msg  # escapado para o parse_mode HTML
    assert "Fim da novena" in devocoes.montar_oracao(nov, 9)[-1]
    sem = {**nov, "abertura": "", "encerramento": ""}
    assert "ORAÇÃO" not in devocoes.montar_oracao(sem, 2)[0]


def test_oracao_longa_divide_so_entre_paragrafos_e_sem_perder_nada():
    paragrafos = [f"Parágrafo {i}. " + ("palavra " * 120).strip() for i in range(12)]  # ~1000 chars cada
    nov = {"nome": "X", "abertura": "", "encerramento": "Fecha.",
           "dias": [{"titulo": "T", "texto": "\n\n".join(paragrafos)}] * 9}
    partes = devocoes.montar_oracao(nov, 1)
    assert len(partes) >= 3 and all(len(p) <= 4096 for p in partes)
    tudo = "\n\n".join(partes)
    for par in paragrafos:
        assert par in tudo  # nenhum parágrafo foi cortado ao meio
    assert partes[-1].count("Fecha.") == 1 and "Amanhã" in partes[-1]


def test_paragrafo_gigante_e_cortado_em_frases():
    gigante = " ".join(f"Frase número {i} termina aqui." for i in range(400))  # ~13 mil caracteres, 1 parágrafo
    nov = {"nome": "X", "abertura": "", "encerramento": "", "dias": [{"titulo": "T", "texto": gigante}] * 9}
    partes = devocoes.montar_oracao(nov, 1)
    assert all(len(p) <= 4096 for p in partes)
    for i in range(400):
        assert f"Frase número {i} termina aqui." in "\n".join(partes)


def test_lista_de_novenas_texto():
    novenas = devocoes.carregar_novenas()
    andamento = devocoes.em_andamento(novenas, date(2026, 12, 22))
    amanha = devocoes.comecam_amanha(novenas, date(2026, 12, 22))
    texto, itens = devocoes.montar_lista_novenas(andamento, amanha)
    linhas = texto.splitlines()
    assert linhas[0] == "Novenas em andamento:"
    assert "1 - " in texto and f"{len(itens)} - Santa Maria, Mãe de Deus (começa amanhã, 1º dia)" in texto
    assert "responda esta mensagem com o número" in texto
    assert [i["id"] for i in itens][-1] == "santa-maria-mae-de-deus"


def test_texto_sem_novena():
    novenas = devocoes.carregar_novenas()
    t = devocoes.texto_sem_novena(devocoes.proxima_novena(novenas, date(2027, 1, 2)), date(2027, 1, 2))
    assert t.startswith("Nenhuma novena em andamento hoje.\nA próxima: ") and "festa em" in t


# ---------------------------------------------------------- jaculatórias

def test_busca_sem_acento_e_sem_maiuscula():
    dados = devocoes.carregar_jaculatorias()
    a = {j["id"] for j in devocoes.buscar(dados, "misericordia")}
    b = {j["id"] for j in devocoes.buscar(dados, "MISERICÓRDIA")}
    assert a == b and len(a) >= 3
    assert {j["id"] for j in devocoes.buscar(dados, "vos confio")} == {j["id"] for j in devocoes.buscar(dados, "CONFIO VÓS")}
    assert devocoes.buscar(dados, "zzzzz") == [] and devocoes.buscar(dados, "   ") == []
    assert all(j["tema"] == "eucaristia" for j in devocoes.buscar(dados, "sacramento") if "Sacramento" in j["texto"])
    assert devocoes.buscar(dados, "eucaristia")  # o nome do tema também busca


def test_escolher_evita_recentes_e_lembrar_limita():
    cands = [{"id": f"a-{i}"} for i in range(5)]
    rng = random.Random(1)
    for _ in range(50):
        assert devocoes.escolher(cands, ["a-0", "a-1", "a-2", "a-3"], rng)["id"] == "a-4"
    # todas recentes: só evita a última
    for _ in range(50):
        assert devocoes.escolher(cands, [c["id"] for c in cands], rng)["id"] != "a-4"
    assert devocoes.escolher([{"id": "x"}], ["x"], rng)["id"] == "x"
    r = []
    for i in range(100):
        r = devocoes.lembrar(r, f"j{i}", 72)
    assert len(r) == 20 and r[-1] == "j99"
    assert devocoes.lembrar(["a", "b", "c"], "a", 6) == ["b", "c", "a"]  # total 6: guarda metade (3)
    assert len(devocoes.lembrar([], "a", 1)) == 1


def test_lista_de_busca_limita_e_numera():
    dados = devocoes.carregar_jaculatorias()
    achadas = devocoes.buscar(dados, "de")
    texto, itens = devocoes.montar_lista_jaculatorias(achadas, "de", maximo=5)
    assert len(itens) == 5 and "1 - " in texto and "5 - " in texto and "6 - " not in texto
    assert f"e mais {len(achadas) - 5}" in texto


# ---------------------------------------------------------- comandos no bot

class TgFalso:
    def __init__(self):
        self.chat_id = "-100"
        self.eventos: list[tuple] = []
        self._n = 500

    def _id(self):
        self._n += 1
        return {"message_id": self._n}

    def enviar(self, texto, parse_mode=None, responder_a=None, botoes=None):
        self.eventos.append(("msg", texto, parse_mode, responder_a, botoes))
        return self._id()

    def mensagem(self, texto):
        self.eventos.append(("msg-simples", texto))

    def foto_do_repo(self, caminho, caption, parse_mode=None):
        self.eventos.append(("foto", Path(caminho).name, caption, parse_mode))
        return self._id()

    def responder_callback(self, cid, texto="", alerta=False):
        self.eventos.append(("callback-ok", cid) if not texto else ("callback-aviso", texto, alerta))

    def remover_botoes(self, message_id):
        self.eventos.append(("sem-botoes", message_id))

    def tipos(self):
        return [e[0] for e in self.eventos]


@pytest.fixture(autouse=True)
def _sem_pausa_nem_estado(monkeypatch):
    monkeypatch.setattr(bot, "PAUSA", 0)
    memoria = {"recentes": []}
    monkeypatch.setattr(bot, "ler_recentes", lambda *a: list(memoria["recentes"]))
    monkeypatch.setattr(bot, "gravar_recentes", lambda ids, *a: memoria.__setitem__("recentes", list(ids)))
    bot._LISTAS.clear()
    bot._AVISADOS.clear()
    monkeypatch.delenv("IGNORAR_RESPOSTA", raising=False)
    return memoria


def _upd(texto, uid=8, **extra):
    m = {"chat": {"id": -100}, "text": texto, "from": {"id": uid, "first_name": "X"}, "message_id": 77}
    m.update(extra)
    return {"message": m}


def _botao(dado, uid=8, chat=-100):
    return {"callback_query": {"id": "cb", "data": dado, "from": {"id": uid, "first_name": "X"},
                               "message": {"chat": {"id": chat}, "message_id": 1}}}


def test_novena_varias_em_andamento_mostra_lista_com_botoes():
    tg = TgFalso()
    assert bot.tratar_update(tg, _upd("/novena"), AGORA) is True
    (ev,) = tg.eventos
    assert ev[0] == "msg" and ev[1].startswith("Novenas em andamento:") and ev[2] is None
    botoes = ev[4]
    assert botoes[0][0]["callback_data"].startswith("nv:") and botoes[0][0]["text"].startswith("1 - ")
    assert len(botoes) == len(re.findall(r"^\d+ - ", ev[1], re.M))
    assert bot._LISTAS[("-100", 501)]["tipo"] == "novena"


def test_novena_unica_em_andamento_vai_direto(monkeypatch):
    tg = TgFalso()
    natal = devocoes.carregar_novenas()["novena-de-natal"]
    monkeypatch.setattr(devocoes, "carregar_novenas", lambda *a: {"novena-de-natal": natal})
    bot.responder_novena(tg, AGORA)
    assert tg.tipos()[0] == "foto" and tg.eventos[0][1] == "novena-de-natal.jpg" and tg.eventos[0][3] == "HTML"
    assert tg.eventos[0][2].startswith("<b>NOVENA DE NATAL</b>\nDia 5 de 9  ●●●●●○○○○")
    resto = tg.eventos[1:]
    assert resto and all(e[0] == "msg" and e[2] == "HTML" and e[3] == 501 for e in resto)  # resposta ao cartão
    assert "ORAÇÃO INICIAL" in resto[0][1] and "Amanhã: 6º dia" in resto[-1][1]


def test_novena_sem_nenhuma_mostra_a_proxima():
    tg = TgFalso()
    bot.responder_novena(tg, datetime(2027, 1, 5, 9, 0, tzinfo=bot.TZ_BRASILIA))
    (ev,) = tg.eventos
    assert ev[1].startswith("Nenhuma novena em andamento hoje.\nA próxima: ")


def test_novena_so_comecando_amanha_vira_lista(monkeypatch):
    tg = TgFalso()
    mae = devocoes.carregar_novenas()["santa-maria-mae-de-deus"]
    monkeypatch.setattr(devocoes, "carregar_novenas", lambda *a: {mae["id"]: mae})
    bot.responder_novena(tg, datetime(2026, 12, 22, 9, 0, tzinfo=bot.TZ_BRASILIA))
    (ev,) = tg.eventos
    assert ev[1].startswith("Nenhuma novena em andamento. Começa amanhã:") and "(começa amanhã, 1º dia)" in ev[1]


def test_botao_da_novena_envia_o_dia_de_hoje(monkeypatch):
    tg = TgFalso()
    assert bot.tratar_update(tg, _botao("nv:novena-de-natal"), AGORA) is True
    assert tg.tipos()[:3] == ["callback-ok", "sem-botoes", "foto"] and "Dia 5 de 9" in tg.eventos[2][2]
    assert tg.eventos[1] == ("sem-botoes", 1)  # a mensagem da lista perde os botões
    tg2 = TgFalso()  # novena fora de época
    bot.tratar_update(tg2, _botao("nv:nossa-senhora-de-fatima"), AGORA)
    assert tg2.eventos[-1][1] == "A novena de Nossa Senhora de Fátima não está em andamento hoje."


def test_botao_de_outro_chat_ou_ignorado_nao_responde():
    tg = TgFalso()
    assert bot.tratar_update(tg, _botao("nv:novena-de-natal", chat=-999), AGORA) is False
    assert bot.tratar_update(tg, _botao("nv:novena-de-natal", uid=123456789), AGORA,
                             ignorados=bot.parse_ignorados("123456789")) is False
    assert "foto" not in tg.tipos()
    assert bot.tratar_update(tg, _botao("xx:1"), AGORA) is False


def test_resposta_com_numero_a_lista():
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/novena"), AGORA)
    ids = bot._LISTAS[("-100", 501)]["ids"]
    tg.eventos.clear()
    resp = lambda txt, mid=501, bot_=True: _upd(txt, reply_to_message={
        "message_id": mid, "from": {"is_bot": bot_}, "text": "Novenas em andamento:\n\n1 - X"})
    assert bot.tratar_update(tg, resp("2"), AGORA) is True
    assert tg.eventos[0] == ("sem-botoes", 501)  # responder com o número também limpa os botões
    assert tg.eventos[1][0] == "foto" and ids[1].replace("-", "") in tg.eventos[1][1].replace("-", "")
    tg.eventos.clear()
    assert bot.tratar_update(tg, resp("9"), AGORA) is True  # fora da faixa
    assert tg.eventos[0][1] == f"Escolha um número de 1 a {len(ids)}." and tg.eventos[0][3] == 77
    tg.eventos.clear()
    assert bot.tratar_update(tg, resp("2", bot_=False), AGORA) is False  # resposta a gente, não ao bot
    assert bot.tratar_update(tg, _upd("2"), AGORA) is False  # número solto, sem resposta
    assert tg.eventos == []


def test_resposta_a_lista_antiga_avisa_que_expirou():
    tg = TgFalso()
    upd = _upd("1", reply_to_message={"message_id": 9, "from": {"is_bot": True}, "text": "Novenas em andamento:\n\n1 - X"})
    assert bot.tratar_update(tg, upd, AGORA) is True
    assert tg.eventos[0][1].startswith("Essa lista expirou")
    tg2 = TgFalso()  # resposta numérica a outra mensagem do bot (ex.: um santo) não é problema nosso
    upd2 = _upd("1", reply_to_message={"message_id": 9, "from": {"is_bot": True}, "text": "Santo do dia"})
    assert bot.tratar_update(tg2, upd2, AGORA) is False and tg2.eventos == []


def test_jaculatoria_sorteia_com_imagem_do_tema_e_lembra(_sem_pausa_nem_estado):
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/jaculatoria"), AGORA)
    (ev,) = tg.eventos
    assert ev[0] == "foto" and re.fullmatch(r"[a-z-]+-[12]\.jpg", ev[1]) and ev[2].startswith("🙏 ")
    assert len(_sem_pausa_nem_estado["recentes"]) == 1


def test_jaculatoria_nao_repete_ate_esgotar(_sem_pausa_nem_estado):
    tg = TgFalso()
    for _ in range(20):
        bot.tratar_update(tg, _upd("/jaculatoria"), AGORA)
    legendas = [e[2] for e in tg.eventos]
    assert len(set(legendas)) == 20  # 20 sorteios seguidos, nenhum repetido (guarda as 20 últimas)


def test_jaculatoria_busca_zero_um_e_varias():
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/jaculatoria@CatesantoBot zzzzz"), AGORA)
    assert tg.eventos[-1][1].startswith("Não achei jaculatória com “zzzzz”")
    bot.tratar_update(tg, _upd("/jaculatoria  AUGUSTA   trindade"), AGORA)
    assert tg.eventos[-1][0] == "foto" and "Augusta Trindade" in tg.eventos[-1][2]
    tg.eventos.clear()
    bot.tratar_update(tg, _upd("/jaculatoria confio"), AGORA)
    ev = tg.eventos[0]
    assert ev[0] == "msg" and ev[1].startswith("Achei ") and "confio" in ev[1]
    assert all(b["callback_data"].startswith("jq:") for linha in ev[4] for b in linha)
    # responder com número escolhe da lista
    tg.eventos.clear()
    (chave,) = [k for k, v in bot._LISTAS.items() if v["tipo"] == "jaculatoria"]
    bot.tratar_update(tg, _upd("1", reply_to_message={"message_id": chave[1], "from": {"is_bot": True}, "text": "Achei"}), AGORA)
    assert tg.eventos[0][0] == "sem-botoes" and tg.eventos[1][0] == "foto" and tg.eventos[1][2].startswith("🙏 ")


def test_jaculatorias_botoes_de_tema_e_sorteio_no_tema():
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/jaculatorias"), AGORA)
    ev = tg.eventos[0]
    assert ev[1] == "Escolha um tema:"
    dados = [b["callback_data"] for linha in ev[4] for b in linha]
    assert len(dados) == 10 and all(len(d.encode()) <= 64 for d in dados)
    assert max(len(linha) for linha in ev[4]) == 2
    tg.eventos.clear()
    for _ in range(5):
        assert bot.tratar_update(tg, _botao("jt:anjo-da-guarda"), AGORA) is True
    fotos = [e for e in tg.eventos if e[0] == "foto"]
    assert len(fotos) == 5 and all(f[1].startswith("anjo-da-guarda-") and "Anjo da Guarda" in f[2] for f in fotos)
    assert bot.tratar_update(tg, _botao("jt:inexistente"), AGORA) is False


def test_imagem_que_falha_cai_para_texto(monkeypatch):
    tg = TgFalso()

    def quebra(*a, **k):
        raise RuntimeError("timeout")
    monkeypatch.setattr(tg, "foto_do_repo", quebra)
    bot.responder_jaculatoria(tg, "")
    assert tg.eventos[0][0] == "msg-simples" and tg.eventos[0][1].startswith("🙏 ")
    tg2 = TgFalso()
    monkeypatch.setattr(tg2, "foto_do_repo", quebra)
    bot.tratar_update(tg2, _botao("nv:novena-de-natal"), AGORA)
    cartao = [e for e in tg2.eventos if e[0] == "msg" and e[2] == "HTML"]
    assert cartao[0][1].startswith("<b>NOVENA DE NATAL</b>") and len(cartao) >= 2  # cartão em texto + oração


def test_parse_args():
    assert bot.parse_args("/jaculatoria@Bot  Confio   em  vós") == "Confio em vós"
    assert bot.parse_args("/jaculatoria") == "" and bot.parse_args(None) == ""
    assert bot.parse_comando("/novena@CatesantoBot") == "/novena"
    assert bot.parse_comando("/jaculatorias") == "/jaculatorias"


def test_resposta_com_digito_nao_ascii_nao_quebra():
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/novena"), AGORA)
    upd = _upd("\u00b2", reply_to_message={"message_id": 501, "from": {"is_bot": True}, "text": "Novenas em andamento:"})
    assert bot.tratar_update(tg, upd, AGORA) is False


def test_busca_longa_e_encurtada_na_resposta():
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/jaculatoria " + "z" * 4000), AGORA)
    assert len(tg.eventos[-1][1]) < 200


def test_botao_de_outro_chat_tira_o_carregando():
    tg = TgFalso()
    assert bot.tratar_update(tg, _botao("nv:novena-de-natal", chat=-999), AGORA) is False
    assert tg.tipos() == ["callback-ok"]  # outro chat: nem mexe nos botões


def test_parse_dias():
    assert bot.parse_dias("") == 10 and bot.parse_dias("abc") == 10 and bot.parse_dias("²") == 10
    assert bot.parse_dias("30") == 30 and bot.parse_dias("0") == 1 and bot.parse_dias("999") == 60


def test_novenas_panorama_hoje():
    tg = TgFalso()
    assert bot.tratar_update(tg, _upd("/novenas"), AGORA) is True
    (ev,) = tg.eventos
    assert ev[0] == "msg" and ev[2] is None
    assert "Novena de Natal: 5º dia (festa 25/12)" in ev[1] and "Sagrada Família: 3º dia (festa 27/12)" in ev[1]
    assert "Começam nos próximos 10 dias:" in ev[1]
    assert "Santa Maria, Mãe de Deus: começa 23/12, em 3 dias (festa 01/01)" in ev[1]
    assert [b[0]["callback_data"] for b in ev[4]] == [
        "nv:menino-jesus-de-praga", "nv:novena-de-natal", "nv:sagrada-familia"]


def test_novenas_alcance_e_vazio():
    novenas = devocoes.carregar_novenas()
    hoje = date(2026, 12, 20)
    assert [n["id"] for n, *_ in devocoes.comecam_nos_proximos(novenas, hoje, 2)] == []
    assert [n["id"] for n, *_ in devocoes.comecam_nos_proximos(novenas, hoje, 3)] == ["santa-maria-mae-de-deus"]
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/novenas 30"), AGORA)
    assert "próximos 30 dias" in tg.eventos[0][1] and "Menino Jesus de Praga: começa 16/01" in tg.eventos[0][1]
    tg2 = TgFalso()
    bot.responder_novenas(tg2, datetime(2027, 1, 5, 9, 0, tzinfo=bot.TZ_BRASILIA), 3)
    ev = tg2.eventos[0]
    assert "Nenhuma novena em andamento hoje." in ev[1] and "Nenhuma novena começa nos próximos 3 dias." in ev[1]
    assert "A próxima:" in ev[1] and ev[4] is None


def test_novenas_atravessa_o_ano():
    novenas = devocoes.carregar_novenas()
    assert devocoes.comecam_nos_proximos(novenas, date(2026, 12, 28), 10) == []  # nada de 29/12 a 07/01
    achadas = devocoes.comecam_nos_proximos(novenas, date(2026, 12, 28), 25)
    assert [(n["id"], i) for n, i, _ in achadas] == [
        ("sao-sebastiao", date(2027, 1, 11)), ("santa-ines", date(2027, 1, 12)),
        ("sao-francisco-de-sales", date(2027, 1, 15)), ("menino-jesus-de-praga", date(2027, 1, 16)),
        ("dom-bosco", date(2027, 1, 22))]


def test_botao_de_tema_tambem_remove_os_botoes():
    tg = TgFalso()
    bot.tratar_update(tg, _botao("jt:maria"), AGORA)
    assert tg.tipos()[:3] == ["callback-ok", "sem-botoes", "foto"]


def test_remover_botoes_chama_a_api_e_ignora_erro(monkeypatch):
    tg = bot.Telegram("1:X", "-100")
    chamadas = []

    class R:
        pass
    monkeypatch.setattr(tg.client, "post", lambda url, data=None, **k: chamadas.append((url.rsplit("/", 1)[1], data)) or R())
    tg.remover_botoes(42)
    assert chamadas == [("editMessageReplyMarkup", {"chat_id": "-100", "message_id": 42, "reply_markup": '{"inline_keyboard": []}'})]
    tg.remover_botoes(None)
    assert len(chamadas) == 1

    def falha(*a, **k):
        raise RuntimeError("rede")
    monkeypatch.setattr(tg.client, "post", falha)
    tg.remover_botoes(42)  # não propaga


AVISO = "Aviso de teste para ignorados"


def test_ignorado_recebe_o_texto_fixo_uma_vez_por_hora(monkeypatch):
    monkeypatch.setenv("IGNORAR_RESPOSTA", AVISO)
    relogio = [1000.0]
    monkeypatch.setattr(bot.time, "monotonic", lambda: relogio[0])
    ign = bot.parse_ignorados("123456789")
    tg = TgFalso()
    for cmd in ("/santo", "/novena", "/jaculatoria"):
        assert bot.tratar_update(tg, _upd(cmd, uid=123456789), AGORA, ignorados=ign) is False
    assert tg.eventos == [("msg", AVISO, None, 77, None)]  # uma resposta, em reply ao comando
    relogio[0] += 3599
    bot.tratar_update(tg, _upd("/santo", uid=123456789), AGORA, ignorados=ign)
    assert len(tg.eventos) == 1
    relogio[0] += 2
    bot.tratar_update(tg, _upd("/santo", uid=123456789), AGORA, ignorados=ign)
    assert len(tg.eventos) == 2  # passou uma hora: avisa de novo
    assert not any(e[0] == "foto" for e in tg.eventos)  # nunca manda conteúdo


def test_ignorado_sem_texto_configurado_continua_calado():
    ign = bot.parse_ignorados("123456789")
    tg = TgFalso()
    assert bot.tratar_update(tg, _upd("/santo", uid=123456789), AGORA, ignorados=ign) is False
    assert tg.eventos == []


def test_aviso_so_para_comandos_e_so_para_ignorados(monkeypatch):
    monkeypatch.setenv("IGNORAR_RESPOSTA", AVISO)
    ign = bot.parse_ignorados("123456789,@fulano")
    tg = TgFalso()
    resp = {"message_id": 5, "from": {"is_bot": True}, "text": "Novenas em andamento:"}
    assert bot.tratar_update(tg, _upd("2", uid=123456789, reply_to_message=resp), AGORA, ignorados=ign) is False
    assert bot.tratar_update(tg, _upd("oi", uid=123456789), AGORA, ignorados=ign) is False
    assert tg.eventos == []  # número solto ou conversa: nada
    assert bot.tratar_update(tg, _upd("/jaculatoria", uid=8), AGORA, ignorados=ign) is True  # outra pessoa: normal
    assert all(e[1] != AVISO for e in tg.eventos)
    tg2 = TgFalso()  # ignorado por @username
    bot.tratar_update(tg2, _upd("/santo", uid=999, **{"from": {"id": 999, "username": "Fulano"}}), AGORA, ignorados=ign)
    assert tg2.eventos and tg2.eventos[0][1] == AVISO


def test_ignorado_no_botao_ve_janelinha_e_nada_mais(monkeypatch):
    monkeypatch.setenv("IGNORAR_RESPOSTA", AVISO)
    tg = TgFalso()
    ign = bot.parse_ignorados("123456789")
    assert bot.tratar_update(tg, _botao("nv:novena-de-natal", uid=123456789), AGORA, ignorados=ign) is False
    assert tg.eventos == [("callback-aviso", AVISO, True)]  # sem foto, sem remover botões
    tg2 = TgFalso()  # chat errado: nada de aviso
    bot.tratar_update(tg2, _botao("nv:novena-de-natal", uid=123456789, chat=-999), AGORA, ignorados=ign)
    assert tg2.eventos == [("callback-ok", "cb")]


def test_falha_ao_avisar_nao_derruba(monkeypatch):
    monkeypatch.setenv("IGNORAR_RESPOSTA", AVISO)
    tg = TgFalso()

    def quebra(*a, **k):
        raise RuntimeError("rede")
    monkeypatch.setattr(tg, "enviar", quebra)
    assert bot.avisar_ignorado(tg, _upd("/santo", uid=5)["message"]) is False


def test_mensagem_fixa_vem_do_arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "MENSAGENS_DIR", tmp_path)
    tg = TgFalso()
    assert bot.tratar_update(tg, _upd("/capela"), AGORA) is False  # sem arquivo: comando não existe
    (tmp_path / "capela.txt").write_text("linha 1\n\nhttps://exemplo.test/x\n", encoding="utf-8")
    assert bot.tratar_update(tg, _upd("/CAPELA@CatesantoBot"), AGORA) is True
    assert tg.eventos == [("msg-simples", "linha 1\n\nhttps://exemplo.test/x")]
    assert bot.tratar_update(tg, _upd("/capela", chat={"id": -999}), AGORA) is False  # outro chat
    ign = bot.parse_ignorados("123456789")
    assert bot.tratar_update(tg, _upd("/capela", uid=123456789), AGORA, ignorados=ign) is False
    assert len(tg.eventos) == 1


def test_mensagem_fixa_nomes_invalidos_vazios_e_builtins(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "MENSAGENS_DIR", tmp_path / "m")
    (tmp_path / "m").mkdir()
    (tmp_path / "fora.txt").write_text("segredo", encoding="utf-8")
    (tmp_path / "m" / "vazio.txt").write_text("  \n", encoding="utf-8")
    (tmp_path / "m" / "novena.txt").write_text("nao substitui", encoding="utf-8")
    assert bot.parse_comando("/../fora") is None
    assert bot.parse_comando("/vazio") is None
    assert bot.parse_comando("/") is None
    tg = TgFalso()
    bot.tratar_update(tg, _upd("/novena"), AGORA)
    assert all("nao substitui" not in str(e) for e in tg.eventos)


def test_novena_e_novenas_respondem_em_todos_os_dias_de_varios_anos():
    """Regressão: em 25/12 o /novenas quebrava ao procurar a próxima novena."""
    from datetime import timedelta
    novenas = devocoes.carregar_novenas()
    dia = date(2026, 1, 1)
    while dia < date(2030, 1, 1):
        for nov in novenas.values():
            inicio, festa = devocoes.proximo_inicio(nov["festa"], dia)
            assert inicio > dia, (nov["id"], dia)
        agora = datetime(dia.year, dia.month, dia.day, 9, 0, tzinfo=bot.TZ_BRASILIA)
        for cmd in ("/novenas", "/novenas 1", "/novena"):
            tg = TgFalso()
            assert bot.tratar_update(tg, _upd(cmd), agora) is True and tg.eventos, (cmd, dia)
        dia += timedelta(days=1)


def test_numero_do_dia_nao_se_repete_no_titulo():
    assert devocoes.titulo_do_dia(1, "1º dia — Cristão onde trabalhava") == "1º dia — Cristão onde trabalhava"
    assert devocoes.titulo_do_dia(2, "Segundo dia: A fé") == "2º dia — A fé"
    assert devocoes.titulo_do_dia(3, "Dia 3 - A esperança") == "3º dia — A esperança"
    for nov in devocoes.carregar_novenas().values():
        for n, d in enumerate(nov["dias"], 1):
            t = devocoes.titulo_do_dia(n, d["titulo"])
            assert len(re.findall(r"\d+º dia", t)) == 1, (nov["id"], t)
