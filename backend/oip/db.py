import json
import os
import secrets
from datetime import UTC, date, datetime
from decimal import Decimal
from time import time_ns
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    Double,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.dialects.mysql import DATETIME, LONGTEXT
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from oip.config import database_settings


def uid():
    return uuid4().hex


def now():
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {
        str: String(64),
        dict: JSON,
        list: JSON,
        datetime: DateTime().with_variant(DATETIME(fsp=6), "mysql"),
        float: Float().with_variant(Double(), "mysql"),
    }


def new_public_id():
    return 10_000_000 + secrets.randbelow(90_000_000)


def initial_public_id(context):
    # Direct ORM inserts in fixtures share the same domain rules.
    if (context.get_current_parameters().get("id") or "").startswith("guest-"):
        return None
    return new_public_id()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "(id LIKE 'guest-%' AND public_id IS NULL) OR "
            "(id NOT LIKE 'guest-%' AND public_id IS NOT NULL "
            "AND public_id BETWEEN 10000000 AND 99999999)",
            name="valid_public_id",
        ).ddl_if(dialect="mysql"),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    public_id: Mapped[int | None] = mapped_column(
        Integer, default=initial_public_id, index=True, unique=True
    )
    is_admin: Mapped[bool] = mapped_column(default=False, server_default="0")
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))  # Empty without a password
    nickname: Mapped[str | None]
    alerts: Mapped[bool] = mapped_column(default=True, server_default="1")

    email: Mapped[str | None] = mapped_column(String(254), index=True, unique=True)
    email_verified: Mapped[datetime | None]
    mail_language: Mapped[str | None] = mapped_column(String(2))
    # A fresh subscription on opt-in also invalidates links from older emails.
    mail_subscription: Mapped[str | None] = mapped_column(index=True)


