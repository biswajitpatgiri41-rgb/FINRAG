"""Decimal operations with a fixed precision independent of process settings."""

from decimal import Decimal, localcontext

DECIMAL_PRECISION = 50


def scale_value(value: Decimal, scale: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        return value * scale


def divide_values(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        return numerator / denominator


def percent_ratio(numerator: Decimal, denominator: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        return numerator / denominator * Decimal(100)


def percent_change(current: Decimal, previous: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        return (current - previous) / previous * Decimal(100)


def difference(right: Decimal, left: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        return right - left
