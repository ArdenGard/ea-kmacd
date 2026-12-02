"""
tests/test_engine.py
=====================
Testes automatizados do motor logico. Rodar da raiz do projeto com:

    python -m pytest tests/ -v
"""

from datetime import datetime, timedelta

import pytest

from ea_kmacd.candle import Candle, Signal, CloseReason
from ea_kmacd.sma import SMA
from ea_kmacd.macd import MACD, EMA
from ea_kmacd.strategy import is_doji
from ea_kmacd.risk_manager import compute_sl_and_risk, DailyState
from ea_kmacd.engine import EAKMacdEngine


def make_candle(t, o, h, l, c):
    return Candle(time=t, open=o, high=h, low=l, close=c)


class TestCandleValidation:
    def test_high_menor_que_low_e_invalido(self):
        with pytest.raises(ValueError):
            make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2349.0, 2351.0, 2350.0)

    def test_open_fora_do_range_e_invalido(self):
        with pytest.raises(ValueError):
            make_candle(datetime(2026, 9, 9, 9, 5), 2360.0, 2351.0, 2349.0, 2350.0)

    def test_close_fora_do_range_e_invalido(self):
        with pytest.raises(ValueError):
            make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2351.0, 2349.0, 2360.0)

    def test_candle_valido_nao_levanta_erro(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2351.0, 2349.0, 2350.5)
        assert c.amplitude == pytest.approx(2.0)


class TestDojiFilter:
    def test_doji_e_detectado(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2351.0, 2349.0, 2350.05)
        assert is_doji(c) is True

    def test_candle_normal_nao_e_doji(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2351.0, 2349.0, 2350.8)
        assert is_doji(c) is False

    def test_amplitude_zero_e_descartado(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2350.0, 2350.0, 2350.0)
        assert is_doji(c) is True


class TestIndicadores:
    def test_sma_so_entrega_valor_apos_period_candles(self):
        sma = SMA(period=5)
        for price in [1, 2, 3, 4]:
            assert sma.update(price) is None
        assert sma.update(5) == pytest.approx(3.0)

    def test_sma_rejeita_period_invalido(self):
        with pytest.raises(ValueError):
            SMA(period=0)

    def test_ema_semeia_com_media_simples(self):
        ema = EMA(period=3)
        assert ema.update(10) is None
        assert ema.update(20) is None
        assert ema.update(30) == pytest.approx(20.0)  # seed = media de (10,20,30)

    def test_macd_fica_pronto_no_candle_matematicamente_correto(self):
        # com fast/slow/signal = 3/5/2, o histograma so pode ficar pronto a
        # partir do candle max(3,5)+2-1 = 6 (indice 5, contando de 0)
        macd = MACD(fast=3, slow=5, signal=2)
        results = [macd.update(float(i)) for i in range(1, 9)]
        assert all(r is None for r in results[:5])
        assert all(r is not None for r in results[5:])


class TestRiskManager:
    def test_risco_valido_direto_em_n1(self):
        # amplitude=10 -> buffer=1.0 -> sl_distance(BUY)=close-(low-buffer)=6.0
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2355.0, 2345.0, 2350.0)
        r = compute_sl_and_risk(Signal.BUY, c, point_value=8.0)  # risco/contrato=48
        assert r.ok is True
        assert r.contracts == 1
        assert r.total_risk == pytest.approx(48.0)

    def test_buraco_entre_multiplos_descarta(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2355.0, 2345.0, 2350.0)
        r = compute_sl_and_risk(Signal.BUY, c, point_value=5.0)  # risco/contrato=30: N=1->30, N=2->60
        assert r.ok is False

    def test_risco_por_contrato_ja_excede_maximo(self):
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2355.0, 2345.0, 2350.0)
        r = compute_sl_and_risk(Signal.BUY, c, point_value=100.0)
        assert r.ok is False

    def test_point_value_invalido_nao_trava_em_loop_infinito(self):
        # regressao: point_value<=0 tem que descartar na hora, nao entrar
        # num loop que nunca termina
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2355.0, 2345.0, 2350.0)
        r = compute_sl_and_risk(Signal.BUY, c, point_value=0.0)
        assert r.ok is False

    def test_borda_exata_da_banda_de_risco(self):
        # risco/contrato = 55.0 exato -> N=1 deve cair dentro da banda (<=55)
        c = make_candle(datetime(2026, 9, 9, 9, 5), 2350.0, 2360.0, 2340.0, 2350.0)  # amplitude=20, buffer=2, sl_distance=12
        r = compute_sl_and_risk(Signal.BUY, c, point_value=55.0 / 12.0)
        assert r.ok is True
        assert r.contracts == 1
        assert r.total_risk == pytest.approx(55.0)


