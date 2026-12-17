from decimal import Decimal as D

import pytest

from app.valor_venal import Imovel, ParametrosPGV, calcular

P = ParametrosPGV(
    valor_m2_construcao={"baixo": D("900"), "medio": D("1500"), "alto": D("2400")},
    aliquota={"residencial": D("0.008"), "comercial": D("0.012"), "terreno": D("0.020")},
    fatores_terreno={"esquina": D("1.10"), "aclive": D("0.90")},
)


def test_terreno_vago_usa_so_valor_do_terreno():
    r = calcular(Imovel(D("300"), D("250"), D("0"), "medio", "terreno"), P)
    assert r.valor_construcao == D("0.00")
    assert r.valor_venal == D("75000.00")
    assert r.iptu == D("1500.00")


def test_casa_nova_sem_depreciacao():
    r = calcular(Imovel(D("250"), D("300"), D("120"), "medio", "residencial"), P)
    assert r.valor_terreno == D("75000.00")
    assert r.valor_construcao == D("180000.00")
    assert r.iptu == D("2040.00")


def test_depreciacao_tem_teto():
    velha = calcular(Imovel(D("200"), D("200"), D("100"), "baixo", "residencial", idade_anos=80), P)
    # 80 anos x 1% = 80%, limitado a 40%
    assert velha.valor_construcao == D("54000.00")


def test_fatores_de_terreno_se_multiplicam():
    r = calcular(Imovel(D("100"), D("1000"), D("0"), "medio", "terreno",
                        fatores=("esquina", "aclive")), P)
    assert r.valor_terreno == D("99000.00")


def test_ampliacao_aumenta_o_iptu():
    antes = calcular(Imovel(D("250"), D("300"), D("120"), "medio", "residencial", 10), P)
    depois = calcular(Imovel(D("250"), D("300"), D("186"), "medio", "residencial", 10), P)
    assert depois.iptu - antes.iptu == D("712.80")


def test_padrao_desconhecido_falha_alto():
    with pytest.raises(KeyError):
        calcular(Imovel(D("100"), D("100"), D("50"), "luxo", "residencial"), P)
