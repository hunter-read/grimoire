"""Pydantic schemas for the OIDC API."""
from typing import Optional

from pydantic import BaseModel, Field


class DiscoverRequest(BaseModel):
    issuer_url: str


class DiscoverResponse(BaseModel):
    """The endpoint URLs pulled out of the IdP's discovery document.

    The handler defaults each key to `""` / `[]` when absent, but the document
    itself is untrusted third-party JSON: an IdP that emits an explicit
    `"userinfo_endpoint": null` would pass that null straight through, so every
    field is Optional rather than a strict `str`.
    """

    issuer: Optional[str] = None
    authorization_endpoint: Optional[str] = None
    token_endpoint: Optional[str] = None
    userinfo_endpoint: Optional[str] = None
    jwks_uri: Optional[str] = None
    end_session_endpoint: Optional[str] = None
    id_token_signing_alg_values_supported: Optional[list[str]] = None


class LinksResponse(BaseModel):
    """How many OIDC links a link action kept or cleared."""

    links: int


class AppSignInRequestOut(BaseModel):
    """Who an app is about to be signed in as."""

    username: str
    display_name: Optional[str] = None


class AppSignInAnswer(BaseModel):
    allow: bool


class AppSignInAnswerOut(BaseModel):
    """Where the page sends the browser next: back to the app."""

    redirect_to: str


class AppTokenRequest(BaseModel):
    """The one-time code an app was sent back with, and the PKCE verifier
    behind the challenge it gave `/login`."""

    code: str = Field(max_length=256)
    code_verifier: str = Field(min_length=43, max_length=128)
