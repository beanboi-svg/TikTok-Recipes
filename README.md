# TikTok → Apple HomeView Recipes

A zero-dependency web app that lets you paste a TikTok recipe link, extracts the ingredients and cooking steps, and renders a persistent recipe page formatted specifically for **Apple HomeView**.

## Why This Works With Apple HomeView

Apple HomeView features a 7-inch square (`1088×1088`) Liquid Retina display with Safari (WebKit). When Safari on HomeView loads a webpage (or receives one via **iPhone Handoff**), it automatically scans the initial HTML for **`schema.org/Recipe` JSON-LD** (`<script type="application/ld+json">`):

- **Native "Start Cooking" Mode:** Valid `Recipe` JSON-LD (`recipeIngredient`, `recipeInstructions` with `HowToStep`, `prepTime`, `cookTime`, `recipeYield`) triggers HomeView's built-in hands-free step-by-step cooking overlay and automatic kitchen timers.
- **Persistent Server-Rendered Pages:** Every converted TikTok recipe gets its own bookmarkable URL (`/recipe/<id>`) with the JSON-LD embedded directly in `<head>` so both HomeView Safari and iPhone Handoff recognize it immediately.
- **Built-in Square Kitchen Mode:** Each recipe page also includes a high-contrast, touch-friendly Kitchen Mode with swipeable steps, ingredient checkboxes, one-tap countdown timers with an audio chime, Read Aloud (`speechSynthesis`), Keep Screen Awake, and a `1088×1088` HomeView preview toggle.

---

## TikTok API Investigation Summary

| API / Method | Auth Required? | Can Fetch Any Pasted TikTok Recipe? | What It Provides |
| :--- | :--- | :--- | :--- |
| **TikTok oEmbed API** (`/oembed?url=...`) | None (public) | Yes | Video title/caption snippet, author name/URL, thumbnail, embed HTML |
| **TikTok Display API** (`/v2/video/query/`) | OAuth 2.0 Login Kit | **No** — only the logged-in creator's own videos | User profile & creator's own video feed |
| **TikTok Research API** | Approved academic/non-profit application | **No** — not open for consumer/personal apps | Bulk public metadata, subtitles, voice-to-text |
| **Web Page Rehydration + Native Subtitles** | None | Yes (public videos) | Full caption (`desc`), cover image, native WebVTT/SRT `claInfo.captionInfos` |
| **`yt-dlp` (optional)** | None | Yes | Resilient metadata + auto-captions without API keys |
| **Supadata / Social Fetch (optional)** | API Key | Yes | Spoken audio speech-to-text even when a video has no native captions |

### How This App Fetches Recipes (`tiktok_fetcher.py`)

1. **TikTok Official oEmbed API** (public, no key needed)
2. **TikTok Page Rehydration JSON & Native WebVTT Subtitles** (`__UNIVERSAL_DATA_FOR_REHYDRATION__`)
3. **Optional `yt-dlp` Fallback** (automatically used if `yt-dlp` is installed on the host/Docker image)
4. **Optional Third-Party Transcript API** (`SUPADATA_API_KEY` or `SOCIALFETCH_API_KEY`)
5. **Recipe Structuring (`recipe_parser.py`):** Uses `GEMINI_API_KEY` or `OPENAI_API_KEY` if configured, otherwise falls back to a built-in smart parser + manual Edit modal.

---

## Running Locally

Requires **Python 3.9+** (uses only the Python standard library — no `pip install` required):

```bash
python3 app.py
```

Open `http://localhost:8000` in your browser.

To run tests:

```bash
python3 -m unittest discover -s tests -v
```

---

## Hosting Online for Mom

Because Apple HomeView needs to reach the recipe URL over the network:

- **Home Network (Mac):** Run `python3 app.py` on an always-on Mac and open `http://<your-mac-local-ip>:8000` on Mom's iPhone or HomeView Safari.
- **Cloud Hosting (Docker):** Deploy the included `Dockerfile` to **Render**, **Railway**, or **Fly.io** (set `PORT=8000`, mount a persistent volume at `/app/data`, and optionally add `GEMINI_API_KEY` / `SUPADATA_API_KEY` from `.env.example`).
