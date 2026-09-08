from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Protocol
from urllib.parse import urlsplit, urlunsplit

try:
    import jwt
except ImportError:  # Static LAN auth must remain usable without the OAuth extra.
    jwt = None  # type: ignore[assignment]


DEFAULT_READ_SCOPE = "planner:read"
DEFAULT_WRITE_SCOPE = "planner:write"
SUPPORTED_AUTH_MODES = {"static", "oauth", "none"}
MAX_BEARER_TOKEN_LENGTH = 16 * 1024


class McpOAuthConfigError(ValueError):
    pass


class McpOAuthAccessError(ValueError):
    def __init__(self, error_code: str) -> None:
        super().__init__(error_code)
        self.error_code = error_code


@dataclass(frozen=True)
class McpOAuthIdentity:
    name: str
    subject: str
    scopes: frozenset[str]
    organization_id: str | None = None


@dataclass(frozen=True)
class McpOAuthConfig:
    resource_url: str
    issuer: str
    audience: str
    jwks_uri: str
    required_org_id: str | None
    actor_claims: tuple[str, ...]
    read_scope: str
    write_scope: str

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "McpOAuthConfig":
        values = os.environ if environ is None else environ
        resource_url = _required(values, "MCP_OAUTH_RESOURCE_URL")
        issuer = _required(values, "MCP_OAUTH_ISSUER")
        audience = _required(values, "MCP_OAUTH_AUDIENCE")
        jwks_uri = str(values.get("MCP_OAUTH_JWKS_URI") or "").strip()
        if not jwks_uri:
            jwks_uri = f"{issuer.rstrip('/')}/.well-known/jwks.json"
        required_org_id = str(values.get("MCP_OAUTH_REQUIRED_ORG_ID") or "").strip() or None
        actor_claims = _claim_names(
            values.get("MCP_OAUTH_ACTOR_CLAIMS"),
            default=("name", "preferred_username", "email"),
        )
        read_scope = _scope_name(values.get("MCP_OAUTH_READ_SCOPE"), DEFAULT_READ_SCOPE)
        write_scope = _scope_name(values.get("MCP_OAUTH_WRITE_SCOPE"), DEFAULT_WRITE_SCOPE)
        if read_scope == write_scope:
            raise McpOAuthConfigError("Scope đọc và scope ghi MCP OAuth phải khác nhau.")
        _validate_https_url("MCP_OAUTH_RESOURCE_URL", resource_url)
        _validate_https_url("MCP_OAUTH_ISSUER", issuer)
        _validate_https_url("MCP_OAUTH_JWKS_URI", jwks_uri)
        if audience != resource_url:
            raise McpOAuthConfigError(
                "MCP_OAUTH_AUDIENCE phải khớp chính xác MCP_OAUTH_RESOURCE_URL."
            )
        if len(audience) > 500:
            raise McpOAuthConfigError("MCP_OAUTH_AUDIENCE dài quá 500 ký tự.")
        if required_org_id and len(required_org_id) > 255:
            raise McpOAuthConfigError("MCP_OAUTH_REQUIRED_ORG_ID dài quá 255 ký tự.")
        return cls(
            resource_url=resource_url,
            issuer=issuer,
            audience=audience,
            jwks_uri=jwks_uri,
            required_org_id=required_org_id,
            actor_claims=actor_claims,
            read_scope=read_scope,
            write_scope=write_scope,
        )

    @property
    def scopes_supported(self) -> tuple[str, str]:
        return (self.read_scope, self.write_scope)

    @property
    def resource_metadata_url(self) -> str:
        parsed = urlsplit(self.resource_url)
        resource_path = parsed.path.rstrip("/")
        suffix = resource_path if resource_path and resource_path != "/" else ""
        metadata_path = f"/.well-known/oauth-protected-resource{suffix}"
        return urlunsplit((parsed.scheme, parsed.netloc, metadata_path, "", ""))

    @property
    def resource_metadata_paths(self) -> frozenset[str]:
        configured_path = urlsplit(self.resource_metadata_url).path
        return frozenset({"/.well-known/oauth-protected-resource", configured_path})

    def protected_resource_metadata(self) -> dict[str, Any]:
        return {
            "resource": self.resource_url,
            "authorization_servers": [self.issuer],
            "scopes_supported": list(self.scopes_supported),
            "bearer_methods_supported": ["header"],
        }


