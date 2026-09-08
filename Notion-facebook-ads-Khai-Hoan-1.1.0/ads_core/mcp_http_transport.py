from __future__ import annotations

import hmac
import ipaddress
import json
import os
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlsplit

from ads_core.mcp_auth_policy import (
    AUTHENTICATED_IDENTITY_CONTEXT,
    tool_auth_policy,
    tool_required_scopes,
)
from ads_core.mcp_oauth import (
    DEFAULT_READ_SCOPE,
    DEFAULT_WRITE_SCOPE,
    McpOAuthAccessError,
    McpOAuthConfigError,
    McpOAuthIdentity,
    McpOAuthJwtVerifier,
    load_mcp_auth_mode,
)


MAX_REQUEST_BYTES = 2 * 1024 * 1024
DEFAULT_ALLOWED_ORIGINS = {"null"}
SUPPORTED_PROTOCOL_VERSIONS = {"2025-03-26", "2025-06-18"}
OAUTH_PUBLIC_METHODS = {"initialize", "ping", "tools/list", "notifications/initialized"}


class McpHttpConfigError(ValueError):
    pass


@dataclass(frozen=True)
class McpHttpIdentity:
    name: str
    token: str = field(repr=False)
    scopes: frozenset[str] = frozenset({DEFAULT_READ_SCOPE, DEFAULT_WRITE_SCOPE})


McpAuthenticatedIdentity = McpHttpIdentity | McpOAuthIdentity
NO_AUTH_IDENTITY = McpHttpIdentity(name="ChatGPT public no-auth", token="__khai_hoan_no_auth__")


def load_identities(raw_value: str | None = None) -> tuple[McpHttpIdentity, ...]:
    raw = raw_value if raw_value is not None else os.environ.get("MCP_LAN_TOKENS_JSON", "")
    if not raw.strip():
        raise McpHttpConfigError("Thiếu MCP_LAN_TOKENS_JSON. MCP LAN sẽ không khởi động khi chưa có token nhân viên.")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise McpHttpConfigError("MCP_LAN_TOKENS_JSON không phải JSON hợp lệ.") from exc
    if not isinstance(data, dict) or not data:
        raise McpHttpConfigError("MCP_LAN_TOKENS_JSON phải là object tên nhân viên → token.")
    identities: list[McpHttpIdentity] = []
    tokens: set[str] = set()
    for raw_name, raw_token in data.items():
        name = str(raw_name or "").strip()
        token = str(raw_token or "").strip()
        if not name or len(name) > 100:
            raise McpHttpConfigError("Tên nhân viên MCP phải có 1–100 ký tự.")
        if len(token) < 32 or any(character.isspace() for character in token):
            raise McpHttpConfigError(f"Token MCP của {name} phải có ít nhất 32 ký tự và không chứa khoảng trắng.")
        if token in tokens:
            raise McpHttpConfigError("Mỗi nhân viên phải có token MCP riêng.")
        tokens.add(token)
        identities.append(McpHttpIdentity(name=name, token=token))
    return tuple(identities)


def load_allowed_origins(raw_value: str | None = None) -> frozenset[str]:
    raw = raw_value if raw_value is not None else os.environ.get("MCP_LAN_ALLOWED_ORIGINS", "")
    values = {value.strip().rstrip("/") for value in raw.split(",") if value.strip()}
    return frozenset(values or DEFAULT_ALLOWED_ORIGINS)


def is_private_bind_host(host: str) -> bool:
    normalized = str(host or "").strip().casefold()
    if normalized in {"localhost", "::1"}:
        return True
    if normalized in {"0.0.0.0", "::"}:
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return bool(address.is_private or address.is_loopback)


def authenticate(authorization: str | None, identities: tuple[McpHttpIdentity, ...]) -> McpHttpIdentity | None:
    parts = str(authorization or "").split(None, 1)
    if len(parts) != 2 or parts[0].casefold() != "bearer":
        return None
    supplied = parts[1].strip()
    for identity in identities:
        if hmac.compare_digest(supplied, identity.token):
            return identity
    return None