class IssuedUID(Base):
    """A one-column reference pins the issued number without MySQL triggers."""

    __tablename__ = "issued_uids"
    public_id: Mapped[int] = mapped_column(
        ForeignKey("users.public_id", onupdate="RESTRICT", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )


@event.listens_for(User, "after_insert")
def pin_uid(mapper, connection, account):
    if account.public_id is not None:
        connection.execute(
            IssuedUID.__table__.insert().values(public_id=account.public_id)
        )


class MailCode(Base):
    __tablename__ = "mail_codes"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    purpose: Mapped[str]
    email: Mapped[str] = mapped_column(String(254), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    digest: Mapped[str]
    source: Mapped[str] = mapped_column(index=True)
    errors: Mapped[int] = mapped_column(default=0)
    expires: Mapped[datetime]
    created: Mapped[datetime] = mapped_column(default=now, index=True)


class MailQuota(Base):
    """One row coordinates the rolling limits and the daily budget across processes."""

    __tablename__ = "mail_quota"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date]
    used: Mapped[int]
    rebalance_used: Mapped[int] = mapped_column(default=0, server_default="0")


class TurnstileToken(Base):
    __tablename__ = "turnstile_tokens"
    digest: Mapped[str] = mapped_column(primary_key=True)
    expires: Mapped[datetime] = mapped_column(index=True)


class RebalanceMail(Base):
    __tablename__ = "rebalance_mail"
    __table_args__ = (UniqueConstraint("owner", "day", name="one_mail_per_day"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"))
    day: Mapped[date]
    items: Mapped[list]
    attempts: Mapped[int] = mapped_column(default=0)
    due: Mapped[datetime | None] = mapped_column(default=now, index=True)
    lease: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="pending")


class Identity(Base):
    """An account at a sign-in provider. Nothing but its number there is kept."""

    __tablename__ = "identities"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", name="one_login_per_provider"),
    )
    provider: Mapped[str] = mapped_column(primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created: Mapped[datetime] = mapped_column(default=now)


class DeviceSession(Base):
    __tablename__ = "sessions"
    admin_at_login: Mapped[bool] = mapped_column(default=False, server_default="0")
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires: Mapped[datetime]


class Project(Base):
    __tablename__ = "strategies"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(128))
    hidden: Mapped[bool] = mapped_column(default=False, server_default="0")
    community: Mapped[bool] = mapped_column(default=False, server_default="0")
    withdrawn: Mapped[bool] = mapped_column(default=False, server_default="0")
    deleted: Mapped[datetime | None]  # Private strategies only, can be restored
    code_public: Mapped[bool] = mapped_column(default=False, server_default="0")
    official: Mapped[bool] = mapped_column(default=False)


class Version(Base):
    __tablename__ = "strategy_versions"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"))
    source_id: Mapped[str | None] = mapped_column(ForeignKey("strategy_versions.id"))
    revision: Mapped[int] = mapped_column(server_default="1", default=1)
    edit_regions: Mapped[list | None]  # Unused since whole files became editable
    kind: Mapped[str | None]
    signal_type: Mapped[str | None] = mapped_column(String(16))
    library_path: Mapped[str | None] = mapped_column(String(1024))
    code_ref: Mapped[str] = mapped_column(String(200))
    digest: Mapped[str]
    pool: Mapped[list]
    params: Mapped[dict]
    limits: Mapped[dict]
    engine: Mapped[str] = mapped_column(default="aqtrader", server_default="akquant")
    market: Mapped[str | None]
    universe: Mapped[str | None]
    benchmark: Mapped[str | None]
    locked: Mapped[bool] = mapped_column(default=False, server_default="0")
    source_released: Mapped[bool] = mapped_column(default=False, server_default="0")
    restricted: Mapped[bool] = mapped_column(default=False, server_default="0")
    placeholder: Mapped[bool] = mapped_column(default=False, server_default="0")
    note: Mapped[str | None] = mapped_column(Text)
    standard_start: Mapped[date | None]
    standard_end: Mapped[date | None]
    profile_draft: Mapped[bool] = mapped_column(default=False, server_default="0")
    oos_start: Mapped[date | None]
    tags: Mapped[list | None]
    summary: Mapped[str | None] = mapped_column(Text)
    how_it_works: Mapped[str | None] = mapped_column(Text)
    highlights: Mapped[str | None] = mapped_column(Text)
    rebalance_frequency: Mapped[str | None]
    rebalance_threshold: Mapped[float | None]


def job_id():
    # Stable submission order even when MySQL stores created at second precision.
    return f"{time_ns():016x}{uid()[:16]}"


class BacktestUse(Base):
    """An admission survives deletion of the strategy and its history."""

    __tablename__ = "backtest_uses"
    __table_args__ = (Index("ix_backtest_owner_created", "owner", "created"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created: Mapped[datetime] = mapped_column(default=now)
    pending: Mapped[bool] = mapped_column(default=False)


class Job(Base):
    __tablename__ = "jobs"
    # NULL for queued/finished rows. Both databases enforce one active slot per user.
    __table_args__ = (
        UniqueConstraint("owner", "slot", name="one_running_job"),
        Index("ix_job_owner_started", "owner", "started"),
        CheckConstraint(
            "kind = 'generate' OR version_id IS NOT NULL",
            name="version_required_for_execution",
        ),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=job_id)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"))
    version_id: Mapped[str | None] = mapped_column(ForeignKey("strategy_versions.id"))
    kind: Mapped[str] = mapped_column(default="backtest")
    status: Mapped[str] = mapped_column(default="queued", index=True)
    favorite: Mapped[bool] = mapped_column(default=False, server_default="0")
    memo: Mapped[str | None] = mapped_column(String(200))
    slot: Mapped[int | None]
    inputs: Mapped[dict]
    snapshot: Mapped[dict | None]
    error: Mapped[str | None] = mapped_column(String(512))
    created: Mapped[datetime] = mapped_column(default=now)
    started: Mapped[datetime | None]
    finished: Mapped[datetime | None]
    deadline: Mapped[datetime | None]


class Follow(Base):
    __tablename__ = "follows"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(
        ForeignKey("strategies.id"), primary_key=True
    )


class ExactDocument(TypeDecorator):
    """MySQL's native JSON renderer can shorten a double's final digit.
    Preserve Python's round-trip representation for settlement comparisons.
    """

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(
            LONGTEXT() if dialect.name == "mysql" else JSON()
        )

    def process_bind_param(self, value, dialect):
        return json.dumps(value, allow_nan=False) if dialect.name == "mysql" else value

    def process_result_value(self, value, dialect):
        # An outer join without a match has no document at all.
        if value is None or dialect.name != "mysql":
            return value
        return json.loads(value)


class Result(Base):
    __tablename__ = "backtest_results"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    metrics: Mapped[dict] = mapped_column(ExactDocument())
    files: Mapped[dict]


class Close(Base):
    """Only the series prefix through day is visible to API readers."""

    __tablename__ = "portfolio_closes"
    id: Mapped[str] = mapped_column(primary_key=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    day: Mapped[date]
    series_ref: Mapped[str] = mapped_column(String(300))
    cash: Mapped[float] = mapped_column(Double)
    metrics: Mapped[dict] = mapped_column(ExactDocument())
    snapshot: Mapped[dict]
    signal: Mapped[dict] = mapped_column(ExactDocument())


class Shared(Base):
    __tablename__ = "shared_results"
    version_id: Mapped[str] = mapped_column(
        ForeignKey("strategy_versions.id"), primary_key=True
    )
    close_id: Mapped[str] = mapped_column(ForeignKey("portfolio_closes.id"))


class Wallet(Base):
    """The simulated account of a user. Money is in whole US cents."""

    __tablename__ = "wallets"
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    initial: Mapped[int] = mapped_column(BigInteger)
    cash: Mapped[int] = mapped_column(BigInteger)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 6))  # Yuan per dollar, fixed


class Paper(Base):
    __tablename__ = "paper_accounts"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    replay: Mapped[bool] = mapped_column(default=False, server_default="0")
    frozen: Mapped[bool] = mapped_column(default=False, server_default="0")
    pending_start: Mapped[bool] = mapped_column(default=False, server_default="0")
    start: Mapped[date]
    initial_cash: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    amount: Mapped[int | None] = mapped_column(BigInteger)  # US cents from the wallet
    proceeds: Mapped[int | None] = mapped_column(BigInteger)
    closed: Mapped[date | None]
    close_id: Mapped[str | None] = mapped_column(ForeignKey("portfolio_closes.id"))
    error: Mapped[str | None] = mapped_column(String(512))


class SoldInvestment(Base):
    """Wallet-only receipt, independent of a removed strategy and its files."""

    __tablename__ = "sold_investments"
    id: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    start: Mapped[date]
    closed: Mapped[date]
    amount: Mapped[int] = mapped_column(BigInteger)
    proceeds: Mapped[int] = mapped_column(BigInteger)
    detail: Mapped[dict | None] = mapped_column(ExactDocument())


class PendingRemoval(Base):
    __tablename__ = "pending_removals"
    path: Mapped[str] = mapped_column(String(300), primary_key=True)


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    version_id: Mapped[str] = mapped_column(
        ForeignKey("strategy_versions.id"), index=True
    )
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("comments.id"))
    text: Mapped[str | None] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(default=now)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(default=now)


class Post(Base):
    __tablename__ = "posts"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("posts.id"), index=True)
    text: Mapped[str | None] = mapped_column(Text)  # NULL after deletion
    created: Mapped[datetime] = mapped_column(default=now, index=True)


