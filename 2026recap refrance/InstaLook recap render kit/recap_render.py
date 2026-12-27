"""InstaLook 2026 recap renderer.
  python3 recap_render.py base  <clips_dir>                       -> base_no_text.mp4 (backgrounds + logo + music)
  python3 recap_render.py one   <sheet.xlsx> <base.mp4> <Mcode>    -> one personalised video
  python3 recap_render.py all   <sheet.xlsx> <base.mp4> [out_dir]  -> every Mcode in the 'Video slides' tab
Needs: ffmpeg, Python 3 with pandas, openpyxl, pillow (pip install pandas openpyxl pillow). Fonts and assets sit next to this file."""
import os, sys, subprocess, re
import pandas as pd
from PIL import Image, ImageDraw, ImageFont
HERE = os.path.dirname(os.path.abspath(__file__))
W, H, FPS = 1080, 1920, 24
SERIF, SANS = f'{HERE}/fonts/PlayfairDisplay-Bold.ttf', f'{HERE}/fonts/Montserrat-SemiBold.ttf'
LOGO, MUSIC = f'{HERE}/assets/logo_overlay.png', f'{HERE}/assets/music_120bpm.wav'
GOLD, BAR, SHADE = (245, 212, 0), (30, 180, 90), (10, 34, 24)
TIMELINE = [  # slot, clip (inside clips_dir), start in clip, seconds, text zone
 (1, 'Abhimanyu/hook.mp4', 0, 4, 'bottom'), (2, 'Abhimanyu/years in numbers .mp4', 0, 4, 'top'), (3, 'Abhimanyu/years in numbers .mp4', 4, 4, 'top'),
 (4, 'Abhimanyu/customers reached.mp4', 0, 4, 'top'), (5, 'Seedance/v2_seedance_5.mp4', 0, 4, 'top'), (6, 'Seedance/v2_seedance_6.mp4', 0, 4, 'top'),
 (7, 'Seedance/v2_seedance_7.mp4', 0, 4, 'top'), (8, 'Abhimanyu/room mix.mp4', 1, 4, 'top'), (9, 'Abhimanyu/top 3 tiles.mp4', 0, 4, 'top'),
 (10, 'Abhimanyu/top 3 tiles.mp4', 4, 4, 'top'), (11, 'Abhimanyu/orders after shwoing.mp4', 0, 4, 'top'), (12, 'Abhimanyu/orders after shwoing.mp4', 4, 4, 'top'),
 (13, 'Seedance/v2_seedance_13.mp4', 0, 4, 'bottom'), (14, 'Seedance/v2_seedance_14.mp4', 0, 4, 'bottom'), (15, 'Abhimanyu/thank you .mp4', 2, 6, 'bottom')]
POS = {t[0]: t[4] for t in TIMELINE}
BAR_Y = {'top': 230, 'bottom': 1290}   # fixed green-bar position; text always flows down from it

def run(cmd): subprocess.run(cmd, check=True)

