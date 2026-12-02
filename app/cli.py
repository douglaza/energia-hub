import argparse
from getpass import getpass
import sys
from app.core.config import Settings
from app.core.database import build_database
from app.domain.schemas import UserRole
from app.repositories.audit_repository import AuditLogRepository
from app.repositories.auth_repository import AuthRepository
from app.services.auth_service import AuthService


def create_user(username: str, role: UserRole, password: str, confirmation: str) -> None:
    if password != confirmation:
        raise ValueError("As senhas informadas não coincidem.")
    settings = Settings()
    engine, session_factory = build_database(settings.database_url)
    try:
        with session_factory() as session:
            service = AuthService(
                AuthRepository(session, AuditLogRepository(session)),
                None,
            )
            user = service.create_user(username, role, password)
        print(f"Usuário {user.username} criado com perfil {user.role}.")
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)
    user_parser = subparsers.add_parser("create-user")
    user_parser.add_argument("--username", required=True)
    user_parser.add_argument("--role", required=True, choices=[role.value for role in UserRole])
    arguments = parser.parse_args()

    try:
        password = getpass("Senha (mínimo 12 caracteres): ")
        confirmation = getpass("Confirme a senha: ")
        create_user(arguments.username, UserRole(arguments.role), password, confirmation)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
