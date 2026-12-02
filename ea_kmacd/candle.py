"""
candle.py
=========
Estruturas de dados basicas compartilhadas por todo o resto do pacote: o
candle OHLC e os enums de sinal / estado da ordem / motivo de fechamento.

[AUDITORIA] Adicionei validacao de OHLC no Candle (protecao contra dado
invindo com high<low, ou open/close fora do range high-low - isso nunca
deveria acontecer com dado real, mas se acontecer por um bug no leitor de
candles, e melhor falhar alto na hora do que gerar um sinal fantasma em
cima de um candle corrompido).
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class Signal(Enum):
    NONE = "NONE"
    BUY = "BUY"
    SELL = "SELL"


class OrderState(Enum):
    PENDING = "PENDING"
    EXECUTED = "EXECUTED"
    CLOSED = "CLOSED"


class CloseReason(Enum):
    """Motivo de fechamento/cancelamento de uma Order (secao 5). Antes eram
    strings soltas espalhadas pelo trade_manager - centralizei aqui pra
    evitar erro de digitacao e permitir checagem exaustiva."""

    WIN = "WIN"
    LOSS = "LOSS"
    BREAKEVEN = "BREAKEVEN"
    FECHADO_FIM_DE_JANELA = "FECHADO_FIM_DE_JANELA"
    CANCELADA_BE_VIRTUAL_ANTES_DO_FILL = "CANCELADA_BE_VIRTUAL_ANTES_DO_FILL"
    CANCELADA_EXPIRACAO_TEMPORAL = "CANCELADA_EXPIRACAO_TEMPORAL"
    CANCELADA_FIM_DE_JANELA = "CANCELADA_FIM_DE_JANELA"


@dataclass
class Candle:
    time: datetime
    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        if self.high < self.low:
            raise ValueError(f"Candle invalido: high ({self.high}) < low ({self.low}) em {self.time}")
        if not (self.low <= self.open <= self.high):
            raise ValueError(f"Candle invalido: open ({self.open}) fora do range [{self.low}, {self.high}] em {self.time}")
        if not (self.low <= self.close <= self.high):
            raise ValueError(f"Candle invalido: close ({self.close}) fora do range [{self.low}, {self.high}] em {self.time}")

    @property
    def amplitude(self) -> float:
        """Secao 2: Amplitude (A) = High - Low."""
        return self.high - self.low

    @property
    def body(self) -> float:
        """Secao 2: Tamanho do corpo (B) = |Close - Open|."""
        return abs(self.close - self.open)

    @property
    def is_bullish(self) -> bool:
        return self.close > self.open

    @property
    def is_bearish(self) -> bool:
        return self.close < self.open
