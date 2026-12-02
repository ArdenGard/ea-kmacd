"""
trade_log.py
============
Registro de trades num banco SQLite leve (biblioteca padrao do Python,
sem dependencia externa) - usado pelo modo de simulacao (simulate.py) e
pode ser plugado no modo ao vivo tambem, se quiser manter um historico
proprio alem do que a corretora ja guarda.

Schema (tabela `trades`):
    id            - chave primaria
    signal        - "BUY" ou "SELL"
    entry_time    - horario do candle de sinal (ISO 8601)
    entry_price, sl_price, contracts
    close_time    - horario do candle que fechou/cancelou a ordem
    close_reason  - motivo do fechamento (ver CloseReason em candle.py)
    result_r      - resultado em multiplos de R (NULL se a ordem foi
                    cancelada ainda pendente, isto e, nunca chegou a
                    executar)
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .trade_manager import Order

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    signal        TEXT    NOT NULL,
    entry_time    TEXT    NOT NULL,
    entry_price   REAL    NOT NULL,
    sl_price      REAL    NOT NULL,
    contracts     INTEGER NOT NULL,
    close_time    TEXT    NOT NULL,
    close_reason  TEXT    NOT NULL,
    result_r      REAL
);
"""


@dataclass
class TradeRecord:
    id: int
    signal: str
    entry_time: str
    entry_price: float
    sl_price: float
    contracts: int
    close_time: str
    close_reason: str
    result_r: Optional[float]


class TradeLog:
    def __init__(self, db_path: str = "ea_kmacd_trades.db"):
        self.db_path = db_path
        parent = Path(db_path).parent
        if str(parent) not in ("", "."):
            parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(_SCHEMA)
            conn.commit()

    def log_closed_order(self, order: Order, close_time: datetime) -> None:
        if order.state.value != "CLOSED":
            raise ValueError("so ordens fechadas (CLOSED) podem ser registradas no trade log")
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(
                """INSERT INTO trades
                   (signal, entry_time, entry_price, sl_price, contracts,
                    close_time, close_reason, result_r)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    order.signal.value,
                    order.created_time.isoformat(),
                    order.entry_price,
                    order.sl_price,
                    order.contracts,
                    close_time.isoformat(),
                    order.close_reason.value if order.close_reason else None,
                    order.result_r,
                ),
            )
            conn.commit()

    def fetch_all(self) -> List[TradeRecord]:
        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM trades ORDER BY id").fetchall()
            return [TradeRecord(**dict(row)) for row in rows]

    def summary(self) -> dict:
        records = self.fetch_all()
        executed = [r for r in records if r.result_r is not None]
        wins = [r for r in executed if r.result_r > 0]
        losses = [r for r in executed if r.result_r < 0]
        breakeven = [r for r in executed if r.result_r == 0]
        total_r = sum(r.result_r for r in executed)
        return {
            "total_signals": len(records),
            "executed_trades": len(executed),
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": len(breakeven),
            "win_rate_pct": (len(wins) / len(executed) * 100) if executed else 0.0,
            "total_r": total_r,
        }
