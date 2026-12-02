"""
strategy.py
===========
Filtro de doji (secao 2) + regras de disparo de sinal de compra/venda
(secao 3), aplicadas sobre o Bar[1] ja fechado.

NOTA: a especificacao define o pullback em cima da SMA20 classica. Em
conversas anteriores a ideia era trocar isso por um Filtro de Kalman -
implementei aqui exatamente como o documento escreveu (SMA20 pura). Se
for pra usar o Kalman, so trocar o valor que chega no parametro
`sma20_1` de `detect_signal` (a funcao nao muda).
"""

from .candle import Candle, Signal
from .config import DOJI_BODY_RATIO_MIN


def is_doji(candle: Candle) -> bool:
    """Secao 2: protecao contra divisao por zero (amplitude 0 -> descarta)
    e filtro de doji (corpo/amplitude < 5% -> descarta)."""
    if candle.amplitude == 0:
        return True
    ratio = candle.body / candle.amplitude
    return ratio < DOJI_BODY_RATIO_MIN


def detect_signal(prev1: Candle, sma20_1: float, macd_hist_1: float, macd_hist_2: float) -> Signal:
    """Secao 3: regras de disparo. `prev1` e o Bar[1]; macd_hist_1/2 sao o
    histograma do MACD em Bar[1] e Bar[2] respectivamente."""

    if is_doji(prev1):
        return Signal.NONE

    if macd_hist_1 == macd_hist_2:
        return Signal.NONE  # regra de empate: sinal anulado

    buy = (
        prev1.open > sma20_1
        and prev1.low <= sma20_1
        and prev1.is_bullish
        and macd_hist_1 > 0.0
        and macd_hist_1 > macd_hist_2
    )
    if buy:
        return Signal.BUY

    sell = (
        prev1.open < sma20_1
        and prev1.high >= sma20_1
        and prev1.is_bearish
        and macd_hist_1 < 0.0
        and macd_hist_1 < macd_hist_2
    )
    if sell:
        return Signal.SELL

    return Signal.NONE