class PostLike(Base):
    __tablename__ = "post_likes"
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)


class Mention(Base):
    __tablename__ = "post_mentions"
    post_id: Mapped[str] = mapped_column(ForeignKey("posts.id"), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(
        ForeignKey("strategies.id"), primary_key=True, index=True
    )
    label: Mapped[str] = mapped_column(String(128))  # Name as written in the text


class Media(Base):
    __tablename__ = "media"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    post_id: Mapped[str | None] = mapped_column(ForeignKey("posts.id"), index=True)
    position: Mapped[int] = mapped_column(default=0, server_default="0")
    mime: Mapped[str]
    size: Mapped[int]
    meta: Mapped[dict]
    created: Mapped[datetime] = mapped_column(default=now)


class AuthAttempt(Base):
    __tablename__ = "auth_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(index=True)
    created: Mapped[datetime] = mapped_column(default=now, index=True)


class AICall(Base):
    """Usage only. Messages and answers are not stored."""

    __tablename__ = "ai_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    created: Mapped[datetime] = mapped_column(default=now)


class ModelAccount(Base):
    """A removed connection stays selected but unusable until an explicit switch."""

    __tablename__ = "model_accounts"
    owner: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    provider: Mapped[str | None]
    connection_id: Mapped[str | None]
    model: Mapped[str | None] = mapped_column(String(160))
    consented: Mapped[datetime | None]
    # Null means the one-off grant has not been issued. Zero is a spent account.
    tokens: Mapped[int | None] = mapped_column(BigInteger)


class ModelConnection(Base):
    __tablename__ = "model_connections"
    __table_args__ = (
        UniqueConstraint("owner", "provider", name="provider_per_account"),
    )
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str]
    endpoint: Mapped[str] = mapped_column(String(512))
    sealed: Mapped[str] = mapped_column(Text)
    suffix: Mapped[str] = mapped_column(String(4))
    models: Mapped[list]
    verified: Mapped[bool]
    usable: Mapped[bool] = mapped_column(default=True)
    created: Mapped[datetime] = mapped_column(default=now)


