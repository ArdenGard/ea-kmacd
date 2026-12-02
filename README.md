# EA KMACD

Protótipo experimental de um sistema de trading automatizado por Expert Advisor (EA), desenvolvido para testes e simulação.

O motor em Python calcula sinais com SMA e MACD e aplica regras de risco e gestão de ordens. Um módulo em C# (NinjaScript) integra a execução ao NinjaTrader por socket. O modo de simulação registra as operações em SQLite.

## Estrutura

```
ea_kmacd_project/
├── ea_kmacd/
│   ├── config.py         # todos os parametros num so lugar (com validacao de sanidade)
│   ├── candle.py         # Candle (com validacao de OHLC), Signal, OrderState, CloseReason
│   ├── sma.py            # Media Movel Simples
│   ├── macd.py           # EMA (semeada por SMA) + MACD (histograma)
│   ├── strategy.py       # secoes 2 e 3: filtro de doji + regras de sinal
│   ├── risk_manager.py   # secao 4: buffer de SL, busca de N contratos (O(1)), trava diaria
│   ├── trade_manager.py  # secao 5: maquina de estados da ordem
│   ├── engine.py         # orquestrador geral (EAKMacdEngine)
│   ├── bridge.py         # envio do pacote pro NinjaTrader via socket
│   ├── trade_log.py      # registro de trades em SQLite (usado pelo simulador)
│   ├── simulate.py       # modo de simulacao - NUNCA envia ordem real
│   └── main.py           # demo executavel de ponta a ponta
├── tests/
│   └── test_engine.py    # 25 testes (indicadores, doji, risco/lote, ordem, trava diaria, regressoes)
├── ninjatrader/
│   └── EA_KMACD_Executor.cs   # secao 6: modulo de execucao (limit + OCO nativo)
├── requirements.txt
└── README.md
```

## Rodando

```bash
pip install pytest             # unica dependencia (so pra rodar os testes)

python -m pytest tests/ -v     # 25 testes
python -m ea_kmacd.main        # demo de ponta a ponta (aquecimento -> sinal -> fill -> BE -> TP)
```

## Modo de simulação (sem mandar ordem real)

`simulate.py` roda o motor lógico normalmente, mas **nunca chama
`bridge.send_order_package`** — cada trade fechado (execução, cancelamento,
resultado) é gravado num banco SQLite local em vez de ser enviado pro
NinjaTrader.

```bash
# com dado sintetico, so pra ver o pipeline funcionando
python -m ea_kmacd.simulate --demo

# com historico real (CSV com colunas: time,open,high,low,close)
python -m ea_kmacd.simulate --csv dados_xauusd_m1.csv --point-value 10 --db resultados.db
```

Isso imprime um resumo (sinais gerados, trades executados, win rate,
resultado total em R) e grava tudo na tabela `trades` do SQLite:

| coluna | conteúdo |
|---|---|
| `signal` | BUY ou SELL |
| `entry_time` / `close_time` | horário do candle de sinal e do candle que fechou/cancelou |
| `entry_price`, `sl_price`, `contracts` | dados da ordem |
| `close_reason` | WIN / LOSS / BREAKEVEN / FECHADO_FIM_DE_JANELA / CANCELADA_* |
| `result_r` | resultado em múltiplos de R — `NULL` se a ordem foi cancelada ainda pendente (nunca executou) |

Dá pra consultar com qualquer cliente SQLite (`sqlite3 resultados.db`,
DB Browser for SQLite, pandas via `pd.read_sql`, etc).

## Como plugar no bridge ao vivo

```python
from ea_kmacd import EAKMacdEngine, send_order_package, Candle

engine = EAKMacdEngine(point_value=SEU_VALOR_DE_PONTO_REAL)

pacote = engine.on_bar_close(candle)   # chamar a cada fechamento de M1
if pacote:
    send_order_package(pacote, host="127.0.0.1", port=5555)
```

O lado `ninjatrader/EA_KMACD_Executor.cs` escuta nessa porta, refaz a
validação final de risco com o `PointValue` real do instrumento, manda a
limit e gerencia o OCO nativo (TP fixo + SL que move pra BE a cada tick).

## Auditoria desta versão (bugs corrigidos e otimizações)

Pedido explícito de revisão completa — aqui está o que mudou e por quê,
arquivo por arquivo:

**`macd.py`** — a EMA era semeada com o primeiro valor bruto recebido, e
um contador manual (`_warmup`) decidia quando o histograma "valia".
Matematicamente o histograma só fica pronto em `max(fast,slow)+signal-1`
candles, não `+signal` — o contador antigo tinha 1 candle de aquecimento
a mais que o necessário. Troquei pra semear cada EMA com a **média simples**
dos primeiros `period` valores (prática padrão) e deixar o próprio
encadeamento de `None` se propagar — sem contador manual pra manter
sincronizado.

**`risk_manager.py`** — a busca do número de contratos incrementava N
num loop `while True`. Se `risk_per_contract` fosse `0` ou negativo
(`POINT_VALUE_USD` mal configurado, por exemplo), o **loop nunca
terminava** — o motor travaria a primeira vez que um sinal aparecesse
nessa condição. Troquei por cálculo direto (`ceil`/`floor`), O(1) em vez
de O(N), com uma tolerância numérica pra não perder a borda exata da
banda por erro de ponto flutuante, e uma guarda explícita contra risco
por contrato inválido.

