from datetime import timedelta
from uuid import uuid4
import jwt
from jwt import InvalidTokenError
from app.core.security import hash_password, normalize_username, utc_now, validate_jwt_secret, verify_password
from app.domain.models import User
from app.domain.schemas import TokenResponse, UserRole
from app.repositories.auth_repository import AuthRepository


class AuthService:
    def __init__(
        self,
        repository: AuthRepository,
        jwt_secret_key: str | None,
        access_token_minutes: int = 15,
        refresh_token_days: int = 7,
    ):
        self.repository = repository
        self.jwt_secret_key = jwt_secret_key
        self.access_token_minutes = access_token_minutes
        self.refresh_token_days = refresh_token_days

    def create_user(self, username: str, role: UserRole, password: str) -> User:
        username = normalize_username(username)
        if self.repository.get_user_by_username(username) is not None:
            raise ValueError("Já existe um usuário com esse nome.")
        return self.repository.create_user(User(
            username=username,
            password_hash=hash_password(password),
            role=role.value,
            is_active=True,
        ))

    def login(self, username: str, password: str) -> TokenResponse | None:
        normalized_username = username.strip().lower()
        user = (
            self.repository.get_user_by_username(normalized_username)
            if len(normalized_username) <= 120
            else None
        )
        password_valid = verify_password(
            password,
            user.password_hash if user is not None else None,
        )
        if user is None or not user.is_active or not password_valid:
            self.repository.record_login_failure(normalized_username[:120])
            return None
        return self._issue_tokens(user, "login_succeeded")

    def refresh(self, refresh_token: str) -> TokenResponse | None:
        claims = self._decode_token(refresh_token)
        if claims is None or claims.get("type") != "refresh":
            return None
        user_id = self._user_id_from_claims(claims)
        jti = claims.get("jti")
        if user_id is None or not isinstance(jti, str):
            return None
        user = self.repository.get_user_by_id(user_id)
        if user is None or not user.is_active:
            return None

        now = utc_now()
        access_expiration = now + timedelta(minutes=self.access_token_minutes)
        refresh_expiration = now + timedelta(days=self.refresh_token_days)
        new_jti = uuid4().hex
        access_token = self._encode_token(user, "access", uuid4().hex, now, access_expiration)
        new_refresh_token = self._encode_token(user, "refresh", new_jti, now, refresh_expiration)
        if not self.repository.rotate_refresh_token(
            jti, user, new_jti, refresh_expiration, now
        ):
            return None
        return TokenResponse(access_token=access_token, refresh_token=new_refresh_token)

    def authenticate_access_token(self, access_token: str) -> User | None:
        claims = self._decode_token(access_token)
        if claims is None or claims.get("type") != "access":
            return None
        user_id = self._user_id_from_claims(claims)
        if user_id is None:
            return None
        user = self.repository.get_user_by_id(user_id)
        return user if user is not None and user.is_active else None

    def _issue_tokens(self, user: User, event_type: str) -> TokenResponse:
        now = utc_now()
        access_expiration = now + timedelta(minutes=self.access_token_minutes)
        refresh_expiration = now + timedelta(days=self.refresh_token_days)
        refresh_jti = uuid4().hex
        access_token = self._encode_token(user, "access", uuid4().hex, now, access_expiration)
        refresh_token = self._encode_token(
            user, "refresh", refresh_jti, now, refresh_expiration
        )
        self.repository.create_refresh_token(user, refresh_jti, refresh_expiration, event_type)
        return TokenResponse(access_token=access_token, refresh_token=refresh_token)

    def _encode_token(self, user: User, token_type: str, jti: str, issued_at, expires_at) -> str:
        secret = validate_jwt_secret(self.jwt_secret_key)
        return jwt.encode({
            "sub": str(user.id),
            "type": token_type,
            "jti": jti,
            "iat": issued_at,
            "exp": expires_at,
        }, secret, algorithm="HS256")

    def _decode_token(self, token: str) -> dict | None:
        secret = validate_jwt_secret(self.jwt_secret_key)
        try:
            claims = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                options={"require": ["exp", "iat", "jti", "sub", "type"]},
            )
        except InvalidTokenError:
            return None
        return claims

    @staticmethod
    def _user_id_from_claims(claims: dict) -> int | None:
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.isdigit():
            return None
        return int(subject)
