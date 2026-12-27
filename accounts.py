from __future__ import annotations

import base64
import hashlib
import hmac
import json
import io
import logging
import math
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import (Boolean, DateTime, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint, create_engine, select, func, update, inspect, text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker, Session
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from PIL import Image, UnidentifiedImageError

logger = logging.getLogger("uvicorn.error")
ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("LOGORASTER_DATA_DIR", ROOT / "data")).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(DATA_DIR / 'logoraster.db').as_posix()}")
_configured_secret = os.getenv("SECRET_KEY", "").encode("utf-8")
if _configured_secret:
    TOKEN_PEPPER = _configured_secret
else:
    # Persist a per-installation development secret so local sessions survive restarts.
    _pepper_path = DATA_DIR / ".session_pepper"
    if not _pepper_path.exists():
        _pepper_path.write_bytes(secrets.token_bytes(48))
        try: _pepper_path.chmod(0o600)
        except OSError: pass
    TOKEN_PEPPER = _pepper_path.read_bytes()
_engine_kwargs = {"pool_pre_ping": True}
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

SESSION_COOKIE = "lr_session"
CSRF_COOKIE = "lr_csrf"
SESSION_TTL_DAYS = int(os.getenv("SESSION_TTL_DAYS", "14"))
GUEST_SESSION_TTL_DAYS = max(1, min(90, int(os.getenv("GUEST_SESSION_TTL_DAYS", "30"))))
MAX_REGISTRATIONS_PER_HOUR = 12
MAX_CLASS_REGISTRATIONS_PER_HOUR = 80
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0").lower() in {"1", "true", "yes"}
password_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
_DUMMY_PASSWORD_HASH = password_hasher.hash("not-a-real-user-password-9d6c6d5f")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def token_hash(value: str) -> str:
    return hmac.new(TOKEN_PEPPER, value.encode("utf-8"), hashlib.sha256).hexdigest()


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(500))
    role: Mapped[str] = mapped_column(String(16), index=True)  # teacher | student
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserSession(Base):
    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_digest: Mapped[str] = mapped_column(String(64))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    ip: Mapped[str] = mapped_column(String(100), primary_key=True)
    window_started: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    count: Mapped[int] = mapped_column(Integer, default=0)


