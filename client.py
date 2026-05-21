"""
client.py - Client TCP con GUI Tkinter per la Battaglia Navale.

Architettura:
  - NetworkThread: thread dedicato alla ricezione dei messaggi TCP.
  - BattleshipClient: classe principale che gestisce la GUI e la logica client.

Schermate:
  1. Login      - inserimento nome e coordinate del server
  2. Placement  - drag/click per posizionare le navi
  3. Game       - griglia di gioco + chat
  4. End        - risultato finale + statistiche

Utilizzo:
    python client.py [--host HOST] [--port PORT]
"""

import socket
import threading
import queue
import argparse
import tkinter as tk
from tkinter import ttk, messagebox, font as tkfont
from typing import Optional, List, Tuple

import protocol as P
import stats as Stats
from game_logic import FLEET_CONFIG, GRID_SIZE, Board, MISS, HIT, SUNK

# ---------------------------------------------------------------------------
# Palette colori
# ---------------------------------------------------------------------------
C = {
    "bg":       "#0a0e1a",
    "panel":    "#111827",
    "border":   "#1e3a5f",
    "accent":   "#00d4ff",
    "accent2":  "#ff6b35",
    "water":    "#0d2137",
    "water_h":  "#1a3a5c",
    "miss":     "#4a5568",
    "hit":      "#f6ad55",
    "sunk":     "#fc5c7d",
    "ship":     "#48bb78",
    "ship_h":   "#68d391",
    "text":     "#e2e8f0",
    "text_dim": "#718096",
    "green":    "#48bb78",
    "red":      "#fc5c7d",
    "yellow":   "#f6e05e",
    "white":    "#ffffff",
    "fog":      "#1a2744",
}

CELL_SIZE   = 42
GRID_OFFSET = 2   # spessore bordo griglia

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5555


# ---------------------------------------------------------------------------
# Thread di rete
# ---------------------------------------------------------------------------

class NetworkThread(threading.Thread):
    """
    Thread dedicato alla ricezione dei messaggi dal server.
    Inserisce ogni messaggio in una coda thread-safe.
    """

    def __init__(self, conn: socket.socket, msg_queue: queue.Queue):
        super().__init__(daemon=True)
        self.conn  = conn
        self.queue = msg_queue
        self.file  = conn.makefile("r", encoding="utf-8")

    def run(self):
        try:
            for line in self.file:
                line = line.strip()
                if line:
                    try:
                        msg = P.decode(line)
                        self.queue.put(msg)
                    except ValueError:
                        pass
        except OSError:
            pass
        finally:
            self.queue.put({"type": "__DISCONNECTED__"})


# ---------------------------------------------------------------------------
# Widget griglia
# ---------------------------------------------------------------------------

