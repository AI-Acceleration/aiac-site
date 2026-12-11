# AI Acceleration (AIAC) — website

The public site of AI Acceleration: free training, the open-source trainer pack, and implementation help.

- **Source:** `src/index.html` — one self-contained page (inline CSS and vanilla JS, no dependencies, EN + ES).
- **Build:** `python3 build.py` writes `dist/` and runs every check (no external requests, EN/ES keys match, no private strings).
- **Preview:** `python3 build.py --serve` prints a local URL.
- **Deploy:** every push to `main` builds and publishes to GitHub Pages (`.github/workflows/pages.yml`).

Open source code. Paid help when you want it.
