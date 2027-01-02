"""Audio/video recording sessions.

Recording is opt-in through ``DNA_ENABLE_AV_RECORDING``. With it off, DNA
keeps no recording of a review: the routes return 404 and in-review changes
are not logged.
"""

import os


def av_recording_enabled() -> bool:
    """Whether this deployment offers audio/video recording."""
    return os.getenv("DNA_ENABLE_AV_RECORDING", "false").lower() == "true"
