# Truckroll one-pager

`truckroll/` is the page for https://siniaev.dev/truckroll: one self-contained HTML file and `img/`.

- Screenshots come from the live system: `python -I site/capture.py [seconds to wait for a question]` (Playwright).
- Copy rules: no em dashes, curly apostrophes, stop-words glued to the next word with a non-breaking space.
- Preview: open `truckroll/index.html` in a browser.

This is the only copy of the page. Fixes go here; the siniaev.dev site publishes it from a given commit and adds
its own navigation and metadata.

## Time-lapse

`caffeinate -ims python -I site/timelapse.py --hours 96` saves a frame of the live map every 30 s to
`~/Movies/truckroll-timelapse/frames` (about 250 KB each, ~3 GB for 4 days). Stop with Ctrl-C or
`touch ~/Movies/truckroll-timelapse/STOP`. Render with `python -I site/timelapse_render.py --crop full|map|map-header|incidents`
(`--from/--to YYYYMMDDTHHMM` UTC for one period, `--fps` for speed).
