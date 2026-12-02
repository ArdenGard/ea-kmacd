"""
bridge.py
=========
Envio do pacote de ordem pro NinjaTrader via socket TCP (uma conexao
curta por pacote: conecta, manda uma linha JSON, fecha). Ajusta
host/porta/formato pro bridge que voce ja usa no EA_KMACD se for
diferente.

[AUDITORIA] Antes, uma falha de conexao (NinjaTrader fechado, porta
errada, timeout) subia como excecao nao tratada - o que, dependendo de
onde isso e chamado no seu loop ao vivo, pode derrubar o processo
inteiro por causa de UM sinal que nao conseguiu ser entregue. Agora a
funcao devolve True/False e loga o erro, deixando o chamador decidir o
que fazer (tentar de novo, alertar, etc.) em vez de estourar.
"""

import json
import logging
import socket

logger = logging.getLogger(__name__)


def send_order_package(package: dict, host: str = "127.0.0.1", port: int = 5555, timeout: float = 2.0) -> bool:
    """Retorna True se o pacote foi enviado com sucesso, False se falhou
    (loga o motivo em vez de propagar a excecao)."""
    message = json.dumps(package) + "\n"
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(message.encode("utf-8"))
        return True
    except OSError as exc:
        logger.error("Falha ao enviar pacote pro NinjaTrader (%s:%s): %s", host, port, exc)
        return False
