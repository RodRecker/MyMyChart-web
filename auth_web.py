"""
Copyright (c) 2026 Recklight Holdings, LLC. All rights reserved.

OAuth2 SMART on FHIR for the web server.
Stateless — state/verifier are kept in the session, not on disk.
"""

import base64
import hashlib
import secrets
import ssl
from urllib.parse import urlencode

import httpx

REDIRECT_URI = None   # set at startup from env; e.g. https://myapp.railway.app/callback

SCOPES = [
    "openid", "fhirUser", "offline_access", "launch/patient",
    "patient/Patient.rs",
    "patient/Condition.rs",
    "patient/MedicationRequest.rs",
    "patient/Observation.rs",
    "patient/AllergyIntolerance.rs",
    "patient/Immunization.rs",
    "patient/Procedure.rs",
    "patient/DiagnosticReport.rs",
    "patient/CarePlan.rs",
]


def _ssl_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return ctx


def _discover(fhir_base_url: str) -> tuple[str, str]:
    url = fhir_base_url.rstrip("/") + "/.well-known/smart-configuration"
    with httpx.Client(verify=_ssl_ctx()) as http:
        r = http.get(url, timeout=10, follow_redirects=True)
    r.raise_for_status()
    cfg = r.json()
    return cfg["authorization_endpoint"], cfg["token_endpoint"]


def build_auth_url(fhir_base_url: str, client_id: str) -> tuple[str, str, str]:
    """Return (auth_url, state, code_verifier)."""
    import os
    global REDIRECT_URI
    if REDIRECT_URI is None:
        REDIRECT_URI = os.environ.get("REDIRECT_URI", "https://localhost:8443/callback")

    auth_url, _ = _discover(fhir_base_url)

    verifier  = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)

    params = urlencode({
        "response_type":         "code",
        "client_id":             client_id,
        "redirect_uri":          REDIRECT_URI,
        "scope":                 " ".join(SCOPES),
        "state":                 state,
        "aud":                   fhir_base_url,
        "code_challenge":        challenge,
        "code_challenge_method": "S256",
    })
    return f"{auth_url}?{params}", state, verifier


async def exchange_code(fhir_base_url: str, client_id: str,
                        code: str, verifier: str) -> dict:
    """Exchange auth code for token dict."""
    import os
    global REDIRECT_URI
    if REDIRECT_URI is None:
        REDIRECT_URI = os.environ.get("REDIRECT_URI", "https://localhost:8443/callback")

    _, token_url = _discover(fhir_base_url)

    with httpx.Client(verify=_ssl_ctx()) as http:
        r = http.post(
            token_url,
            data={
                "grant_type":    "authorization_code",
                "code":          code,
                "redirect_uri":  REDIRECT_URI,
                "client_id":     client_id,
                "code_verifier": verifier,
            },
            timeout=30,
        )
    r.raise_for_status()
    return r.json()
