"""Dashboard appearance. Independent of conversation storage and model settings."""
import base64
import json
import re
from tempfile import NamedTemporaryFile
from pathlib import Path
from threading import Lock

_LOCK = Lock()
MODES = ("light", "dark", "contrast", "oled")
LIMITS = {"mask": (48, 100), "glass": (0, 30), "wallBlur": (0, 30),
          "glow": (0, 30), "tint": (0, 100)}
JPEG = "data:image/jpeg;base64,"


MOTION_LIMITS = {
    "speed": (.5, 2), "stiffness": (120, 800), "damping": (12, 60),
    "mass": (.5, 2), "amplitude": (.3, 1.5),
}


def validate_motion(motion):
    if not isinstance(motion, dict) or motion.keys() != {*MOTION_LIMITS, "preset", "reduced"}:
        raise ValueError
    if type(motion["reduced"]) is not bool or motion["preset"] not in ("natural", "quick", "gentle", "custom"):
        raise ValueError
    for key, (low, high) in MOTION_LIMITS.items():
        if type(motion[key]) not in (int, float) or not low <= motion[key] <= high:
            raise ValueError


def validate(prefs):
    if not isinstance(prefs, dict) or prefs.keys() - {"motion"} != {"mode", "character", "colors", "wall", *LIMITS}:
        raise ValueError
    if prefs["mode"] not in MODES or prefs["character"] not in ("none", "dragon", "whale"):
        raise ValueError
    if prefs["wall"] not in ("none", "mist", "dusk", "sand", "custom"):
        raise ValueError
    for key, (low, high) in LIMITS.items():
        if type(prefs[key]) is not int or not low <= prefs[key] <= high:
            raise ValueError
    # Old files intentionally keep their original shape until edited.
    if "motion" in prefs:
        validate_motion(prefs["motion"])
    colors = prefs["colors"]
    if not isinstance(colors, dict):
        raise ValueError
    for mode, palette in colors.items():
        if mode not in ("light", "dark", "oled", "dragon", "whale") or not isinstance(palette, dict):
            raise ValueError
        for key, value in palette.items():
            if key not in ("bg", "surface", "ink", "accent", "secondary") or not isinstance(value, str) or not re.fullmatch("#[0-9a-fA-F]{6}", value):
                raise ValueError


def read(folder):
    path = folder / "appearance.json"
    try:
        record = json.loads(path.read_text("utf8"))
    except FileNotFoundError:
        return {"prefs": None, "image": ""}
    if not isinstance(record, dict) or record.keys() != {"prefs", "image"}:
        raise ValueError
    validate(record["prefs"])
    validate_image(record["image"])
    return record


def validate_image(image):
    if image == "":
        return
    if not isinstance(image, str) or len(image) > 3000000 or not image.startswith(JPEG):
        raise ValueError
    data = base64.b64decode(image[len(JPEG):], validate=True)
    if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
        raise ValueError


def save(folder, data):
    if not isinstance(data, dict) or "prefs" not in data or data.keys() - {"prefs", "image"}:
        raise ValueError
    validate(data["prefs"])
    with _LOCK:
        image = data["image"] if "image" in data else read(folder)["image"]
        validate_image(image)
        if data["prefs"]["wall"] == "custom" and not image:
            raise ValueError
        tmp = NamedTemporaryFile("w", encoding="utf8", dir=folder, delete=False)
        try:
            with tmp:
                json.dump({"prefs": data["prefs"], "image": image}, tmp)
            Path(tmp.name).replace(folder / "appearance.json")
        finally:
            Path(tmp.name).unlink(missing_ok=True)

