"""Запуск: python -m app.tasks.worker. На Windows запускать внутри Linux Docker."""

import os

from redis import Redis
from rq import Queue, Worker

from app.config import get_settings
from app.services.renders import reconcile_interrupted_jobs


def main() -> None:
    """Запустить RQ worker и восстановить прерванные задания."""
    if os.name == "nt":
        raise RuntimeError(
            "RQ worker запускайте в Linux-контейнере: docker compose up worker"
        )

    connection = Redis.from_url(get_settings().redis_url)
    queue = Queue("renders", connection=connection, default_timeout=300)

    reconcile_interrupted_jobs()
    Worker([queue], connection=connection).work()


if __name__ == "__main__":
    main()
