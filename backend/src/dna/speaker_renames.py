"""Speaker rename rules ("apply to all").

A rule maps a transcriber's speaker attribution (a Vexa participant name, or a
diarization label such as ``Speaker 1``) to the name a user chose. Rules live on
the DNA session, are applied to the segments already stored for the session's
playlists, and are applied to new segments as they arrive.

Matching is always on the *original* attribution, never the displayed name, so
a rule can be changed or removed later.
"""

from datetime import datetime
from typing import Any, Optional

_EDIT_FIELDS = ("original_text", "original_speaker", "edited_at", "edited_by")


def original_speaker_of(doc: dict[str, Any]) -> Optional[str]:
    """The transcriber's attribution for a stored segment document."""
    if doc.get("edited_at") is not None:
        return doc.get("original_speaker")
    return doc.get("speaker")


def rename_update(
    doc: dict[str, Any],
    original: str,
    name: str,
    edited_by: str,
    now: datetime,
) -> Optional[dict[str, Any]]:
    """MongoDB update that applies ``original -> name`` to one segment.

    ``name == original`` removes the rule's effect. Returns None when the
    segment is out of scope:

    - its original attribution is a different speaker;
    - a user reverted it, which exempts it from rules;
    - a user set its speaker by hand to something else (a misattributed line
      they already fixed).
    """
    if doc.get("speaker_rule_exempt"):
        return None
    if original_speaker_of(doc) != original:
        return None

    edited = doc.get("edited_at") is not None
    from_rule = bool(doc.get("speaker_from_rule"))

    if name == original:
        if not from_rule:
            return None
        if doc.get("text") == doc.get("original_text"):
            # The rule was the segment's only edit: back to untouched.
            return {
                "$set": {"speaker": original, "updated_at": now},
                "$unset": {
                    **{field: "" for field in _EDIT_FIELDS},
                    "speaker_from_rule": "",
                },
            }
        return {
            "$set": {"speaker": original, "updated_at": now},
            "$unset": {"speaker_from_rule": ""},
        }

    if not edited:
        return {
            "$set": {
                "original_text": doc.get("text"),
                "original_speaker": original,
                "speaker": name,
                "edited_at": now,
                "edited_by": edited_by,
                "speaker_from_rule": True,
                "updated_at": now,
            }
        }

    if from_rule and doc.get("speaker") == name:
        return None
    if from_rule or doc.get("speaker") == original:
        return {"$set": {"speaker": name, "speaker_from_rule": True, "updated_at": now}}
    return None
