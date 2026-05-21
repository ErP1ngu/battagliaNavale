"""
server.py - Server TCP per la Battaglia Navale.

Gestisce:
  - Accettazione di esattamente 2 client in sequenza.
  - Fase di handshake (nomi dei giocatori).
  - Fase di posizionamento navi (raccolta e validazione).
  - Fase di gioco (gestione turni, verifica colpi, condizione di vittoria).
  - Chat integrata (inoltro messaggi tra i client).
  - Gestione della disconnessione improvvisa (senza crash).
  - Salvataggio delle statistiche al termine della partita.

Utilizzo:
    python server.py [--host HOST] [--port PORT]
"""

import socket
import threading
import argparse
import logging
import sys

import protocol as P
import stats
from game_logic import (
    FLEET_CONFIG, GRID_SIZE, validate_ship_placement,
    MISS, HIT, SUNK
)

# ---------------------------------------------------------------------------
# Configurazione logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [SERVER] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("server")

# ---------------------------------------------------------------------------
# Costanti
# ---------------------------------------------------------------------------
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 5555
FLEET = [{"name": n, "size": s} for n, s in FLEET_CONFIG]


# ---------------------------------------------------------------------------
# Classe che gestisce una sessione di gioco completa tra 2 client
# ---------------------------------------------------------------------------

