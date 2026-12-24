"""Regression tests for standard metric and SKU auxiliary unit conversion."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.exceptions import BusinessError
from app.utils.unit_util import try_metric_convert, try_sku_unit_convert


@pytest.mark.parametrize(
    ("quantity", "source", "target", "expected"),
    [
        ("1000", "g", "kg", "1.0000"),
        ("0.5", "kg", "g", "500.0000"),
        ("500", "ml", "L", "0.5000"),
        ("2", "L", "ml", "2000.0000"),
        ("1000000", "mg", "kg", "1.0000"),
    ],
)
def test_standard_metric_unit_conversion(quantity, source, target, expected):
    converted = try_metric_convert(Decimal(quantity), source, target)
    assert converted == Decimal(expected)


def test_metric_conversion_rejects_weight_volume_cross_dimension():
    with pytest.raises(BusinessError, match="跨量纲"):
        try_metric_convert(Decimal("1"), "ml", "kg")


def test_sku_auxiliary_unit_uses_declared_ratio():
    converted = try_sku_unit_convert(
        Decimal("2"),
        "桶",
        "kg",
        base_unit="kg",
        aux_unit="桶",
        unit_conversion=Decimal("25"),
    )
    assert converted == Decimal("50.0000")