def bind_authenticated_actor(request: Any, identity: McpAuthenticatedIdentity) -> Any:
    if not isinstance(request, dict) or request.get("method") != "tools/call":
        return request
    params = request.get("params")
    if not isinstance(params, dict):
        return request
    tool_name = str(params.get("name") or "")
    policy = tool_auth_policy(tool_name)
    if policy is None or not policy.actor_field:
        return request
    arguments = params.get("arguments")
    clean_arguments = dict(arguments) if isinstance(arguments, dict) else {}
    clean_arguments[policy.actor_field] = identity.name
    clean_params = dict(params)
    clean_params["arguments"] = clean_arguments
    clean_request = dict(request)
    clean_request["params"] = clean_params
    clean_request[AUTHENTICATED_IDENTITY_CONTEXT] = identity
    return clean_request


def trusted_identity_from_request(request: Any) -> McpAuthenticatedIdentity | None:
    if not isinstance(request, dict):
        return None
    identity = request.get(AUTHENTICATED_IDENTITY_CONTEXT)
    if isinstance(identity, (McpHttpIdentity, McpOAuthIdentity)):
        return identity
    return None


class McpLanHttpServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        *,
        identities: tuple[McpHttpIdentity, ...],
        auth_mode: str,
        oauth_verifier: McpOAuthJwtVerifier | None,
        allowed_origins: frozenset[str],
        request_handler: Callable[[Any], dict[str, Any] | None],
    ) -> None:
        self.identities = identities
        self.auth_mode = auth_mode
        self.oauth_verifier = oauth_verifier
        self.allowed_origins = allowed_origins
        self.mcp_request_handler = request_handler
        super().__init__(server_address, handler)