class TeacherInvite(Base):
    __tablename__ = "teacher_invites"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    used_by: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserToolLibrary(Base):
    __tablename__ = "user_tool_libraries"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    tools_json: Mapped[str] = mapped_column(Text, default="[]")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class UsageDaily(Base):
    """Anonymous daily totals. Never store users, addresses or file data here."""
    __tablename__ = "usage_daily"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    event: Mapped[str] = mapped_column(String(40), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    total_ms: Mapped[int] = mapped_column(Integer, default=0)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    mode: Mapped[str] = mapped_column(String(20), default="nc")
    filename: Mapped[str] = mapped_column(String(255), default="programa.nc")
    content: Mapped[str] = mapped_column(Text)
    snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_image: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    source_image_mime_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    source_image_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_image_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Classroom(Base):
    __tablename__ = "classrooms"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    teacher_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    join_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ClassroomMember(Base):
    __tablename__ = "classroom_members"
    __table_args__ = (UniqueConstraint("classroom_id", "student_id", name="uq_classroom_student"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    classroom_id: Mapped[str] = mapped_column(ForeignKey("classrooms.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Exercise(Base):
    __tablename__ = "exercises"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    classroom_id: Mapped[str] = mapped_column(ForeignKey("classrooms.id", ondelete="CASCADE"), index=True)
    teacher_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    instructions: Mapped[str] = mapped_column(Text, default="")
    starter_nc: Mapped[str] = mapped_column(Text, default="")
    due_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("exercise_id", "student_id", name="uq_exercise_student_submission"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    nc_text: Mapped[str] = mapped_column(Text)
    feedback: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    project_mode: Mapped[str] = mapped_column(String(20), default="nc")
    project_filename: Mapped[str] = mapped_column(String(255), default="programa.nc")
    project_title: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    project_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_image: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    source_image_mime_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    source_image_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_image_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SubmissionVersion(Base):
    __tablename__ = "submission_versions"
    __table_args__ = (UniqueConstraint("submission_id", "version", name="uq_submission_version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    submission_id: Mapped[str] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    nc_text: Mapped[str] = mapped_column(Text)
    project_mode: Mapped[str] = mapped_column(String(20), default="nc")
    project_filename: Mapped[str] = mapped_column(String(255), default="programa.nc")
    project_title: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    project_snapshot_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_image: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    source_image_mime_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    source_image_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    source_image_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RegisterPayload(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str
    password: str = Field(min_length=12, max_length=200)
    role: str = Field(default="student", pattern="^(student|teacher)$")
    class_code: str | None = Field(default=None, max_length=32)
    teacher_code: str | None = Field(default=None, max_length=64)


class LoginPayload(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=200)


class SetupPayload(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str
    password: str = Field(min_length=14, max_length=200)


class PasswordChangePayload(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


class ProjectPayload(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    mode: str = Field(default="nc", pattern="^(vcarve|zdepth|nc)$")
    filename: str = Field(default="programa.nc", max_length=255)
    content: str = Field(min_length=1, max_length=15_000_000)
    project_id: str | None = Field(default=None, max_length=36)
    revision: int | None = Field(default=None, ge=1)
    snapshot: dict[str, Any] | None = None
    source_image_base64: str | None = Field(default=None, max_length=16_777_216)
    source_image_mime_type: str | None = Field(default=None, max_length=80)
    source_image_name: str | None = Field(default=None, max_length=255)


class ToolLibraryPayload(BaseModel):
    revision: int = Field(ge=0)
    tools: list[dict[str, Any]] = Field(max_length=100)


class ClassroomPayload(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class JoinPayload(BaseModel):
    code: str = Field(min_length=5, max_length=32)


class ExercisePayload(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    instructions: str = Field(default="", max_length=10_000)
    starter_nc: str = Field(default="", max_length=2_000_000)
    due_date: str | None = Field(default=None, max_length=32)


class SubmissionPayload(BaseModel):
    nc_text: str = Field(min_length=1, max_length=15_000_000)
    mode: str = Field(default="nc", pattern="^(vcarve|zdepth|nc)$")
    filename: str = Field(default="programa.nc", max_length=255)
    project_title: str | None = Field(default=None, max_length=160)
    snapshot: dict[str, Any] | None = None
    source_image_base64: str | None = Field(default=None, max_length=16_777_216)
    source_image_mime_type: str | None = Field(default=None, max_length=80)
    source_image_name: str | None = Field(default=None, max_length=255)


class FeedbackPayload(BaseModel):
    feedback: str = Field(default="", max_length=10_000)
    score: int | None = Field(default=None, ge=0, le=100)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_schema() -> None:
    """Apply idempotent, additive schema migrations for existing classroom databases."""
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version VARCHAR(64) PRIMARY KEY, "
            "applied_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        ))
        applied = conn.execute(
            text("SELECT version FROM schema_migrations WHERE version=:version"),
            {"version": "001_project_snapshots"},
        ).first()
        if not applied:
            existing = {column["name"] for column in inspect(conn).get_columns("projects")}
            binary_type = str(LargeBinary().compile(dialect=conn.dialect))
            columns = (
                ("snapshot_json", "TEXT"),
                ("source_image", binary_type),
                ("source_image_mime_type", "VARCHAR(80)"),
                ("source_image_name", "VARCHAR(255)"),
                ("source_image_sha256", "VARCHAR(64)"),
            )
            for name, sql_type in columns:
                if name not in existing:
                    conn.execute(text(f'ALTER TABLE projects ADD COLUMN "{name}" {sql_type}'))
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"),
                {"version": "001_project_snapshots"},
            )

        applied = conn.execute(
            text("SELECT version FROM schema_migrations WHERE version=:version"),
            {"version": "002_submission_cam_artifacts"},
        ).first()
        if not applied:
            existing = {column["name"] for column in inspect(conn).get_columns("submissions")}
            binary_type = str(LargeBinary().compile(dialect=conn.dialect))
            columns = (
                ("version", "INTEGER NOT NULL DEFAULT 1"),
                ("project_mode", "VARCHAR(20) NOT NULL DEFAULT 'nc'"),
                ("project_filename", "VARCHAR(255) NOT NULL DEFAULT 'programa.nc'"),
                ("project_title", "VARCHAR(160)"),
                ("project_snapshot_json", "TEXT"),
                ("source_image", binary_type),
                ("source_image_mime_type", "VARCHAR(80)"),
                ("source_image_name", "VARCHAR(255)"),
                ("source_image_sha256", "VARCHAR(64)"),
            )
            for name, sql_type in columns:
                if name not in existing:
                    conn.execute(text(f'ALTER TABLE submissions ADD COLUMN "{name}" {sql_type}'))
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"),
                {"version": "002_submission_cam_artifacts"},
            )

        applied = conn.execute(
            text("SELECT version FROM schema_migrations WHERE version=:version"),
            {"version": "003_user_tool_libraries"},
        ).first()
        if not applied:
            # Base.metadata.create_all creates the table before these additive
            # migration records are applied on both fresh and existing installs.
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"),
                {"version": "003_user_tool_libraries"},
            )

        applied = conn.execute(
            text("SELECT version FROM schema_migrations WHERE version=:version"),
            {"version": "004_project_revisions"},
        ).first()
        if not applied:
            existing = {column["name"] for column in inspect(conn).get_columns("projects")}
            if "revision" not in existing:
                conn.execute(text('ALTER TABLE projects ADD COLUMN "revision" INTEGER NOT NULL DEFAULT 1'))
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:version)"),
                {"version": "004_project_revisions"},
            )


def purge_unreachable_guests(db: Session) -> int:
    """Delete guest identities that no session can open any more.

    Guests have no password: once their last session expires or is closed, the
    account and its projects cannot be reached by anyone, yet they would keep
    using database space forever. Registered accounts are never touched.
    """
    orphans = select(User.id).where(
        User.role == "guest", User.created_at < utcnow() - timedelta(days=1),
        ~select(UserSession.id).where(UserSession.user_id == User.id).exists(),
    )
    ids = list(db.scalars(orphans))
    for offset in range(0, len(ids), 500):
        batch = ids[offset:offset + 500]
        # SQLite does not enforce ON DELETE CASCADE by default.
        db.query(Project).filter(Project.owner_id.in_(batch)).delete(synchronize_session=False)
        db.query(UserToolLibrary).filter(UserToolLibrary.user_id.in_(batch)).delete(synchronize_session=False)
        db.query(User).filter(User.id.in_(batch), User.role == "guest").delete(synchronize_session=False)
    return len(ids)


USAGE_EVENTS = ("visit_guest", "visit_registered", "vcarve", "zdepth", "stock", "guests_purged")


def usage_today():
    """Current date in Spain, where the classes take place."""
    try:
        return datetime.now(ZoneInfo("Europe/Madrid")).date()
    except ZoneInfoNotFoundError:  # Windows without the tzdata package.
        return datetime.now().date()


def record_usage(event: str, count: int = 1, errors: int = 0, elapsed_ms: int = 0) -> None:
    """Add to today's totals. Statistics must never break the request they measure."""
    day = usage_today().isoformat()
    try:
        with SessionLocal() as db:
            for _ in range(2):
                changed = db.execute(
                    update(UsageDaily).where(UsageDaily.day == day, UsageDaily.event == event).values(
                        count=UsageDaily.count + count, errors=UsageDaily.errors + errors,
                        total_ms=UsageDaily.total_ms + elapsed_ms)).rowcount
                if not changed:
                    db.add(UsageDaily(day=day, event=event, count=count, errors=errors, total_ms=elapsed_ms))
                try:
                    db.commit()
                    return
                except IntegrityError:  # Another request created today's row first.
                    db.rollback()
    except SQLAlchemyError:
        logger.exception("No se pudo guardar la estadística de uso")


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    migrate_schema()
    with SessionLocal() as db:
        db.query(UserSession).filter(UserSession.expires_at < utcnow()).delete(synchronize_session=False)
        purged = purge_unreachable_guests(db)
        email = os.getenv("BOOTSTRAP_TEACHER_EMAIL", "").strip().lower()
        password = os.getenv("BOOTSTRAP_TEACHER_PASSWORD", "")
        name = os.getenv("BOOTSTRAP_TEACHER_NAME", "Profesor administrador").strip() or "Profesor administrador"
        if email and password and db.scalar(select(User).where(User.email == email)) is None:
            if len(password) < 14:
                raise RuntimeError("BOOTSTRAP_TEACHER_PASSWORD debe tener al menos 14 caracteres.")
            db.add(User(email=email, display_name=name, password_hash=password_hasher.hash(password), role="teacher", is_admin=True))
        db.commit()
    if purged:
        logger.warning("Invitados sin sesión eliminados: %d", purged)
        record_usage("guests_purged", purged)


def user_public(user: User) -> dict:
    return {"id": user.id, "email": user.email, "name": user.display_name, "role": user.role,
            "is_admin": bool(user.is_admin), "is_guest": user.role == "guest",
            "created_at": user.created_at.isoformat() if user.created_at else None}


def validate_csrf_cookie(session_token: str, csrf_token: str) -> bool:
    if not session_token or not csrf_token:
        return False
    with SessionLocal() as db:
        row = db.scalar(select(UserSession).where(UserSession.token_digest == token_hash(session_token)))
        if not row or row.expires_at < utcnow():
            return False
        return secrets.compare_digest(row.csrf_digest, token_hash(csrf_token))


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    raw = request.cookies.get(SESSION_COOKIE)
    if not raw:
        raise HTTPException(401, "Inicia sesión para continuar.")
    session_row = db.scalar(select(UserSession).where(UserSession.token_digest == token_hash(raw)))
    if not session_row or session_row.expires_at < utcnow():
        raise HTTPException(401, "La sesión ha caducado. Vuelve a iniciar sesión.")
    user = db.get(User, session_row.user_id)
    if not user or not user.active:
        raise HTTPException(401, "La cuenta no está disponible.")
    request.state.session_row = session_row
    request.state.user_role = user.role
    return user


def require_teacher(user: User = Depends(current_user)) -> User:
    if user.role != "teacher":
        raise HTTPException(403, "Esta acción está reservada al profesorado.")
    return user


def require_student(user: User = Depends(current_user)) -> User:
    if user.role != "student":
        raise HTTPException(403, "Esta acción está reservada al alumnado.")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Esta acción está reservada al administrador.")
    return user


def set_login_cookies(response: Response, db: Session, user: User, ttl_days: int | None = None) -> None:
    raw_session = secrets.token_urlsafe(48)
    csrf = secrets.token_urlsafe(32)
    db.add(UserSession(token_digest=token_hash(raw_session), csrf_digest=token_hash(csrf),
                       user_id=user.id, expires_at=utcnow() + timedelta(days=int(ttl_days or SESSION_TTL_DAYS))))
    db.commit()
    common = {"max_age": int(ttl_days or SESSION_TTL_DAYS) * 86400, "secure": COOKIE_SECURE,
              "samesite": "strict", "path": "/"}
    response.set_cookie(SESSION_COOKIE, raw_session, httponly=True, **common)
    response.set_cookie(CSRF_COOKIE, csrf, httponly=False, **common)


def new_join_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(2))


router = APIRouter(prefix="/api")


@router.get("/auth/setup-status")
def setup_status(db: Session = Depends(get_db)):
    allowed = os.getenv("APP_ENV", "development").lower() != "production"
    return {"needed": allowed and (db.scalar(select(func.count(User.id))) or 0) == 0}


@router.post("/auth/setup")
def first_run_setup(payload: SetupPayload, response: Response, db: Session = Depends(get_db)):
    if os.getenv("APP_ENV", "development").lower() == "production":
        raise HTTPException(404, "No disponible en producción. Configura la cuenta inicial mediante BOOTSTRAP_TEACHER_EMAIL y BOOTSTRAP_TEACHER_PASSWORD.")
    if (db.scalar(select(func.count(User.id))) or 0) != 0:
        raise HTTPException(409, "La configuración inicial ya se ha completado.")
    email = payload.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Introduce un correo electrónico válido.")
    user = User(email=email, display_name=payload.name.strip(), password_hash=password_hasher.hash(payload.password),
                role="teacher", is_admin=True)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "No se pudo crear el administrador inicial.")
    set_login_cookies(response, db, user)
    return {"ok": True, "user": user_public(user)}


@router.post("/auth/register")
def register(payload: RegisterPayload, request: Request, response: Response, db: Session = Depends(get_db)):
    # Throttle account creation per source IP to reduce automated public sign-ups.
    ip = request.client.host if request.client else "unknown"
    ip_key = "register:" + ip
    now = utcnow()
    attempt = db.get(LoginAttempt, ip_key)
    # A whole classroom normally shares one public IP. A valid class code proves
    # the sign-up is expected, so it gets a group-sized quota.
    has_class = payload.role == "student" and bool(payload.class_code) and db.scalar(
        select(Classroom.id).where(Classroom.join_code == payload.class_code.strip().upper())) is not None
    limit = MAX_CLASS_REGISTRATIONS_PER_HOUR if has_class else MAX_REGISTRATIONS_PER_HOUR
    if attempt and attempt.window_started > now - timedelta(hours=1) and attempt.count >= limit:
        attempt.count += 1
        db.commit()
        raise HTTPException(429, "Se han creado demasiadas cuentas desde esta conexión. Espera una hora o contacta con tu profesor.")
    if attempt is None:
        attempt = LoginAttempt(ip=ip_key, window_started=now, count=0)
        db.add(attempt)
    elif attempt.window_started <= now - timedelta(hours=1):
        attempt.window_started, attempt.count = now, 0
    attempt.count += 1
    db.commit()
    email = str(payload.email).strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(400, "Introduce un correo electrónico válido.")
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Ya existe una cuenta con ese correo.")
    role = payload.role
    invite = None
    classroom = None
    if role == "teacher":
        if not payload.teacher_code:
            raise HTTPException(403, "Necesitas un código de invitación del administrador para crear una cuenta de profesor.")
        invite = db.scalar(select(TeacherInvite).where(TeacherInvite.token_digest == token_hash(payload.teacher_code.strip()),
                                                       TeacherInvite.used_by.is_(None)))
        if not invite or invite.expires_at < utcnow():
            raise HTTPException(403, "El código de profesor no existe, ha caducado o ya se ha utilizado.")
    else:
        if payload.class_code:
            classroom = db.scalar(select(Classroom).where(Classroom.join_code == payload.class_code.strip().upper()))
            if not classroom:
                raise HTTPException(404, "El código de clase no existe.")
        elif os.getenv("ALLOW_OPEN_STUDENT_REGISTRATION", "0").lower() not in {"1", "true", "yes"}:
            raise HTTPException(403, "Para crear una cuenta de alumno necesitas el código de tu clase.")
    user = User(email=email, display_name=payload.name.strip(), password_hash=password_hasher.hash(payload.password), role=role)
    db.add(user)
    try:
        db.flush()
        if classroom is not None:
            db.add(ClassroomMember(classroom_id=classroom.id, student_id=user.id))
        if invite is not None:
            claimed = db.execute(update(TeacherInvite).where(
                TeacherInvite.id == invite.id, TeacherInvite.used_by.is_(None), TeacherInvite.expires_at > utcnow()
            ).values(used_by=user.id))
            if claimed.rowcount != 1:
                raise HTTPException(403, "El código de profesor acaba de utilizarse o ha caducado.")
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "No se pudo crear la cuenta. Comprueba el correo o el código de invitación.")
    set_login_cookies(response, db, user)
    return {"ok": True, "user": user_public(user)}


@router.post("/auth/login")
def login(payload: LoginPayload, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    ip_key = ip + ":" + hashlib.sha256(str(payload.email).strip().lower().encode("utf-8")).hexdigest()[:20]
    attempt = db.get(LoginAttempt, ip_key)
    now = utcnow()
    if attempt and attempt.window_started > now - timedelta(minutes=15) and attempt.count >= 10:
        raise HTTPException(429, "Demasiados intentos. Espera 15 minutos antes de volver a intentarlo.")
    if attempt is None:
        attempt = LoginAttempt(ip=ip_key, window_started=now, count=0)
        db.add(attempt)
    elif attempt.window_started <= now - timedelta(minutes=15):
        attempt.window_started, attempt.count = now, 0
    user = db.scalar(select(User).where(User.email == str(payload.email).strip().lower()))
    valid = False
    try:
        valid_hash = user.password_hash if user and user.active else _DUMMY_PASSWORD_HASH
        valid = password_hasher.verify(valid_hash, payload.password) and bool(user and user.active)
    except (VerifyMismatchError, VerificationError):
        valid = False
    if not valid:
        attempt.count += 1
        db.commit()
        raise HTTPException(401, "Correo o contraseña incorrectos.")
    attempt.count = 0
    if password_hasher.check_needs_rehash(user.password_hash):
        user.password_hash = password_hasher.hash(payload.password)
    db.commit()
    set_login_cookies(response, db, user)
    return {"ok": True, "user": user_public(user)}


@router.post("/auth/change-password")
def change_password(payload: PasswordChangePayload, response: Response,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        valid = password_hasher.verify(user.password_hash, payload.current_password)
    except (VerifyMismatchError, VerificationError):
        valid = False
    if not valid:
        raise HTTPException(400, "La contraseña actual no es correcta.")
    if payload.current_password == payload.new_password:
        raise HTTPException(400, "La nueva contraseña debe ser diferente.")
    user.password_hash = password_hasher.hash(payload.new_password)
    db.query(UserSession).filter(UserSession.user_id == user.id).delete(synchronize_session=False)
    db.commit()
    set_login_cookies(response, db, user)
    return {"ok": True, "message": "Contraseña actualizada. Se han cerrado las demás sesiones."}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        db.query(UserSession).filter(UserSession.token_digest == token_hash(raw)).delete(synchronize_session=False)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/", secure=COOKIE_SECURE, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", secure=COOKIE_SECURE, httponly=False, samesite="strict")
    return {"ok": True}



@router.post("/auth/guest")
def create_guest_session(request: Request, response: Response, db: Session = Depends(get_db)):
    """Create or reuse a restricted guest workspace without requiring registration."""
    raw = request.cookies.get(SESSION_COOKIE)
    if raw:
        existing = db.scalar(select(UserSession).where(UserSession.token_digest == token_hash(raw)))
        if existing and existing.expires_at >= utcnow():
            existing_user = db.get(User, existing.user_id)
            if existing_user and existing_user.active and existing_user.role == "guest":
                return {"ok": True, "user": user_public(existing_user), "reused": True}

    # Limit creation of throwaway guest identities while allowing repeat visits
    # from an already authenticated guest browser without consuming this quota.
    ip = request.client.host if request.client else "unknown"
    ip_key = "guest:" + ip
    now = utcnow()
    attempt = db.get(LoginAttempt, ip_key)
    if attempt is None:
        attempt = LoginAttempt(ip=ip_key, window_started=now, count=0)
        db.add(attempt)
    elif attempt.window_started <= now - timedelta(hours=1):
        attempt.window_started, attempt.count = now, 0
    if attempt.count >= 30:
        raise HTTPException(429, "Se han creado demasiadas sesiones de invitado desde esta conexión. Inténtalo más tarde.")
    attempt.count += 1
    db.commit()

    guest = User(
        email=f"guest-{uuid4().hex}@guest.logoraster.invalid",
        display_name="Invitado",
        password_hash=password_hasher.hash(secrets.token_urlsafe(40)),
        role="guest",
        is_admin=False,
    )
    db.add(guest)
    db.commit()
    set_login_cookies(response, db, guest, ttl_days=GUEST_SESSION_TTL_DAYS)
    return {"ok": True, "user": user_public(guest), "reused": False}

@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return {"ok": True, "user": user_public(user)}


MAX_PROJECT_IMAGE_BYTES = 12 * 1024 * 1024
MAX_ACCOUNT_IMAGE_BYTES = 100 * 1024 * 1024
MAX_SUBMISSION_VERSIONS = 50
MAX_SUBMISSION_IMAGE_BYTES = 100 * 1024 * 1024
MAX_SUBMISSION_TEXT_BYTES = 100 * 1024 * 1024
_PROJECT_IMAGE_SIGNATURES = {
    "image/png": lambda data: data.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))),
    "image/jpeg": lambda data: data.startswith(bytes((255, 216, 255))),
    "image/webp": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    "image/bmp": lambda data: data.startswith(b"BM"),
    "image/tiff": lambda data: data.startswith((bytes((73, 73, 42, 0)), bytes((77, 77, 0, 42)))),
}


def _decode_project_image(encoded: str | None, mime_type: str | None) -> tuple[bytes | None, str | None]:
    if not encoded:
        return None, None
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        raise HTTPException(400, "La imagen del proyecto no contiene datos base64 válidos.")
    if not raw or len(raw) > MAX_PROJECT_IMAGE_BYTES:
        raise HTTPException(413, "La imagen del proyecto debe ocupar como máximo 12 MB. Reduce su tamaño y vuelve a guardarlo.")
    mime = (mime_type or "").strip().lower()
    signature_check = _PROJECT_IMAGE_SIGNATURES.get(mime)
    if signature_check is None or not signature_check(raw):
        raise HTTPException(415, "Formato de imagen no admitido para guardar proyectos. Usa PNG, JPEG, WEBP, BMP o TIFF.")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.width < 1 or image.height < 1 or image.width * image.height > 64_000_000:
                raise HTTPException(413, "La imagen del proyecto supera el límite de 64 megapíxeles.")
            detected_format = (image.format or "").upper()
            expected_format = {"image/png":"PNG", "image/jpeg":"JPEG", "image/webp":"WEBP",
                               "image/bmp":"BMP", "image/tiff":"TIFF"}[mime]
            if detected_format != expected_format:
                raise HTTPException(415, "El tipo MIME de la imagen no coincide con su contenido.")
            image.verify()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(415, "El archivo de imagen está dañado o no se puede validar.")
    return raw, mime


@router.get("/projects")
def list_projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Project).where(Project.owner_id == user.id).order_by(Project.updated_at.desc()).limit(200)).all()
    return {"projects": [{"id": p.id, "title": p.title, "mode": p.mode, "filename": p.filename,
                           "has_snapshot": bool(p.snapshot_json), "has_source_image": p.source_image is not None,
                           "revision": p.revision, "updated_at": p.updated_at.isoformat()} for p in rows]}


@router.post("/projects")
def save_project(payload: ProjectPayload, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Project, payload.project_id) if payload.project_id else None
    if payload.project_id and (not p or p.owner_id != user.id):
        raise HTTPException(404, "Proyecto no encontrado.")
    image_bytes, image_mime = _decode_project_image(payload.source_image_base64, payload.source_image_mime_type)
    snapshot_json = json.dumps(payload.snapshot or {}, ensure_ascii=False, separators=(",", ":"))
    if len(snapshot_json.encode("utf-8")) > 1_000_000:
        raise HTTPException(413, "Los parámetros guardados del proyecto superan el límite de 1 MB.")

    count = db.scalar(select(func.count(Project.id)).where(Project.owner_id == user.id)) or 0
    if p is None and count >= 200:
        raise HTTPException(413, "Has alcanzado el límite de 200 proyectos guardados. Borra alguno antes de añadir más.")
    stored_chars = db.scalar(select(func.coalesce(func.sum(func.length(Project.content)), 0)).where(Project.owner_id == user.id)) or 0
    previous_chars = len(p.content or "") if p else 0
    if stored_chars - previous_chars + len(payload.content) > 100_000_000:
        raise HTTPException(413, "El espacio de proyectos de esta cuenta está lleno (100 MB de texto NC).")

    if image_bytes is not None:
        stored_image_bytes = db.scalar(select(func.coalesce(func.sum(func.length(Project.source_image)), 0)).where(Project.owner_id == user.id)) or 0
        previous_image_bytes = len(p.source_image or b"") if p else 0
        if stored_image_bytes - previous_image_bytes + len(image_bytes) > MAX_ACCOUNT_IMAGE_BYTES:
            raise HTTPException(413, "El espacio de imágenes de esta cuenta está lleno (100 MB). Borra proyectos antiguos antes de continuar.")

    if p is None:
        p = Project(owner_id=user.id, title=payload.title.strip(), mode=payload.mode,
                    filename=Path(payload.filename.replace("\\", "/")).name[:255], content=payload.content)
        db.add(p)
    else:
        expected_revision = payload.revision if payload.revision is not None else p.revision
        if expected_revision != p.revision:
            raise HTTPException(409, {
                "message": "El proyecto ha cambiado en otro dispositivo.",
                "current_revision": p.revision,
                "submitted_revision": expected_revision,
            })
        claimed = db.execute(
            update(Project)
            .where(Project.id == p.id, Project.owner_id == user.id, Project.revision == expected_revision)
            .values(revision=Project.revision + 1, updated_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            db.rollback()
            current_revision = db.scalar(select(Project.revision).where(Project.id == p.id, Project.owner_id == user.id))
            raise HTTPException(409, {
                "message": "El proyecto ha cambiado en otro dispositivo.",
                "current_revision": current_revision,
                "submitted_revision": expected_revision,
            })
        p.revision = expected_revision + 1
        p.title = payload.title.strip()
        p.mode = payload.mode
        p.filename = Path(payload.filename.replace("\\", "/")).name[:255]
        p.content = payload.content
        p.updated_at = utcnow()

    p.snapshot_json = snapshot_json
    # Distinguish an omitted field (legacy client: preserve the existing image)
    # from an explicit null (current client: clear the image for an NC-only project).
    if "source_image_base64" in payload.model_fields_set:
        if image_bytes is None:
            p.source_image = None
            p.source_image_mime_type = None
            p.source_image_name = None
            p.source_image_sha256 = None
        else:
            p.source_image = image_bytes
            p.source_image_mime_type = image_mime
            p.source_image_name = Path((payload.source_image_name or payload.filename).replace("\\", "/")).name[:255]
            p.source_image_sha256 = hashlib.sha256(image_bytes).hexdigest()
    db.commit()
    return {"ok": True, "project": {"id": p.id, "title": p.title, "mode": p.mode, "filename": p.filename,
                                    "has_snapshot": bool(p.snapshot_json), "has_source_image": p.source_image is not None,
                                    "source_image_sha256": p.source_image_sha256, "revision": p.revision}}


@router.get("/projects/{project_id}")
def get_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Project, project_id)
    if not p or p.owner_id != user.id:
        raise HTTPException(404, "Proyecto no encontrado.")
    try:
        snapshot = json.loads(p.snapshot_json) if p.snapshot_json else {}
    except (ValueError, TypeError):
        snapshot = {}
    return {"id": p.id, "title": p.title, "mode": p.mode, "filename": p.filename, "content": p.content,
            "snapshot": snapshot, "revision": p.revision,
            "source_image_base64": base64.b64encode(p.source_image).decode("ascii") if p.source_image is not None else None,
            "source_image_mime_type": p.source_image_mime_type,
            "source_image_name": p.source_image_name, "source_image_sha256": p.source_image_sha256}


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Project, project_id)
    if not p or p.owner_id != user.id:
        raise HTTPException(404, "Proyecto no encontrado.")
    db.delete(p); db.commit()
    return {"ok": True}


TOOL_LIBRARY_MATERIALS = {
    "birch-plywood", "solid-hardwood", "solid-softwood", "mdf",
    "plastics", "aluminium", "custom",
}


def _tool_number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise HTTPException(422, f"El valor {label} no es numérico.")
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        raise HTTPException(422, f"El valor {label} no es numérico.")
    if not math.isfinite(numeric) or numeric < minimum or numeric > maximum:
        raise HTTPException(422, f"El valor {label} debe estar entre {minimum:g} y {maximum:g}.")
    return numeric


def _normalize_tool_library(raw_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(raw_tools) > 100:
        raise HTTPException(413, "La biblioteca admite como máximo 100 herramientas.")
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(raw_tools):
        if not isinstance(raw, dict):
            raise HTTPException(422, f"La herramienta {index + 1} no es un objeto válido.")
        tool_id = str(raw.get("id") or "").strip()
        name = str(raw.get("name") or "").strip()
        tool_type = str(raw.get("type") or "")
        if not tool_id or len(tool_id) > 80 or tool_id in seen_ids:
            raise HTTPException(422, f"El identificador de la herramienta {index + 1} está vacío, repetido o es demasiado largo.")
        if not name or len(name) > 80:
            raise HTTPException(422, f"El nombre de la herramienta {index + 1} debe tener entre 1 y 80 caracteres.")
        if tool_type not in {"V-bit", "flat", "ball"}:
            raise HTTPException(422, f"La geometría de la herramienta {name} no está admitida.")
        seen_ids.add(tool_id)

        diameter = _tool_number(raw.get("diameter"), f"diámetro de {name}", 0.05, 100)
        angle = _tool_number(raw.get("angle", 90), f"ángulo de {name}", 1, 179)
        tip = _tool_number(raw.get("tip", 0), f"punta de {name}", 0, diameter)
        cut_length = _tool_number(raw.get("cutLength"), f"longitud de corte de {name}", 0.1, 500)
        shank = _tool_number(raw.get("shank", diameter), f"mango de {name}", 0.05, 100)
        total_length = _tool_number(raw.get("totalLength", cut_length), f"longitud total de {name}", 0.1, 500)
        if total_length < cut_length:
            raise HTTPException(422, f"La longitud total de {name} no puede ser menor que la longitud de corte.")

        profiles_raw = raw.get("cutProfiles") or {}
        if not isinstance(profiles_raw, dict) or len(profiles_raw) > len(TOOL_LIBRARY_MATERIALS):
            raise HTTPException(422, f"Los perfiles de material de {name} no son válidos.")
        profiles: dict[str, dict[str, Any]] = {}
        for material, profile_raw in profiles_raw.items():
            if material not in TOOL_LIBRARY_MATERIALS or not isinstance(profile_raw, dict):
                raise HTTPException(422, f"El perfil de material {material} de {name} no está admitido.")
            profile: dict[str, Any] = {}
            for key, value in profile_raw.items():
                if key == "source":
                    source = str(value or "").strip()
                    if len(source) > 160:
                        raise HTTPException(422, f"La referencia del perfil {name}/{material} supera 160 caracteres.")
                    if source:
                        profile["source"] = source
                elif key in {"spindleRpm", "feedXY", "plunge", "stepDown", "stepOver"}:
                    maximum = 100_000 if key in {"spindleRpm", "feedXY", "plunge"} else 500
                    profile[key] = _tool_number(value, f"{key} de {name}/{material}", 0.001, maximum)
                else:
                    raise HTTPException(422, f"El campo {key} del perfil {name}/{material} no está admitido.")
            profiles[material] = profile

        normalized.append({
            "id": tool_id, "name": name, "type": tool_type,
            "diameter": diameter, "angle": angle, "tip": tip,
            "cutLength": cut_length, "shank": shank,
            "totalLength": total_length, "cutProfiles": profiles,
        })
    serialized = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(serialized.encode("utf-8")) > 1_000_000:
        raise HTTPException(413, "La biblioteca supera el límite de 1 MB.")
    return normalized


def _require_registered_tool_library_user(user: User) -> None:
    if user.role not in {"teacher", "student"}:
        raise HTTPException(403, "La sincronización de herramientas requiere una cuenta de alumno o profesor.")


@router.get("/tool-library")
def get_tool_library(user: User = Depends(current_user), db: Session = Depends(get_db)):
    _require_registered_tool_library_user(user)
    record = db.get(UserToolLibrary, user.id)
    if record is None:
        return {"tools": [], "revision": 0, "updated_at": None}
    try:
        tools = json.loads(record.tools_json or "[]")
    except (ValueError, TypeError):
        raise HTTPException(500, "La biblioteca sincronizada no se puede leer. Conserva la copia local y contacta con soporte.")
    if not isinstance(tools, list):
        raise HTTPException(500, "La biblioteca sincronizada contiene un formato no válido.")
    return {"tools": tools, "revision": int(record.revision), "updated_at": record.updated_at.isoformat() if record.updated_at else None}


@router.put("/tool-library")
def put_tool_library(payload: ToolLibraryPayload, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _require_registered_tool_library_user(user)
    normalized = _normalize_tool_library(payload.tools)
    serialized = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    record = db.get(UserToolLibrary, user.id)
    current_revision = int(record.revision) if record is not None else 0
    if payload.revision != current_revision:
        raise HTTPException(409, f"La biblioteca de la cuenta ha cambiado (revisión {current_revision}). Descárgala antes de volver a subir cambios.")
    now = utcnow()
    next_revision = current_revision + 1
    try:
        if record is None:
            if payload.revision != 0:
                raise HTTPException(409, "La biblioteca de la cuenta ha cambiado. Descárgala antes de volver a subir cambios.")
            record = UserToolLibrary(user_id=user.id, tools_json=serialized, revision=1, updated_at=now)
            db.add(record)
            db.flush()
        else:
            # Compare-and-swap at the database layer: two devices cannot both
            # overwrite the same revision after reading it concurrently.
            result = db.execute(
                update(UserToolLibrary)
                .where(
                    UserToolLibrary.user_id == user.id,
                    UserToolLibrary.revision == payload.revision,
                )
                .values(tools_json=serialized, revision=next_revision, updated_at=now)
            )
            if result.rowcount != 1:
                db.rollback()
                latest = db.get(UserToolLibrary, user.id)
                revision = int(latest.revision) if latest is not None else 0
                raise HTTPException(409, f"Conflicto al sincronizar la biblioteca (revisión actual {revision}). Descárgala y vuelve a intentarlo.")
            db.expire_all()
            record = db.get(UserToolLibrary, user.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        latest = db.get(UserToolLibrary, user.id)
        revision = int(latest.revision) if latest is not None else 0
        raise HTTPException(409, f"Conflicto al sincronizar la biblioteca (revisión actual {revision}). Descárgala y vuelve a intentarlo.")
    return {"ok": True, "tools": normalized, "revision": int(record.revision),
            "updated_at": record.updated_at.isoformat() if record.updated_at else None}


@router.get("/admin/usage")
def usage_report(days: int = Query(30, ge=1, le=366), admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    first = (usage_today() - timedelta(days=days - 1)).isoformat()
    by_day: dict[str, dict] = {}
    totals = {event: {"count": 0, "errors": 0, "average_seconds": None} for event in USAGE_EVENTS}
    elapsed = dict.fromkeys(USAGE_EVENTS, 0)
    rows = db.scalars(select(UsageDaily).where(UsageDaily.day >= first).order_by(UsageDaily.day.desc()))
    for row in rows:
        if row.event not in totals:
            continue
        by_day.setdefault(row.day, {})[row.event] = {"count": row.count, "errors": row.errors}
        totals[row.event]["count"] += row.count
        totals[row.event]["errors"] += row.errors
        elapsed[row.event] += row.total_ms
    for event in ("vcarve", "zdepth", "stock"):
        if totals[event]["count"]:
            totals[event]["average_seconds"] = round(elapsed[event] / totals[event]["count"] / 1000, 1)
    accounts = dict(db.execute(select(User.role, func.count(User.id)).group_by(User.role)).all())
    return {"ok": True, "since": db.scalar(select(func.min(UsageDaily.day))), "totals": totals,
            "accounts": {role: accounts.get(role, 0) for role in ("teacher", "student", "guest")},
            "days": [{"day": day, "events": events} for day, events in by_day.items()]}


@router.post("/admin/teacher-invites")
def create_teacher_invite(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    raw = secrets.token_urlsafe(24)
    invite = TeacherInvite(token_digest=token_hash(raw), created_by=admin.id,
                           expires_at=utcnow() + timedelta(days=7))
    db.add(invite); db.commit()
    return {"ok": True, "code": raw, "expires_at": invite.expires_at.isoformat(),
            "message": "Comparte este código una sola vez. Caduca en 7 días."}


@router.post("/classrooms")
def create_classroom(payload: ClassroomPayload, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    code = new_join_code()
    while db.scalar(select(Classroom).where(Classroom.join_code == code)):
        code = new_join_code()
    row = Classroom(teacher_id=teacher.id, name=payload.name.strip(), join_code=code)
    db.add(row); db.commit()
    return {"ok": True, "classroom": {"id": row.id, "name": row.name, "join_code": row.join_code, "member_count": 0}}


@router.post("/classrooms/{classroom_id}/rotate-code")
def rotate_classroom_code(classroom_id: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    classroom = db.get(Classroom, classroom_id)
    if not classroom or classroom.teacher_id != teacher.id:
        raise HTTPException(404, "Clase no encontrada.")
    code = new_join_code()
    while db.scalar(select(Classroom).where(Classroom.join_code == code)):
        code = new_join_code()
    classroom.join_code = code
    db.commit()
    return {"ok": True, "join_code": code}


@router.get("/classrooms")
def list_classrooms(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "teacher":
        rows = db.scalars(select(Classroom).where(Classroom.teacher_id == user.id).order_by(Classroom.created_at.desc())).all()
    else:
        rows = db.scalars(select(Classroom).join(ClassroomMember, ClassroomMember.classroom_id == Classroom.id)
                          .where(ClassroomMember.student_id == user.id).order_by(Classroom.created_at.desc())).all()
    return {"classrooms": [{"id": c.id, "name": c.name,
                            "join_code": c.join_code if user.role == "teacher" else None,
                            "member_count": db.scalar(select(func.count(ClassroomMember.id)).where(ClassroomMember.classroom_id == c.id)) or 0}
                           for c in rows]}


@router.post("/classrooms/join")
def join_classroom(payload: JoinPayload, student: User = Depends(require_student), db: Session = Depends(get_db)):
    code = payload.code.strip().upper()
    classroom = db.scalar(select(Classroom).where(Classroom.join_code == code))
    if not classroom:
        raise HTTPException(404, "Código de clase no encontrado.")
    exists = db.scalar(select(ClassroomMember).where(ClassroomMember.classroom_id == classroom.id,
                                                        ClassroomMember.student_id == student.id))
    if not exists:
        db.add(ClassroomMember(classroom_id=classroom.id, student_id=student.id)); db.commit()
    return {"ok": True, "classroom": {"id": classroom.id, "name": classroom.name}}


@router.get("/classrooms/{classroom_id}/members")
def classroom_members(classroom_id: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    classroom = db.get(Classroom, classroom_id)
    if not classroom or classroom.teacher_id != teacher.id:
        raise HTTPException(404, "Clase no encontrada.")
    rows = db.scalars(select(User).join(ClassroomMember, ClassroomMember.student_id == User.id)
                      .where(ClassroomMember.classroom_id == classroom_id).order_by(User.display_name)).all()
    return {"members": [user_public(x) for x in rows]}


@router.post("/classrooms/{classroom_id}/exercises")
def create_exercise(classroom_id: str, payload: ExercisePayload, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    classroom = db.get(Classroom, classroom_id)
    if not classroom or classroom.teacher_id != teacher.id:
        raise HTTPException(404, "Clase no encontrada.")
    exercise = Exercise(classroom_id=classroom_id, teacher_id=teacher.id, title=payload.title.strip(),
                        instructions=payload.instructions.strip(), starter_nc=payload.starter_nc, due_date=payload.due_date)
    db.add(exercise); db.commit()
    return {"ok": True, "exercise": {"id": exercise.id, "title": exercise.title}}


@router.get("/exercises")
def list_exercises(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "teacher":
        rows = db.scalars(select(Exercise).where(Exercise.teacher_id == user.id).order_by(Exercise.created_at.desc())).all()
    else:
        rows = db.scalars(select(Exercise).join(ClassroomMember, ClassroomMember.classroom_id == Exercise.classroom_id)
                          .where(ClassroomMember.student_id == user.id).order_by(Exercise.created_at.desc())).all()
    result = []
    for e in rows:
        classroom = db.get(Classroom, e.classroom_id)
        submission = db.scalar(select(Submission).where(Submission.exercise_id == e.id, Submission.student_id == user.id)) if user.role == "student" else None
        result.append({"id": e.id, "title": e.title, "instructions": e.instructions, "starter_nc": e.starter_nc,
                       "due_date": e.due_date, "classroom_id": e.classroom_id, "classroom_name": classroom.name if classroom else "",
                       "submitted": bool(submission), "submitted_at": submission.submitted_at.isoformat() if submission else None,
                       "feedback": submission.feedback if submission else "", "score": submission.score if submission else None})
    return {"exercises": result}


@router.post("/exercises/{exercise_id}/submit")
def submit_exercise(exercise_id: str, payload: SubmissionPayload, student: User = Depends(require_student), db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise:
        raise HTTPException(404, "Ejercicio no encontrado.")
    member = db.scalar(select(ClassroomMember).where(ClassroomMember.classroom_id == exercise.classroom_id,
                                                       ClassroomMember.student_id == student.id))
    if not member:
        raise HTTPException(403, "No perteneces a la clase asignada a este ejercicio.")

    image_bytes, image_mime = _decode_project_image(payload.source_image_base64, payload.source_image_mime_type)
    snapshot_json = (json.dumps(payload.snapshot, ensure_ascii=False, separators=(",", ":"))
                     if payload.snapshot is not None else None)
    if snapshot_json is not None and len(snapshot_json.encode("utf-8")) > 1_000_000:
        raise HTTPException(413, "Los parámetros CAM de la entrega superan el límite de 1 MB.")
    if payload.snapshot and payload.snapshot.get("mode") not in (None, payload.mode):
        raise HTTPException(422, "El modo de la instantánea CAM no coincide con el modo de la entrega.")

    existing = db.scalar(select(Submission).where(
        Submission.exercise_id == exercise_id, Submission.student_id == student.id
    ))
    stored_text = (
        (db.scalar(select(func.coalesce(func.sum(func.length(Submission.nc_text)), 0))
                   .where(Submission.student_id == student.id)) or 0)
        + (db.scalar(select(func.coalesce(func.sum(func.length(Submission.project_snapshot_json)), 0))
                     .where(Submission.student_id == student.id)) or 0)
        + (db.scalar(select(func.coalesce(func.sum(func.length(SubmissionVersion.nc_text)), 0))
                     .join(Submission, Submission.id == SubmissionVersion.submission_id)
                     .where(Submission.student_id == student.id)) or 0)
        + (db.scalar(select(func.coalesce(func.sum(func.length(SubmissionVersion.project_snapshot_json)), 0))
                     .join(Submission, Submission.id == SubmissionVersion.submission_id)
                     .where(Submission.student_id == student.id)) or 0)
    )
    if stored_text + len(payload.nc_text) + len(snapshot_json or "") > MAX_SUBMISSION_TEXT_BYTES:
        raise HTTPException(413, "El espacio de entregas de esta cuenta está lleno (100 MB de NC y parámetros CAM).")

    stored_images = (
        (db.scalar(select(func.coalesce(func.sum(func.length(Submission.source_image)), 0))
                   .where(Submission.student_id == student.id)) or 0)
        + (db.scalar(select(func.coalesce(func.sum(func.length(SubmissionVersion.source_image)), 0))
                     .join(Submission, Submission.id == SubmissionVersion.submission_id)
                     .where(Submission.student_id == student.id)) or 0)
    )
    if image_bytes is not None and stored_images + len(image_bytes) > MAX_SUBMISSION_IMAGE_BYTES:
        raise HTTPException(413, "El espacio de imágenes de las entregas está lleno (100 MB).")

    clean_filename = Path(payload.filename.replace("\\", "/")).name[:255] or "programa.nc"
    clean_title = (payload.project_title or clean_filename).strip()[:160]
    now = utcnow()
    if existing:
        current_version = int(existing.version or 1)
        if current_version >= MAX_SUBMISSION_VERSIONS:
            raise HTTPException(409, f"Esta entrega ha alcanzado el límite de {MAX_SUBMISSION_VERSIONS} versiones.")
        db.add(SubmissionVersion(
            submission_id=existing.id, version=current_version, nc_text=existing.nc_text,
            project_mode=existing.project_mode or "nc", project_filename=existing.project_filename or "programa.nc",
            project_title=existing.project_title, project_snapshot_json=existing.project_snapshot_json,
            source_image=existing.source_image, source_image_mime_type=existing.source_image_mime_type,
            source_image_name=existing.source_image_name, source_image_sha256=existing.source_image_sha256,
            submitted_at=existing.submitted_at,
        ))
        existing.version = current_version + 1
        existing.nc_text = payload.nc_text
        existing.project_mode = payload.mode
        existing.project_filename = clean_filename
        existing.project_title = clean_title
        existing.project_snapshot_json = snapshot_json
        existing.source_image = image_bytes
        existing.source_image_mime_type = image_mime
        existing.source_image_name = Path((payload.source_image_name or clean_filename).replace("\\", "/")).name[:255] if image_bytes is not None else None
        existing.source_image_sha256 = hashlib.sha256(image_bytes).hexdigest() if image_bytes is not None else None
        existing.submitted_at = now
        existing.feedback = ""
        existing.score = None
        version_number = existing.version
    else:
        submission = Submission(
            exercise_id=exercise_id, student_id=student.id, nc_text=payload.nc_text,
            project_mode=payload.mode, project_filename=clean_filename, project_title=clean_title,
            project_snapshot_json=snapshot_json, source_image=image_bytes, source_image_mime_type=image_mime,
            source_image_name=Path((payload.source_image_name or clean_filename).replace("\\", "/")).name[:255] if image_bytes is not None else None,
            source_image_sha256=hashlib.sha256(image_bytes).hexdigest() if image_bytes is not None else None,
            version=1, submitted_at=now,
        )
        db.add(submission)
        version_number = 1
    db.commit()
    return {"ok": True, "version": version_number,
            "message": f"Entrega CAM/NC registrada correctamente (versión {version_number})."}


@router.get("/exercises/{exercise_id}/submissions")
def list_submissions(exercise_id: str, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    exercise = db.get(Exercise, exercise_id)
    if not exercise or exercise.teacher_id != teacher.id:
        raise HTTPException(404, "Ejercicio no encontrado.")
    rows = db.scalars(select(Submission).where(Submission.exercise_id == exercise_id).order_by(Submission.submitted_at.desc())).all()
    result = []
    for submission in rows:
        previous = db.scalars(select(SubmissionVersion).where(
            SubmissionVersion.submission_id == submission.id
        ).order_by(SubmissionVersion.version.asc())).all()
        def version_summary(item, current=False):
            return {
                "version": item.version, "current": current,
                "mode": item.project_mode or "nc", "filename": item.project_filename or "programa.nc",
                "title": item.project_title or "", "has_snapshot": bool(item.project_snapshot_json),
                "has_source_image": item.source_image is not None,
                "submitted_at": item.submitted_at.isoformat() if item.submitted_at else None,
            }
        result.append({
            "id": submission.id, "student": user_public(db.get(User, submission.student_id)),
            "submitted_at": submission.submitted_at.isoformat(), "nc_text": submission.nc_text,
            "feedback": submission.feedback, "score": submission.score, "version": submission.version or 1,
            "mode": submission.project_mode or "nc", "filename": submission.project_filename or "programa.nc",
            "title": submission.project_title or "", "has_snapshot": bool(submission.project_snapshot_json),
            "has_source_image": submission.source_image is not None,
            "versions": [version_summary(item) for item in previous] + [version_summary(submission, True)],
        })
    return {"submissions": result}


@router.get("/submissions/{submission_id}/artifact")
def get_submission_artifact(submission_id: str, version: int | None = None,
                            teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    submission = db.get(Submission, submission_id)
    if not submission:
        raise HTTPException(404, "Entrega no encontrada.")
    exercise = db.get(Exercise, submission.exercise_id)
    if not exercise or exercise.teacher_id != teacher.id:
        raise HTTPException(404, "Entrega no encontrada.")
    requested_version = int(version or submission.version or 1)
    if requested_version == int(submission.version or 1):
        artifact = submission
    else:
        artifact = db.scalar(select(SubmissionVersion).where(
            SubmissionVersion.submission_id == submission.id,
            SubmissionVersion.version == requested_version,
        ))
    if artifact is None:
        raise HTTPException(404, "No existe esa versión de la entrega.")
    try:
        snapshot = json.loads(artifact.project_snapshot_json) if artifact.project_snapshot_json else {}
    except (ValueError, TypeError):
        snapshot = {}
    return {
        "id": None,
        "title": f"Entrega · {exercise.title} · v{requested_version}",
        "mode": artifact.project_mode or "nc",
        "filename": artifact.project_filename or "programa.nc",
        "content": artifact.nc_text,
        "snapshot": snapshot,
        "source_image_base64": base64.b64encode(artifact.source_image).decode("ascii") if artifact.source_image is not None else None,
        "source_image_mime_type": artifact.source_image_mime_type,
        "source_image_name": artifact.source_image_name,
        "source_image_sha256": artifact.source_image_sha256,
    }


@router.post("/submissions/{submission_id}/feedback")
def feedback_submission(submission_id: str, payload: FeedbackPayload, teacher: User = Depends(require_teacher), db: Session = Depends(get_db)):
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(404, "Entrega no encontrada.")
    exercise = db.get(Exercise, sub.exercise_id)
    if not exercise or exercise.teacher_id != teacher.id:
        raise HTTPException(404, "Entrega no encontrada.")
    sub.feedback = payload.feedback.strip(); sub.score = payload.score; db.commit()
    return {"ok": True}
