"""
EA_KMACD - motor logico (Python)
=================================
Pacote com os modulos do sistema XAUUSD M1: indicadores, filtro/sinal,
risco/lote, maquina de estados da ordem, orquestracao geral e o bridge
pro NinjaTrader.

Modulos:
    config          parametros gerais (janela, R-multiples, banda de risco)
    candle          Candle, Signal, OrderState
    sma             media movel simples
    macd            EMA + MACD (histograma)
    strategy        filtro de doji + regras de disparo de sinal
    risk_manager    buffer de SL, busca de N contratos, trava/reset diario
    trade_manager   Order (maquina de estados da ordem)
    engine          EAKMacdEngine (orquestrador)
    bridge          envio do pacote pro NinjaTrader via socket
    main            demo executavel (python -m ea_kmacd.main)
"""

from .candle import Candle, Signal, OrderState, CloseReason
from .sma import SMA
from .macd import MACD, EMA
from .strategy import is_doji, detect_signal
from .risk_manager import RiskResult, compute_sl_and_risk, DailyState
from .trade_manager import Order
from .engine import EAKMacdEngine
from .bridge import send_order_package
from .trade_log import TradeLog, TradeRecord

__all__ = [
    "Candle", "Signal", "OrderState", "CloseReason",
    "SMA", "MACD", "EMA",
    "is_doji", "detect_signal",
    "RiskResult", "compute_sl_and_risk", "DailyState",
    "Order",
    "EAKMacdEngine",
    "send_order_package",
    "TradeLog", "TradeRecord",
]
