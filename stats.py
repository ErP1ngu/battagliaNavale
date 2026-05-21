"""
stats.py - Persistenza delle statistiche dei giocatori su file JSON.

Le statistiche vengono salvate in 'battleship_stats.json' nella stessa
directory dell'eseguibile.

Schema del file:
{
    "PlayerName": {
        "wins":   <int>,
        "losses": <int>,
        "games":  <int>
    },
    ...
}
"""

import json
import os
from typing import Dict

STATS_FILE = "battleship_stats.json"


def _load() -> Dict[str, dict]:
    """Carica le statistiche dal file JSON; restituisce dict vuoto se assente."""
    if not os.path.exists(STATS_FILE):
        return {}
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _save(data: Dict[str, dict]) -> None:
    """Salva le statistiche su file JSON con indentazione leggibile."""
    try:
        with open(STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"[stats] Impossibile salvare le statistiche: {e}")


def record_win(name: str) -> None:
    """Registra una vittoria per il giocatore `name`."""
    data = _load()
    entry = data.setdefault(name, {"wins": 0, "losses": 0, "games": 0})
    entry["wins"]  += 1
    entry["games"] += 1
    _save(data)


def record_loss(name: str) -> None:
    """Registra una sconfitta per il giocatore `name`."""
    data = _load()
    entry = data.setdefault(name, {"wins": 0, "losses": 0, "games": 0})
    entry["losses"] += 1
    entry["games"]  += 1
    _save(data)


def get_stats(name: str) -> dict:
    """
    Restituisce le statistiche del giocatore `name`.
    Se non esiste, restituisce il record vuoto.
    """
    data = _load()
    return data.get(name, {"wins": 0, "losses": 0, "games": 0})


def all_stats() -> Dict[str, dict]:
    """Restituisce tutte le statistiche salvate."""
    return _load()


def win_rate(name: str) -> float:
    """Restituisce il win-rate (0.0–1.0) del giocatore, 0.0 se nessuna partita."""
    s = get_stats(name)
    if s["games"] == 0:
        return 0.0
    return s["wins"] / s["games"]
