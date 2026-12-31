import pytest

from parallax import privacy
from parallax.detectors import load_cards


def test_shipped_cards_are_all_allowed_tasks():
    cards = load_cards()
    assert cards and all(c["task"] in privacy.ALLOWED_TASKS for c in cards.values())


@pytest.mark.parametrize("task", ["face-recognition", "license-plate-recognition", "person-reid", "plate-ocr",
                                  "emotion-recognition", "face-detection"])
def test_identification_cards_are_refused(task):
    with pytest.raises(privacy.PrivacyRefusal):
        privacy.check_card({"id": "x", "task": task})


def test_reid_settings_are_refused():
    with pytest.raises(privacy.PrivacyRefusal):
        privacy.check_tracker_settings({"reid_model": "osnet"})


@pytest.mark.parametrize("cls", ["person", "Person", " pedestrian "])
def test_follow_refuses_people(cls):
    with pytest.raises(privacy.PrivacyRefusal):
        privacy.check_follow_target(cls)


def test_follow_allows_objects():
    privacy.check_follow_target("car")


def test_image_payload_finder():
    assert privacy.find_image_payloads({"a": {"thumbnail": "x"}}) == ["$.a.thumbnail"]
    assert privacy.find_image_payloads({"a": "data:image/png;base64,AAAA"}) == ["$.a"]
    assert privacy.find_image_payloads({"a": [1, 2], "images": []}) == []


def _tracked_text_files():
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    try:
        names = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    for n in names:
        p = root / n
        if n.endswith("package-lock.json") or not p.is_file():
            continue
        try:
            yield n, p.read_text()
        except UnicodeDecodeError:
            continue


def test_published_examples_hold_no_real_hardware():
    """Committed examples describe the machine as "example"; nothing tracked names this computer."""
    import getpass
    import json
    import platform
    import re
    from pathlib import Path

    from parallax.runs import hardware

    examples = sorted((Path(__file__).resolve().parents[1] / "docs" / "examples").glob("*.json"))
    assert examples
    for p in examples:
        hw = json.loads(p.read_text()).get("provenance", {}).get("hardware")
        if hw is not None:
            assert set(hw.values()) == {"example"}, p.name

    here = hardware()
    needles = {platform.platform(), platform.node(), platform.node().split(".")[0], str(Path.home())}
    user = getpass.getuser()
    words = {user} if len(user) >= 4 and user not in {"runner", "root", "user"} else set()
    pats = [re.compile(r"\b" + re.escape(w) + r"\b") for w in words]
    if here["memory_gb"]:
        pats.append(re.compile(rf"\b{here['memory_gb']} ?GB\b"))
        pats.append(re.compile(rf'"memory_gb":\s*{here["memory_gb"]}\b'))
    needles = {n for n in needles if len(n) >= 6}
    found = []
    for name, text in _tracked_text_files():
        found += [f"{name}: {n}" for n in needles if n in text]
        found += [f"{name}: {p.pattern}" for p in pats if p.search(text)]
    assert not found, found


def test_redact_hardware_for_sharing():
    from parallax.export import redact_hardware

    doc = {"provenance": {"hardware": {"chip": "Some chip", "memory_gb": 64, "os": "Some-OS-1.2"}}, "series": []}
    out = redact_hardware(doc)
    assert out["provenance"]["hardware"] == {"chip": "redacted", "memory_gb": "redacted", "os": "redacted"}
    assert doc["provenance"]["hardware"]["chip"] == "Some chip"