class McpLanRequestHandler(BaseHTTPRequestHandler):
    server_version = "KhaiHoanMCP/0.2"

    @property
    def mcp_server(self) -> McpLanHttpServer:
        return self.server  # type: ignore[return-value]

    def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _send_empty(self, status: HTTPStatus) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _request_error(self, status: HTTPStatus, code: int, message: str) -> None:
        self._send_json(status, {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}})

    def _send_auth_challenge(
        self,
        *,
        required_scopes: frozenset[str],
        error_code: str | None = None,
    ) -> None:
        if self.mcp_server.auth_mode == "static":
            challenge = 'Bearer realm="Khai Hoan Ads MCP"'
            status = HTTPStatus.UNAUTHORIZED
        else:
            challenge = self._oauth_challenge_value(
                required_scopes=required_scopes,
                error_code=error_code,
            )
            if challenge is None:
                self._request_error(HTTPStatus.INTERNAL_SERVER_ERROR, -32603, "OAuth chưa được cấu hình.")
                return
            status = HTTPStatus.FORBIDDEN if error_code == "insufficient_scope" else HTTPStatus.UNAUTHORIZED
        self.send_response(status)
        self.send_header("WWW-Authenticate", challenge)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Authorization")
        self.end_headers()

    def _oauth_challenge_value(
        self,
        *,
        required_scopes: frozenset[str],
        error_code: str | None,
        error_description: str | None = None,
    ) -> str | None:
        verifier = self.mcp_server.oauth_verifier
        if verifier is None:
            return None
        ordered_scopes = [
            scope
            for scope in verifier.config.scopes_supported
            if scope in required_scopes
        ]
        parameters = [
            f'resource_metadata="{verifier.config.resource_metadata_url}"',
            f'scope="{" ".join(ordered_scopes)}"',
        ]
        if error_code:
            description = error_description or (
                "The access token does not grant the required scope."
                if error_code == "insufficient_scope"
                else "The access token is invalid or expired."
            )
            parameters.extend(
                [
                    f'error="{error_code}"',
                    f'error_description="{description}"',
                ]
            )
        return f"Bearer {', '.join(parameters)}"

    def _send_oauth_tool_auth_error(
        self,
        request: Any,
        *,
        required_scopes: frozenset[str],
        error_code: str,
        error_description: str,
    ) -> None:
        challenge = self._oauth_challenge_value(
            required_scopes=required_scopes,
            error_code=error_code,
            error_description=error_description,
        )
        if challenge is None:  # Factory validation makes this unreachable.
            self._request_error(HTTPStatus.INTERNAL_SERVER_ERROR, -32603, "OAuth chưa được cấu hình.")
            return
        request_id = request.get("id") if isinstance(request, dict) else None
        result = {
            "content": [{"type": "text", "text": error_description}],
            "structuredContent": {
                "error": {
                    "code": error_code,
                    "message": error_description,
                }
            },
            "_meta": {"mcp/www_authenticate": [challenge]},
            "isError": True,
        }
        self._send_json(
            HTTPStatus.OK,
            {"jsonrpc": "2.0", "id": request_id, "result": result},
        )

    def _authorized_identity(
        self,
        required_scopes: frozenset[str],
    ) -> McpAuthenticatedIdentity | None:
        if self.mcp_server.auth_mode == "none":
            return NO_AUTH_IDENTITY
        authorization = self.headers.get("Authorization")
        if self.mcp_server.auth_mode == "static":
            identity = authenticate(authorization, self.mcp_server.identities)
            if identity is None:
                self._send_auth_challenge(required_scopes=required_scopes)
            return identity
        verifier = self.mcp_server.oauth_verifier
        if verifier is None:  # Factory validation makes this unreachable.
            self._request_error(HTTPStatus.INTERNAL_SERVER_ERROR, -32603, "OAuth chưa được cấu hình.")
            return None
        try:
            return verifier.verify_authorization(authorization, required_scopes=required_scopes)
        except McpOAuthAccessError as exc:
            self._send_auth_challenge(
                required_scopes=required_scopes,
                error_code=exc.error_code if authorization else None,
            )
            return None

    def _required_scopes(self, request: Any) -> frozenset[str]:
        verifier = self.mcp_server.oauth_verifier
        if self.mcp_server.auth_mode != "oauth" or verifier is None:
            return frozenset({DEFAULT_READ_SCOPE})
        required = {verifier.config.read_scope}
        if isinstance(request, dict) and request.get("method") == "tools/call":
            params = request.get("params")
            tool_name = str(params.get("name") or "") if isinstance(params, dict) else ""
            return tool_required_scopes(tool_name, verifier.config.read_scope, verifier.config.write_scope)
        return frozenset(required)

    def _is_oauth_public_request(self, request: Any) -> bool:
        return bool(
            self.mcp_server.auth_mode == "oauth"
            and isinstance(request, dict)
            and request.get("method") in OAUTH_PUBLIC_METHODS
        )

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        return origin.rstrip("/") in self.mcp_server.allowed_origins

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "service": "Khai Hoan Ads MCP", "transport": "http"})
            return
        oauth_verifier = self.mcp_server.oauth_verifier
        if (
            self.mcp_server.auth_mode == "oauth"
            and oauth_verifier is not None
            and path in oauth_verifier.config.resource_metadata_paths
        ):
            self._send_json(HTTPStatus.OK, oauth_verifier.config.protected_resource_metadata())
            return
        if path != "/mcp":
            self._request_error(HTTPStatus.NOT_FOUND, -32601, "Not found")
            return
        if not self._origin_allowed():
            self._request_error(HTTPStatus.FORBIDDEN, -32003, "Origin không được phép.")
            return
        read_scope = (
            self.mcp_server.oauth_verifier.config.read_scope
            if self.mcp_server.oauth_verifier is not None
            else DEFAULT_READ_SCOPE
        )
        if self._authorized_identity(frozenset({read_scope})) is None:
            return
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "POST")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/mcp":
            self._request_error(HTTPStatus.NOT_FOUND, -32601, "Not found")
            return
        if not self._origin_allowed():
            self._request_error(HTTPStatus.FORBIDDEN, -32003, "Origin không được phép.")
            return
        identity: McpAuthenticatedIdentity | None = None
        if self.mcp_server.auth_mode == "static":
            identity = self._authorized_identity(frozenset({DEFAULT_READ_SCOPE}))
            if identity is None:
                return
        elif self.mcp_server.auth_mode == "none":
            identity = NO_AUTH_IDENTITY
        protocol_version = self.headers.get("MCP-Protocol-Version")
        if protocol_version and protocol_version not in SUPPORTED_PROTOCOL_VERSIONS:
            self._request_error(HTTPStatus.BAD_REQUEST, -32600, "MCP-Protocol-Version không được hỗ trợ.")
            return
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().casefold()
        if content_type != "application/json":
            self._request_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, -32600, "Content-Type phải là application/json.")
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = -1
        if content_length < 1 or content_length > MAX_REQUEST_BYTES:
            self._request_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, -32600, "Kích thước request MCP không hợp lệ.")
            return
        try:
            request = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._request_error(HTTPStatus.BAD_REQUEST, -32700, "Parse error")
            return
        required_scopes = self._required_scopes(request)
        if self.mcp_server.auth_mode == "oauth" and not self._is_oauth_public_request(request):
            verifier = self.mcp_server.oauth_verifier
            if verifier is None:  # Factory validation makes this unreachable.
                self._request_error(HTTPStatus.INTERNAL_SERVER_ERROR, -32603, "OAuth chưa được cấu hình.")
                return
            try:
                identity = verifier.verify_authorization(
                    self.headers.get("Authorization"),
                    required_scopes=required_scopes,
                )
            except McpOAuthAccessError as exc:
                if isinstance(request, dict) and request.get("method") == "tools/call":
                    missing_token = not self.headers.get("Authorization")
                    description = (
                        "Authentication required: no access token provided."
                        if missing_token
                        else (
                            "The access token does not grant the required scope."
                            if exc.error_code == "insufficient_scope"
                            else "The access token is invalid or expired."
                        )
                    )
                    self._send_oauth_tool_auth_error(
                        request,
                        required_scopes=required_scopes,
                        error_code=exc.error_code,
                        error_description=description,
                    )
                else:
                    self._send_auth_challenge(
                        required_scopes=required_scopes,
                        error_code=exc.error_code if self.headers.get("Authorization") else None,
                    )
                return
        if identity is not None:
            request = bind_authenticated_actor(request, identity)
        response = self.mcp_server.mcp_request_handler(request)
        if response is None:
            self._send_empty(HTTPStatus.ACCEPTED)
            return
        self._send_json(HTTPStatus.OK, response)

    def log_message(self, format: str, *args: Any) -> None:
        print(f'{self.client_address[0]} - {format % args}', file=os.sys.stderr)


