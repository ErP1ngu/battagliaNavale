"""
protocol.py - Protocollo applicativo per la Battaglia Navale TCP.

Tutti i messaggi vengono scambiati come oggetti JSON codificati in UTF-8,
terminati dal carattere newline '\n' (framing).

Formato generale:
    {"type": "<MSG_TYPE>", ...campi specifici...}

Tipi di messaggi definiti come costanti di classe.
"""

import json


# ---------------------------------------------------------------------------
# Costanti dei tipi di messaggio
# ---------------------------------------------------------------------------

class MsgType:
    # Handshake
    HELLO        = "HELLO"        # client → server: annuncio del nome
    WAIT         = "WAIT"         # server → client: in attesa dell'avversario
    START        = "START"        # server → client: partita iniziata
    YOUR_TURN    = "YOUR_TURN"    # server → client: tocca a te sparare
    WAIT_TURN    = "WAIT_TURN"    # server → client: aspetta il tuo turno

    # Posizionamento navi
    PLACE_SHIPS  = "PLACE_SHIPS"  # server → client: invia il tuo posizionamento
    SHIPS_OK     = "SHIPS_OK"     # server → client: posizionamento accettato
    SHIPS_ERR    = "SHIPS_ERR"    # server → client: posizionamento non valido

    # Gioco
    FIRE         = "FIRE"         # client → server: coordinate del colpo
    FIRE_RESULT  = "FIRE_RESULT"  # server → client: risultato del colpo
    OPPONENT_FIRE= "OPPONENT_FIRE"# server → client: l'avversario ha sparato

    # Chat
    CHAT         = "CHAT"         # bidirezionale: messaggio di chat
    CHAT_MSG     = "CHAT_MSG"     # server → client: messaggio chat dell'avversario

    # Fine partita
    WIN          = "WIN"          # server → client: hai vinto
    LOSE         = "LOSE"         # server → client: hai perso

    # Errori / disconnessione
    ERROR        = "ERROR"        # generico errore
    DISCONNECT   = "DISCONNECT"   # notifica disconnessione avversario


# ---------------------------------------------------------------------------
# Builder: funzioni per costruire i messaggi
# ---------------------------------------------------------------------------

def make_hello(name: str) -> dict:
    return {"type": MsgType.HELLO, "name": name}

def make_wait() -> dict:
    return {"type": MsgType.WAIT}

def make_start(opponent: str, first: bool) -> dict:
    return {"type": MsgType.START, "opponent": opponent, "first": first}

def make_place_ships(grid_size: int, fleet: list) -> dict:
    """
    grid_size: dimensione della griglia (es. 10)
    fleet: lista di dict {"name": str, "size": int}
    """
    return {"type": MsgType.PLACE_SHIPS, "grid_size": grid_size, "fleet": fleet}

def make_ships_ok() -> dict:
    return {"type": MsgType.SHIPS_OK}

def make_ships_err(reason: str) -> dict:
    return {"type": MsgType.SHIPS_ERR, "reason": reason}

def make_your_turn() -> dict:
    return {"type": MsgType.YOUR_TURN}

def make_wait_turn() -> dict:
    return {"type": MsgType.WAIT_TURN}

def make_fire(row: int, col: int) -> dict:
    return {"type": MsgType.FIRE, "row": row, "col": col}

def make_fire_result(row: int, col: int, result: str, sunk_name: str = None, sunk_cells: list = None) -> dict:
    """
    result: "miss" | "hit" | "sunk"
    sunk_name: nome della nave affondata (solo se result=="sunk")
    sunk_cells: lista di [row, col] delle celle della nave affondata
    """
    msg = {"type": MsgType.FIRE_RESULT, "row": row, "col": col, "result": result}
    if sunk_name:
        msg["sunk_name"] = sunk_name
    if sunk_cells:
        msg["sunk_cells"] = sunk_cells
    return msg

def make_opponent_fire(row: int, col: int, result: str, sunk_name: str = None, sunk_cells: list = None) -> dict:
    msg = {"type": MsgType.OPPONENT_FIRE, "row": row, "col": col, "result": result}
    if sunk_name:
        msg["sunk_name"] = sunk_name
    if sunk_cells:
        msg["sunk_cells"] = sunk_cells
    return msg

def make_chat(text: str) -> dict:
    return {"type": MsgType.CHAT, "text": text}

def make_chat_msg(sender: str, text: str) -> dict:
    return {"type": MsgType.CHAT_MSG, "sender": sender, "text": text}

def make_win(reason: str = "") -> dict:
    return {"type": MsgType.WIN, "reason": reason}

def make_lose(reason: str = "") -> dict:
    return {"type": MsgType.LOSE, "reason": reason}

def make_error(reason: str) -> dict:
    return {"type": MsgType.ERROR, "reason": reason}

def make_disconnect(name: str) -> dict:
    return {"type": MsgType.DISCONNECT, "name": name}


# ---------------------------------------------------------------------------
# Serializzazione / deserializzazione
# ---------------------------------------------------------------------------

def encode(msg: dict) -> bytes:
    """Serializza un messaggio dict in bytes pronti per l'invio (con \n finale)."""
    return (json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8")

def decode(raw: str) -> dict:
    """Deserializza una stringa JSON in dict."""
    return json.loads(raw.strip())
