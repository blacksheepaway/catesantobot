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
NOME_ARQ = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\.json$")


def _arquivos():
    return sorted(SANTOS.glob("*.json")) if SANTOS.is_dir() else []


# ---------------------------------------------------------- dados reais

def test_dados_reais_validos():
    for arq in _arquivos():
        assert NOME_ARQ.match(arq.name), f"nome inválido: {arq.name}"
        datetime.strptime("2024-" + arq.stem, "%Y-%m-%d")  # dia existente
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
            img = SANTOS / s["imagem"]
            assert img.is_file(), f"{arq.name}: imagem ausente {s['imagem']}"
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
    (tmp_path / "12-18.json").write_text(
        json.dumps({"santos": [{"nome": "X", "imagem": "img/x.jpg", "texto": "t"}]}),
        encoding="utf-8",
    )
    achado = bot.arquivo_do_dia("12-18", tmp_path)
    assert achado == tmp_path / "12-18.json"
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
