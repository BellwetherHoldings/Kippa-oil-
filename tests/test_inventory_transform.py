"""Inventory z -> signal transform: bounded, monotonic, no saturation at |z|>=3."""
import math

from src.engines.scoring.composite_signal import (
    INVENTORY_Z_SCALE, inventory_signal_from_z)


def test_sign_build_is_bearish_draw_is_bullish():
    assert inventory_signal_from_z(2.0) < 0
    assert inventory_signal_from_z(-2.0) > 0
    assert inventory_signal_from_z(0.0) == 0


def test_bounded_strictly_inside_unit_interval():
    for z in (3.0, 3.41, 5.0, 8.0, 10.0, -10.0):
        assert -1.0 < inventory_signal_from_z(z) < 1.0


def test_no_saturation_above_three():
    # The documented defect: z=3.41 and z=8 both read exactly -1.000.
    a, b, c = (inventory_signal_from_z(z) for z in (3.0, 3.41, 8.0))
    assert a > b > c                    # strictly ordered
    assert round(b, 3) != round(c, 3)   # distinguishable at log precision


def test_ordinary_prints_close_to_old_linear_scale():
    for z in (-1.5, -0.5, 0.3, 1.0, 1.5):
        old = max(-1.0, min(1.0, -z / 3.0))
        assert abs(inventory_signal_from_z(z) - old) < 0.04


def test_scale_is_documented_value():
    assert INVENTORY_Z_SCALE == 3.0
    assert math.isclose(inventory_signal_from_z(3.0), -math.tanh(1.0))
