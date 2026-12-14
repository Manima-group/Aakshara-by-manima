from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from ...db import PlatformModel


class User(PlatformModel):
    """Global identity. Email is the login identifier; never name-based identity."""

    __tablename__ = "app_user"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(32))
    password_hash: Mapped[str | None] = mapped_column(String(255))  # Argon2id
    status: Mapped[str] = mapped_column(String(20), default="active")  # invited|active|disabled
    platform_roles: Mapped[list] = mapped_column(JSON, default=list)
    mfa_secret: Mapped[str | None] = mapped_column(String(64))
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_logins: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None]
    reseller_id: Mapped[uuid.UUID | None]
    preferred_language: Mapped[str] = mapped_column(String(10), default="en")


class AuthSession(PlatformModel):
    """Server-side session. Only the SHA-256 of the opaque token is stored."""

    __tablename__ = "auth_session"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    membership_id: Mapped[uuid.UUID | None]
    is_platform: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip: Mapped[str | None] = mapped_column(String(64))
    csrf_token: Mapped[str] = mapped_column(String(64))


class PasswordResetToken(PlatformModel):
    __tablename__ = "password_reset_token"
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("app_user.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
