import os
from datetime import UTC, date, datetime
from time import time_ns
from typing import ClassVar
from uuid import uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from oip import config  # noqa: F401 - load project environment


def uid():
    return uuid4().hex


def now():
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {
        str: String(64),
        dict: JSON,
        list: JSON,
        datetime: DateTime,
    }


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))


class DeviceSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    expires: Mapped[datetime]


class Project(Base):
    __tablename__ = "strategies"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    owner: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(128))
    official: Mapped[bool] = mapped_column(default=False)


class Version(Base):
    __tablename__ = "strategy_versions"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"))
    source_id: Mapped[str | None] = mapped_column(ForeignKey("strategy_versions.id"))
    revision: Mapped[int] = mapped_column(server_default="1", default=1)
    edit_regions: Mapped[list | None]
    kind: Mapped[str | None]
    code_ref: Mapped[str] = mapped_column(String(200))
    digest: Mapped[str]
    pool: Mapped[list]
    params: Mapped[dict]
    limits: Mapped[dict]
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


class Job(Base):
    __tablename__ = "jobs"
    # NULL for queued/finished rows. Both databases enforce one active slot per user.
    __table_args__ = (UniqueConstraint("owner", "slot", name="one_running_job"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=job_id)
    owner: Mapped[str] = mapped_column(ForeignKey("users.id"))
    version_id: Mapped[str] = mapped_column(ForeignKey("strategy_versions.id"))
    kind: Mapped[str] = mapped_column(default="backtest")
    status: Mapped[str] = mapped_column(default="queued", index=True)
    slot: Mapped[int | None]
    inputs: Mapped[dict]
    snapshot: Mapped[dict | None]
    error: Mapped[str | None] = mapped_column(String(512))
    created: Mapped[datetime] = mapped_column(default=now)
    started: Mapped[datetime | None]
    finished: Mapped[datetime | None]
    deadline: Mapped[datetime | None]


class Result(Base):
    __tablename__ = "backtest_results"
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    metrics: Mapped[dict]
    files: Mapped[dict]


engine = create_async_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
Session = async_sessionmaker(engine, expire_on_commit=False)
