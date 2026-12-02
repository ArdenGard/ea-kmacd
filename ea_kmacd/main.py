"""
main.py
=======
Demo do motor logico de ponta a ponta (aquecimento -> sinal -> fill -> BE
-> TP). Roda com:

    python -m ea_kmacd.main

Isso NAO e o loop ao vivo nem o simulador (ver simulate.py pra isso) - e
so uma demonstracao rapida de como as pecas se encaixam. No bridge real,
quem chama `engine.on_bar_close(candle)` seria o seu leitor de candles, e
o dict retornado vai direto pro `bridge.send_order_package`.
"""

import json
from datetime import datetime, timedelta

from .candle import Candle
from .engine import EAKMacdEngine
from .sma import SMA


def make_candle(t, o, h, l, c) -> Candle:
    return Candle(time=t, open=o, high=h, low=l, close=c)


def run_demo() -> None:
    engine = EAKMacdEngine(point_value=10.0)  # ex.: MGC ~ $10/ponto - AJUSTAR

    t0 = datetime(2026, 9, 9, 9, 0)
    base = 2350.0
    warmup_prices = [base + (i % 5 - 2) * 0.2 for i in range(40)]
    for i, price in enumerate(warmup_prices):
        c = make_candle(t0 + timedelta(minutes=i), price, price + 0.3, price - 0.3, price)
        engine.on_bar_close(c)

    # calcula a SMA de referencia por fora (o engine, por design, nao expoe
    # mais o historico completo de indicadores - so o necessario pra decidir
    # o proximo candle - ver AUDITORIA em engine.py)
    ref_sma = SMA(20)
    sma_ref = None
    for price in warmup_prices:
        sma_ref = ref_sma.update(price)
    print("--- apos aquecimento ---")
    print("SMA20 de referencia:", sma_ref)

    t_signal = t0 + timedelta(minutes=len(warmup_prices))
    signal_candle = make_candle(t_signal, sma_ref + 0.5, sma_ref + 1.2, sma_ref - 0.4, sma_ref + 1.0)
    pkg = engine.on_bar_close(signal_candle)
    print("\n--- candle de sinal ---")
    print("Pacote de ordem gerado:", json.dumps(pkg, indent=2) if pkg else None)

    if not pkg:
        return

    entry = pkg["entry_price"]
    sl_dist = pkg["sl_distance"]

    fill_candle = make_candle(t_signal + timedelta(minutes=1), entry + 0.1, entry + 0.15, entry - 0.05, entry)
    engine.on_bar_close(fill_candle)
    print("\nEstado apos possivel fill:", engine.active_order.state if engine.active_order else "fechada")

    be_price = entry + 1.5 * sl_dist
    be_candle = make_candle(t_signal + timedelta(minutes=2), entry + 0.2, be_price + 0.1, entry + 0.1, be_price)
    engine.on_bar_close(be_candle)
    if engine.active_order:
        print("BE movido?", engine.active_order.be_moved, "| novo SL:", engine.active_order.sl_price)

    tp_price = entry + 2.5 * sl_dist
    tp_candle = make_candle(t_signal + timedelta(minutes=3), be_price, tp_price + 0.1, be_price - 0.05, tp_price)
    engine.on_bar_close(tp_candle)

    print("\n--- resultado final ---")
    last_order = engine.closed_orders[-1]
    print("Motivo:", last_order.close_reason.value, "| Resultado (R):", last_order.result_r)
    print("Saldo diario acumulado (R):", engine.daily.accumulated_r, "| Travado?", engine.daily.locked)


if __name__ == "__main__":
    run_demo()
