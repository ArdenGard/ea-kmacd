"""
trade_manager.py
================
Secao 5: maquina de estados da ordem (PENDING -> EXECUTED -> CLOSED),
incluindo cancelamento por BE-virtual-antes-do-fill, expiracao em N
candles, fim de janela, movimento de SL pra BE e fechamento por TP/SL.

NOTA sobre "pontos": tratei o TP (+2.5), o gatilho de BE (+1.5) e o SL
(-1.0) como MULTIPLOS da distancia de SL de cada trade (R), nao como
pontos absolutos de preco - e a unica leitura que bate com o buffer de SL
variavel (10% da amplitude de cada candle de sinal).

NOTA sobre SL/TP no mesmo candle: se um candle (M1) tocar SL e TP juntos
(possivel com dados so de OHLC), fecha priorizando o SL - cenario mais
conservador dado que nao sabemos a ordem real dentro do candle.

[AUDITORIA - bug corrigido] A versao anterior verificava "BE virtual
atingido antes do fill" ANTES de verificar se a ordem tinha preenchido
nesse mesmo candle. Isso significa que um candle largo o suficiente pra
preencher a limit E alcancar o gatilho de BE no mesmo minuto era
CANCELADO como se nunca tivesse sido preenchido - descartando um trade
que na verdade entrou (e ja tinha ido a favor). Troquei a ordem: agora
verifica o FILL primeiro; se preencheu, processa esse mesmo candle contra
as regras de ordem executada (BE/TP/SL) antes de devolver o controle. So
verifica o cancelamento por "BE virtual sem fill" quando o candle
realmente NAO preencheu a ordem.

Essa mudanca tambem corrigiu, de tabela, a contagem do resultado diario
em R: como agora um trade pode ir de PENDING a CLOSED dentro de uma unica
chamada a update(), o motor (engine.py) parou de depender de comparar o
estado "antes" e "depois" da chamada pra saber se deve contabilizar o
resultado - ele passou a confiar em result_r (que so vem preenchido
quando a ordem de fato foi executada).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .candle import Candle, Signal, OrderState, CloseReason
from .config import BE_TRIGGER_R, TP_R, SL_R, EXPIRATION_CANDLES, WINDOW_END


@dataclass
class Order:
    signal: Signal
    entry_price: float
    sl_price: float
    sl_distance: float
    contracts: int
    created_time: datetime
    created_bar_index: int
    state: OrderState = OrderState.PENDING
    be_moved: bool = False
    close_reason: Optional[CloseReason] = None
    result_r: Optional[float] = None

    def _direction(self) -> int:
        return 1 if self.signal == Signal.BUY else -1

    def r_price(self, r: float) -> float:
        """Preco a `r` multiplos de R de distancia do entry, a favor do trade."""
        return self.entry_price + self._direction() * r * self.sl_distance

    def update(self, candle: Candle, bar_index: int, now: datetime) -> None:
        if self.state == OrderState.PENDING:
            self._update_pending(candle, bar_index, now)
        elif self.state == OrderState.EXECUTED:
            self._update_executed(candle, now)

    def _update_pending(self, candle: Candle, bar_index: int, now: datetime) -> None:
        # 1) preencheu? verifica isso ANTES de qualquer motivo de
        #    cancelamento - um candle que preenche e ja anda favoravel no
        #    mesmo minuto e um trade executado, nao uma ordem cancelada.
        filled = candle.low <= self.entry_price <= candle.high
        if filled:
            self.state = OrderState.EXECUTED
            self._update_executed(candle, now)
            return

        # 2) nao preencheu - ai sim avalia se deve desistir da ordem
        be_price = self.r_price(BE_TRIGGER_R)
        reached_be_before_fill = (
            candle.high >= be_price if self.signal == Signal.BUY else candle.low <= be_price
        )
        if reached_be_before_fill:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.CANCELADA_BE_VIRTUAL_ANTES_DO_FILL
            return

        if bar_index - self.created_bar_index >= EXPIRATION_CANDLES:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.CANCELADA_EXPIRACAO_TEMPORAL
            return

        if now.time() >= WINDOW_END:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.CANCELADA_FIM_DE_JANELA
            return

    def _update_executed(self, candle: Candle, now: datetime) -> None:
        tp_price = self.r_price(TP_R)
        be_price = self.r_price(BE_TRIGGER_R)

        if not self.be_moved:
            reached_be = (
                candle.high >= be_price if self.signal == Signal.BUY else candle.low <= be_price
            )
            if reached_be:
                self.sl_price = self.entry_price
                self.be_moved = True

        hit_sl = (
            candle.low <= self.sl_price if self.signal == Signal.BUY else candle.high >= self.sl_price
        )
        hit_tp = (
            candle.high >= tp_price if self.signal == Signal.BUY else candle.low <= tp_price
        )

        if hit_sl:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.BREAKEVEN if self.be_moved else CloseReason.LOSS
            self.result_r = 0.0 if self.be_moved else -SL_R
            return

        if hit_tp:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.WIN
            self.result_r = TP_R
            return

        if now.time() >= WINDOW_END:
            self.state = OrderState.CLOSED
            self.close_reason = CloseReason.FECHADO_FIM_DE_JANELA
            self.result_r = self._direction() * (candle.close - self.entry_price) / self.sl_distance
            return
