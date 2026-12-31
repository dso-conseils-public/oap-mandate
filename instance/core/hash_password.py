"""Génère le hash bcrypt du mot de passe administrateur.

Usage : python -m instance.core.hash_password
Le hash affiché se place dans la clé admin-password-hash du Secret Kubernetes,
ou en local dans la variable référencée par admin.password_hash de
config/settings.yaml (MANDATE_ADMIN_PASSWORD_HASH).
"""
from getpass import getpass

import bcrypt


def main() -> None:
    password = getpass("Mot de passe administrateur : ")
    if not password:
        raise SystemExit("Mot de passe vide : abandon.")
    if password != getpass("Confirmation : "):
        raise SystemExit("Les deux saisies diffèrent : abandon.")
    print(bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode())


if __name__ == "__main__":
    main()