class GridWidget(tk.Canvas):
    """
    Canvas che disegna una griglia di gioco N×N.
    Gestisce la visualizzazione di navi, colpi, e la selezione durante
    il posizionamento.
    """

    def __init__(self, parent, size: int = GRID_SIZE, clickable: bool = True, **kw):
        total = size * CELL_SIZE + GRID_OFFSET * 2 + 22  # 22 = spazio label
        kw.pop("bg", None)
        super().__init__(parent, width=total, height=total,
                         bg=C["bg"], highlightthickness=0, **kw)
        self.size      = size
        self.clickable = clickable
        self.offset    = 22   # spazio per le etichette A-J / 1-10
        self._hover    = None
        self._callback = None   # fn(row, col) al click
        self._hover_cb = None   # fn(row, col) all'hover

        self._draw_grid()
        if clickable:
            self.bind("<Motion>",  self._on_motion)
            self.bind("<Button-1>",self._on_click)
            self.bind("<Leave>",   self._on_leave)

    # ------------------------------------------------------------------
    # Disegno base
    # ------------------------------------------------------------------

    def _draw_grid(self):
        self.delete("all")
        s = self.size
        o = self.offset
        cs = CELL_SIZE

        # Sfondo
        total = s * cs + o
        self.create_rectangle(o, o, total, total, fill=C["water"], outline=C["border"], width=2)

        # Etichette colonne (A-J)
        for c in range(s):
            x = o + c * cs + cs // 2
            self.create_text(x, o // 2, text=chr(65 + c),
                             fill=C["text_dim"], font=("Consolas", 9, "bold"))

        # Etichette righe (1-10)
        for r in range(s):
            y = o + r * cs + cs // 2
            self.create_text(o // 2, y, text=str(r + 1),
                             fill=C["text_dim"], font=("Consolas", 9))

        # Linee della griglia
        for i in range(s + 1):
            x = o + i * cs
            y = o + i * cs
            self.create_line(o, y, o + s * cs, y, fill=C["border"], width=1, tags="grid")
            self.create_line(x, o, x, o + s * cs, fill=C["border"], width=1, tags="grid")

    # ------------------------------------------------------------------
    # Coordinate
    # ------------------------------------------------------------------

    def _cell(self, x, y) -> Tuple[int, int] | None:
        o = self.offset
        r = (y - o) // CELL_SIZE
        c = (x - o) // CELL_SIZE
        if 0 <= r < self.size and 0 <= c < self.size:
            return r, c
        return None

    def _cell_rect(self, row, col):
        o  = self.offset
        x0 = o + col * CELL_SIZE
        y0 = o + row * CELL_SIZE
        return x0, y0, x0 + CELL_SIZE, y0 + CELL_SIZE

    # ------------------------------------------------------------------
    # API pubblica
    # ------------------------------------------------------------------

    def on_click(self, fn):
        self._callback = fn

    def on_hover(self, fn):
        self._hover_cb = fn

    def paint_cell(self, row: int, col: int, color: str, tag: str = ""):
        x0, y0, x1, y1 = self._cell_rect(row, col)
        tags = ("cell", tag) if tag else ("cell",)
        self.create_rectangle(x0 + 1, y0 + 1, x1 - 1, y1 - 1,
                              fill=color, outline="", tags=tags)

    def paint_symbol(self, row: int, col: int, symbol: str, color: str, tag: str = ""):
        x0, y0, x1, y1 = self._cell_rect(row, col)
        cx = (x0 + x1) // 2
        cy = (y0 + y1) // 2
        tags = ("symbol", tag) if tag else ("symbol",)
        self.create_text(cx, cy, text=symbol, fill=color,
                         font=("Consolas", 14, "bold"), tags=tags)

    def highlight_cells(self, cells: List[Tuple[int,int]], color: str, tag: str = "preview"):
        self.delete(tag)
        for r, c in cells:
            x0, y0, x1, y1 = self._cell_rect(r, c)
            self.create_rectangle(x0 + 1, y0 + 1, x1 - 1, y1 - 1,
                                  fill=color, outline=C["accent"], width=2, tags=tag)

    def clear_tag(self, tag: str):
        self.delete(tag)

    def refresh_board(self, board: Board, show_ships: bool = True):
        """Ridisegna l'intera griglia a partire da un Board."""
        self._draw_grid()
        if show_ships:
            for ship in board.ships:
                for (r, c) in ship.cells:
                    self.paint_cell(r, c, C["ship"])
        for (r, c), result in board.shots.items():
            if result == MISS:
                self.paint_cell(r, c, C["miss"])
                self.paint_symbol(r, c, "·", C["text"])
            elif result == HIT:
                self.paint_cell(r, c, C["hit"])
                self.paint_symbol(r, c, "✕", C["white"])
            elif result == SUNK:
                self.paint_cell(r, c, C["sunk"])
                self.paint_symbol(r, c, "✕", C["white"])

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_motion(self, event):
        cell = self._cell(event.x, event.y)
        if cell != self._hover:
            self._hover = cell
            if self._hover_cb and cell:
                self._hover_cb(cell[0], cell[1])

    def _on_click(self, event):
        cell = self._cell(event.x, event.y)
        if cell and self._callback:
            self._callback(cell[0], cell[1])

    def _on_leave(self, event):
        self._hover = None
        self.clear_tag("hover")


# ---------------------------------------------------------------------------
# Applicazione principale
# ---------------------------------------------------------------------------

