"""Shared labels and model metadata for the desktop and web frontends."""

MODEL_CHOICES = (
    ("速度优先", "htdemucs"),
    ("精细分轨 · 五轨", "htdemucs_6s"),
    ("细节优先 · 四轨", "htdemucs_ft"),
)

MODELS = [
    {"id": "htdemucs_6s", "name": "精细分轨 · 五轨", "detail": "人声 / 鼓 / 贝斯 / 吉他 / 其他", "tracks": 5},
    {"id": "htdemucs", "name": "速度优先 · 四轨", "detail": "人声 / 鼓 / 贝斯 / 其他", "tracks": 4},
    {"id": "htdemucs_ft", "name": "细节优先 · 四轨", "detail": "四模型集成，需要更长时间", "tracks": 4},
]

LABELS = {
    "vocals": "人声", "drums": "鼓组", "bass": "贝斯", "guitar": "吉他",
    "other": "其他", "guitar_left": "声像 L", "guitar_right": "声像 R",
}

STEM_NAMES = ["drums", "bass", "other", "vocals", "guitar"]
PAN_TRACKS = ["guitar_left", "guitar_right"]
STEM_COLORS = {
    "vocals": "#EF9F27", "drums": "#D85A30", "bass": "#D4537E",
    "guitar": "#639922", "other": "#378ADD",
}
