"""Keycloak 26 JWKS 验签与用户身份提取（严格校验 iss / azp / exp 与 tenant_id 声明）。"""

from dataclasses import dataclass

import jwt


@dataclass(frozen=True)
class VerifiedUser:
    user_id: str
    tenant_id: str
    subject: str


class KeycloakJWTVerifier:
    """使用 Keycloak JWKS 公钥在线校验 RS256 Access Token，拒绝伪造、过期与错误 Issuer。"""

    def __init__(
        self,
        *,
        jwks_url: str,
        expected_issuer: str,
        expected_client_id: str = "ai-kb-web",
    ) -> None:
        self._jwks_client = jwt.PyJWKClient(jwks_url, cache_keys=True)
        self._expected_issuer = expected_issuer.rstrip("/")
        self._expected_client_id = expected_client_id

    def verify_bearer_token(self, token: str) -> VerifiedUser:
        signing_key = self._jwks_client.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=self._expected_issuer,
            options={"verify_aud": False},
        )
        azp = claims.get("azp")
        if self._expected_client_id and azp != self._expected_client_id:
            raise jwt.InvalidTokenError(f"Unexpected azp={azp!r}")

        tenant_id = str(claims.get("tenant_id") or "").strip()
        if not tenant_id:
            raise jwt.InvalidTokenError("Missing required tenant_id claim in token")

        user_id = str(claims.get("preferred_username") or claims.get("sub") or "").strip()
        if not user_id:
            raise jwt.InvalidTokenError("Missing user identifier in token")

        return VerifiedUser(
            user_id=user_id,
            tenant_id=tenant_id,
            subject=str(claims.get("sub", user_id)),
        )
