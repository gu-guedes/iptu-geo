"""Cálculo do valor venal e do IPTU.

A fórmula segue o modelo mais comum das Plantas Genéricas de Valores:

    VV  = VVT + VVC
    VVT = área do terreno x valor do m² da face de quadra x fatores do terreno
    VVC = área construída x valor do m² do padrão construtivo x fator de depreciação
    IPTU = VV x alíquota (do uso)

Cada município tem a sua lei. Os parâmetros ficam em `ParametrosPGV`, carregados por
município, e a fórmula pode ser trocada sem mexer no resto do sistema.
"""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class ParametrosPGV:
    valor_m2_construcao: dict[str, Decimal]          # por padrão construtivo
    aliquota: dict[str, Decimal]                     # por uso
    depreciacao_anual: Decimal = Decimal("0.01")     # 1% ao ano
    depreciacao_maxima: Decimal = Decimal("0.40")    # até 40%
    fatores_terreno: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class Imovel:
    area_terreno_m2: Decimal
    valor_m2_terreno: Decimal        # da face de quadra na PGV
    area_construida_m2: Decimal
    padrao: str
    uso: str
    idade_anos: int = 0
    fatores: tuple[str, ...] = ()    # chaves em ParametrosPGV.fatores_terreno (esquina, topografia...)


@dataclass(frozen=True)
class Resultado:
    valor_terreno: Decimal
    valor_construcao: Decimal
    valor_venal: Decimal
    iptu: Decimal


def _r(v: Decimal) -> Decimal:
    return v.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def calcular(imovel: Imovel, p: ParametrosPGV) -> Resultado:
    fator_terreno = Decimal(1)
    for chave in imovel.fatores:
        fator_terreno *= p.fatores_terreno[chave]
    vvt = imovel.area_terreno_m2 * imovel.valor_m2_terreno * fator_terreno

    if imovel.area_construida_m2 > 0:
        depreciacao = min(p.depreciacao_anual * imovel.idade_anos, p.depreciacao_maxima)
        vvc = (imovel.area_construida_m2 * p.valor_m2_construcao[imovel.padrao]
               * (1 - depreciacao))
    else:
        vvc = Decimal(0)

    vv = vvt + vvc
    iptu = vv * p.aliquota[imovel.uso]
    return Resultado(_r(vvt), _r(vvc), _r(vv), _r(iptu))
