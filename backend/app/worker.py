"""Standalone job worker: `python -m app.worker`.

Use this when RUN_WORKER_IN_PROCESS=false (e.g. the Docker Compose `worker` service).
"""

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.jobs import Worker


def main() -> None:
    configure_logging(get_settings().log_level)
    Worker().run_forever()


if __name__ == "__main__":
    main()
