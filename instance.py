import sys

import uvicorn

from instance.core.config import SettingsError, get_settings


def init():
    # Réglages validés avant l'import de l'application : message court (sans trace Python) si invalides.
    try:
        server = get_settings().server
    except SettingsError as error:
        sys.exit(f"OAP-MANDATE : démarrage impossible.\n{error}")
    from instance.main import app
    uvicorn.run(app, host=server.host, port=server.port, log_level=server.log_level.lower(),
                proxy_headers=True, forwarded_allow_ips=server.forwarded_allow_ips)


if __name__ == "__main__":
    init()
