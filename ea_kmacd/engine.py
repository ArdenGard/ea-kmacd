"""
engine.py
=========
Orquestrador geral: liga indicadores, filtro/sinal, risco/lote, a ordem
ativa e a trava diaria. Ponto unico de entrada pra quem for consumir o
motor logico - seja o bridge ao vivo (chamando on_bar_close a cada
fechamento de candle M1) ou o simulador (simulate.py).

[AUDITORIA - otimizacao] A versao anterior guardava TRES listas que so
cresciam (history, sma_history, macd_hist_history) com um candle a mais
a cada chamada, pra sempre - rodando ao vivo por meses, isso e memoria
sendo desperdicada sem necessidade (a unica coisa que o motor realmente
precisa lembrar sao os ULTIMOS 2 valores do histograma do MACD, e um
contador de candles pro calculo de expiracao). Troquei por um deque de
tamanho fixo (maxlen=2) e um contador simples. Quem quiser guardar o
historico completo pra analise (o simulador, por exemplo) guarda por
fora, no proprio chamador - nao e responsabilidade do motor.

[AUDITORIA - bug corrigido] A versao anterior decidia se devia
contabilizar o resultado no saldo diario comparando o estado da ordem
"antes" e "depois" de chamar update() (so contava se o estado anterior
fosse EXECUTED). Isso quebrava exatamente no caso corrigido em
trade_manager.py: um trade que vai de PENDING pra CLOSED (passando por
EXECUTED) dentro de uma unica chamada tinha seu "antes" registrado como
PENDING, entao o resultado NUNCA era contabilizado no saldo diario -
mesmo tendo sido um trade real, com resultado real. Troquei pra confiar
em `result_r is not None`, que so vem preenchido quando a ordem
realmente executou (nas 3 rotas de cancelamento por PENDING,
result_r nunca e definido).
"""

from collections import deque
from datetime import datetime
from typing import Deque, Optional

from .candle import Candle, Signal, OrderState
from .config import SMA_PERIOD, POINT_VALUE_USD, WINDOW_START, WINDOW_END, TP_R, BE_TRIGGER_R, EXPIRATION_CANDLES
from .sma import SMA
from .macd import MACD
from .strategy import detect_signal
from .risk_manager import compute_sl_and_risk, DailyState
from .trade_manager import Order


class EAKMacdEngine:
    """Uso: chamar `on_bar_close(candle)` exatamente quando uma vela M1
    fecha (esse candle vira o Bar[1] da proxima decisao). Retorna o
    pacote de ordem (dict), pronto pra mandar pro NinjaTrader via
    `bridge.send_order_package`, quando um sinal novo e valido aparecer -
    ou None quando nao ha nada a fazer nesse candle."""

    def __init__(self, point_value: float = POINT_VALUE_USD):
        if point_value <= 0:
            raise ValueError(f"point_value precisa ser > 0, recebido {point_value}")

        self.sma = SMA(SMA_PERIOD)
        self.macd = MACD()
        self.point_value = point_value

        self._bar_index: int = -1
        self._macd_hist: Deque[float] = deque(maxlen=2)

        self.active_order: Optional[Order] = None
        self.closed_orders: list = []
        self.daily = DailyState()

    def on_bar_close(self, candle: Candle) -> Optional[dict]:
        now = candle.time
        self.daily.reset_if_new_day(now)

        sma_value = self.sma.update(candle.close)
        macd_value = self.macd.update(candle.close)
        if macd_value is not None:
            self._macd_hist.append(macd_value)
        self._bar_index += 1

        if self.active_order is not None:
            self.active_order.update(candle, self._bar_index, now)
            if self.active_order.state == OrderState.CLOSED:
                if self.active_order.result_r is not None:
                    self.daily.register_result(self.active_order.result_r)
                self.closed_orders.append(self.active_order)
                self.active_order = None

        if not (WINDOW_START <= now.time() < WINDOW_END):
            return None
        if self.daily.locked:
            return None
        if self.active_order is not None:
            return None
        if sma_value is None or len(self._macd_hist) < 2:
            return None

        macd_hist_2, macd_hist_1 = self._macd_hist[0], self._macd_hist[1]
        signal = detect_signal(candle, sma_value, macd_hist_1, macd_hist_2)
        if signal == Signal.NONE:
            return None

        risk = compute_sl_and_risk(signal, candle, self.point_value)
        if not risk.ok:
            return None

        direction = 1 if signal == Signal.BUY else -1
        entry_price = candle.close
        sl_price = entry_price - direction * risk.sl_distance

        order = Order(
            signal=signal,
            entry_price=entry_price,
            sl_price=sl_price,
            sl_distance=risk.sl_distance,
            contracts=risk.contracts,
            created_time=now,
            created_bar_index=self._bar_index,
        )
        self.active_order = order

        return {
            "signal": signal.value,
            "entry_price": round(entry_price, 5),
            "sl_price": round(sl_price, 5),
            "sl_distance": round(risk.sl_distance, 5),
            "contracts": risk.contracts,
            "risk_per_contract_usd": round(risk.risk_per_contract, 2),
            "total_risk_usd": round(risk.total_risk, 2),
            "tp_r": TP_R,
            "be_trigger_r": BE_TRIGGER_R,
            "expiration_candles": EXPIRATION_CANDLES,
            "created_time": now.isoformat(),
            "window_close_time": datetime.combine(now.date(), WINDOW_END).isoformat(),
        }
