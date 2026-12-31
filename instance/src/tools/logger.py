import logging
import sys
from logging.handlers import RotatingFileHandler

from instance.core.config import get_settings

_FORMAT = "[%(asctime)s] %(levelname)s [%(name)s] %(message)s"


def configure_logging() -> None:
    root = logging.getLogger("mandate")
    if root.handlers:
        return
    settings = get_settings()
    data_dir = settings.storage.data_dir
    formatter = logging.Formatter(_FORMAT)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root.addHandler(handler)
    if data_dir:
        try:
            log_dir = data_dir / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(log_dir / "mandate.log", maxBytes=5_000_000, backupCount=5,
                                               encoding="utf-8")
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)
        except OSError as error:
            root.warning("Journal fichier désactivé (%s) : %s", data_dir, error)
    root.setLevel(settings.server.log_level)
    root.propagate = False


def get_logger(name: str = "api") -> logging.Logger:
    configure_logging()
    return logging.getLogger(f"mandate.{name}")
