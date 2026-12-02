"""
risk_manager.py
===============
Secao 4: buffer de stop loss (10% da amplitude do candle de sinal) e
busca do numero de contratos N com risco total dentro de [$40, $55].

Tambem guarda o DailyState: saldo acumulado do dia (em R) e a trava de
loss diario / reset as 00:00.

NOTA sobre a busca de N: implementei a busca generica (acha o menor N>=1
com risco total na banda, descarta se nenhum N cair nela - ex.:
risco/contrato=$30 -> N=1 da $30 [abaixo], N=2 da $60 [acima] -> sem N
valido -> descarta). O texto da especificacao fala em "mesmo com 1
contrato" como exemplo do caso mais comum de descarte, nao tratei como
uma regra restrita a olhar so N=1 (isso tornaria a busca inutil).

[AUDITORIA - bug corrigido] A versao anterior fazia essa busca com um
loop incrementando N de 1 em 1. Isso tinha DOIS problemas:
  1) Se `risk_per_contract` fosse 0 ou negativo (ex.: point_value=0 por
     erro de configuracao), o loop nunca terminava (loop infinito - o
     motor travaria de vez em quando um sinal aparecesse com essa
     configuracao quebrada).
  2) Pra um risco por contrato muito pequeno, o loop podia rodar
     milhares de vezes ate achar o N certo.
Troquei por calculo direto (ceil/floor), O(1) em vez de O(N), e adicionei
uma guarda explicita contra risco por contrato invalido.
"""

import math
from dataclasses import dataclass
from datetime import date as date_type, datetime
from typing import Optional

from .candle import Candle, Signal
from .config import SL_BUFFER_PCT, RISK_MIN_USD, RISK_MAX_USD, POINT_VALUE_USD, DAILY_LOSS_LOCK_R

_EPS = 1e-9  # tolerancia pra evitar que erro de ponto flutuante empurre N pra fora da banda numa borda exata


@dataclass
class RiskResult:
    ok: bool
    contracts: int = 0
    sl_distance: float = 0.0
    risk_per_contract: float = 0.0
    total_risk: float = 0.0


def compute_sl_and_risk(signal: Signal, candle: Candle, point_value: float = POINT_VALUE_USD) -> RiskResult:
    buffer = SL_BUFFER_PCT * candle.amplitude

    if signal == Signal.BUY:
        sl_distance = candle.close - (candle.low - buffer)
    elif signal == Signal.SELL:
        sl_distance = (candle.high + buffer) - candle.close
    else:
        return RiskResult(ok=False)

    if sl_distance <= 0:
        return RiskResult(ok=False)

    risk_per_contract = sl_distance * point_value
    if risk_per_contract <= 0:
        # POINT_VALUE_USD invalido (0 ou negativo) - descarta em vez de
        # arriscar um loop infinito ou uma ordem com risco sem sentido
        return RiskResult(ok=False)

    n_min = math.ceil(RISK_MIN_USD / risk_per_contract - _EPS)
    n_max = math.floor(RISK_MAX_USD / risk_per_contract + _EPS)
    n = max(n_min, 1)

    if n > n_max:
        return RiskResult(ok=False)  # nenhum N cabe na banda [$40, $55]

    total_risk = n * risk_per_contract
    return RiskResult(ok=True, contracts=n, sl_distance=sl_distance,
                       risk_per_contract=risk_per_contract, total_risk=total_risk)


@dataclass
class DailyState:
    """Saldo acumulado do dia (em multiplos de R) + trava de loss diario."""

    date: Optional[date_type] = None
    accumulated_r: float = 0.0
    locked: bool = False

    def reset_if_new_day(self, now: datetime) -> None:
        if self.date is None or now.date() != self.date:
            self.date = now.date()
            self.accumulated_r = 0.0
            self.locked = False

    def register_result(self, result_r: float) -> None:
        self.accumulated_r += result_r
        if self.accumulated_r <= DAILY_LOSS_LOCK_R:
            self.locked = True