class GameSession:
    """
    Gestisce l'intera sessione di gioco tra due client connessi.
    Viene eseguita in un thread dedicato per ogni coppia di giocatori.
    """

    def __init__(self, conn0: socket.socket, addr0, conn1: socket.socket, addr1):
        self.conns  = [conn0, conn1]
        self.addrs  = [addr0, addr1]
        self.names  = ["", ""]
        self.boards = [None, None]  # Board di ogni giocatore (con le loro navi)
        self.files  = [conn0.makefile("r", encoding="utf-8"),
                       conn1.makefile("r", encoding="utf-8")]
        self.lock   = threading.Lock()  # per l'accesso concorrente ai socket

    # ------------------------------------------------------------------
    # Invio / ricezione
    # ------------------------------------------------------------------

    def send(self, idx: int, msg: dict) -> bool:
        """Invia un messaggio al client `idx`. Restituisce False in caso di errore."""
        try:
            self.conns[idx].sendall(P.encode(msg))
            return True
        except OSError:
            return False

    def recv(self, idx: int) -> dict | None:
        """
        Riceve un messaggio dal client `idx`.
        Restituisce None se la connessione è chiusa o il messaggio non è valido.
        """
        try:
            line = self.files[idx].readline()
            if not line:
                return None
            return P.decode(line)
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------------
    # Fase 1: Handshake
    # ------------------------------------------------------------------

    def phase_hello(self) -> bool:
        """
        Raccoglie i nomi dei due giocatori.
        Restituisce False se uno dei client si disconnette.
        """
        for i in range(2):
            msg = self.recv(i)
            if msg is None or msg.get("type") != P.MsgType.HELLO:
                log.warning("Client %s: atteso HELLO, ricevuto %s", self.addrs[i], msg)
                return False
            self.names[i] = msg.get("name", f"Player{i+1}")
            log.info("Giocatore %d: '%s' da %s", i+1, self.names[i], self.addrs[i])

        return True

    # ------------------------------------------------------------------
    # Fase 2: Posizionamento navi
    # ------------------------------------------------------------------

    def phase_placement(self) -> bool:
        """
        Invia la richiesta di posizionamento a entrambi i client in parallelo,
        raccoglie le risposte e le valida.
        Restituisce False se un client si disconnette o invia dati non validi.
        """
        # Invia PLACE_SHIPS a entrambi
        for i in range(2):
            self.send(i, P.make_place_ships(GRID_SIZE, FLEET))

        results   = [None, None]
        errors    = [None, None]

        def collect(idx):
            msg = self.recv(idx)
            if msg is None or msg.get("type") != "PLACE_SHIPS_RESPONSE":
                errors[idx] = "Risposta non valida"
                return
            ok, reason, board = validate_ship_placement(
                msg.get("ships", []), GRID_SIZE, FLEET
            )
            if not ok:
                errors[idx] = reason
            else:
                results[idx] = board

        threads = [threading.Thread(target=collect, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # Feedback ai client
        for i in range(2):
            if errors[i]:
                log.warning("Posizionamento non valido per '%s': %s", self.names[i], errors[i])
                self.send(i, P.make_ships_err(errors[i]))
                # Notifica l'altro
                self.send(1 - i, P.make_error("L'avversario ha inviato un posizionamento non valido."))
                return False
            self.send(i, P.make_ships_ok())

        self.boards[0], self.boards[1] = results[0], results[1]
        log.info("Posizionamento completato per entrambi i giocatori.")
        return True

    # ------------------------------------------------------------------
    # Fase 3: Gioco
    # ------------------------------------------------------------------

    def phase_game(self) -> None:
        """
        Loop principale del gioco: gestisce i turni, verifica i colpi,
        rileva la vittoria e invia le notifiche appropriate.
        """
        # Chi inizia (indice 0 = primo connesso)
        current = 0
        self.send(0, P.make_start(self.names[1], first=True))
        self.send(1, P.make_start(self.names[0], first=False))

        log.info("Partita iniziata: '%s' vs '%s'", self.names[0], self.names[1])

        while True:
            opponent = 1 - current
            self.send(current,  P.make_your_turn())
            self.send(opponent, P.make_wait_turn())

            # Attendi il colpo dal giocatore di turno
            msg = self._wait_fire_or_chat(current, opponent)
            if msg is None:
                # Disconnessione
                self._handle_disconnect(current)
                return

            row = msg["row"]
            col = msg["col"]
            log.info("'%s' spara su (%d,%d)", self.names[current], row, col)

            # Elabora il colpo sulla griglia dell'avversario
            result, ship = self.boards[opponent].receive_shot(row, col)

            sunk_name  = ship.name  if result == SUNK else None
            sunk_cells = [list(c) for c in ship.cells] if result == SUNK else None

            # Invia risultato all'attaccante
            self.send(current, P.make_fire_result(row, col, result, sunk_name, sunk_cells))
            # Informa il difensore
            self.send(opponent, P.make_opponent_fire(row, col, result, sunk_name, sunk_cells))

            log.info("Risultato: %s%s", result, f" ({sunk_name})" if sunk_name else "")

            # Verifica vittoria
            if self.boards[opponent].all_sunk():
                winner = self.names[current]
                loser  = self.names[opponent]
                log.info("'%s' ha vinto!", winner)
                self.send(current,  P.make_win(f"Hai affondato tutta la flotta di {loser}!"))
                self.send(opponent, P.make_lose(f"{winner} ha affondato tutta la tua flotta!"))
                # Salva statistiche
                stats.record_win(winner)
                stats.record_loss(loser)
                return

            # Passa il turno
            current = opponent

    # ------------------------------------------------------------------
    # Helper per attendere FIRE o CHAT
    # ------------------------------------------------------------------

    def _wait_fire_or_chat(self, current: int, opponent: int) -> dict | None:
        """
        Attende un messaggio FIRE dal giocatore di turno.
        I messaggi CHAT vengono inoltrati all'avversario senza interrompere l'attesa.
        Restituisce None in caso di disconnessione.
        """
        while True:
            msg = self.recv(current)
            if msg is None:
                return None
            mtype = msg.get("type")
            if mtype == P.MsgType.FIRE:
                return msg
            if mtype == P.MsgType.CHAT:
                # Inoltro chat
                self.send(opponent, P.make_chat_msg(self.names[current], msg.get("text", "")))
            # Ignora altri tipi di messaggio inattesi

    # ------------------------------------------------------------------
    # Gestione disconnessione
    # ------------------------------------------------------------------

    def _handle_disconnect(self, disconnected_idx: int) -> None:
        """Notifica il giocatore rimasto che l'avversario si è disconnesso."""
        name      = self.names[disconnected_idx]
        other_idx = 1 - disconnected_idx
        log.warning("'%s' si è disconnesso durante la partita.", name)
        self.send(other_idx, P.make_disconnect(name))
        self.send(other_idx, P.make_win("L'avversario si è disconnesso. Hai vinto!"))
        stats.record_win(self.names[other_idx])

    # ------------------------------------------------------------------
    # Entry point del thread
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Esegue l'intera sessione di gioco."""
        try:
            # Handshake
            if not self.phase_hello():
                return

            # Notifica attesa a entrambi i client
            self.send(0, P.make_wait())
            self.send(1, P.make_wait())

            # Posizionamento navi
            if not self.phase_placement():
                return

            # Loop di gioco
            self.phase_game()

        except Exception as e:
            log.exception("Errore imprevisto nella sessione: %s", e)
        finally:
            for i in range(2):
                try:
                    self.conns[i].close()
                except OSError:
                    pass
            log.info("Sessione terminata: '%s' vs '%s'", self.names[0], self.names[1])


# ---------------------------------------------------------------------------
# Server principale
# ---------------------------------------------------------------------------

class BattleshipServer:
    """
    Server TCP che accetta coppie di client e avvia una GameSession per ognuna.
    Supporta più partite simultanee (una per ogni coppia).
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.host    = host
        self.port    = port
        self.running = False

    def start(self) -> None:
        """Avvia il server in ascolto."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(10)
        self.running = True
        log.info("Server in ascolto su %s:%d", self.host, self.port)

        waiting: list = []  # client in attesa di avversario: [(conn, addr)]

        try:
            while self.running:
                try:
                    conn, addr = srv.accept()
                except OSError:
                    break
                log.info("Nuova connessione da %s", addr)
                waiting.append((conn, addr))

                if len(waiting) >= 2:
                    (c0, a0), (c1, a1) = waiting.pop(0), waiting.pop(0)
                    session = GameSession(c0, a0, c1, a1)
                    t = threading.Thread(target=session.run, daemon=True)
                    t.start()
                    log.info("Sessione avviata tra %s e %s", a0, a1)

        except KeyboardInterrupt:
            log.info("Interruzione da tastiera.")
        finally:
            srv.close()
            log.info("Server chiuso.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(description="Server Battaglia Navale TCP")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Indirizzo di bind")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Porta TCP")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    BattleshipServer(args.host, args.port).start()
