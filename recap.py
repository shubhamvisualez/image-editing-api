"""InstaLook 2026 recap: one personalised video per mcode, made on first request.

The text comes from the "Video slides" tab of recap_assets/recap_data.xlsx and is
drawn over recap_assets/base.mp4, which already has the backgrounds, dark fade,
green bar, logo and music. The finished mp4 goes to S3 with a row in MySQL (see
video_catalog), so later requests for the same mcode return the stored file.

Editing the sheet is picked up without a restart. If a person's text changes,
their next request makes a new video.
"""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading

import openpyxl
import pymysql
from PIL import Image, ImageDraw, ImageFont

import video_catalog

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recap_assets")
BASE_VIDEO = os.path.join(ASSETS, "base.mp4")
SHEET = os.path.join(ASSETS, "recap_data.xlsx")
LOGO = os.path.join(ASSETS, "logo_overlay.png")
# Playfair with lining numerals, and its kerning pairs: scripts/build_recap_font.py
SERIF = os.path.join(ASSETS, "PlayfairDisplay-Bold-Lining.ttf")
KERNING = os.path.join(ASSETS, "PlayfairDisplay-Bold-Lining.kern.json")
SANS = os.path.join(ASSETS, "Montserrat-SemiBold.ttf")

with open(KERNING, encoding="utf-8") as _handle:
    _KERN = json.load(_handle)

TEMPLATE_ID = "recap-2026"
DESIGN_VERSION = 1  # raise this after changing the look, so stored videos are remade

W, H, FPS = 1080, 1920, 24
GOLD, WHITE, SOFT_WHITE = (245, 212, 0, 255), (255, 255, 255, 255), (255, 255, 255, 215)
MARGIN = 64
BAR_Y = {"top": 230, "bottom": 1290}  # green bar in the base video; text flows down from it
# (seconds, text zone) for slides 1-15. Must match base.mp4.
SLIDES = [(4, "bottom")] + [(4, "top")] * 11 + [(4, "bottom")] * 2 + [(6, "bottom")]
DURATION = sum(seconds for seconds, _zone in SLIDES)

HEARTBEAT_SECONDS = 30
STALE_SECONDS = 5 * 60      # no heartbeat for this long: the process died, start again
RETRY_ERROR_SECONDS = 60    # a failed video can be tried again after this

STORAGE_ERRORS = (video_catalog.CatalogError, pymysql.MySQLError)

_people = {}
_people_mtime = None
_people_lock = threading.Lock()
_render_slot = threading.Semaphore(1)  # one encode at a time per worker process


class McodeNotFound(Exception):
    pass


# ----------------------------------------------------------------- data ----

def _read_sheet():
    book = openpyxl.load_workbook(SHEET, read_only=True, data_only=True)
    try:
        rows = book["Video slides"].iter_rows(min_row=3, values_only=True)
        header = list(next(rows))
        columns = [
            [header.index(f"S{n:02d} {field}") for field in ("Number", "Caption", "Second line")]
            for n in range(1, len(SLIDES) + 1)
        ]
        people = {}
        for row in rows:
            if row[0] is None:
                continue
            mcode = str(row[0]).strip()
            people[mcode.upper()] = {
                "mcode": mcode,
                "name": str(row[3] or "").strip(),
                "slides": [
                    ["" if row[c] is None else str(row[c]).strip() for c in cols]
                    for cols in columns
                ],
            }
        return people
    finally:
        book.close()


def get_person(mcode):
    global _people, _people_mtime
    mtime = os.stat(SHEET).st_mtime_ns
    if mtime != _people_mtime:
        with _people_lock:
            if mtime != _people_mtime:
                _people = _read_sheet()
                _people_mtime = mtime
    person = _people.get(mcode.strip().upper())
    if not person:
        raise McodeNotFound(mcode)
    return person


# -------------------------------------------------------------- drawing ----

def _font(path, size):
    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.BASIC)


def _number_layout(draw, text, font):
    """Kerned x offset of each letter, and the total width."""
    offsets, x = [], 0.0
    for i, ch in enumerate(text):
        if i:
            x += _KERN.get(text[i - 1] + ch, 0) * font.size / 1000
        offsets.append(x)
        x += draw.textlength(ch, font=font)
    return offsets, x


def _spaced_width(draw, text, font, track=3):
    return sum(draw.textlength(ch, font=font) + track for ch in text) - track


def _draw_spaced(draw, x, y, text, font, fill, track=3):
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + track


def _wrap(draw, text, font, max_width):
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and _spaced_width(draw, candidate, font) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    return lines + [current] if current else lines


