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
LIMITE_FOTO = 800 * 1024  # mantém o repositório pequeno (o Telegram reduz as fotos de qualquer forma)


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
                "reduza para 1280 px, qualidade 85")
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
    assert bot.abertura("12-18", agora) == "Bom dia!!!\nHoje, 18/12/2026, celebramos:"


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
