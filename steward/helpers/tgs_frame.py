"""Decode Telegram vector stickers outside the bot process."""
import gzip
import json
import resource
import sys
from pathlib import Path


def render(folder):
    resource.setrlimit(resource.RLIMIT_CPU, (3, 3))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (768 << 20, 768 << 20))
    from rlottie_python import LottieAnimation

    with gzip.open(folder / "source") as stream:
        raw = stream.read((2 << 20) + 1)
    if len(raw) > 2 << 20:
        raise ValueError("TGS too large")
    doc = json.loads(raw)
    if (not 0 < doc["w"] <= 1024 or not 0 < doc["h"] <= 1024
            or not 0 < doc["op"] - doc["ip"] <= 600
            or any("p" in asset or "u" in asset for asset in doc.get("assets", []))):
        raise ValueError("Unsupported TGS")
    animation = LottieAnimation.from_data(raw.decode())
    count = animation.lottie_animation_get_totalframe()
    if not 0 < count <= 600:
        raise ValueError("Bad animation length")
    for pos, index in enumerate(sorted({count // 10, count // 2, count * 9 // 10})):
        frame = animation.render_pillow_frame(frame_num=index, width=256, height=256)
        frame.save(folder / f"frame{pos}.png")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
