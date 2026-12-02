"""
simulate.py
===========
Modo de simulacao: roda o motor logico exatamente como no modo ao vivo,
mas NUNCA chama bridge.send_order_package - so registra cada trade
fechado no banco SQLite (trade_log.py) e imprime um resumo no final.

Uso:
    python -m ea_kmacd.simulate --csv caminho/para/dados.csv
    python -m ea_kmacd.simulate --demo               # dados sinteticos, so pra testar o pipeline
    python -m ea_kmacd.simulate --demo --db meu.db --point-value 10

O CSV esperado tem colunas: time,open,high,low,close (time em qualquer
formato que datetime.fromisoformat aceite, ex.: 2026-01-05T09:00:00).
"""

import argparse
import csv as csv_module
import random
from datetime import datetime, timedelta
from typing import Iterator, Optional

from .candle import Candle
from .config import POINT_VALUE_USD, WINDOW_START, WINDOW_END
from .engine import EAKMacdEngine
from .trade_log import TradeLog


def read_candles_from_csv(path: str) -> Iterator[Candle]:
    with open(path, newline="") as f:
        reader = csv_module.DictReader(f)
        for row in reader:
            yield Candle(
                time=datetime.fromisoformat(row["time"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
            )


def generate_demo_candles(days: int = 10, seed: int = 42) -> Iterator[Candle]:
    """Gera candles sinteticos (passeio aleatorio com uma leve tendencia de
    curto prazo que muda de vez em quando) so pra exercitar o pipeline
    ponta a ponta sem precisar de um CSV real. NAO e dado de mercado -
    serve so pra ver o simulador funcionando."""
    rng = random.Random(seed)
    price = 2350.0
    drift = 0.0
    start = datetime(2026, 1, 5, 0, 0)
    for day in range(days):
        day_start = (start + timedelta(days=day)).date()
        t = datetime.combine(day_start, WINDOW_START)
        end = datetime.combine(day_start, WINDOW_END)
        while t < end:
            if rng.random() < 0.02:
                drift = rng.uniform(-0.15, 0.15)
            change = drift + rng.uniform(-0.4, 0.4)
            o = price
            c = price + change
            h = max(o, c) + rng.uniform(0, 0.25)
            l = min(o, c) - rng.uniform(0, 0.25)
            yield Candle(time=t, open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2))
            price = c
            t += timedelta(minutes=1)


def run_simulation(candles: Iterator[Candle], db_path: str, point_value: float = POINT_VALUE_USD) -> dict:
    engine = EAKMacdEngine(point_value=point_value)
    log = TradeLog(db_path)

    trades_before = 0
    n_candles = 0
    for candle in candles:
        engine.on_bar_close(candle)
        n_candles += 1
        if len(engine.closed_orders) > trades_before:
            order = engine.closed_orders[-1]
            log.log_closed_order(order, close_time=candle.time)
            trades_before += 1

    summary = log.summary()
    summary["candles_processados"] = n_candles
    return summary


def print_summary(summary: dict, db_path: str) -> None:
    print("\n=== RESUMO DA SIMULACAO (nenhuma ordem real foi enviada) ===")
    print(f"Candles processados: {summary['candles_processados']}")
    print(f"Sinais gerados: {summary['total_signals']}")
    print(f"Trades executados: {summary['executed_trades']}")
    print(f"Wins: {summary['wins']} | Losses: {summary['losses']} | Breakeven: {summary['breakeven']}")
    print(f"Win rate: {summary['win_rate_pct']:.1f}%")
    print(f"Resultado total: {summary['total_r']:.2f}R")
    print(f"Banco de dados: {db_path}")


def main(argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(description="Simulacao do EA_KMACD (sem enviar ordens reais pro NinjaTrader)")
    parser.add_argument("--csv", type=str, help="Caminho pro CSV historico (colunas: time,open,high,low,close)")
    parser.add_argument("--demo", action="store_true", help="Usa dados sinteticos em vez de um CSV real")
    parser.add_argument("--db", type=str, default="ea_kmacd_trades.db", help="Caminho do banco SQLite de saida")
    parser.add_argument("--point-value", type=float, default=POINT_VALUE_USD, help="Valor em $ de 1 ponto por contrato")
    args = parser.parse_args(argv)

    if args.csv:
        candles = read_candles_from_csv(args.csv)
    elif args.demo:
        candles = generate_demo_candles()
    else:
        parser.error("informe --csv <arquivo> ou --demo")
        return

    summary = run_simulation(candles, db_path=args.db, point_value=args.point_value)
    print_summary(summary, args.db)


if __name__ == "__main__":
    main()