def create_mcp_http_server(
    host: str,
    port: int,
    *,
    identities: tuple[McpHttpIdentity, ...] = (),
    auth_mode: str = "static",
    oauth_verifier: McpOAuthJwtVerifier | None = None,
    allowed_origins: frozenset[str],
    request_handler: Callable[[Any], dict[str, Any] | None],
) -> McpLanHttpServer:
    if not is_private_bind_host(host):
        raise McpHttpConfigError("MCP LAN chỉ được bind vào localhost hoặc địa chỉ mạng riêng.")
    if not 0 <= int(port) <= 65535:
        raise McpHttpConfigError("Cổng MCP LAN không hợp lệ.")
    try:
        normalized_auth_mode = load_mcp_auth_mode(auth_mode)
    except McpOAuthConfigError as exc:
        raise McpHttpConfigError(str(exc)) from exc
    if normalized_auth_mode == "static":
        if not identities:
            raise McpHttpConfigError("Chế độ MCP static cần ít nhất một token nhân viên.")
        if oauth_verifier is not None:
            raise McpHttpConfigError("Không được trộn cấu hình OAuth vào chế độ MCP static.")
    elif normalized_auth_mode == "oauth":
        if identities:
            raise McpHttpConfigError("Không được trộn token static vào chế độ MCP OAuth.")
        if oauth_verifier is None:
            raise McpHttpConfigError("Chế độ MCP OAuth cần OAuth JWT verifier.")
    else:
        if identities or oauth_verifier is not None:
            raise McpHttpConfigError("Chế độ MCP none không dùng token static hoặc OAuth verifier.")
    return McpLanHttpServer(
        (host, int(port)),
        McpLanRequestHandler,
        identities=identities,
        auth_mode=normalized_auth_mode,
        oauth_verifier=oauth_verifier,
        allowed_origins=allowed_origins,
        request_handler=request_handler,
    )
