"""
sma.py
======
Media Movel Simples, calculada de forma incremental (candle a candle) -
nao recalcula a lista inteira a cada update, so mantem uma janela deslizante.
"""

from collections import deque
from typing import Deque, Optional

from .config import SMA_PERIOD


class SMA:
    def __init__(self, period: int = SMA_PERIOD):
        if period < 1:
            raise ValueError(f"period precisa ser >= 1, recebido {period}")
        self.period = period
        self._buffer: Deque[float] = deque(maxlen=period)

    def update(self, close: float) -> Optional[float]:
        """Alimenta um novo close e retorna a SMA atual, ou None enquanto
        o buffer ainda nao tem `period` candles (aquecimento)."""
        self._buffer.append(close)
        if len(self._buffer) < self.period:
            return None
        return sum(self._buffer) / self.period
