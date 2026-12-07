"""Turn screenshots of a run into an animated GIF for sharing."""

import io
from collections.abc import Sequence
from pathlib import Path

from PIL import Image

REAL_TIME_FPS = 60


def save_gif(frames: Sequence[bytes], path: Path, frame_step: int = 4) -> None:
    """Write PNG pictures taken every `frame_step` game frames as a GIF at real-time speed."""
    if not frames:
        raise ValueError("a GIF needs at least one picture")
    images = [Image.open(io.BytesIO(png)).convert("RGB") for png in frames]
    # GIF timing is in hundredths of a second, so this is as close as it gets.
    duration_ms = max(20, round(1000 * frame_step / REAL_TIME_FPS / 10) * 10)
    path.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(
        path,
        save_all=True,
        append_images=images[1:],
        duration=duration_ms,
        loop=0,
        optimize=True,
    )
