# TikTok → Apple HomeView Recipes

A stateless, database-free web app that fetches a TikTok recipe link, strips out video commentary using **Gemini 4 Hydrogen** (`gemini-4-hydrogen`) or the built-in heuristic parser, and renders a clean page with **Schema.org/Recipe JSON-LD** for **Apple HomeView**.

## Architecture (No Server Database)

- **Client-Side Library:** Saved recipes are stored in your browser's `localStorage` (`homeview_recipes_v1`)—the server stores nothing.
- **Stateless Apple HomeView Links:** Each converted recipe gets a compressed shareable URL (`/recipe?d=...`). When Apple HomeView Safari opens that URL (or receives it via iPhone Handoff), the server decodes `?d=` on the fly and emits `<script type="application/ld+json">` (`schema.org/Recipe`) right in `<head>`.

## Setup & Configuration (`.env`)

Copy [.env.example](.env.example) to `.env` and add your Gemini API key:

```env
GEMINI_API_KEY=your-key-here
GEMINI_MODEL=gemini-4-hydrogen
GEMINI_THINKING_LEVEL=low
```

### Logging Options (`.env`)

- `LOG_LEVEL`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` (default: `INFO`)
- `LOG_FORMAT`: `text` or `json` (default: `text`)
- `LOG_FILE`: optional log file path, e.g. `logs/app.log` (empty = console only)
- `LOG_HTTP_REQUESTS`: `true` / `false` (HTTP request logging)
- `LOG_TIKTOK_FETCH`: `true` / `false` (TikTok oEmbed/page/subtitle extraction logs)
- `LOG_LLM`: `true` / `false` (Gemini/OpenAI latency, token counts, and errors)

## Running Locally

Requires **Python 3.9+** (standard library only):

```bash
python3 app.py
```

Open `http://localhost:8000`.

To run tests:

```bash
python3 -m unittest discover -s tests -v
```