class TestDailyState:
    def test_trava_apos_cinco_losses(self):
        d = DailyState()
        d.reset_if_new_day(datetime(2026, 9, 9, 9, 0))
        for _ in range(5):
            d.register_result(-1.0)
        assert d.locked is True
        assert d.accumulated_r == pytest.approx(-5.0)

    def test_reset_novo_dia(self):
        d = DailyState()
        d.reset_if_new_day(datetime(2026, 9, 9, 9, 0))
        d.register_result(-5.0)
        assert d.locked is True
        d.reset_if_new_day(datetime(2026, 9, 10, 9, 0))
        assert d.locked is False
        assert d.accumulated_r == 0.0


class TestEngineFullFlow:
    WARMUP_PRICES = [2350.0 + (i % 5 - 2) * 0.2 for i in range(40)]

    def _reference_sma(self) -> float:
        """Calcula a SMA de referencia de forma independente do engine (o
        engine, por design, nao guarda mais o historico completo - ver
        AUDITORIA em engine.py)."""
        sma = SMA(20)
        value = None
        for price in self.WARMUP_PRICES:
            value = sma.update(price)
        return value

    def _build_engine_at_signal(self):
        engine = EAKMacdEngine(point_value=10.0)
        t0 = datetime(2026, 9, 9, 9, 0)
        for i, price in enumerate(self.WARMUP_PRICES):
            c = make_candle(t0 + timedelta(minutes=i), price, price + 0.3, price - 0.3, price)
            engine.on_bar_close(c)

        sma_ref = self._reference_sma()
        t_signal = t0 + timedelta(minutes=len(self.WARMUP_PRICES))
        signal_candle = make_candle(t_signal, sma_ref + 0.5, sma_ref + 1.2, sma_ref - 0.4, sma_ref + 1.0)
        pkg = engine.on_bar_close(signal_candle)
        return engine, pkg, t_signal

    def test_engine_rejeita_point_value_invalido_na_construcao(self):
        with pytest.raises(ValueError):
            EAKMacdEngine(point_value=0)

    def test_sinal_de_compra_gera_pacote_dentro_da_banda_de_risco(self):
        engine, pkg, _ = self._build_engine_at_signal()
        assert pkg is not None
        assert pkg["signal"] == "BUY"
        assert 40.0 <= pkg["total_risk_usd"] <= 55.0

    def test_fluxo_completo_ate_win(self):
        engine, pkg, t_signal = self._build_engine_at_signal()
        entry = pkg["entry_price"]
        sl_dist = pkg["sl_distance"]

        fill_candle = make_candle(t_signal + timedelta(minutes=1), entry + 0.1, entry + 0.15, entry - 0.05, entry)
        engine.on_bar_close(fill_candle)
        assert engine.active_order is not None
        assert engine.active_order.state.value == "EXECUTED"

        # avanca 1.5R sem tocar de volta no novo SL (BE), num candle separado do TP
        be_price = entry + 1.5 * sl_dist
        be_candle = make_candle(t_signal + timedelta(minutes=2), entry + 0.2, be_price + 0.1, entry + 0.1, be_price)
        engine.on_bar_close(be_candle)
        assert engine.active_order.be_moved is True
        assert engine.active_order.sl_price == pytest.approx(entry)

        # avanca ate 2.5R -> fecha em WIN
        tp_price = entry + 2.5 * sl_dist
        tp_candle = make_candle(t_signal + timedelta(minutes=3), be_price, tp_price + 0.1, be_price - 0.05, tp_price)
        engine.on_bar_close(tp_candle)

        last_order = engine.closed_orders[-1]
        assert last_order.close_reason == CloseReason.WIN
        assert last_order.result_r == pytest.approx(2.5)
        assert engine.daily.accumulated_r == pytest.approx(2.5)

    def test_be_e_stopout_no_mesmo_candle_fecha_em_breakeven(self):
        # candle que toca a BE-trigger E volta pro novo SL (BE) no mesmo candle
        # M1 - com dados so de OHLC nao da pra saber a ordem real, entao o
        # motor fecha em BREAKEVEN (nao em LOSS) - comportamento esperado.
        engine, pkg, t_signal = self._build_engine_at_signal()
        entry = pkg["entry_price"]
        sl_dist = pkg["sl_distance"]

        fill_candle = make_candle(t_signal + timedelta(minutes=1), entry + 0.1, entry + 0.15, entry - 0.05, entry)
        engine.on_bar_close(fill_candle)

        be_price = entry + 1.5 * sl_dist
        swing_candle = make_candle(t_signal + timedelta(minutes=2), entry, be_price + 0.1, entry - 0.05, be_price)
        engine.on_bar_close(swing_candle)

        last_order = engine.closed_orders[-1]
        assert last_order.close_reason == CloseReason.BREAKEVEN
        assert last_order.result_r == pytest.approx(0.0)

    def test_fill_e_be_no_mesmo_candle_nao_cancela_como_se_nunca_tivesse_entrado(self):
        """Regressao do bug de ordenacao encontrado na auditoria: um candle
        que preenche a ordem E ja alcanca o gatilho de BE no mesmo minuto
        tem que ser contabilizado como um trade EXECUTADO (mesmo que feche
        logo em seguida em BREAKEVEN, dado que so temos OHLC) - e NUNCA
        como 'CANCELADA_BE_VIRTUAL_ANTES_DO_FILL', que informaria (errado)
        que a ordem nunca chegou a entrar."""
        engine, pkg, t_signal = self._build_engine_at_signal()
        entry = pkg["entry_price"]
        sl_dist = pkg["sl_distance"]
        be_price = entry + 1.5 * sl_dist

        # candle largo: low toca o entry (preenche) e high alcança o BE
        wide_candle = make_candle(t_signal + timedelta(minutes=1), entry, be_price + 0.2, entry, be_price)
        engine.on_bar_close(wide_candle)

        assert engine.active_order is None  # ja fechou dentro desse mesmo candle
        last_order = engine.closed_orders[-1]
        assert last_order.close_reason != CloseReason.CANCELADA_BE_VIRTUAL_ANTES_DO_FILL
        # o resultado tem que ter sido contabilizado no saldo diario, prova
        # de que o motor tratou isso como um trade real (nao uma ordem
        # descartada sem execucao)
        assert last_order.result_r is not None
        assert engine.daily.accumulated_r == pytest.approx(last_order.result_r)

    def test_expiracao_de_pendente_apos_7_candles(self):
        engine, pkg, t_signal = self._build_engine_at_signal()
        entry = pkg["entry_price"]
        sl_dist = pkg["sl_distance"]
        # candles que ficam entre o entry e a BE-trigger, sem preencher nem cancelar
        safe_high = entry + 0.3 * sl_dist
        safe_low = entry + 0.05 * sl_dist
        for i in range(1, 8):
            c = make_candle(t_signal + timedelta(minutes=i), entry + 0.1, safe_high, safe_low, entry + 0.15)
            engine.on_bar_close(c)
        assert engine.active_order is None
        assert engine.closed_orders[-1].close_reason == CloseReason.CANCELADA_EXPIRACAO_TEMPORAL
        assert engine.closed_orders[-1].result_r is None  # nunca executou -> nao entra no saldo
        assert engine.daily.accumulated_r == pytest.approx(0.0)

    def test_trava_diaria_bloqueia_novos_sinais(self):
        engine, pkg, t_signal = self._build_engine_at_signal()
        engine.daily.locked = True
        entry = pkg["entry_price"]
        next_candle = make_candle(t_signal + timedelta(minutes=1), entry, entry + 1, entry - 1, entry + 0.5)
        result = engine.on_bar_close(next_candle)
        assert result is None
