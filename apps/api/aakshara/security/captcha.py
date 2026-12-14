"""SEC-11 server-side CAPTCHA verification for public forms.

Providers: Cloudflare Turnstile and hCaptcha via their documented siteverify endpoints. The sandbox
provider (development/test only; refused in staging/production by config) accepts the token
'sandbox-pass' and rejects everything else so the failure path is testable.
Accessible path: both providers offer non-visual/managed challenges; additionally the
/public/enquiries endpoint accepts submissions whose contact is then verified by email/OTP
(status 'unverified' until confirmed), documented in docs/security/SEC-11.md.
"""
from __future__ import annotations

import httpx

from ..config import get_settings

VERIFY_URLS = {
    "turnstile": "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    "hcaptcha": "https://api.hcaptcha.com/siteverify",
}


def verify_captcha(token: str | None, remote_ip: str | None) -> bool:
    s = get_settings()
    if not token or len(token) > 4096:
        return False
    if s.captcha_provider == "sandbox":
        return token == "sandbox-pass"  # noqa: S105 - sandbox provider; refused in staging/production by config
    if not s.captcha_secret:
        return False
    try:
        resp = httpx.post(
            VERIFY_URLS[s.captcha_provider],
            data={"secret": s.captcha_secret, "response": token, "remoteip": remote_ip or ""},
            timeout=5.0,
        )
        return bool(resp.json().get("success"))
    except (httpx.HTTPError, ValueError):
        return False  # fail closed
