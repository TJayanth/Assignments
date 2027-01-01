"""Render the meter and dashboard images described by image_truth in the case file."""
import argparse
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from generate_data import CASES, ROOT, load_cases

DEFAULT_OUT = ROOT / "generated" / "images"
SIZE = (900, 600)
RENDERED_KINDS = ("meter", "dashboard")


def text(draw, xy, value, size, fill="black", anchor="mm"):
    draw.text(xy, value, font=ImageFont.load_default(size), fill=fill, anchor=anchor)


def draw_meter(truth, rng):
    wall = rng.randint(95, 135)
    image = Image.new("RGB", SIZE, (wall, wall, wall - 8))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((150, 30, 750, 570), radius=36, fill=(222, 218, 205),
                           outline=(70, 70, 70), width=4)
    text(draw, (450, 75), "SINGLE PHASE SMART METER", 30)

    draw.rectangle((215, 115, 685, 300), fill=(168, 196, 160), outline=(40, 40, 40), width=6)
    if truth["display_code"]:
        text(draw, (450, 207), truth["display_code"], 110, (20, 35, 20))
    else:
        text(draw, (430, 207), f"{rng.randint(1000, 89999) / 10:08.1f}", 92, (20, 35, 20))
        text(draw, (645, 265), "kWh", 30, (20, 35, 20))

    draw.rectangle((250, 345, 650, 465), fill="white", outline=(40, 40, 40), width=3)
    text(draw, (450, 372), "SERIAL NO.", 26, (60, 60, 60))
    text(draw, (450, 425), truth["meter_id"] or "MTR-00000", 62)
    text(draw, (450, 520), "230 V   50 Hz   5-30 A", 28)
    return image


def draw_dashboard(truth):
    image = Image.new("RGB", SIZE, (244, 246, 249))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 900, 90), fill=(32, 56, 90))
    text(draw, (40, 45), "My Energy", 40, "white", "lm")

    draw.rounded_rectangle((60, 130, 840, 540), radius=20, fill="white",
                           outline=(200, 205, 212), width=2)
    text(draw, (100, 185), "Meter", 28, (100, 108, 120), "lm")
    text(draw, (100, 235), truth["meter_id"], 56, anchor="lm")
    text(draw, (100, 320), "Connection status", 28, (100, 108, 120), "lm")
    draw.rounded_rectangle((100, 355, 800, 470), radius=16, fill=(190, 40, 40))
    text(draw, (450, 412), truth["status"], 60, "white")
    return image


def add_noise(image, rng):
    pixels = rng.randbytes(image.width * image.height)
    noise = Image.frombytes("L", image.size, pixels).convert("RGB")
    return Image.blend(image, noise, 0.28)


def apply_quality(image, quality, rng):
    if quality == "serial_hidden":
        draw = ImageDraw.Draw(image)
        draw.polygon([(262, 397), (642, 388), (646, 455), (258, 461)], fill=(118, 112, 98))
        return image
    if quality == "blur":
        return image.filter(ImageFilter.GaussianBlur(2.5))
    if quality == "unreadable":
        return image.filter(ImageFilter.GaussianBlur(18))
    if quality == "noisy":
        image = image.rotate(rng.uniform(-4, 4), resample=Image.Resampling.BICUBIC,
                             fillcolor=image.getpixel((0, 0)))
        return add_noise(image, rng)
    if quality != "clear":
        raise ValueError(f"unknown image quality: {quality}")
    return image


def render_truth(truth, seed):
    rng = random.Random(seed)
    image = draw_meter(truth, rng) if truth["kind"] == "meter" else draw_dashboard(truth)
    return apply_quality(image, truth["quality"], rng)


def render(out_dir=DEFAULT_OUT, cases_path=CASES):
    """Write one PNG per rendered case or reply photo and return the paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for case in load_cases(cases_path)["cases"]:
        reply = case.get("reply", {})
        for truth, image, seed in (
                (case["image_truth"], case["input"]["image"], case["case_id"]),
                (reply.get("image_truth"), reply.get("image"), f"{case['case_id']} reply")):
            if (truth or {}).get("kind") in RENDERED_KINDS:
                path = out_dir / Path(image).name
                render_truth(truth, seed).save(path)
                paths.append(path)
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    print(f"{len(render(args.out))} images written to {args.out}")


if __name__ == "__main__":
    main()
