"""Privacy by design (CLAUDE.md rule 1).

The lab counts and measures objects. It never identifies people. These checks make the
refusals testable instead of a promise:

- model cards for identification tasks are refused at load time;
- appearance re-identification (embeddings that could link a person across clips) is off;
- the simulated robot will not follow a track whose class is "person";
- exports and world-state streams carry no images and no appearance features.
"""

from __future__ import annotations

FORBIDDEN_TASKS = {
    "face-detection",
    "face-recognition",
    "face-embedding",
    "person-reid",
    "reid",
    "license-plate-recognition",
    "plate-ocr",
    "gait-recognition",
    "attribute-inference",
    "emotion-recognition",
    "age-estimation",
    "gender-estimation",
    "ethnicity-estimation",
}

ALLOWED_TASKS = {"detection", "segmentation", "tracking"}

PEOPLE_CLASSES = {"person", "pedestrian", "people", "rider"}

REFUSAL_MESSAGES = {
    "identify": "The lab does not identify people. It has no face recognition, plate reading or "
    "re-identification, and track numbers are anonymous and reset for every clip.",
    "follow_person": "The robot will not follow a person. It can avoid people as obstacles, and follow "
    "vehicles, animals or objects.",
    "reid": "Appearance re-identification is turned off. Its embeddings could link the same person across "
    "clips, which the lab refuses to do.",
}


class PrivacyRefusal(ValueError):
    """Raised when a request would identify or single out a person."""


def check_card(card: dict) -> None:
    task = str(card.get("task", "")).lower()
    if task in FORBIDDEN_TASKS or any(t in task for t in ("face", "plate", "reid", "identity")):
        raise PrivacyRefusal(f"model card {card.get('id')!r} declares task {task!r}. " + REFUSAL_MESSAGES["identify"])
    if task not in ALLOWED_TASKS:
        raise PrivacyRefusal(f"model card {card.get('id')!r} has unknown task {task!r}; allowed: {sorted(ALLOWED_TASKS)}")


def check_tracker_settings(settings: dict) -> None:
    for key in settings:
        if "reid" in key.lower() or "appearance" in key.lower():
            raise PrivacyRefusal(REFUSAL_MESSAGES["reid"])


def check_follow_target(class_name: str) -> None:
    if class_name.strip().lower() in PEOPLE_CLASSES:
        raise PrivacyRefusal(REFUSAL_MESSAGES["follow_person"])


_IMAGE_KEYS = {"image", "images", "frame", "frames", "thumbnail", "jpeg", "png", "pixels", "crop", "crops",
               "embedding", "embeddings", "appearance", "features"}


def find_image_payloads(obj, path: str = "$") -> list[str]:
    """Paths of anything in a JSON-like object that looks like image data or appearance features."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if str(k).lower() in _IMAGE_KEYS and v not in (None, False, [], {}):
                hits.append(p)
            hits.extend(find_image_payloads(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:10000]):
            hits.extend(find_image_payloads(v, f"{path}[{i}]"))
    elif isinstance(obj, str) and (obj.startswith("data:image/") or (len(obj) > 2000 and obj[:4] in ("/9j/", "iVBO"))):
        hits.append(path)
    return hits
