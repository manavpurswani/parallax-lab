from parallax import synth


def test_crossing_scene_truth(tmp_path):
    t = synth.generate("crossing", tmp_path)
    assert len(t["crossings"]) == 8
    total_in = sum(v["in"] for v in t["line_counts"].values())
    total_out = sum(v["out"] for v in t["line_counts"].values())
    assert (total_in, total_out) == (3, 5)  # three move left (in), five move right (out)
    assert (tmp_path / "video.mp4").exists() and (tmp_path / "gt.txt").read_text().count("\n") > 500


def test_dwell_scene_known_stays(tmp_path):
    t = synth.generate("dwell", tmp_path)
    assert len(t["zone_stays"]) == 3
    assert all(s["dwell_s"] and s["dwell_s"] > 3 for s in t["zone_stays"])


def test_perspective_speeds_are_recorded(tmp_path):
    t = synth.generate("perspective", tmp_path)
    assert sorted(o["speed_mps"] for o in t["objects"]) == [3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
