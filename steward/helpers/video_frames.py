import asyncio
import logging
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageStat

from steward.helpers.media import ffprobe_duration, run_ffmpeg

logger = logging.getLogger(__name__)

_FPS = 4
_MAX_CANDIDATES = 24
_MAX_FRAMES = 4
_SHEET_FRAMES = 12
_MAX_SHEETS = 5
_EDGE = 384
_MIN_DIFFERENCE = 12  # Mean absolute RGB difference on a 32×32 thumbnail (0–255).


def _distinct(paths: list[Path], limit: int) -> list[Path]:
    if not paths:
        return []
    thumbnails = []
    for path in paths:
        with Image.open(path) as frame:
            thumbnails.append(frame.convert("RGB").resize((32, 32)))

    # Keep the opening scene, then pick the frame least like any already selected.
    selected = [0]
    distances = [float("inf")] * len(paths)
    while len(selected) < min(limit, len(paths)):
        last = thumbnails[selected[-1]]
        for i, thumb in enumerate(thumbnails):
            diff = ImageStat.Stat(ImageChops.difference(last, thumb))
            distances[i] = min(distances[i], sum(diff.mean) / 3)
        best = max(range(len(paths)), key=distances.__getitem__)
        if distances[best] < _MIN_DIFFERENCE:
            break
        selected.append(best)

    return [paths[i] for i in sorted(selected)]


def _sheet(paths: list[Path], timestamps: bool, *, first_number: int | None = None) -> bytes:
    count = len(paths)
    with Image.open(paths[0]) as first:
        width, height = first.size
    columns = 2 if count == 4 else (1 if width > height else count)
    if count > 4:
        columns = 3 if width > height else 4
    rows = (count + columns - 1) // columns
    # Leave the frame itself unobstructed, including subtitles.
    tile_width = max(width, 164 if first_number else 120) if timestamps else width
    tile_height = height + (28 if timestamps else 0)
    sheet = Image.new("RGB", (columns * tile_width, rows * tile_height))
    for pos, path in enumerate(paths):
        x = pos % columns * tile_width
        y = pos // columns * tile_height
        with Image.open(path) as frame:
            sheet.paste(frame, (x + (tile_width - frame.width) // 2, y))
        if timestamps:
            minutes, seconds = divmod(int(path.stem) / _FPS, 60)
            number = f"#{first_number + pos}  " if first_number else ""
            ImageDraw.Draw(sheet).text(
                (x + 5, y + height + 3), f"{number}{int(minutes):02d}:{seconds:05.2f}",
                fill="white", font_size=18,
            )
    output = BytesIO()
    sheet.save(output, "JPEG", quality=88)
    return output.getvalue()


def _collage(paths: list[Path], timestamps=False) -> tuple[bytes, int] | None:
    selected = _distinct(paths, _MAX_FRAMES)
    return (_sheet(selected, timestamps), len(selected)) if selected else None


def _storyboard(paths: list[Path]) -> tuple[list[bytes], list[float]] | None:
    selected = _distinct(paths, _MAX_SHEETS * _SHEET_FRAMES)
    if not selected:
        return None
    sheets = [
        _sheet(selected[start:start + _SHEET_FRAMES], True, first_number=start + 1)
        for start in range(0, len(selected), _SHEET_FRAMES)
    ]
    return sheets, [int(path.stem) / _FPS for path in selected]


async def _extract(video_path, tmp_dir, duration, candidates, edge):
    min_gap = max(1 / _FPS, duration / candidates)
    # Hard cuts plus periodic samples for slow pans and very short clips.
    vf = (
        f"fps={_FPS}:start_time=0:round=up,select='eq(n,0)+gte(t-prev_selected_t,{min_gap:.3f})"
        f"*(gt(scene,0.18)+gte(t-prev_selected_t,{2 * min_gap:.3f}))',"
        f"scale={edge}:{edge}:force_original_aspect_ratio=decrease,format=yuvj420p"
    )
    await run_ffmpeg(
        "-nostdin", "-loglevel", "error", "-threads", "2",
        "-protocol_whitelist", "file", "-i", str(video_path),
        "-map", "0:V:0", "-an", "-filter_threads", "2", "-vf", vf, "-q:v", "3",
        # Retain sampling timestamps across scene selection, including gaps.
        "-fps_mode", "passthrough", "-enc_time_base", f"1:{_FPS}", "-frame_pts", "1",
        "-frames:v", str(candidates), str(Path(tmp_dir) / "%010d.jpg"),
    )
    return sorted(Path(tmp_dir).glob("*.jpg"))


async def video_storyboard(video_path: Path, duration: float) -> tuple[list[bytes], list[float]] | None:
    """Chronological collages with a single timeline across all sheets."""
    try:
        async with asyncio.timeout(18):
            with tempfile.TemporaryDirectory(prefix="storyboard_") as tmp_dir:
                paths = await _extract(video_path, tmp_dir, duration, 2 * _MAX_SHEETS * _SHEET_FRAMES, 448)
                return await asyncio.to_thread(_storyboard, paths)
    except Exception as exc:
        logger.warning("Cannot prepare video storyboard (%s)", type(exc).__name__)
        return None


async def video_collage(video_path: Path, *, timestamps=False) -> tuple[bytes, int] | None:
    """One bounded, chronological JPEG. A visual failure must not lose speech."""
    try:
        async with asyncio.timeout(10):
            with tempfile.TemporaryDirectory(prefix="video_frames_") as tmp_dir:
                duration = await ffprobe_duration(video_path)
                paths = await _extract(video_path, tmp_dir, duration, _MAX_CANDIDATES, 512 if timestamps else _EDGE)
                return await asyncio.to_thread(_collage, paths, timestamps)
    except Exception as exc:
        logger.warning("Cannot prepare video frames (%s)", type(exc).__name__)
        return None