**`trade_manager.py`** — este foi o bug mais sério: a ordem verificava
"BE virtual atingido antes do fill" **antes** de verificar se a ordem
tinha preenchido naquele mesmo candle. Um candle largo o suficiente pra
preencher a limit E alcançar o gatilho de BE no mesmo minuto era
**cancelado como se nunca tivesse sido preenchido** — descartando um
trade que na verdade entrou (e já tinha ido a favor). Troquei a ordem:
agora verifica o fill primeiro; se preencheu, resolve esse mesmo candle
contra as regras de ordem executada antes de considerar qualquer
cancelamento. Também troquei os motivos de fechamento de strings soltas
pra um enum (`CloseReason`), pra evitar erro de digitação.

**`engine.py`** — de tabela, a correção acima também consertava um
segundo problema: o saldo diário só era atualizado comparando o estado
"antes" e "depois" de uma chamada a `update()`. Com um trade indo de
pendente a fechado numa única chamada (o caso acima), o "antes" ficava
registrado como pendente e o resultado **nunca entrava no saldo do dia**
— mesmo sendo um trade real com resultado real. Troquei pra confiar em
`result_r is not None` (só vem preenchido quando a ordem de fato
executou). Além disso, o motor guardava três listas que só cresciam
(histórico completo de candles, SMA e MACD) — rodando ao vivo por meses
isso é memória desperdiçada à toa; troquei por um contador simples e um
buffer de tamanho fixo (só os últimos 2 valores de MACD, que é tudo que
a regra de sinal precisa).

**`candle.py`** — adicionei validação de OHLC (`high >= low`, `open` e
`close` dentro do range) na criação do candle. Nunca deveria receber dado
inválido, mas se um bug no leitor de candles algum dia gerar um candle
corrompido, é melhor falhar na hora do que gerar um sinal fantasma em
cima dele.

**`bridge.py`** — uma falha de conexão (NinjaTrader fechado, porta
errada) subia como exceção não tratada, podendo derrubar o processo
inteiro por causa de um sinal que não foi entregue. Agora loga o erro e
retorna `False` em vez de propagar.

**`sma.py`** — validação de `period >= 1` na construção.

**`ninjatrader/EA_KMACD_Executor.cs`** — mesmo bug de loop infinito do
`risk_manager.py` estava presente aqui também (busca de N contratos com
`while`); apliquei a mesma correção. Também passei a tratar
`PartFilled` (execução parcial) além de `Filled` ao montar o OCO — antes,
uma execução parcial deixava a ordem presa em "pendente" sem stop nem
alvo até (se algum dia) vir um fill completo.

Todos os 25 testes automatizados passam depois dessas mudanças
(`python -m pytest tests/ -v`), incluindo dois testes de regressão
específicos pro bug do `trade_manager.py` (um confirmando que o cenário
"preenche e atinge BE no mesmo candle" não é mais cancelado por engano, e
outro confirmando que o resultado desse trade entra corretamente no
saldo diário).

**O que eu não pude testar**: o `.cs` não compila aqui (sem NinjaTrader
no ambiente) — revisei a lógica manualmente, mas roda num Sim/Playback
antes de conta real.

## O que NÃO está incluído

- **Leitura de candles ao vivo**: o motor espera receber objetos `Candle`
  já prontos. Como o NinjaTrader entrega isso pro Python no seu setup
  atual eu não sei — é só plugar na entrada do `on_bar_close` (ou do
  `simulate.py`, se quiser rodar em modo "paper" ao vivo em vez de só
  backtest via CSV).
- **Compilação/teste do `.cs` num NinjaTrader real** (ver acima).

## Pontos de interpretação (confirma se bateu)

1. **SMA20 vs Filtro de Kalman** — implementei a regra de pullback com a
   SMA20 pura, exatamente como a especificação escreveu. Se a ideia for
   usar o Kalman aqui, é só trocar o valor que alimenta `sma20_1` em
   `strategy.detect_signal` — a função não muda.
2. **"Pontos" = múltiplos de R** — tratei o TP (+2.5), o gatilho de BE
   (+1.5) e o SL (-1.0) como múltiplos da distância de SL de cada trade,
   não pontos fixos de preço (é a única leitura compatível com o buffer
   de SL variável, que é 10% da amplitude de cada candle de sinal).
3. **Busca de N contratos** — busca genérica (menor N≥1 com risco total
   em [$40, $55]), não uma checagem restrita a N=1.
4. **MACD 12/26/9** — a especificação não define os períodos; assumi o
   padrão de mercado. Ajusta em `config.py` se usa outro.
5. **SL e TP no mesmo candle** — se acontecer dos dois serem tocados no
   mesmo candle M1, o motor fecha priorizando o SL — mais conservador.
6. **`POINT_VALUE_USD`** é um placeholder em `config.py` — o valor real
   e autoritativo é validado do lado do NinjaTrader
   (`Instrument.MasterInstrument.PointValue`).
