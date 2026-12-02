// =============================================================================
// EA_KMACD_Executor.cs - Modulo de Execucao (NinjaScript / C#)
// =============================================================================
// Responsabilidade exclusiva (secao 6 da especificacao):
//   - Recebe o pacote de ordem ja calculado pelo motor logico em Python
//     (via socket TCP, uma conexao curta por pacote - ver send_order_package
//     no lado Python).
//   - Refaz o calculo final de N contratos usando o PointValue REAL do
//     instrumento ativo (nao confia cegamente no `contracts` sugerido pelo
//     Python).
//   - Envia a ordem Limite fisica pra corretora.
//   - Gerencia o OCO nativo: Take Profit fixo (+TP_R) e Stop Loss que comeca
//     no preco calculado e e movido pro entry quando o preco atinge +BE_R
//     (monitorado a cada tick, como discutido - o BE fica sob controle do
//     NinjaTrader, nao do Python).
//   - Cancela a ordem pendente por BE-virtual-antes-do-fill, expiracao em
//     N candles, ou fim de janela (15:00); fecha a mercado se a janela
//     fechar com posicao aberta.
//
// ================================ LEIA ANTES DE USAR ========================
// Isso e um ponto de partida, escrito com base na especificacao - eu NAO
// consegui compilar/testar isso num NinjaTrader real (nao tenho acesso ao
// ambiente aqui). Antes de rodar em conta real:
//   1) Confere os overloads exatos de EnterLongLimit/EnterShortLimit,
//      SetStopLoss/SetProfitTarget e OnOrderUpdate na versao do seu NT8
//      (podem mudar sutilmente entre versoes).
//   2) Voce ja tem um bridge/estrategia rodando pro EA_KMACD - se o formato
//      de mensagem (JSON) ou o mecanismo (socket/porta) que voce ja usa for
//      diferente do que assumi aqui, e so ajustar a classe OrderPackage e o
//      ListenLoop. Se preferir, me manda o .cs que voce ja tem que eu faco
//      o patch direto nele em vez de um arquivo paralelo.
//   3) O parsing de JSON usa Newtonsoft.Json (vem com o NT8) - se seu
//      projeto nao tiver a referencia, avisa que troco por parsing manual.
// =============================================================================

#region Using declarations
using System;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Collections.Concurrent;
using NinjaTrader.Cbi;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.Strategies;
using Newtonsoft.Json;
#endregion

namespace NinjaTrader.NinjaScript.Strategies
{
    public class EA_KMACD_Executor : Strategy
    {
        // ---------------------------------------------------------------
        // Parametros editaveis no painel de propriedades da estrategia
        // ---------------------------------------------------------------
        [NinjaScriptProperty]
        public int ListenPort { get; set; } = 5555;

        [NinjaScriptProperty]
        public double RiskMinUsd { get; set; } = 40.0;

        [NinjaScriptProperty]
        public double RiskMaxUsd { get; set; } = 55.0;

        [NinjaScriptProperty]
        public int ExpirationCandles { get; set; } = 7;

        private const string SignalName = "EA_KMACD_Entry";

        // ---------------------------------------------------------------
        // Estado interno
        // ---------------------------------------------------------------
        private enum ExecState { Idle, PendingLimit, PositionOpen }
        private ExecState _state = ExecState.Idle;

        private TcpListener _listener;
        private Thread _listenerThread;
        private volatile bool _running;
        private readonly ConcurrentQueue<OrderPackage> _incoming = new ConcurrentQueue<OrderPackage>();