def build_base(clips_dir, out='base_no_text.mp4', tmp='_base_tmp'):
    os.makedirs(tmp, exist_ok=True); segs = []
    for slot, clip, st, dur, pos in TIMELINE:
        o = f'{tmp}/s{slot:02d}.mp4'; fr = f'{tmp}/frame_{pos}.png'; frame(pos, fr)
        run(['ffmpeg', '-v', 'error', '-y', '-ss', str(st), '-t', str(dur), '-i', f'{clips_dir}/{clip}', '-loop', '1', '-i', fr,
             '-filter_complex', f'[0:v]scale={W}:{H}:flags=lanczos,setsar=1,fps={FPS}[b];[b][1:v]overlay=0:0:shortest=1,format=yuv420p[v]',
             '-map', '[v]', '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', o])
        segs.append(os.path.basename(o))
    open(f'{tmp}/list.txt', 'w').writelines(f"file '{s}'\n" for s in segs)
    run(['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', f'{tmp}/list.txt', '-loop', '1', '-i', LOGO, '-i', MUSIC,
         '-filter_complex', '[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p[v]', '-map', '[v]', '-map', '2:a', '-shortest',
         '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out])
    return out

def _spaced(d, xy, text, font, fill, track=3):
    x, y = xy
    for ch in text: d.text((x, y), ch, font=font, fill=fill); x += d.textlength(ch, font=font) + track
def _wspaced(d, text, font, track=3): return sum(d.textlength(c, font=font) + track for c in text) - track
def _wrap(d, text, font, maxw, track=3):
    lines, cur = [], ''
    for w in str(text).split(' '):
        t = (cur + ' ' + w).strip()
        if cur and _wspaced(d, t, font, track) > maxw: lines.append(cur); cur = w
        else: cur = t
    return lines + [cur] if cur else lines

def frame(pos, path):
    """Dark fade on the text side + green bar. Baked into the base video."""
    g = Image.new('L', (1, H)); px = g.load()
    for y in range(H):
        t = (1 - (y - 120) / (H * 0.5)) if pos == 'top' else ((y - H * 0.50) / (H * 0.42))
        px[0, y] = int(215 * max(0, min(1, t)) ** 1.3)
    img = Image.new('RGBA', (W, H), SHADE + (0,)); img.putalpha(g.resize((W, H)))
    ImageDraw.Draw(img).rectangle((64, BAR_Y[pos], 64 + 70, BAR_Y[pos] + 8), fill=BAR + (255,))
    img.save(path)

def card(big, cap, sub, pos, path):
    """Text only (number, caption, second line), transparent background."""
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
    x0, maxw, size = 64, W - 128, 210
    while size > 90:
        fb = ImageFont.truetype(SERIF, size)
        if d.textlength(str(big), font=fb, features=['lnum']) <= maxw: break
        size -= 6
    fc, fs = ImageFont.truetype(SANS, 44), ImageFont.truetype(SANS, 36)
    cl = _wrap(d, cap, fc, maxw)[:2]; sl = (_wrap(d, sub, fs, maxw)[:2] if isinstance(sub, str) and sub.strip() else [])
    y = BAR_Y[pos] + 34
    d.text((x0 - 4, y - int(size * 0.18)), str(big), font=fb, fill=GOLD + (255,), features=['lnum']); y += int(size * 0.98) + 18
    for l in cl: _spaced(d, (x0, y), l, fc, (255, 255, 255, 255)); y += 58
    y += 8
    for l in sl: _spaced(d, (x0, y), l, fs, (255, 255, 255, 215)); y += 46
    img.save(path)

def render_one(row, base, out, tmp):
    os.makedirs(tmp, exist_ok=True); ins, fc, last = ['-i', base], [], '0:v'; S = 0.0
    txt = lambda v: '' if pd.isna(v) else str(v)
    for k, (slot, clip, st, dur, pos) in enumerate(TIMELINE, 1):
        png = f'{tmp}/c{slot:02d}.png'
        card(txt(row[f'S{slot:02d} Number']), txt(row[f'S{slot:02d} Caption']), txt(row[f'S{slot:02d} Second line']), pos, png)
        if k > 1: S += TIMELINE[k - 2][3]
        ins += ['-loop', '1', '-framerate', str(FPS), '-t', str(dur), '-i', png]
        fc.append(f'[{k}:v]format=rgba,fade=t=in:st=0.15:d=0.45:alpha=1,fade=t=out:st={dur-0.35}:d=0.3:alpha=1,setpts=PTS+{S}/TB[t{k}]')
        fc.append(f"[{last}][t{k}]overlay=x=0:y='if(between(t,{S},{S+0.6}),30*(1-(t-{S})/0.6),0)':eof_action=pass[v{k}]")
        last = f'v{k}'
    n = len(TIMELINE) + 1; ins += ['-loop', '1', '-i', LOGO]
    fc.append(f'[{last}][{n}:v]overlay=0:0:shortest=1,format=yuv420p[v]')
    run(['ffmpeg', '-v', 'error', '-y', *ins, '-filter_complex', ';'.join(fc), '-map', '[v]', '-map', '0:a', '-c:v', 'libx264',
         '-preset', 'veryfast', '-crf', '20', '-c:a', 'copy', '-movflags', '+faststart', out])

def safe(s): return re.sub(r'[^A-Za-z0-9 ._-]+', '', str(s).replace('&', 'and')).strip()

if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'base': print(build_base(sys.argv[2], *(sys.argv[3:4] or [])))
    else:
        sheet, base = sys.argv[2], sys.argv[3]
        df = pd.read_excel(sheet, sheet_name='Video slides', header=2, dtype={'Mcode': str})   # 3 header rows; field names on row 3
        df = df.rename(columns={df.columns[0]: 'Mcode', df.columns[3]: 'Name'})
        if mode == 'one':
            row = df[df.Mcode == sys.argv[4]].iloc[0]
            out = f'InstaLook recap - {safe(row.Name)}.mp4'; render_one(row, base, out, '_tmp_one'); print(out)
        else:
            od = sys.argv[4] if len(sys.argv) > 4 else 'videos'; os.makedirs(od, exist_ok=True)
            for i, row in enumerate(df.itertuples(index=False), 1):
                row = df.iloc[i - 1]; out = f'{od}/{safe(row.Mcode)} - {safe(row.Name)}.mp4'
                if os.path.exists(out): continue
                render_one(row, base, out, '_tmp_all'); print(i, out, flush=True)
