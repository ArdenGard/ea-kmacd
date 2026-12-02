"""
config.py
=========
Unico lugar pra mexer nos parametros do sistema. Regra de negocio fixa
(R-multiples do TP/BE, ratio do doji, banda de risco) mora aqui; o que
depende do instrumento/corretora (POINT_VALUE_USD) tambem esta aqui,
como placeholder pra voce ajustar.
"""

from datetime import time as dtime

# --- Timeframe e janela operacional -----------------------------------------
TIMEFRAME = "M1"
WINDOW_START = dtime(9, 0)
WINDOW_END = dtime(15, 0)

# --- Indicadores --------------------------------------------------------------
SMA_PERIOD = 20
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

# --- Filtro de doji (secao 2) --------------------------------------------------
DOJI_BODY_RATIO_MIN = 0.05

# --- Stop loss / risco (secao 4) -----------------------------------------------
SL_BUFFER_PCT = 0.10
RISK_MIN_USD = 40.0
RISK_MAX_USD = 55.0
POINT_VALUE_USD = 1.0  # AJUSTAR: valor real em $ de 1 ponto por contrato
                        # (o NinjaTrader revalida isso com o tick value real)

# --- Ciclo de vida da ordem, em multiplos de R (secao 5) -----------------------
BE_TRIGGER_R = 1.5
TP_R = 2.5
SL_R = 1.0
EXPIRATION_CANDLES = 7

# --- Trava/reset diario ---------------------------------------------------------
DAILY_LOSS_LOCK_R = -5.0


def _validate() -> None:
    """[AUDITORIA] Checagem de sanidade dos parametros, rodada uma vez na
    importacao do modulo - falha alto e cedo se alguem alterar um valor
    pra algo sem sentido (ex.: banda de risco invertida), em vez de deixar
    o sinal ser silenciosamente descartado la no risk_manager sem
    explicacao."""
    assert WINDOW_START < WINDOW_END, "WINDOW_START precisa ser antes de WINDOW_END"
    assert 0 < RISK_MIN_USD <= RISK_MAX_USD, "RISK_MIN_USD precisa ser > 0 e <= RISK_MAX_USD"
    assert POINT_VALUE_USD > 0, "POINT_VALUE_USD precisa ser > 0"
    assert 0 < DOJI_BODY_RATIO_MIN < 1, "DOJI_BODY_RATIO_MIN precisa estar entre 0 e 1"
    assert 0 < SL_BUFFER_PCT < 1, "SL_BUFFER_PCT precisa estar entre 0 e 1"
    assert DAILY_LOSS_LOCK_R < 0, "DAILY_LOSS_LOCK_R precisa ser negativo (e uma trava de LOSS)"
    assert EXPIRATION_CANDLES >= 1, "EXPIRATION_CANDLES precisa ser >= 1"
    assert SMA_PERIOD >= 1 and MACD_FAST >= 1 and MACD_SLOW >= 1 and MACD_SIGNAL >= 1


_validate()