class JwksClient(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> Any: ...


class McpOAuthJwtVerifier:
    def __init__(self, config: McpOAuthConfig, *, jwks_client: JwksClient | None = None) -> None:
        if jwt is None:
            raise McpOAuthConfigError(
                "Chế độ MCP OAuth cần PyJWT[crypto]. Hãy cài dependencies từ requirements.txt."
            )
        self.config = config
        self._jwks_client = jwks_client or jwt.PyJWKClient(
            config.jwks_uri,
            cache_keys=True,
            cache_jwk_set=True,
            lifespan=300,
            timeout=5,
        )

    def verify_authorization(
        self,
        authorization: str | None,
        *,
        required_scopes: Iterable[str] = (),
    ) -> McpOAuthIdentity:
        token = _bearer_token(authorization)
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise McpOAuthAccessError("invalid_token")
            signing_key = self._jwks_client.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                signing_key,
                algorithms=["RS256"],
                audience=self.config.audience,
                issuer=self.config.issuer,
                options={"require": ["iss", "aud", "exp", "sub"]},
            )
        except McpOAuthAccessError:
            raise
        except Exception as exc:
            # Never surface the token, JWKS response, or decoder exception to callers/logs.
            raise McpOAuthAccessError("invalid_token") from exc
        if not isinstance(claims, dict):
            raise McpOAuthAccessError("invalid_token")
        raw_subject = claims.get("sub")
        subject = raw_subject.strip() if isinstance(raw_subject, str) else ""
        if not subject or len(subject) > 255:
            raise McpOAuthAccessError("invalid_token")
        raw_organization_id = claims.get("org_id")
        organization_id = raw_organization_id.strip() if isinstance(raw_organization_id, str) else None
        organization_id = organization_id or None
        if self.config.required_org_id and organization_id != self.config.required_org_id:
            raise McpOAuthAccessError("invalid_token")
        scopes = _token_scopes(claims)
        required = frozenset(str(scope).strip() for scope in required_scopes if str(scope).strip())
        if not required.issubset(scopes):
            raise McpOAuthAccessError("insufficient_scope")
        actor = _actor_name(claims, self.config.actor_claims, subject)
        return McpOAuthIdentity(
            name=actor,
            subject=subject,
            scopes=scopes,
            organization_id=organization_id,
        )


def load_mcp_auth_mode(raw_value: str | None = None) -> str:
    raw = raw_value if raw_value is not None else os.environ.get("MCP_AUTH_MODE", "static")
    mode = str(raw or "static").strip().casefold()
    if mode not in SUPPORTED_AUTH_MODES:
        raise McpOAuthConfigError("MCP_AUTH_MODE chỉ chấp nhận static, oauth hoặc none.")
    return mode


def _required(values: Mapping[str, str], key: str) -> str:
    value = str(values.get(key) or "").strip()
    if not value:
        raise McpOAuthConfigError(f"Thiếu {key} cho chế độ MCP OAuth.")
    return value


def _validate_https_url(key: str, value: str) -> None:
    if len(value) > 2048 or any(character.isspace() or character in {'"', "\\"} for character in value):
        raise McpOAuthConfigError(f"{key} chứa ký tự không hợp lệ.")
    parsed = urlsplit(value)
    if parsed.scheme.casefold() != "https" or not parsed.hostname:
        raise McpOAuthConfigError(f"{key} phải là URL HTTPS tuyệt đối.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise McpOAuthConfigError(f"{key} không được chứa userinfo, query hoặc fragment.")


def _claim_names(raw_value: str | None, *, default: tuple[str, ...]) -> tuple[str, ...]:
    values = tuple(part.strip() for part in str(raw_value or "").split(",") if part.strip()) or default
    if len(values) > 10 or any(len(value) > 200 or any(character.isspace() for character in value) for value in values):
        raise McpOAuthConfigError("MCP_OAUTH_ACTOR_CLAIMS không hợp lệ.")
    return values


def _scope_name(raw_value: str | None, default: str) -> str:
    value = str(raw_value or default).strip()
    if (
        not value
        or len(value) > 200
        or any(character.isspace() or character in {'"', "\\"} for character in value)
    ):
        raise McpOAuthConfigError("Tên scope MCP OAuth không hợp lệ.")
    return value


def _bearer_token(authorization: str | None) -> str:
    parts = str(authorization or "").split(None, 1)
    if len(parts) != 2 or parts[0].casefold() != "bearer":
        raise McpOAuthAccessError("invalid_token")
    token = parts[1].strip()
    if not token or len(token) > MAX_BEARER_TOKEN_LENGTH or any(character.isspace() for character in token):
        raise McpOAuthAccessError("invalid_token")
    return token


def _token_scopes(claims: Mapping[str, Any]) -> frozenset[str]:
    scopes: set[str] = set()
    raw_scope = claims.get("scope")
    if isinstance(raw_scope, str):
        scopes.update(raw_scope.split())
    elif isinstance(raw_scope, list):
        scopes.update(str(value).strip() for value in raw_scope if str(value).strip())
    raw_permissions = claims.get("permissions")
    if isinstance(raw_permissions, list):
        scopes.update(str(value).strip() for value in raw_permissions if str(value).strip())
    return frozenset(scope for scope in scopes if scope and len(scope) <= 200)


def _actor_name(claims: Mapping[str, Any], claim_names: tuple[str, ...], subject: str) -> str:
    for claim_name in claim_names:
        raw_value = claims.get(claim_name)
        if isinstance(raw_value, str):
            value = raw_value.strip()
            if value:
                return value[:100]
    return subject[:100]