class BattleshipClient:
    """
    Classe principale del client. Gestisce:
      - GUI Tkinter multi-schermata
      - Connessione TCP al server
      - Ricezione messaggi in un thread separato
      - Polling della coda messaggi con after()
    """

    def __init__(self, root: tk.Tk, default_host: str, default_port: int):
        self.root         = root
        self.default_host = default_host
        self.default_port = default_port

        self.conn:    Optional[socket.socket] = None
        self.net:     Optional[NetworkThread] = None
        self.mq:      queue.Queue             = queue.Queue()

        self.my_name:  str   = ""
        self.opp_name: str   = ""
        self.my_board: Optional[Board] = None
        self.opp_board:Optional[Board] = None
        self.my_turn:  bool  = False

        # Dati di posizionamento
        self.fleet_to_place = list(FLEET_CONFIG)  # [(nome, size), ...]
        self.current_ship_idx = 0
        self.horizontal       = True
        self.placed_ships     = []  # lista dict per il server

        self._build_login()
        root.after(100, self._poll)

    # ==================================================================
    # Schermata 1: LOGIN
    # ==================================================================

    def _build_login(self):
        self._clear()
        self.root.title("Battaglia Navale")
        self.root.configure(bg=C["bg"])
        self.root.resizable(False, False)

        frame = tk.Frame(self.root, bg=C["bg"])
        frame.pack(expand=True, fill="both", padx=60, pady=40)

        # Titolo
        tk.Label(frame, text="⚓", bg=C["bg"], fg=C["accent"],
                 font=("Segoe UI Emoji", 48)).pack(pady=(0, 5))
        tk.Label(frame, text="BATTAGLIA NAVALE", bg=C["bg"], fg=C["accent"],
                 font=("Consolas", 22, "bold")).pack()
        tk.Label(frame, text="GIOCO TCP CLIENT-SERVER", bg=C["bg"], fg=C["text_dim"],
                 font=("Consolas", 9)).pack(pady=(0, 30))

        # Form
        def lbl(text):
            tk.Label(frame, text=text, bg=C["bg"], fg=C["text_dim"],
                     font=("Consolas", 10), anchor="w").pack(fill="x")

        lbl("NOME GIOCATORE")
        self.name_var = tk.StringVar()
        e1 = tk.Entry(frame, textvariable=self.name_var, bg=C["panel"],
                      fg=C["accent"], insertbackground=C["accent"],
                      font=("Consolas", 13), relief="flat", bd=6)
        e1.pack(fill="x", pady=(2, 14))
        e1.focus()

        lbl("HOST SERVER")
        self.host_var = tk.StringVar(value=self.default_host)
        tk.Entry(frame, textvariable=self.host_var, bg=C["panel"],
                 fg=C["text"], insertbackground=C["accent"],
                 font=("Consolas", 13), relief="flat", bd=6).pack(fill="x", pady=(2, 14))

        lbl("PORTA")
        self.port_var = tk.StringVar(value=str(self.default_port))
        tk.Entry(frame, textvariable=self.port_var, bg=C["panel"],
                 fg=C["text"], insertbackground=C["accent"],
                 font=("Consolas", 13), relief="flat", bd=6).pack(fill="x", pady=(2, 24))

        # Bottone connetti
        btn = tk.Button(frame, text="CONNETTI  →",
                        bg=C["accent"], fg=C["bg"],
                        font=("Consolas", 13, "bold"),
                        relief="flat", bd=0, padx=20, pady=10,
                        activebackground=C["accent2"],
                        cursor="hand2",
                        command=self._do_connect)
        btn.pack(fill="x")

        self.status_lbl = tk.Label(frame, text="", bg=C["bg"], fg=C["text_dim"],
                                   font=("Consolas", 10))
        self.status_lbl.pack(pady=12)

        # Statistiche salvate
        self._show_stats_preview(frame)

        self.root.bind("<Return>", lambda _: self._do_connect())

    def _show_stats_preview(self, parent):
        all_s = Stats.all_stats()
        if not all_s:
            return
        tk.Label(parent, text="── STATISTICHE ──", bg=C["bg"], fg=C["border"],
                 font=("Consolas", 9)).pack(pady=(20, 4))
        for name, s in list(all_s.items())[:5]:
            wr = Stats.win_rate(name) * 100
            tk.Label(parent,
                     text=f"{name:<16} V:{s['wins']:>3}  S:{s['losses']:>3}  {wr:.0f}%",
                     bg=C["bg"], fg=C["text_dim"],
                     font=("Consolas", 9)).pack()

    def _do_connect(self):
        name = self.name_var.get().strip()
        if not name:
            self._set_status("Inserisci un nome!", C["red"])
            return
        host = self.host_var.get().strip()
        try:
            port = int(self.port_var.get())
        except ValueError:
            self._set_status("Porta non valida!", C["red"])
            return

        self.my_name = name
        self._set_status("Connessione in corso...", C["yellow"])
        self.root.update()

        try:
            self.conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.conn.connect((host, port))
        except OSError as e:
            self._set_status(f"Errore: {e}", C["red"])
            return

        # Avvia thread di rete
        self.net = NetworkThread(self.conn, self.mq)
        self.net.start()

        # Invia HELLO
        self._send(P.make_hello(name))
        self._set_status("Connesso! In attesa dell'avversario...", C["green"])

    def _set_status(self, text: str, color: str = C["text_dim"]):
        if hasattr(self, "status_lbl"):
            self.status_lbl.configure(text=text, fg=color)

    # ==================================================================
    # Schermata 2: POSIZIONAMENTO NAVI
    # ==================================================================

    def _build_placement(self, grid_size: int):
        self._clear()
        self.root.title(f"Battaglia Navale – Posizionamento Navi ({self.my_name})")
        self.root.configure(bg=C["bg"])
        self.my_board  = Board(grid_size)
        self.opp_board = Board(grid_size)
        self.placed_ships.clear()
        self.current_ship_idx = 0
        self.horizontal = True
        self.fleet_to_place = list(FLEET_CONFIG)

        outer = tk.Frame(self.root, bg=C["bg"])
        outer.pack(expand=True, fill="both", padx=20, pady=20)

        tk.Label(outer, text="POSIZIONA LA TUA FLOTTA", bg=C["bg"], fg=C["accent"],
                 font=("Consolas", 16, "bold")).pack(pady=(0, 4))
        tk.Label(outer, text="Click per posizionare · [R] per ruotare",
                 bg=C["bg"], fg=C["text_dim"], font=("Consolas", 10)).pack(pady=(0, 12))

        content = tk.Frame(outer, bg=C["bg"])
        content.pack()

        # Griglia
        self.place_grid = GridWidget(content, size=grid_size, clickable=True, bg=C["bg"])
        self.place_grid.pack(side="left", padx=(0, 20))
        self.place_grid.on_click(self._placement_click)
        self.place_grid.on_hover(self._placement_hover)

        # Pannello laterale
        side = tk.Frame(content, bg=C["panel"], padx=16, pady=16)
        side.pack(side="left", fill="y")

        tk.Label(side, text="FLOTTA", bg=C["panel"], fg=C["accent"],
                 font=("Consolas", 12, "bold")).pack(anchor="w", pady=(0, 8))

        self.fleet_frame = tk.Frame(side, bg=C["panel"])
        self.fleet_frame.pack(fill="x")
        self._update_fleet_list()

        tk.Label(side, text="", bg=C["panel"]).pack(pady=4)

        # Orientamento
        self.orient_lbl = tk.Label(side, text="↔ ORIZZONTALE",
                                   bg=C["panel"], fg=C["accent2"],
                                   font=("Consolas", 11, "bold"))
        self.orient_lbl.pack(anchor="w", pady=(8, 4))

        tk.Button(side, text="[R] RUOTA",
                  bg=C["border"], fg=C["text"],
                  font=("Consolas", 10), relief="flat", padx=10, pady=6,
                  cursor="hand2",
                  command=self._toggle_orientation).pack(fill="x")

        # Hint nave corrente
        self.ship_hint = tk.Label(side, text="", bg=C["panel"], fg=C["text"],
                                  font=("Consolas", 10), wraplength=160, justify="left")
        self.ship_hint.pack(anchor="w", pady=(12, 0))
        self._update_ship_hint()

        # Bottone "Posiziona automaticamente"
        tk.Button(side, text="AUTO POSIZIONA",
                  bg=C["water"], fg=C["text_dim"],
                  font=("Consolas", 9), relief="flat", padx=8, pady=4,
                  cursor="hand2",
                  command=self._auto_place).pack(fill="x", pady=(14, 0))

        self.root.bind("<r>", lambda _: self._toggle_orientation())
        self.root.bind("<R>", lambda _: self._toggle_orientation())

    def _update_fleet_list(self):
        for w in self.fleet_frame.winfo_children():
            w.destroy()
        for i, (name, size) in enumerate(self.fleet_to_place):
            if i < self.current_ship_idx:
                color = C["green"]
                prefix = "✓"
            elif i == self.current_ship_idx:
                color = C["accent"]
                prefix = "▶"
            else:
                color = C["text_dim"]
                prefix = "·"
            tk.Label(self.fleet_frame,
                     text=f"{prefix} {name} ({'▪'*size})",
                     bg=C["panel"], fg=color,
                     font=("Consolas", 10)).pack(anchor="w", pady=1)

    def _update_ship_hint(self):
        if self.current_ship_idx < len(self.fleet_to_place):
            name, size = self.fleet_to_place[self.current_ship_idx]
            self.ship_hint.configure(text=f"Piazza:\n{name}\n(lunghezza {size})")
        else:
            self.ship_hint.configure(text="Tutte le navi\nposizionate!")

    def _toggle_orientation(self):
        self.horizontal = not self.horizontal
        self.orient_lbl.configure(
            text="↔ ORIZZONTALE" if self.horizontal else "↕ VERTICALE"
        )

    def _get_preview_cells(self, row: int, col: int) -> List[Tuple[int,int]]:
        if self.current_ship_idx >= len(self.fleet_to_place):
            return []
        _, size = self.fleet_to_place[self.current_ship_idx]
        cells = []
        for i in range(size):
            r = row + (0 if self.horizontal else i)
            c = col + (i if self.horizontal else 0)
            if 0 <= r < GRID_SIZE and 0 <= c < GRID_SIZE:
                cells.append((r, c))
        return cells

    def _placement_hover(self, row: int, col: int):
        cells = self._get_preview_cells(row, col)
        if not cells or len(cells) < (self.fleet_to_place[self.current_ship_idx][1]
                                       if self.current_ship_idx < len(self.fleet_to_place) else 0):
            color = C["red"]
        else:
            valid = self.my_board.can_place(
                cells[0][0], cells[0][1],
                len(cells), self.horizontal
            )
            color = C["ship_h"] if valid else C["red"]
        self.place_grid.highlight_cells(cells, color, tag="hover")

    def _placement_click(self, row: int, col: int):
        if self.current_ship_idx >= len(self.fleet_to_place):
            return
        name, size = self.fleet_to_place[self.current_ship_idx]
        ship = self.my_board.place(name, size, row, col, self.horizontal)
        if ship is None:
            return
        # Registra per il server
        self.placed_ships.append({
            "name": name, "size": size,
            "row": row, "col": col,
            "horizontal": self.horizontal
        })
        self.current_ship_idx += 1
        self.place_grid.refresh_board(self.my_board, show_ships=True)
        self._update_fleet_list()
        self._update_ship_hint()

        if self.current_ship_idx >= len(self.fleet_to_place):
            self._send_placement()

    def _auto_place(self):
        """Posiziona automaticamente le navi rimanenti."""
        import random
        remaining = self.fleet_to_place[self.current_ship_idx:]
        for name, size in remaining:
            placed = False
            for _ in range(1000):
                r = random.randint(0, GRID_SIZE - 1)
                c = random.randint(0, GRID_SIZE - 1)
                h = random.choice([True, False])
                ship = self.my_board.place(name, size, r, c, h)
                if ship:
                    self.placed_ships.append({
                        "name": name, "size": size,
                        "row": r, "col": c, "horizontal": h
                    })
                    self.current_ship_idx += 1
                    placed = True
                    break
            if not placed:
                messagebox.showerror("Errore", f"Impossibile posizionare automaticamente {name}")
                return
        self.place_grid.refresh_board(self.my_board, show_ships=True)
        self._update_fleet_list()
        self._update_ship_hint()
        self._send_placement()

    def _send_placement(self):
        self._send({"type": "PLACE_SHIPS_RESPONSE", "ships": self.placed_ships})
        self._set_placement_waiting()

    def _set_placement_waiting(self):
        if hasattr(self, "ship_hint"):
            self.ship_hint.configure(text="In attesa\ndell'avversario...", fg=C["yellow"])

    # ==================================================================
    # Schermata 3: GIOCO
    # ==================================================================

    def _build_game(self):
        self._clear()
        self.root.title(f"Battaglia Navale – {self.my_name} vs {self.opp_name}")
        self.root.configure(bg=C["bg"])

        # --- Header ---
        hdr = tk.Frame(self.root, bg=C["bg"])
        hdr.pack(fill="x", padx=20, pady=(16, 0))
        tk.Label(hdr, text=f"⚓  {self.my_name}  vs  {self.opp_name}",
                 bg=C["bg"], fg=C["accent"],
                 font=("Consolas", 14, "bold")).pack(side="left")
        self.turn_lbl = tk.Label(hdr, text="", bg=C["bg"], fg=C["yellow"],
                                 font=("Consolas", 12, "bold"))
        self.turn_lbl.pack(side="right")

        # --- Griglie ---
        grids_frame = tk.Frame(self.root, bg=C["bg"])
        grids_frame.pack(padx=20, pady=10)

        def grid_col(parent, title, grid: GridWidget):
            f = tk.Frame(parent, bg=C["bg"])
            f.pack(side="left", padx=10)
            tk.Label(f, text=title, bg=C["bg"], fg=C["text_dim"],
                     font=("Consolas", 10, "bold")).pack(pady=(0, 4))
            grid.pack()
            return f

        self.my_grid  = GridWidget(grids_frame, size=GRID_SIZE, clickable=False)
        self.opp_grid = GridWidget(grids_frame, size=GRID_SIZE, clickable=True)

        grid_col(grids_frame, f"LA TUA FLOTTA", self.my_grid)
        grid_col(grids_frame, f"FLOTTA NEMICA", self.opp_grid)

        self.my_grid.refresh_board(self.my_board, show_ships=True)
        self.opp_grid.refresh_board(self.opp_board, show_ships=False)

        self.opp_grid.on_click(self._fire)
        self.opp_grid.on_hover(self._hover_enemy)

        # --- Chat ---
        chat_frame = tk.Frame(self.root, bg=C["panel"], bd=0)
        chat_frame.pack(fill="x", padx=20, pady=(0, 16))

        tk.Label(chat_frame, text="CHAT", bg=C["panel"], fg=C["accent"],
                 font=("Consolas", 9, "bold")).pack(anchor="w", padx=8, pady=(6, 0))

        self.chat_box = tk.Text(chat_frame, height=5, bg=C["water"], fg=C["text"],
                                font=("Consolas", 10), state="disabled",
                                relief="flat", bd=0, padx=6, pady=4,
                                insertbackground=C["accent"])
        self.chat_box.pack(fill="x", padx=8)

        chat_input_frame = tk.Frame(chat_frame, bg=C["panel"])
        chat_input_frame.pack(fill="x", padx=8, pady=(4, 8))

        self.chat_var = tk.StringVar()
        chat_entry = tk.Entry(chat_input_frame, textvariable=self.chat_var,
                              bg=C["water"], fg=C["text"],
                              insertbackground=C["accent"],
                              font=("Consolas", 10), relief="flat", bd=4)
        chat_entry.pack(side="left", fill="x", expand=True)
        chat_entry.bind("<Return>", lambda _: self._send_chat())

        tk.Button(chat_input_frame, text="INVIA",
                  bg=C["accent"], fg=C["bg"],
                  font=("Consolas", 9, "bold"),
                  relief="flat", bd=0, padx=10,
                  cursor="hand2",
                  command=self._send_chat).pack(side="left", padx=(4, 0))

        self._update_turn_label()

    def _update_turn_label(self):
        if self.my_turn:
            self.turn_lbl.configure(text="🎯 IL TUO TURNO", fg=C["green"])
        else:
            self.turn_lbl.configure(text=f"⏳ TURNO DI {self.opp_name}", fg=C["text_dim"])

    def _hover_enemy(self, row: int, col: int):
        if not self.my_turn:
            return
        if (row, col) in self.opp_board.shots:
            return
        self.opp_grid.highlight_cells([(row, col)], C["accent2"], tag="hover")

    def _fire(self, row: int, col: int):
        if not self.my_turn:
            return
        if (row, col) in self.opp_board.shots:
            return
        self.my_turn = False
        self._update_turn_label()
        self._send(P.make_fire(row, col))

    def _send_chat(self):
        text = self.chat_var.get().strip()
        if not text:
            return
        self._send(P.make_chat(text))
        self._append_chat(f"Tu: {text}", C["accent"])
        self.chat_var.set("")

    def _append_chat(self, text: str, color: str = C["text"]):
        self.chat_box.configure(state="normal")
        self.chat_box.insert("end", text + "\n")
        self.chat_box.tag_add(f"c{self.chat_box.index('end')}", "end-2l", "end-1l")
        self.chat_box.configure(state="disabled")
        self.chat_box.see("end")

    def _apply_fire_result(self, row, col, result, sunk_cells=None, on_own=False):
        """Applica il risultato di un colpo sulla griglia corretta."""
        board  = self.my_board if on_own else self.opp_board
        widget = self.my_grid  if on_own else self.opp_grid

        if result == MISS:
            board.shots[(row, col)] = MISS
            widget.paint_cell(row, col, C["miss"])
            widget.paint_symbol(row, col, "·", C["text"])
        elif result in (HIT, SUNK):
            board.shots[(row, col)] = result
            widget.paint_cell(row, col, C["hit"] if result == HIT else C["sunk"])
            widget.paint_symbol(row, col, "✕", C["white"])
            if result == SUNK and sunk_cells:
                for cell in sunk_cells:
                    r, c = cell[0], cell[1]
                    board.shots[(r, c)] = SUNK
                    widget.paint_cell(r, c, C["sunk"])
                    widget.paint_symbol(r, c, "✕", C["white"])

    # ==================================================================
    # Schermata 4: FINE PARTITA
    # ==================================================================

    def _build_end(self, won: bool, reason: str):
        self._clear()
        self.root.title("Battaglia Navale – Fine partita")
        self.root.configure(bg=C["bg"])

        frame = tk.Frame(self.root, bg=C["bg"])
        frame.pack(expand=True, fill="both", padx=60, pady=40)

        emoji = "🏆" if won else "💥"
        title = "VITTORIA!" if won else "SCONFITTA"
        color = C["green"] if won else C["red"]

        tk.Label(frame, text=emoji, bg=C["bg"], fg=color,
                 font=("Segoe UI Emoji", 52)).pack(pady=(0, 8))
        tk.Label(frame, text=title, bg=C["bg"], fg=color,
                 font=("Consolas", 26, "bold")).pack()
        tk.Label(frame, text=reason, bg=C["bg"], fg=C["text_dim"],
                 font=("Consolas", 11), wraplength=320).pack(pady=(8, 24))

        # Statistiche aggiornate
        s = Stats.get_stats(self.my_name)
        wr = Stats.win_rate(self.my_name) * 100
        stats_text = (f"STATISTICHE DI {self.my_name}\n"
                      f"Partite: {s['games']}   "
                      f"Vittorie: {s['wins']}   "
                      f"Sconfitte: {s['losses']}   "
                      f"Win rate: {wr:.0f}%")
        tk.Label(frame, text=stats_text, bg=C["panel"], fg=C["text"],
                 font=("Consolas", 10), padx=16, pady=12,
                 justify="center", relief="flat").pack(fill="x", pady=(0, 24))

        # Bottoni
        btn_frame = tk.Frame(frame, bg=C["bg"])
        btn_frame.pack()
        tk.Button(btn_frame, text="NUOVA PARTITA",
                  bg=C["accent"], fg=C["bg"],
                  font=("Consolas", 12, "bold"),
                  relief="flat", padx=20, pady=10, cursor="hand2",
                  command=self._new_game).pack(side="left", padx=6)
        tk.Button(btn_frame, text="ESCI",
                  bg=C["panel"], fg=C["text"],
                  font=("Consolas", 12),
                  relief="flat", padx=20, pady=10, cursor="hand2",
                  command=self.root.quit).pack(side="left", padx=6)

    def _new_game(self):
        if self.conn:
            try:
                self.conn.close()
            except OSError:
                pass
        self.conn = None
        self.net  = None
        self.mq   = queue.Queue()
        self._build_login()
        self.root.after(100, self._poll)

    # ==================================================================
    # Polling messaggi
    # ==================================================================

    def _poll(self):
        """Controlla la coda messaggi e dispatch al handler appropriato."""
        try:
            while True:
                msg = self.mq.get_nowait()
                self._dispatch(msg)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def _dispatch(self, msg: dict):
        mtype = msg.get("type")

        if mtype == "__DISCONNECTED__":
            messagebox.showwarning("Connessione persa", "Connessione al server persa.")
            self._build_login()
            return

        if mtype == P.MsgType.WAIT:
            self._set_status("In attesa dell'avversario...", C["yellow"])

        elif mtype == P.MsgType.PLACE_SHIPS:
            # Il server ci chiede di posizionare le navi: apri la schermata
            grid_size = msg.get("grid_size", 10)
            self._build_placement(grid_size)

        elif mtype == P.MsgType.SHIPS_OK:
            # Posizionamento accettato: attendi START
            if hasattr(self, "ship_hint"):
                self.ship_hint.configure(text="In attesa\ndell'avversario...", fg=C["yellow"])

        elif mtype == P.MsgType.SHIPS_ERR:
            messagebox.showerror("Errore posizionamento", msg.get("reason", ""))

        elif mtype == P.MsgType.START:
            self.opp_name = msg.get("opponent", "Avversario")
            first = msg.get("first", True)
            self.my_turn = first
            self._build_game()

        elif mtype == P.MsgType.YOUR_TURN:
            self.my_turn = True
            if hasattr(self, "turn_lbl"):
                self._update_turn_label()

        elif mtype == P.MsgType.WAIT_TURN:
            self.my_turn = False
            if hasattr(self, "turn_lbl"):
                self._update_turn_label()

        elif mtype == P.MsgType.FIRE_RESULT:
            row, col   = msg["row"], msg["col"]
            result     = msg["result"]
            sunk_cells = msg.get("sunk_cells")
            self._apply_fire_result(row, col, result, sunk_cells, on_own=False)

        elif mtype == P.MsgType.OPPONENT_FIRE:
            row, col   = msg["row"], msg["col"]
            result     = msg["result"]
            sunk_cells = msg.get("sunk_cells")
            self._apply_fire_result(row, col, result, sunk_cells, on_own=True)
            if hasattr(self, "turn_lbl"):
                self._update_turn_label()

        elif mtype == P.MsgType.CHAT_MSG:
            sender = msg.get("sender", "?")
            text   = msg.get("text", "")
            if hasattr(self, "chat_box"):
                self._append_chat(f"{sender}: {text}", C["accent2"])

        elif mtype == P.MsgType.WIN:
            self._build_end(True, msg.get("reason", "Hai vinto!"))

        elif mtype == P.MsgType.LOSE:
            self._build_end(False, msg.get("reason", "Hai perso!"))

        elif mtype == P.MsgType.DISCONNECT:
            name = msg.get("name", "Avversario")
            if hasattr(self, "chat_box"):
                self._append_chat(f"⚠ {name} si è disconnesso.", C["red"])

        elif mtype == P.MsgType.ERROR:
            messagebox.showerror("Errore", msg.get("reason", "Errore sconosciuto."))

    # ==================================================================
    # Utility
    # ==================================================================

    def _send(self, msg: dict):
        if self.conn:
            try:
                self.conn.sendall(P.encode(msg))
            except OSError:
                pass

    def _clear(self):
        """Rimuove tutti i widget dalla finestra."""
        for w in self.root.winfo_children():
            w.destroy()
        self.root.unbind("<Return>")
        self.root.unbind("<r>")
        self.root.unbind("<R>")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_args():
    parser = argparse.ArgumentParser(description="Client Battaglia Navale TCP")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Host del server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Porta TCP")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    root = tk.Tk()
    root.minsize(400, 500)
    app  = BattleshipClient(root, args.host, args.port)
    root.mainloop()
