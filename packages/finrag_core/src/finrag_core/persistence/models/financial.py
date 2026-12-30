from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Company(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_companies_workspace_id"),
        UniqueConstraint("workspace_id", "ticker", name="uq_companies_workspace_ticker"),
        Index("ix_companies_workspace_name", "workspace_id", "name"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    ticker: Mapped[str] = mapped_column(String(32), nullable=False)
    exchange: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)

    periods: Mapped[list["FinancialPeriod"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", passive_deletes=True
    )
    observations: Mapped[list["FinancialObservation"]] = relationship(
        back_populates="company",
        passive_deletes=True,
        foreign_keys="FinancialObservation.company_id",
    )


class FinancialPeriod(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "financial_periods"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "company_id"],
            ["companies.workspace_id", "companies.id"],
            ondelete="CASCADE",
            name="fk_financial_periods_workspace_company",
        ),
        UniqueConstraint("workspace_id", "id", name="uq_financial_periods_workspace_id"),
        UniqueConstraint(
            "company_id",
            "period_type",
            "period_start",
            "period_end",
            name="uq_financial_periods_company_range",
        ),
        CheckConstraint("period_start <= period_end", name="ck_financial_periods_date_range"),
        Index("ix_financial_periods_workspace_end", "workspace_id", "period_end"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    period_type: Mapped[str] = mapped_column(String(20), nullable=False)
    period_start: Mapped[date] = mapped_column(nullable=False)
    period_end: Mapped[date] = mapped_column(nullable=False)
    fiscal_year: Mapped[int] = mapped_column(nullable=False)
    fiscal_quarter: Mapped[int | None] = mapped_column(nullable=True)

    company: Mapped[Company] = relationship(back_populates="periods")
    observations: Mapped[list["FinancialObservation"]] = relationship(
        back_populates="financial_period",
        passive_deletes=True,
        foreign_keys="FinancialObservation.financial_period_id",
    )


class FinancialMetric(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "financial_metrics"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id", name="uq_financial_metrics_workspace_id"),
        UniqueConstraint("workspace_id", "key", name="uq_financial_metrics_workspace_key"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    observations: Mapped[list["FinancialObservation"]] = relationship(
        back_populates="financial_metric",
        passive_deletes=True,
        foreign_keys="FinancialObservation.financial_metric_id",
    )


class FinancialObservation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "financial_observations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "company_id"],
            ["companies.workspace_id", "companies.id"],
            ondelete="CASCADE",
            name="fk_financial_observations_workspace_company",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "financial_period_id"],
            ["financial_periods.workspace_id", "financial_periods.id"],
            ondelete="CASCADE",
            name="fk_financial_observations_workspace_period",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "financial_metric_id"],
            ["financial_metrics.workspace_id", "financial_metrics.id"],
            ondelete="CASCADE",
            name="fk_financial_observations_workspace_metric",
        ),
        UniqueConstraint(
            "company_id",
            "financial_period_id",
            "financial_metric_id",
            "dimension_key",
            name="uq_financial_observations_metric_period",
        ),
        Index("ix_financial_observations_workspace_company", "workspace_id", "company_id"),
    )

    workspace_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    company_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    financial_period_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    financial_metric_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(30, 10), nullable=False)
    dimension_key: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    company: Mapped[Company] = relationship(
        back_populates="observations", foreign_keys=[company_id]
    )
    financial_period: Mapped[FinancialPeriod] = relationship(
        back_populates="observations", foreign_keys=[financial_period_id]
    )
    financial_metric: Mapped[FinancialMetric] = relationship(
        back_populates="observations", foreign_keys=[financial_metric_id]
    )
