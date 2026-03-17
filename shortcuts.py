"""
Copyright (c) 2026 Recklight Holdings, LLC. All rights reserved.

Shortcut definitions and persistent store for MyMyChart-web.
"""

import json
from pathlib import Path

SHORTCUTS_FILE = Path("data/shortcuts.json")

# ---------------------------------------------------------------------------
# Built-in shortcuts
# ---------------------------------------------------------------------------
BUILTIN_SHORTCUTS: dict[str, dict] = {
    "meds review": {
        "label": "💊 Medication Review",
        "prompt": (
            "Please review all my current medications and for each one identify: "
            "(a) common side effects I should watch for, "
            "(b) any interactions between my medications, and "
            "(c) whether the dosage appears typical or unusual for my age/weight. "
            "Summarize any concerns clearly."
        ),
    },
    "meds pdf": {
        "label": "📄 Medication Card (PDF)",
        "prompt": (
            "Generate a medication summary I can print. For each medication list: "
            "the medicine name and brand name, dosage and frequency, "
            "morning dose amount, evening dose amount, "
            "a brief description of what it treats, and any special instructions "
            "(e.g. take with food). Format it as a clear table."
        ),
    },
    "condition": {
        "label": "🩺 Condition Status",
        "prompt": (
            "First list all my active medical conditions numbered. "
            "Then ask me to pick one by number. "
            "Once I pick, give me a clear summary of that condition's current status, "
            "recent relevant results, and recommended next steps."
        ),
    },
    "labs": {
        "label": "🔬 Recent Lab Results",
        "prompt": "Summarize my most recent lab results. Flag anything outside normal range.",
    },
    "vitals": {
        "label": "❤️ Vitals Trend",
        "prompt": "Show my recent vitals (blood pressure, weight, heart rate) and note any trends.",
    },
    "allergies": {
        "label": "⚠️ Allergies",
        "prompt": "List all my recorded allergies and reactions.",
    },
    "appointments": {
        "label": "📅 Upcoming Care",
        "prompt": "What upcoming care or follow-ups are recommended based on my records?",
    },
}


class ShortcutStore:
    """Persist custom shortcuts to a JSON file."""

    def __init__(self, path: Path = SHORTCUTS_FILE):
        self.path = path

    def load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save(self, shortcuts: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(shortcuts, indent=2, ensure_ascii=False),
                             encoding="utf-8")
