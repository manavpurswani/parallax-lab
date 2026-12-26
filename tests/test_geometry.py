import numpy as np
import pytest

from parallax import synth
from parallax.geometry import Calibration, CalibrationError, Line, Zone, anchor_point


def test_line_direction_convention():
    line = Line("l1", (320, 10), (320, 350))  # arrow points down the screen
    assert line.crossing((330, 100), (310, 100)) == 1  # moving left ends on the left of the arrow: "in"
    assert line.crossing((310, 100), (330, 100)) == -1
    assert line.crossing((330, 100), (340, 100)) == 0
    assert line.crossing((330, 400), (310, 400)) == 0  # outside the drawn segment


def test_point_on_line_counts_once():
    line = Line("l1", (420, 0), (420, 360))
    steps = [(418, 50), (420, 50), (422, 50)]
    total = sum(line.crossing(a, b) for a, b in zip(steps, steps[1:]))
    assert abs(total) == 1


def test_zone_contains_and_needs_three_points():
    z = Zone("z", [(0, 0), (10, 0), (10, 10), (0, 10)])
    assert z.contains((5, 5)) and not z.contains((20, 5))
    with pytest.raises(ValueError):
        Zone("bad", [(0, 0), (1, 1)])


def test_anchor_points():
    assert anchor_point([0, 0, 10, 20]) == (5, 20)
    assert anchor_point([0, 0, 10, 20], "center") == (5, 10)


def test_calibration_recovers_known_ground_and_checks_distance():
    scene = synth.SCENES["perspective"]()
    H = scene.homography()  # metres -> px
    ground = [(0.5, 0.5), (19.5, 0.5), (19.5, 15.5), (0.5, 15.5)]
    img = synth._to_image(H, np.array(ground)).tolist()
    a_px, b_px = synth._to_image(H, np.array([[2.0, 8.0], [12.0, 8.0]])).tolist()
    cal = Calibration(image_px=img, ground_m=ground, check={"a_px": a_px, "b_px": b_px, "distance_m": 10.0})
    assert cal.reprojection_error_m < 1e-6
    res = cal.check_result()
    assert res["passed"] and abs(res["relative_error"]) < 1e-6
    back = cal.to_ground(synth._to_image(H, np.array([[7.0, 3.0]])))[0]
    assert np.allclose(back, [7.0, 3.0], atol=1e-6)


def test_calibration_rejects_collinear_points():
    with pytest.raises(CalibrationError):
        Calibration(image_px=[(0, 0), (1, 1), (2, 2), (3, 3)], ground_m=[(0, 0), (1, 0), (1, 1), (0, 1)])


def test_calibration_check_fails_when_wrong():
    cal = Calibration(image_px=[(0, 0), (100, 0), (100, 100), (0, 100)], ground_m=[(0, 0), (10, 0), (10, 10), (0, 10)],
                      check={"a_px": [0, 0], "b_px": [100, 0], "distance_m": 12.0})
    assert not cal.check_result()["passed"]