        private OrderPackage _pendingPackage;
        private Order _entryOrder;
        private int _pendingSubmittedBar = -1;
        private bool _beMoved;
        private double _beTriggerPrice;
        private double _entryPriceLive;
        private double _slDistanceLive;
        private DateTime _windowCloseTime;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Description = "Modulo de execucao do EA_KMACD: recebe pacotes via socket do motor logico Python e executa (limit + OCO nativo).";
                Name = "EA_KMACD_Executor";
                Calculate = Calculate.OnEachTick;   // precisa de granularidade de tick pro BE e pro cancelamento por BE-virtual
                EntriesPerDirection = 1;
                EntryHandling = EntryHandling.AllEntries;
                IsUnmanaged = false;
                BarsRequiredToTrade = 1;
            }
            else if (State == State.DataLoaded)
            {
                StartListener();
            }
            else if (State == State.Terminated)
            {
                StopListener();
            }
        }

        // ---------------------------------------------------------------
        // Socket listener numa thread separada - so ENFILEIRA o pacote.
        // Quem manda ordem pra corretora e sempre a thread principal
        // (OnBarUpdate), nunca a thread do socket.
        // ---------------------------------------------------------------
        private void StartListener()
        {
            _running = true;
            _listenerThread = new Thread(ListenLoop) { IsBackground = true };
            _listenerThread.Start();
        }

        private void StopListener()
        {
            _running = false;
            try { _listener?.Stop(); } catch { }
        }

        private void ListenLoop()
        {
            try
            {
                _listener = new TcpListener(IPAddress.Loopback, ListenPort);
                _listener.Start();
                while (_running)
                {
                    using (TcpClient client = _listener.AcceptTcpClient())
                    using (NetworkStream stream = client.GetStream())
                    using (System.IO.StreamReader reader = new System.IO.StreamReader(stream, Encoding.UTF8))
                    {
                        string line = reader.ReadLine();
                        if (string.IsNullOrWhiteSpace(line)) continue;
                        try
                        {
                            OrderPackage pkg = JsonConvert.DeserializeObject<OrderPackage>(line);
                            _incoming.Enqueue(pkg);
                        }
                        catch (Exception ex)
                        {
                            Print("EA_KMACD_Executor: falha ao parsear pacote JSON - " + ex.Message);
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                if (_running) Print("EA_KMACD_Executor: listener encerrado - " + ex.Message);
            }
        }

        // ---------------------------------------------------------------
        // Loop principal (roda a cada tick)
        // ---------------------------------------------------------------
        protected override void OnBarUpdate()
        {
            if (BarsInProgress != 0) return;

            if (_state == ExecState.Idle && _incoming.TryDequeue(out OrderPackage pkg))
                TrySubmitEntry(pkg);

            if (_state == ExecState.PendingLimit)
                MonitorPending();

            if (_state == ExecState.PositionOpen)
                MonitorPosition();

            CheckWindowClose();
        }

        // ---------------------------------------------------------------
        // Recebe o pacote -> refaz o calculo de risco/lote com o PointValue
        // REAL do instrumento (secao 6: validacao final e responsabilidade
        // do NinjaTrader, nao confia soh no N sugerido pelo Python).
        // ---------------------------------------------------------------
        private void TrySubmitEntry(OrderPackage pkg)
        {
            double pointValue = Instrument.MasterInstrument.PointValue;
            double riskPerContract = pkg.sl_distance * pointValue;

            // [AUDITORIA - bug corrigido] a versao anterior buscava N com um
            // loop `while (totalRisk < min && totalRisk <= max) n++;` - se
            // riskPerContract fosse <= 0 (PointValue vindo 0/invalido, ou
            // sl_distance <= 0), totalRisk nunca sairia de 0 e o loop
            // rodaria pra sempre, travando a thread da estrategia. Troquei
            // pelo mesmo calculo direto (ceil/floor) usado no lado Python.
            if (riskPerContract <= 0)
            {
                Print("EA_KMACD_Executor: sinal descartado - risco por contrato invalido (PointValue ou sl_distance <= 0)");
                return;
            }

            const double eps = 1e-9;
            int n = Math.Max(1, (int)Math.Ceiling(RiskMinUsd / riskPerContract - eps));
            int nMax = (int)Math.Floor(RiskMaxUsd / riskPerContract + eps);

            if (n > nMax)
            {
                Print(string.Format(
                    "EA_KMACD_Executor: sinal descartado na validacao final (risco/contrato real={0:0.00}, nenhum N cabe em [{1}-{2}])",
                    riskPerContract, RiskMinUsd, RiskMaxUsd));
                return;
            }

            double totalRisk = n * riskPerContract;

            _pendingPackage = pkg;
            _pendingSubmittedBar = CurrentBar;
            _beMoved = false;
            _entryPriceLive = pkg.entry_price;
            _slDistanceLive = pkg.sl_distance;
            _beTriggerPrice = pkg.signal == "BUY"
                ? pkg.entry_price + pkg.be_trigger_r * pkg.sl_distance
                : pkg.entry_price - pkg.be_trigger_r * pkg.sl_distance;

            DateTime parsedWindowClose;
            _windowCloseTime = DateTime.TryParse(pkg.window_close_time, out parsedWindowClose)
                ? parsedWindowClose
                : Time[0].Date.AddHours(15); // fallback de seguranca (15:00) se o parse falhar

            if (pkg.signal == "BUY")
                _entryOrder = EnterLongLimit(0, true, n, pkg.entry_price, SignalName);
            else if (pkg.signal == "SELL")
                _entryOrder = EnterShortLimit(0, true, n, pkg.entry_price, SignalName);
            else
                return;

            _state = ExecState.PendingLimit;
        }

        // ---------------------------------------------------------------
        // Ordem ainda pendente: cancela por BE-virtual, expiracao ou janela
        // ---------------------------------------------------------------
        private void MonitorPending()
        {
            bool isBuy = _pendingPackage.signal == "BUY";
            double refPrice = isBuy ? GetCurrentBid() : GetCurrentAsk();
            bool reachedBeVirtual = isBuy ? refPrice >= _beTriggerPrice : refPrice <= _beTriggerPrice;

            if (reachedBeVirtual)
            {
                CancelPending("BE virtual atingido antes do fill");
                return;
            }

            if (CurrentBar - _pendingSubmittedBar >= ExpirationCandles)
            {
                CancelPending("expiracao temporal (" + ExpirationCandles + " candles)");
            }
        }

        private void CancelPending(string motivo)
        {
            Print("EA_KMACD_Executor: cancelando ordem pendente - " + motivo);
            if (_entryOrder != null) CancelOrder(_entryOrder);
            ResetState();
        }

        // ---------------------------------------------------------------
        // Posicao aberta: move SL pra BE quando atinge +BE_R (monitorado
        // a cada tick, sob controle do NinjaTrader)
        // ---------------------------------------------------------------
        private void MonitorPosition()
        {
            if (_beMoved) return;

            bool isBuy = Position.MarketPosition == MarketPosition.Long;
            double refPrice = isBuy ? GetCurrentBid() : GetCurrentAsk();
            bool reachedBe = isBuy ? refPrice >= _beTriggerPrice : refPrice <= _beTriggerPrice;

            if (reachedBe)
            {
                SetStopLoss(SignalName, CalculationMode.Price, _entryPriceLive, false);
                _beMoved = true;
                Print("EA_KMACD_Executor: BE acionado - SL movido para o entry (" + _entryPriceLive + ")");
            }
        }

        // ---------------------------------------------------------------
        // Fim de janela (15:00): cancela pendente OU fecha posicao a mercado
        // (checado independente do Python, como redundancia de seguranca)
        // ---------------------------------------------------------------
        private void CheckWindowClose()
        {
            if (_state == ExecState.Idle) return;
            if (Time[0] < _windowCloseTime) return;

            if (_state == ExecState.PendingLimit)
            {
                CancelPending("fim de janela (15:00)");
            }
            else if (_state == ExecState.PositionOpen)
            {
                Print("EA_KMACD_Executor: fim de janela - fechando posicao a mercado");
                if (Position.MarketPosition == MarketPosition.Long)
                    ExitLong(SignalName);
                else if (Position.MarketPosition == MarketPosition.Short)
                    ExitShort(SignalName);
            }
        }

        // ---------------------------------------------------------------
        // Callbacks nativos do NinjaScript
        // ---------------------------------------------------------------
        protected override void OnOrderUpdate(Order order, double limitPrice, double stopPrice, int quantity,
            int filled, double averageFillPrice, NinjaTrader.Cbi.OrderState orderState, DateTime time,
            ErrorCode error, string comment)
        {
            if (order.Name != SignalName) return;

            // [AUDITORIA] incluido PartFilled - a versao anterior so montava
            // o OCO em Filled (preenchimento total). Numa execucao parcial
            // (liquidez insuficiente pro lote inteiro no momento), o estado
            // ficava preso em PendingLimit sem TP/SL nenhum ate (se algum
            // dia) vir um Filled completo depois.
            bool gotFilled = orderState == NinjaTrader.Cbi.OrderState.Filled
                              || orderState == NinjaTrader.Cbi.OrderState.PartFilled;

            if (gotFilled && _state == ExecState.PendingLimit)
            {
                double tpPrice = _pendingPackage.signal == "BUY"
                    ? _entryPriceLive + _pendingPackage.tp_r * _slDistanceLive
                    : _entryPriceLive - _pendingPackage.tp_r * _slDistanceLive;

                SetProfitTarget(SignalName, CalculationMode.Price, tpPrice);
                SetStopLoss(SignalName, CalculationMode.Price, _pendingPackage.sl_price, false);

                _state = ExecState.PositionOpen;
            }
            else if (orderState == NinjaTrader.Cbi.OrderState.Cancelled
                     || orderState == NinjaTrader.Cbi.OrderState.Rejected)
            {
                if (_state == ExecState.PendingLimit)
                    ResetState();
            }
        }

        protected override void OnPositionUpdate(Position position, double averagePrice, int quantity,
            MarketPosition marketPosition)
        {
            if (marketPosition == MarketPosition.Flat && _state == ExecState.PositionOpen)
            {
                Print("EA_KMACD_Executor: posicao encerrada (TP/SL/fechamento manual)");
                ResetState();
            }
        }

        private void ResetState()
        {
            _state = ExecState.Idle;
            _pendingPackage = null;
            _entryOrder = null;
            _beMoved = false;
        }

        // ---------------------------------------------------------------
        // Formato do pacote recebido (tem que bater com send_order_package
        // no lado Python)
        // ---------------------------------------------------------------
        public class OrderPackage
        {
            public string signal { get; set; }
            public double entry_price { get; set; }
            public double sl_price { get; set; }
            public double sl_distance { get; set; }
            public int contracts { get; set; }
            public double risk_per_contract_usd { get; set; }
            public double total_risk_usd { get; set; }
            public double tp_r { get; set; }
            public double be_trigger_r { get; set; }
            public int expiration_candles { get; set; }
            public string created_time { get; set; }
            public string window_close_time { get; set; }
        }
    }
}
