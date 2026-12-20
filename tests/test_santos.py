"""Testes dos dados curados e das funções puras de bot.py.

Rodam com `python -m pytest -q` ou `python tests/test_santos.py`.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402

SANTOS = ROOT / "santos"
NOME_ARQ = re.compile(r"^(0[1-9]|[12]\d|3[01])\.json$")
MESES = re.compile(r"^(0[1-9]|1[0-2])$")
LIMITE_FOTO = 200 * 1024  # mantém o repositório pequeno (o Telegram reduz as fotos de qualquer forma)
LADO_MAX_FOTO = 800



def _dim_jpeg(caminho: Path) -> tuple[int, int]:
    import struct
    d = caminho.read_bytes()
    i = 2
    while i < len(d):
        m, n = d[i + 1], struct.unpack(">H", d[i + 2:i + 4])[0]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            alt, larg = struct.unpack(">HH", d[i + 5:i + 9])
            return larg, alt
        i += 2 + n
    raise AssertionError("sem SOF")


def _arquivos():
    return sorted(SANTOS.glob("*/*.json")) if SANTOS.is_dir() else []


# ---------------------------------------------------------- dados reais

def test_dados_reais_validos():
    for arq in _arquivos():
        assert MESES.match(arq.parent.name), f"pasta de mês inválida: {arq.parent.name}"
        assert NOME_ARQ.match(arq.name), f"nome inválido: {arq.name}"
        datetime.strptime(f"2024-{arq.parent.name}-{arq.stem}", "%Y-%m-%d")  # dia existente
        dados = json.loads(arq.read_text(encoding="utf-8"))
        assert set(dados) == {"santos"}, arq.name
        assert isinstance(dados["santos"], list) and dados["santos"], arq.name
        for s in dados["santos"]:
            assert set(s) <= {"nome", "imagem", "texto", "padroeiro"}, (arq.name, s)
            assert {"nome", "imagem", "texto"} <= set(s), (arq.name, s)
            for campo in ("nome", "imagem", "texto"):
                assert isinstance(s[campo], str) and s[campo].strip(), (arq.name, campo)
            if "padroeiro" in s:
                assert isinstance(s["padroeiro"], str) and s["padroeiro"].strip()
            img = arq.parent / s["imagem"]  # relativa à pasta do mês
            assert img.is_file(), f"{arq.parent.name}/{arq.name}: imagem ausente {s['imagem']}"
            assert img.stat().st_size <= LIMITE_FOTO, (
                f"{img.name} tem {img.stat().st_size // 1024} KB (limite {LIMITE_FOTO // 1024} KB): "
                "reduza para 800 px, qualidade 80")
            assert max(_dim_jpeg(img)) <= LADO_MAX_FOTO, f"{img.name}: lado maior que {LADO_MAX_FOTO} px"
            cap = bot.montar_caption(s)
            caption, extra = bot.planejar_envio(cap)
            assert len(caption) <= bot.CAPTION_LIMIT
            assert len(cap) <= bot.CAPTION_LIMIT or extra == cap


# ---------------------------------------------------------- unidades

def test_montar_caption_sem_padroeiro():
    assert bot.montar_caption({"texto": " Olá\nmundo "}) == "Olá\nmundo"


def test_montar_caption_com_padroeiro():
    s = {"texto": "Texto.", "padroeiro": "dos teste"}
    assert bot.montar_caption(s) == "Texto.\n\n🙏 Padroeiro de: dos teste"


def test_planejar_envio_curto_e_longo():
    assert bot.planejar_envio("curto") == ("curto", None)
    longo = "Primeira linha\n" + "x" * 1100
    caption, extra = bot.planejar_envio(longo)
    assert caption == "Primeira linha" and extra == longo


def test_abertura():
    agora = datetime(2026, 12, 18, 7, 0)
    assert bot.abertura("12-18", agora) == "Bom dia, Catebunker.\nHoje, 18/12/2026, celebramos:"


def test_dividir_texto():
    partes = bot.dividir_texto("a\n" * 3000, 100)
    assert all(len(p) <= 100 for p in partes) and len(partes) > 1


def test_arquivo_do_dia_e_carregar(tmp_path):
    (tmp_path / "12").mkdir()
    (tmp_path / "12" / "18.json").write_text(
        json.dumps({"santos": [{"nome": "X", "imagem": "img/x.jpg", "texto": "t"}]}),
        encoding="utf-8",
    )
    achado = bot.arquivo_do_dia("12-18", tmp_path)
    assert achado == tmp_path / "12" / "18.json"
    assert bot.carregar_dia(achado)[0]["nome"] == "X"
    assert bot.arquivo_do_dia("01-01", tmp_path) is None


def test_sem_mensagem_antiga():
    for arq in (ROOT / "bot.py", ROOT / "santo.py"):
        assert "vagabundo" not in arq.read_text(encoding="utf-8").lower()


if __name__ == "__main__":
    import tempfile
    test_dados_reais_validos()
    test_montar_caption_sem_padroeiro()
    test_montar_caption_com_padroeiro()
    test_planejar_envio_curto_e_longo()
    test_abertura()
    test_dividir_texto()
    with tempfile.TemporaryDirectory() as d:
        test_arquivo_do_dia_e_carregar(Path(d))
    test_sem_mensagem_antiga()
    print("ok")


# ---------------------------------------------------------- comando /santo

def test_parse_comando():
    assert bot.parse_comando("/santo") == "/santo"
    assert bot.parse_comando("/santo@CatesantoBot") == "/santo"
    assert bot.parse_comando("/HOJE algo") == "/hoje"
    assert bot.parse_comando("/start") is None
    assert bot.parse_comando("santo") is None
    assert bot.parse_comando(None) is None


def test_proximo_indice_rodizio_e_reset_no_dia_seguinte():
    est = {}
    assert [bot.proximo_indice(est, "2026-12-18", 3) for _ in range(5)] == [0, 1, 2, 0, 1]
    assert bot.proximo_indice(est, "2026-12-19", 3) == 0  # dia novo recomeça
    assert list(est) == ["2026-12-19"]  # só guarda o dia atual


class _TgFalso:
    chat_id = "-100"

    def __init__(self):
        self.enviados = []


def test_responder_santo_rodizio_com_arquivo(tmp_path, monkeypatch):
    (tmp_path / "12" / "img").mkdir(parents=True)
    for n in ("a", "b"):
        (tmp_path / "12" / "img" / f"{n}.jpg").write_bytes(b"x")
    (tmp_path / "12" / "18.json").write_text(json.dumps({"santos": [
        {"nome": "A", "imagem": "img/a.jpg", "texto": "texto A", "padroeiro": "x"},
        {"nome": "B", "imagem": "img/b.jpg", "texto": "texto B"},
    ]}), encoding="utf-8")
    tg = _TgFalso()
    monkeypatch.setattr(bot, "enviar_santo",
                        lambda tg_, img, url, texto: tg.enviados.append((img.name, texto)))
    agora = datetime(2026, 12, 18, 10, 0)
    est = tmp_path / "estado.json"
    for _ in range(3):
        bot.responder_santo(tg, agora, tmp_path, est)
    assert [e[0] for e in tg.enviados] == ["a.jpg", "b.jpg", "a.jpg"]
    assert tg.enviados[0][1] == "texto A\n\n🙏 Padroeiro de: x"
    assert tg.enviados[1][1] == "texto B"


def test_tratar_update_so_responde_no_grupo(monkeypatch):
    tg = _TgFalso()
    chamadas = []
    monkeypatch.setattr(bot, "responder_santo", lambda tg_, agora: chamadas.append(1))
    msg = lambda chat, txt: {"message": {"chat": {"id": chat}, "text": txt}}
    assert bot.tratar_update(tg, msg(-100, "/santo")) is True
    assert bot.tratar_update(tg, msg(-100, "/hoje@Bot")) is True
    assert bot.tratar_update(tg, msg(-999, "/santo")) is False  # outro chat
    assert bot.tratar_update(tg, msg(-100, "oi")) is False
    assert bot.tratar_update(tg, {"edited_message": {}}) is False
    assert len(chamadas) == 2


def test_formatter_esconde_token():
    import logging
    fmt = bot._FormatoSemToken("%(message)s")
    rec = logging.LogRecord("x", logging.WARNING, __file__, 1,
                            "erro em https://api.telegram.org/bot123456:ABC-def_GHI/getUpdates?x=1", None, None)
    saida = fmt.format(rec)
    assert "ABC-def_GHI" not in saida and "bot<TOKEN>/getUpdates" in saida


# ---------------------------------------------------------- usuários ignorados

def test_parse_ignorados():
    assert bot.parse_ignorados("123456789, @Fulano ,,@") == ({123456789}, {"fulano"})
    assert bot.parse_ignorados(None) == (set(), set())
    assert bot.parse_ignorados("") == (set(), set())


def test_remetente_ignorado_por_id_ou_username():
    ign = bot.parse_ignorados("123456789,@fulano")
    assert bot.remetente_ignorado({"from": {"id": 123456789}}, ign)
    assert bot.remetente_ignorado({"from": {"id": 1, "username": "Fulano"}}, ign)
    assert not bot.remetente_ignorado({"from": {"id": 2, "username": "outro"}}, ign)
    assert not bot.remetente_ignorado({"from": {"id": 3}}, ign)  # sem username não casa com nada
    assert not bot.remetente_ignorado({}, ign)


def test_tratar_update_ignora_usuario_listado(monkeypatch):
    tg = _TgFalso()
    chamadas = []
    monkeypatch.setattr(bot, "responder_santo", lambda tg_, agora: chamadas.append(1))
    ign = bot.parse_ignorados("123456789")
    msg = lambda uid: {"message": {"chat": {"id": -100}, "text": "/santo",
                                   "from": {"id": uid, "first_name": "X"}}}
    assert bot.tratar_update(tg, msg(123456789), ignorados=ign) is False
    assert bot.tratar_update(tg, msg(42), ignorados=ign) is True
    assert len(chamadas) == 1  # o ignorado não chamou responder_santo (não avança o rodízio)


# ---------------------------------------------------------- /allsaints (só admins)

class _TgAdmin:
    chat_id = "-100"

    def __init__(self, admins=()):
        self.admins = set(admins)
        self.respostas = []

    def eh_admin(self, uid):
        return uid in self.admins

    def mensagem(self, texto):
        self.respostas.append(texto)


def _msg(uid, txt="/allsaints", **extra):
    m = {"chat": {"id": -100}, "text": txt, "from": {"id": uid, "first_name": "X"}}
    m.update(extra)
    return {"message": m}


def test_allsaints_so_admin(monkeypatch):
    tg = _TgAdmin(admins={7})
    chamadas = []
    monkeypatch.setattr(bot, "enviar_todos", lambda tg_, agora: chamadas.append(1) or 0)
    assert bot.tratar_update(tg, _msg(7)) is True          # admin
    assert bot.tratar_update(tg, _msg(8)) is False         # não admin
    assert len(chamadas) == 1
    assert tg.respostas == ["Só administradores do grupo podem usar esse comando."]
    # admin anônimo: chega como o próprio grupo
    anon = _msg(1087968824, sender_chat={"id": -100})
    assert bot.tratar_update(tg, anon) is True
    # sender_chat de OUTRO canal não vale
    assert bot.tratar_update(tg, _msg(9, sender_chat={"id": -555})) is False
    assert len(chamadas) == 2


def test_allsaints_nao_mexe_no_rodizio_e_ignorado_continua_ignorado(monkeypatch):
    tg = _TgAdmin(admins={123456789})
    chamadas = []
    monkeypatch.setattr(bot, "enviar_todos", lambda tg_, agora: chamadas.append(1) or 0)
    monkeypatch.setattr(bot, "responder_santo", lambda *a, **k: chamadas.append("rodizio"))
    ign = bot.parse_ignorados("123456789")
    assert bot.tratar_update(tg, _msg(123456789), ignorados=ign) is False  # lista de ignorados vence
    assert bot.tratar_update(tg, _msg(123456789), ignorados=(set(), set())) is True
    assert chamadas == [1]  # só o envio do dia; /santo (rodízio) não foi chamado


def test_santo_continua_aberto_a_todos(monkeypatch):
    tg = _TgAdmin(admins=set())
    chamadas = []
    monkeypatch.setattr(bot, "responder_santo", lambda tg_, agora: chamadas.append(1))
    assert bot.tratar_update(tg, _msg(8, "/santo")) is True
    assert len(chamadas) == 1


# ---------------------------------------------------------- envio diário 07:00

def test_parse_horario():
    from datetime import time
    assert bot.parse_horario(None) == time(7, 0)
    assert bot.parse_horario("08:30") == time(8, 30)
    assert bot.parse_horario("OFF") is None
    assert bot.parse_horario("lixo") == time(7, 0)


def test_deve_enviar_agora():
    from datetime import time
    h = time(7, 0)
    d = lambda hh, mm=0: datetime(2026, 12, 19, hh, mm)
    assert not bot.deve_enviar_agora(d(6, 59), h, None)        # cedo
    assert bot.deve_enviar_agora(d(7, 0), h, None)             # na hora
    assert bot.deve_enviar_agora(d(9, 30), h, "2026-12-18")    # atrasado, ontem foi o último
    assert not bot.deve_enviar_agora(d(9, 30), h, "2026-12-19")  # já enviado hoje
    assert not bot.deve_enviar_agora(d(12, 0), h, None)        # fora da janela
    assert not bot.deve_enviar_agora(d(8), None, None)         # desligado


def test_primeira_execucao_nao_dispara_post_surpresa(tmp_path):
    from datetime import time
    p = tmp_path / "envio.json"
    bot.preparar_envio_diario(datetime(2026, 12, 19, 9, 0), time(7, 0), p)   # depois da hora
    assert bot.ler_envio(p) == {"ultimo": "2026-12-19"}
    p2 = tmp_path / "envio2.json"
    bot.preparar_envio_diario(datetime(2026, 12, 19, 5, 0), time(7, 0), p2)  # antes da hora: nada
    assert not p2.exists()


def test_checar_envio_diario_uma_vez_e_retenta_em_falha(tmp_path, monkeypatch):
    from datetime import time, timedelta
    p = tmp_path / "envio.json"
    tg = _TgAdmin()
    resultados = iter([1, 0])  # primeira tentativa falha, segunda dá certo
    chamadas = []
    monkeypatch.setattr(bot, "enviar_todos", lambda tg_, agora: chamadas.append(agora) or next(resultados))
    t0, tentativa = datetime(2026, 12, 19, 7, 0), {}
    assert bot.checar_envio_diario(tg, t0, time(7, 0), tentativa, p) is False        # falhou
    assert bot.checar_envio_diario(tg, t0 + timedelta(minutes=5), time(7, 0), tentativa, p) is False  # espera
    assert len(chamadas) == 1
    assert bot.checar_envio_diario(tg, t0 + timedelta(minutes=11), time(7, 0), tentativa, p) is True  # deu certo
    assert bot.ler_envio(p) == {"ultimo": "2026-12-19"}
    assert bot.checar_envio_diario(tg, t0 + timedelta(minutes=12), time(7, 0), tentativa, p) is False  # não repete
    assert len(chamadas) == 2


# ---------------------------------------------------------- Angelus / Regina Caeli

def test_pascoa_datas_conhecidas():
    import oracoes
    from datetime import date
    esperado = {2024: date(2024, 3, 31), 2025: date(2025, 4, 20), 2026: date(2026, 4, 5),
                2027: date(2027, 3, 28), 2028: date(2028, 4, 16), 2038: date(2038, 4, 25)}
    for ano, d in esperado.items():
        assert oracoes.pascoa(ano) == d, ano


def test_regina_caeli_so_de_pascoa_a_pentecostes():
    import oracoes
    from datetime import date
    # 2027: Páscoa 28/03, Pentecostes 16/05
    assert not oracoes.tempo_pascal(date(2027, 3, 27))   # sábado santo
    assert oracoes.tempo_pascal(date(2027, 3, 28))       # Páscoa
    assert oracoes.tempo_pascal(date(2027, 5, 16))       # Pentecostes (inclusive)
    assert not oracoes.tempo_pascal(date(2027, 5, 17))
    assert not oracoes.tempo_pascal(date(2026, 12, 20))


def test_oracao_titulo_hora_e_tamanho():
    import oracoes
    from datetime import date, time
    nome, texto = oracoes.montar_oracao(date(2026, 12, 20), time(12, 0))
    assert nome == "Angelus"
    assert texto.startswith("Saudação do Anjo à Virgem Maria\nAngelus — 12:00\n")
    assert "℣. O Anjo do Senhor anunciou a Maria." in texto and "℟. E ela concebeu" in texto
    assert texto.endswith("Glória ao Pai (3 vezes)")
    assert "06:00" in oracoes.montar_oracao(date(2026, 12, 20), time(6, 0))[1]
    nome, texto = oracoes.montar_oracao(date(2027, 4, 1), time(18, 0))
    assert nome == "Regina Caeli" and texto.startswith("Rainha do Céu\nRegina Caeli — 18:00\n")
    for d in (date(2026, 12, 20), date(2027, 4, 1)):
        assert len(oracoes.montar_oracao(d, time(12, 0))[1]) <= bot.CAPTION_LIMIT


def test_imagem_do_angelus_existe_e_e_leve():
    assert bot.ANGELUS_IMG.is_file()
    assert bot.ANGELUS_IMG.stat().st_size <= LIMITE_FOTO
    assert max(_dim_jpeg(bot.ANGELUS_IMG)) <= LADO_MAX_FOTO


def test_parse_horarios():
    from datetime import time
    assert bot.parse_horarios(None) == [time(6), time(12), time(18)]
    assert bot.parse_horarios("18:00, 07:30,18:00") == [time(7, 30), time(18)]
    assert bot.parse_horarios("off") == []
    assert bot.parse_horarios("lixo,12:00") == [time(12)]


def test_angelus_devido_janela_de_30_min():
    from datetime import time
    h = time(12)
    d = lambda hh, mm=0: datetime(2026, 12, 20, hh, mm, tzinfo=bot.TZ_BRASILIA)
    assert not bot.angelus_devido(d(11, 59), h, {})
    assert bot.angelus_devido(d(12, 0), h, {})
    assert bot.angelus_devido(d(12, 29), h, {})
    assert not bot.angelus_devido(d(12, 30), h, {})                    # passou da tolerância
    assert not bot.angelus_devido(d(12, 5), h, {"12:00": "2026-12-20"})  # já enviado hoje
    assert bot.angelus_devido(d(12, 5), h, {"12:00": "2026-12-19"})    # ontem não conta


def test_angelus_uma_vez_cada_horario_retenta_e_nao_apaga_o_envio_diario(tmp_path):
    from datetime import time, timedelta
    p = tmp_path / "envio.json"
    bot.gravar_envio({"ultimo": "2026-12-20"}, p)
    fotos, falhar = [], [2]  # foto e texto de reserva falham na 1ª tentativa

    class Tg:
        def foto_do_repo(self, caminho, caption):
            if falhar[0]:
                falhar[0] -= 1
                raise RuntimeError("rede")
            fotos.append(caption)

        def mensagem(self, texto):
            if falhar[0]:
                falhar[0] -= 1
                raise RuntimeError("rede")

    hs = [time(6), time(12), time(18)]
    t0, tent = datetime(2026, 12, 20, 12, 0, tzinfo=bot.TZ_BRASILIA), {}
    assert bot.checar_angelus(Tg(), t0, hs, tent, p) == 0                       # falhou
    assert bot.checar_angelus(Tg(), t0 + timedelta(minutes=5), hs, tent, p) == 0  # espera
    assert bot.checar_angelus(Tg(), t0 + timedelta(minutes=11), hs, tent, p) == 1  # deu certo
    assert bot.checar_angelus(Tg(), t0 + timedelta(minutes=12), hs, tent, p) == 0  # não repete
    assert len(fotos) == 1 and "Angelus — 12:00" in fotos[0]
    dados = bot.ler_envio(p)
    assert dados["angelus"] == {"12:00": "2026-12-20"} and dados["ultimo"] == "2026-12-20"
    assert bot.checar_angelus(Tg(), t0.replace(hour=18), hs, tent, p) == 1      # outro horário, outra vez
    assert len(fotos) == 2


def test_preparar_angelus_nao_dispara_oracao_fora_de_hora(tmp_path):
    from datetime import time
    p = tmp_path / "envio.json"
    hs = [time(6), time(12), time(18)]
    bot.preparar_angelus(datetime(2026, 12, 20, 13, 0, tzinfo=bot.TZ_BRASILIA), hs, p)
    assert bot.ler_envio(p)["angelus"] == {"06:00": "2026-12-20", "12:00": "2026-12-20"}
    # já existe registro: um reinício às 12:10 ainda pode recuperar um horário perdido
    bot.gravar_envio({"angelus": {}}, p)
    bot.preparar_angelus(datetime(2026, 12, 20, 12, 10, tzinfo=bot.TZ_BRASILIA), hs, p)
    assert bot.ler_envio(p)["angelus"] == {}


def test_comando_angelus_so_admin(monkeypatch):
    tg = _TgAdmin(admins={7})
    chamadas = []
    monkeypatch.setattr(bot, "enviar_angelus", lambda tg_, agora, h: chamadas.append(h) or 0)
    monkeypatch.setattr(bot, "enviar_todos", lambda *a: chamadas.append("dia") or 0)
    assert bot.tratar_update(tg, _msg(7, "/angelus")) is True
    assert bot.tratar_update(tg, _msg(8, "/angelus")) is False
    assert bot.tratar_update(tg, _msg(1087968824, "/angelus@CatesantoBot", sender_chat={"id": -100})) is True
    assert len(chamadas) == 2 and "dia" not in chamadas
    assert tg.respostas == ["Só administradores do grupo podem usar esse comando."]


def test_foto_do_repo_usa_url_e_cai_para_upload(monkeypatch):
    monkeypatch.delenv("TELEGRAM_API", raising=False)
    tg = bot.Telegram("1:X", "-100")
    chamadas = []
    monkeypatch.setattr(tg, "foto_url", lambda url, cap: chamadas.append(("url", url)))
    monkeypatch.setattr(tg, "foto_arquivo", lambda p, cap: chamadas.append(("arquivo", Path(p).name)))
    tg.foto_do_repo(bot.ANGELUS_IMG, "x")
    assert chamadas == [("url", bot.RAW_BASE + "/angelus/angelus.jpg")]
    # URL falha -> envia o arquivo local
    def falha(url, cap):
        raise RuntimeError("telegram não conseguiu baixar")
    chamadas.clear()
    monkeypatch.setattr(tg, "foto_url", falha)
    tg.foto_do_repo(bot.ANGELUS_IMG, "x")
    assert chamadas == [("arquivo", "angelus.jpg")]
    # arquivo fora do repositório: só upload
    chamadas.clear()
    tg.foto_do_repo(Path("/etc/hostname"), "x")
    assert chamadas == [("arquivo", "hostname")]


def test_angelus_manda_so_o_texto_se_a_foto_falha(monkeypatch):
    from datetime import time
    textos = []

    class Tg:
        def foto_do_repo(self, caminho, caption):
            raise RuntimeError("timeout")

        def mensagem(self, texto):
            textos.append(texto)

    rc = bot.enviar_angelus(Tg(), datetime(2026, 12, 20, 12, 0, tzinfo=bot.TZ_BRASILIA), time(12, 0))
    assert rc == 0 and len(textos) == 1 and textos[0].startswith("Saudação do Anjo à Virgem Maria")
