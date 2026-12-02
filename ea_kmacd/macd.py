"""
macd.py
=======
EMA (bloco de construcao) e MACD, calculados de forma incremental. O
documento nao especifica os periodos do MACD - assumi o padrao de
mercado (12, 26, 9); ajusta em config.py se voce usa outro.

MACD_Hist = EMA(fast) - EMA(slow) - EMA_signal(dessa diferenca)

[AUDITORIA - bug corrigido] A versao anterior "semeava" a EMA com o
primeiro valor bruto recebido, e usava um contador manual (_warmup =
fast+slow+signal) pra decidir quando o histograma "comecava a valer".
Esse contador estava certo em fechar o gate ANTES de tempo (nao deixava
vazar lixo), mas ele fechava um candle DEPOIS do que deveria
(matematicamente o histograma fica pronto em max(fast,slow)+signal-1
candles, nao +signal) - ou seja, tinhamos 1 candle de aquecimento a mais
do que o necessario.

Troquei pra semear cada EMA com a MEDIA SIMPLES dos primeiros `period`
valores (pratica padrao de mercado) e deixar o proprio encadeamento de
None se propagar naturalmente: cada EMA so entrega valor real quando tem
dado suficiente, e o MACD so calcula o histograma quando as 3 pecas (fast,
slow, signal) ja tem valor - sem precisar de nenhum contador manual
separado pra manter sincronizado.
"""

from typing import List, Optional

from .config import MACD_FAST, MACD_SLOW, MACD_SIGNAL


class EMA:
    def __init__(self, period: int):
        if period < 1:
            raise ValueError(f"period precisa ser >= 1, recebido {period}")
        self.period = period
        self._k = 2.0 / (period + 1)
        self._value: Optional[float] = None
        self._seed_buffer: List[float] = []

    def update(self, value: float) -> Optional[float]:
        if self._value is None:
            self._seed_buffer.append(value)
            if len(self._seed_buffer) < self.period:
                return None
            self._value = sum(self._seed_buffer) / self.period  # semeia com SMA
            self._seed_buffer = []
            return self._value
        self._value = value * self._k + self._value * (1 - self._k)
        return self._value


class MACD:
    def __init__(self, fast: int = MACD_FAST, slow: int = MACD_SLOW, signal: int = MACD_SIGNAL):
        self._ema_fast = EMA(fast)
        self._ema_slow = EMA(slow)
        self._ema_signal = EMA(signal)

    def update(self, close: float) -> Optional[float]:
        """Alimenta um novo close e retorna o histograma atual, ou None
        enquanto qualquer uma das 3 EMAs ainda estiver aquecendo."""
        fast = self._ema_fast.update(close)
        slow = self._ema_slow.update(close)
        if fast is None or slow is None:
            return None
        macd_line = fast - slow
        signal_line = self._ema_signal.update(macd_line)
        if signal_line is None:
            return None
        return macd_line - signal_line
