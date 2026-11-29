"""Defect 7: Hormuz level must not be counted in both geo and chokepoint."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.engines.scoring.composite_signal import hormuz_level_in_geo  # noqa: E402


def test_overlap_only_in_rubric_mode_with_hormuz_scored():
    c = [{"chokepoint": "strait_of_hormuz"}]
    assert hormuz_level_in_geo({"scoring": "rubric_v1", "contributions": c})
    assert not hormuz_level_in_geo({"scoring": "legacy_severity", "contributions": c})
    assert not hormuz_level_in_geo({"scoring": "rubric_v1",
                                    "contributions": [{"chokepoint": "bab_el_mandeb"}]})
