"""Textos do Angelus e do Regina Caeli, e a escolha de qual rezar em cada data.

Do Domingo de Páscoa até o Domingo de Pentecostes (inclusive), reza-se o Regina
Caeli no lugar do Angelus. O texto é o mesmo às 06:00, 12:00 e 18:00; só o
horário no título muda.
"""

from datetime import date, time, timedelta

ANGELUS = """\
Saudação do Anjo à Virgem Maria
Angelus — {hora}

℣. O Anjo do Senhor anunciou a Maria.
℟. E ela concebeu do Espírito Santo.
Ave Maria, cheia de graça, o Senhor é convosco, bendita sois vós entre as mulheres e bendito é o fruto do vosso ventre, Jesus.
Santa Maria, Mãe de Deus, rogai por nós pecadores, agora e na hora de nossa morte. Amém.

℣. Eis aqui a serva do Senhor.
℟. Faça-se em mim segundo a vossa palavra.
Ave Maria...

℣. E o Verbo se fez carne.
℟. E habitou entre nós.
Ave Maria...

℣. Rogai por nós, santa Mãe de Deus.
℟. Para que sejamos dignos das promessas de Cristo.

Oremos: Infundi, Senhor, em nossas almas a vossa graça, para que nós, que pela anunciação do Anjo conhecemos a encarnação de Cristo, vosso Filho, cheguemos, por sua paixão e cruz, à glória da ressurreição. Por Cristo, Senhor nosso. Amém.

Glória ao Pai (3 vezes)"""

REGINA_CAELI = """\
Rainha do Céu
Regina Caeli — {hora}

Rainha do céu, alegrai-vos, aleluia!
Porque Aquele que merecestes trazer em vosso seio, aleluia,
Ressuscitou como disse, aleluia.
Rogai por nós a Deus, aleluia.

℣. Alegrai-vos e exultai, Virgem Maria, aleluia!
℟. Porque o Senhor ressuscitou verdadeiramente, aleluia!

Oremos: Ó Deus, que vos dignastes alegrar o mundo com a ressurreição de vosso Filho, nosso Senhor Jesus Cristo, concedei-nos, por intercessão da Virgem Maria, alcançar as alegrias da vida eterna. Por Cristo, Senhor nosso. Amém.

Glória ao Pai (3 vezes)"""


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (calendário gregoriano, algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def tempo_pascal(dia: date) -> bool:
    """True de Domingo de Páscoa a Domingo de Pentecostes (Páscoa + 49 dias), inclusive."""
    p = pascoa(dia.year)
    return p <= dia <= p + timedelta(days=49)


def montar_oracao(dia: date, horario: time) -> tuple[str, str]:
    """(nome, texto) da oração do dia e do horário. Cabe numa legenda de foto (≤ 1024)."""
    modelo, nome = (REGINA_CAELI, "Regina Caeli") if tempo_pascal(dia) else (ANGELUS, "Angelus")
    return nome, modelo.format(hora=horario.strftime("%H:%M"))
