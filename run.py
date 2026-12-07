"""Punto de entrada principal para ejecutar el dashboard y el buscador continuo."""

from bot_coche.web.app import run_server_with_scheduler

if __name__ == "__main__":
    run_server_with_scheduler()