def draw_card(number, caption, second_line, zone):
    """Transparent full-frame image with one slide's text."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    max_width = W - 2 * MARGIN
    size = 210
    while size > 90 and _number_layout(draw, number, _font(SERIF, size))[1] > max_width:
        size -= 6
    caption_font, second_font = _font(SANS, 44), _font(SANS, 36)

    y = BAR_Y[zone] + 34
    number_font = _font(SERIF, size)
    for ch, x in zip(number, _number_layout(draw, number, number_font)[0]):
        draw.text((MARGIN - 4 + x, y - int(size * 0.18)), ch, font=number_font, fill=GOLD)
    y += int(size * 0.98) + 18
    for line in _wrap(draw, caption, caption_font, max_width)[:2]:
        _draw_spaced(draw, MARGIN, y, line, caption_font, WHITE)
        y += 58
    y += 8
    for line in _wrap(draw, second_line, second_font, max_width)[:2]:
        _draw_spaced(draw, MARGIN, y, line, second_font, SOFT_WHITE)
        y += 46
    return img


def _save_cropped(img, path):
    """Save only the drawn area and return its position, or None if empty.

    Edges stay on even pixels so yuv420 colour lines up as in a full-frame overlay.
    """
    box = img.getchannel("A").getbbox()
    if not box:
        return None
    left, top = box[0] // 2 * 2, box[1] // 2 * 2
    right, bottom = (box[2] + 1) // 2 * 2, (box[3] + 1) // 2 * 2
    img.crop((left, top, right, bottom)).save(path)
    return left, top


def render_video(slides, out_path):
    """Write the finished mp4: each slide's text fades in, rises 30px, fades out."""
    with tempfile.TemporaryDirectory(prefix="recap-") as tmp:
        inputs, filters, last, start = ["-i", BASE_VIDEO], [], "0:v", 0
        index = 0
        for (seconds, zone), text in zip(SLIDES, slides):
            png = os.path.join(tmp, f"text{index}.png")
            position = _save_cropped(draw_card(*text, zone), png)
            if position:
                index += 1
                x, y = position
                inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(seconds), "-i", png]
                filters.append(
                    f"[{index}:v]format=rgba,fade=t=in:st=0.15:d=0.45:alpha=1,"
                    f"fade=t=out:st={seconds - 0.35}:d=0.3:alpha=1,setpts=PTS+{start}/TB[t{index}]"
                )
                filters.append(
                    f"[{last}][t{index}]overlay=x={x}:"
                    f"y='{y}+if(between(t,{start},{start + 0.6}),30*(1-(t-{start})/0.6),0)':"
                    f"eof_action=pass[v{index}]"
                )
                last = f"v{index}"
            start += seconds

        logo_png = os.path.join(tmp, "logo.png")
        with Image.open(LOGO) as logo:
            x, y = _save_cropped(logo.convert("RGBA"), logo_png)
        inputs += ["-loop", "1", "-i", logo_png]
        filters.append(f"[{last}][{index + 1}:v]overlay={x}:{y}:shortest=1,format=yuv420p[v]")

        cmd = [
            "ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters),
            "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "copy", "-movflags", "+faststart", out_path,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=900)
        except FileNotFoundError as exc:
            raise RuntimeError("ffmpeg is not installed on the server.") from exc
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or "ffmpeg failed").strip()[-500:])


# ------------------------------------------------------- make and store ----

def _video_id(person):
    """Same text and design give the same id, so each video is made only once."""
    payload = json.dumps(
        [DESIGN_VERSION, os.path.getsize(BASE_VIDEO), person["mcode"], person["slides"]],
        ensure_ascii=False,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return "recap" + digest[:24], digest


def _claim(person):
    """(video id, True if this caller must make the video)."""
    video_id, digest = _video_id(person)
    claimed = video_catalog.claim_render(
        video_id, TEMPLATE_ID, person["name"], person["mcode"],
        json.dumps({"mcode": person["mcode"]}), digest, DURATION * 1000,
        STALE_SECONDS, RETRY_ERROR_SECONDS,
    )
    return video_id, claimed


def request_video(person):
    """Return the stored row for this person, starting the video if needed."""
    video_id, claimed = _claim(person)
    if claimed:
        threading.Thread(
            target=_make_and_store, args=(video_id, person), name=f"render-{video_id}",
        ).start()
    return video_catalog.get(video_id)


def all_people():
    """[(video id, person)] for every row in the sheet."""
    return [(_video_id(person)[0], person) for person in _read_sheet().values()]


def build_now(person):
    """Make and store one video in this thread. None if another process has it."""
    video_id, claimed = _claim(person)
    if not claimed:
        return None
    _make_and_store(video_id, person)
    return video_catalog.get(video_id)


def _make_and_store(video_id, person):
    finished = threading.Event()
    threading.Thread(target=_heartbeat, args=(video_id, finished), daemon=True).start()
    folder = None
    try:
        with _render_slot:
            folder = tempfile.mkdtemp(prefix="recap-out-")
            path = os.path.join(folder, "out.mp4")
            render_video(person["slides"], path)
        video_catalog.mark_done(video_id, *video_catalog.upload_mp4(path, TEMPLATE_ID, video_id))
    except Exception as exc:
        video_catalog.mark_error(video_id, str(exc) or type(exc).__name__)
    finally:
        finished.set()
        if folder:
            shutil.rmtree(folder, ignore_errors=True)


def _heartbeat(video_id, finished):
    while not finished.wait(HEARTBEAT_SECONDS):
        try:
            video_catalog.touch_processing(video_id)
        except STORAGE_ERRORS:
            pass