class ModelAuthorization(Base):
    """Short-lived browser and session binding for OpenRouter S256."""

    __tablename__ = "model_authorizations"
    owner: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    state_hash: Mapped[str] = mapped_column(unique=True)
    browser_hash: Mapped[str]
    session_hash: Mapped[str]
    verifier: Mapped[str] = mapped_column(Text)
    previous: Mapped[str | None]
    expires: Mapped[datetime]


class PlatformDay(Base):
    __tablename__ = "ai_platform_days"
    day: Mapped[date] = mapped_column(primary_key=True)
    used: Mapped[int]


class PlatformUse(Base):
    """One upstream request, including a repair or evolution attempt."""

    __tablename__ = "ai_platform_uses"
    __table_args__ = (Index("ix_platform_status_created", "status", "created"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    model: Mapped[str] = mapped_column(String(160))
    purpose: Mapped[str]
    reserved: Mapped[int] = mapped_column(BigInteger)
    charged: Mapped[int | None] = mapped_column(BigInteger)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    estimated: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str]
    created: Mapped[datetime] = mapped_column(default=now)


class CreditEntry(Base):
    __tablename__ = "ai_credit_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    actor: Mapped[str | None]
    use_id: Mapped[str | None]
    reason: Mapped[str]
    delta: Mapped[int] = mapped_column(BigInteger)
    balance: Mapped[int] = mapped_column(BigInteger)
    created: Mapped[datetime] = mapped_column(default=now)


class Alert(Base):
    """A notice on the site. `key` keeps a repeated daily run from sending it twice."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("owner", "key", name="one_alert"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    key: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str]
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"))
    data: Mapped[dict]
    seen: Mapped[bool] = mapped_column(default=False, server_default="0")
    created: Mapped[datetime] = mapped_column(default=now)


class DailyState(Base):
    __tablename__ = "daily_state"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    asof: Mapped[date | None]
    pending: Mapped[date | None]


class DailyLog(Base):
    __tablename__ = "daily_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(index=True)
    step: Mapped[str]
    status: Mapped[str]
    seconds: Mapped[float]
    error: Mapped[str | None] = mapped_column(String(512))
    created: Mapped[datetime] = mapped_column(default=now)


url, options = database_settings()
engine = create_async_engine(
    url,
    pool_pre_ping=True,
    connect_args=options,
    hide_parameters=True,
    **(
        {"pool_size": 1, "max_overflow": 0}
        if os.getenv("OIP_BACKUP_SERVICE") == "1" and str(url).startswith("mysql")
        else {}
    ),
)
Session = async_sessionmaker(engine, expire_on_commit=False)
