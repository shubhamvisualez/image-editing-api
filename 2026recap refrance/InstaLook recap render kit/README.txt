InstaLook 2026 recap — batch render kit

What you need
- "InstaLook recap base - no text.mp4" (backgrounds + logo + music, 62 s)
- "Quicklook Recap 2026 by Shop.xlsx" (tab "Video slides": 15 rows per person)
- ffmpeg, Python 3, and: pip install pandas openpyxl pillow

Render
  One person:  python3 recap_render.py one "Quicklook Recap 2026 by Shop.xlsx" "InstaLook recap base - no text.mp4" C101427158214741
  Everyone:    python3 recap_render.py all "Quicklook Recap 2026 by Shop.xlsx" "InstaLook recap base - no text.mp4" videos
  ("all" skips files that already exist, so you can stop and restart it.)

How it works
- Every video uses the same base and the same 15-slide timeline (slides change every 4 s, last slide 6 s), so the music stays in sync.
- The base already has the dark fade, green bar and logo. For each row in "Video slides", the script draws only the text (number, caption, second line) and overlays it at "Starts at (s)" for "Seconds".
- The logo is re-applied on top of the text so the fade never dims it.
- To change wording, edit the sheet and re-run. To change timing or clips, edit TIMELINE in recap_render.py and rebuild the base:
    python3 recap_render.py base "<folder with Abhimanyu/ and Seedance/ clips>"

Speed: about 50 s per video on two cloud cores; a recent Mac should be roughly 2-3x faster. 1,319 videos = several hours: run it overnight.
Music: assets/music_120bpm.wav is an original track made for this video (synthesised, no samples).
