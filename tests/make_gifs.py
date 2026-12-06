"""Turn frames recorded by tests/gui_record.py into README GIFs: crop, scale, draw the cursor,
click rings, a caption bar and the held keys. Needs Pillow.

python tests/make_gifs.py add_command docs/add-command.gif [--crop x0 y0 x1 y1] [--width 960]
"""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]

ARROW = [(0, 0), (0, 17), (4, 13), (7, 20), (10, 19), (7, 12), (13, 12)]


def font(size):
    for name in ('segoeuib.ttf', 'segoeui.ttf', 'arialbd.ttf', 'DejaVuSans-Bold.ttf'):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('scene')
    parser.add_argument('output')
    parser.add_argument('--crop', type=int, nargs=4, default=None)
    parser.add_argument('--width', type=int, default=960)
    parser.add_argument('--colors', type=int, default=128)
    args = parser.parse_args()
    folder = ROOT / 'tests' / 'output' / 'record' / args.scene
    frames = json.loads((folder / 'frames.json').read_text())
    caption_font, key_font = font(22), font(26)
    images, durations = [], []
    for frame in frames:
        image = Image.open(folder / frame['file']).convert('RGB')
        draw = ImageDraw.Draw(image, 'RGBA')
        x, y = frame['cursor'][0], frame['height'] - frame['cursor'][1]
        if frame['click']:
            draw.ellipse((x - 16, y - 16, x + 16, y + 16), outline=(255, 210, 60, 255), width=3)
        arrow = [(x + px, y + py) for px, py in ARROW]
        draw.polygon(arrow, fill=(255, 255, 255, 255), outline=(0, 0, 0, 255))
        crop = args.crop or (0, 0, image.width, image.height)
        image = image.crop(crop)
        scale = args.width / image.width
        image = image.resize((args.width, round(image.height * scale)), Image.LANCZOS)
        draw = ImageDraw.Draw(image, 'RGBA')
        if frame.get('caption'):
            text = frame['caption']
            box = draw.textbbox((0, 0), text, font=caption_font)
            w, h = box[2] - box[0], box[3] - box[1]
            top = image.height - h - 26
            draw.rounded_rectangle(((image.width - w) / 2 - 14, top - 8, (image.width + w) / 2 + 14, top + h + 14),
                                   radius=8, fill=(20, 20, 20, 215))
            draw.text(((image.width - w) / 2, top - box[1] + 3), text, font=caption_font, fill=(255, 255, 255))
        if frame.get('keys'):
            text = frame['keys']
            box = draw.textbbox((0, 0), text, font=key_font)
            w, h = box[2] - box[0], box[3] - box[1]
            draw.rounded_rectangle((image.width - w - 44, 14, image.width - 16, h + 38), radius=8,
                                   fill=(70, 110, 200, 230))
            draw.text((image.width - w - 30, 26 - box[1]), text, font=key_font, fill=(255, 255, 255))
        images.append(image)
        durations.append(frame['ms'])
    # One shared palette keeps colors stable between frames and the file small.
    palette = images[len(images) // 2].quantize(colors=args.colors, method=Image.Quantize.MEDIANCUT)
    quantized = [im.quantize(palette=palette, dither=Image.Dither.NONE) for im in images]
    out = ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    quantized[0].save(out, save_all=True, append_images=quantized[1:], duration=durations, loop=0,
                      optimize=True, disposal=1)
    print(out, len(images), 'frames', round(out.stat().st_size / 1024), 'KB')


if __name__ == '__main__':
    main()
