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
