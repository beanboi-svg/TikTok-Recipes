"""Web server saving parsed TikTok recipe JSON as static files keyed by TikTok ID hash.

No server database is used:
- Each fetched recipe's JSON output is written to a static file: recipes/<hash>.json
  where <hash> is a SHA-256 hash of the TikTok video ID.
- The web server serves that static file at /<hash>.json and renders the
  formatted Apple HomeView Schema.org HTML page at /<hash>/.
- The user's personal recipe list is stored client-side in browser localStorage.
"""

import json
import logging
import os
import re
import shutil
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

import logger_config
import recipe_parser
import templates
import tiktok_fetcher


http_logger = logging.getLogger("http")
app_logger = logging.getLogger("app")

DEFAULT_RECIPES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipes")
HASH_RE = re.compile(r"^[a-f0-9]{12,64}$")


SAMPLE_TIKTOK_DATA = {
    "tiktok_id": "7400000000000000001",
    "tiktok_hash": tiktok_fetcher.hash_tiktok_id("7400000000000000001"),
    "source_url": "https://www.tiktok.com/@nonnaskitchen/video/7400000000000000001",
    "canonical_url": "https://www.tiktok.com/@nonnaskitchen/video/7400000000000000001",
    "author_name": "Nonna's Kitchen",
    "author_url": "https://www.tiktok.com/@nonnaskitchen",
    "thumbnail_url": "",
    "caption": (
        "Creamy Garlic Tuscan Salmon (25-Minute Dinner!)\n"
        "Serves 4\n"
        "Prep time: 10 minutes\n"
        "Cook time: 15 minutes\n\n"
        "Ingredients:\n"
        "- 4 salmon fillets (6 oz each), patted dry\n"
        "- 2 tbsp olive oil\n"
        "- 2 tbsp unsalted butter\n"
        "- 5 cloves garlic, minced\n"
        "- 1 cup cherry tomatoes, halved\n"
        "- 2 cups fresh baby spinach\n"
        "- 1 cup heavy cream\n"
        "- 1/2 cup freshly grated Parmesan cheese\n"
        "- 1 tsp Italian seasoning\n"
        "- Salt and black pepper to taste\n\n"
        "Instructions:\n"
        "1. Season the salmon fillets generously with salt, black pepper, and Italian seasoning.\n"
        "2. Heat olive oil in a large skillet over medium-high heat and sear the salmon for 4 minutes per side until golden, then transfer to a plate.\n"
        "3. Melt butter in the same skillet over medium heat, add minced garlic, and sauté for 1 minute until fragrant.\n"
        "4. Stir in cherry tomatoes and cook for 3 minutes until they begin to blister.\n"
        "5. Pour in the heavy cream and Parmesan cheese, whisking gently, then simmer for 3 minutes until thickened.\n"
        "6. Fold in baby spinach for 2 minutes until wilted, return the salmon to the pan, spoon sauce over top, and serve warm.\n"
        "#tuscansalmon #easyrecipe #dinnerideas #foodtok"
    ),
    "transcript": "",
    "sources_used": ["Sample TikTok Recipe"],
    "warnings": [],
}


def load_dotenv(env_path: Optional[str] = None) -> None:
    """Load key=value pairs from .env into os.environ if not already set."""
    path = env_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
                val = val[1:-1]
            if key and val and key not in os.environ:
                os.environ[key] = val


load_dotenv()


def get_recipes_dir(custom_dir: Optional[str] = None) -> str:
    """Return directory where static <hash>.json recipe files are stored and served."""
    path = custom_dir or os.environ.get("RECIPES_DIR", DEFAULT_RECIPES_DIR)
    os.makedirs(path, exist_ok=True)
    return path


def _safe_static_json_path(recipe_hash: str, recipes_dir: Optional[str] = None) -> Optional[str]:
    if not HASH_RE.fullmatch(recipe_hash or ""):
        return None
    base_dir = os.path.abspath(get_recipes_dir(recipes_dir))
    target = os.path.abspath(os.path.join(base_dir, f"{recipe_hash}.json"))
    if not target.startswith(base_dir + os.sep):
        return None
    return target


def write_static_recipe_json(
    recipe_hash: str,
    recipe: Dict[str, Any],
    json_ld: Dict[str, Any],
    recipes_dir: Optional[str] = None,
) -> str:
    """Write structured recipe + Schema.org JSON-LD to recipes/<hash>.json."""
    path = _safe_static_json_path(recipe_hash, recipes_dir=recipes_dir)
    if not path:
        raise ValueError(f"Invalid recipe hash: {recipe_hash}")
    static_doc = {
        "id": recipe_hash,
        "tiktok_id": recipe.get("tiktok_id", ""),
        "tiktok_hash": recipe_hash,
        "json_url": f"/{recipe_hash}.json",
        "recipe_url": f"/{recipe_hash}/",
        "recipe": {k: v for k, v in recipe.items() if k not in ("raw_caption", "raw_transcript")},
        "json_ld": json_ld,
    }
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(static_doc, fh, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)
    return path


def read_static_recipe_json(
    recipe_hash: str, recipes_dir: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Read raw static JSON file from recipes/<hash>.json."""
    path = _safe_static_json_path(recipe_hash, recipes_dir=recipes_dir)
    if not path or not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def get_capabilities() -> Dict[str, Any]:
    """Report which extractors/LLMs are configured on this server."""
    gemini = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    openai = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    provider = ""
    model = ""
    if gemini:
        provider = "Gemini"
        model = os.environ.get("GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
    elif openai:
        provider = "OpenAI"
        model = os.environ.get("OPENAI_MODEL", "gpt-5-nano").strip() or "gpt-5-nano"

    return {
        "oembed": True,
        "ytdlp": bool(shutil.which("yt-dlp")),
        "transcript_api": bool(
            os.environ.get("SUPADATA_API_KEY") or os.environ.get("SOCIALFETCH_API_KEY")
        ),
        "llm": gemini or openai,
        "llm_provider": provider,
        "llm_model": model,
    }


def _recompute_total_time(prep_iso: str, cook_iso: str) -> str:
    prep_m = recipe_parser._iso_to_minutes(prep_iso)
    cook_m = recipe_parser._iso_to_minutes(cook_iso)
    return recipe_parser.minutes_to_iso_duration(prep_m + cook_m)


def _build_recipe_payload(
    structured: Dict[str, Any],
    video_data: Dict[str, Any],
    recipe_hash: Optional[str] = None,
) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    canonical_or_source = video_data.get("canonical_url", "") or video_data.get("source_url", "")
    tiktok_id = video_data.get("tiktok_id") or tiktok_fetcher.extract_tiktok_id(canonical_or_source)
    computed_hash = recipe_hash or video_data.get("tiktok_hash") or (
        tiktok_fetcher.hash_tiktok_id(tiktok_id)
        if tiktok_id
        else tiktok_fetcher.hash_tiktok_id(uuid.uuid4().hex)
    )

    return {
        "id": computed_hash,
        "tiktok_id": tiktok_id,
        "tiktok_hash": computed_hash,
        "source_url": video_data.get("source_url", ""),
        "canonical_url": canonical_or_source,
        "author_name": video_data.get("author_name", ""),
        "author_url": video_data.get("author_url", ""),
        "thumbnail_url": video_data.get("thumbnail_url", ""),
        "name": structured["name"],
        "description": structured["description"],
        "prep_time": structured["prep_time"],
        "cook_time": structured["cook_time"],
        "total_time": structured["total_time"],
        "recipe_yield": structured["recipe_yield"],
        "category": structured.get("category", ""),
        "cuisine": structured.get("cuisine", ""),
        "ingredients": structured["ingredients"],
        "instructions": structured["instructions"],
        "raw_caption": video_data.get("caption", ""),
        "raw_transcript": video_data.get("transcript", ""),
        "extraction_source": ", ".join(
            p for p in (video_data.get("sources_used", []) + [structured.get("parser_used", "")]) if p
        ),
        "created_at": now,
        "updated_at": now,
    }


class RecipeRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler serving static hashed recipe JSON files and Apple HomeView HTML pages."""

    recipes_dir: Optional[str] = None

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        http_logger.info("%s - %s", self.address_string(), format % args)

    def _base_url(self) -> str:
        configured = os.environ.get("BASE_URL", "").strip().rstrip("/")
        if configured:
            return configured
        proto = self.headers.get("X-Forwarded-Proto", "http")
        host = self.headers.get("Host") or f"localhost:{self.server.server_port}"
        return f"{proto}://{host}"

    def _send_html(self, html_body: str, status: int = HTTPStatus.OK) -> None:
        encoded = html_body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def _send_bytes(self, body: bytes, content_type: str, status: int = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        self._send_bytes(
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
            status=status,
        )

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > 1_000_000:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        started = time.monotonic()
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            self._send_html(templates.render_home_page(get_capabilities()))
            http_logger.debug("GET / completed in %dms", int((time.monotonic() - started) * 1000))
            return

        if path == "/api/health":
            self._send_json(
                {
                    "status": "ok",
                    "storage": "static-json-client-list",
                    "capabilities": get_capabilities(),
                    "logging": logger_config.get_logging_settings(),
                }
            )
            return

        # Serve static JSON file: /<hash>.json
        static_json_match = re.match(r"^/([a-f0-9]{12,64})\.json$", path)
        if static_json_match:
            recipe_hash = static_json_match.group(1)
            file_path = _safe_static_json_path(recipe_hash, recipes_dir=self.recipes_dir)
            if not file_path or not os.path.isfile(file_path):
                self._send_json({"error": "Recipe JSON not found"}, status=HTTPStatus.NOT_FOUND)
                return
            with open(file_path, "rb") as fh:
                self._send_bytes(fh.read(), "application/json; charset=utf-8")
            return

        # Render web-friendly Apple HomeView HTML page from static JSON: /<hash>/ (or /<hash>)
        recipe_hash_match = re.match(r"^/([a-f0-9]{12,64})$", path)
        if recipe_hash_match:
            recipe_hash = recipe_hash_match.group(1)
            doc = read_static_recipe_json(recipe_hash, recipes_dir=self.recipes_dir)
            if not doc or not isinstance(doc.get("recipe"), dict):
                self._send_html(
                    "<h1>Recipe not found</h1><p><a href='/'>Back to recipes</a></p>",
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            recipe = doc["recipe"]
            page_url = f"{self._base_url()}/{recipe_hash}/"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, page_url)
            self._send_html(
                templates.render_recipe_page(
                    recipe,
                    json_ld,
                    json_url=f"/{recipe_hash}.json",
                    recipe_url=f"/{recipe_hash}/",
                )
            )
            return

        # Optional fallback for compressed ?d= links
        if path == "/recipe" and query.get("d"):
            token = query["d"][0]
            recipe = recipe_parser.decode_recipe_token(token)
            if not recipe:
                self._send_html(
                    "<h1>Recipe link is invalid</h1><p><a href='/'>Back to recipes</a></p>",
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            page_url = f"{self._base_url()}/recipe?d={urllib.parse.quote(token, safe='')}"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, page_url)
            self._send_html(
                templates.render_recipe_page(
                    recipe,
                    json_ld,
                    share_token=token,
                    recipe_url=f"/recipe?d={urllib.parse.quote(token, safe='')}",
                )
            )
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/api/fetch":
            body = self._read_json_body()
            is_sample = bool(body.get("sample"))
            extra_notes = str(body.get("extra_notes") or "").strip()

            if is_sample:
                video_data = dict(SAMPLE_TIKTOK_DATA)
            else:
                raw_url = str(body.get("url") or "").strip()
                try:
                    video_data = tiktok_fetcher.fetch_tiktok_video(raw_url)
                except tiktok_fetcher.TikTokFetchError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return
                except Exception as exc:
                    app_logger.error("TikTok fetch error: %s", exc)
                    self._send_json(
                        {"error": f"Failed to reach TikTok: {exc}"},
                        status=HTTPStatus.BAD_GATEWAY,
                    )
                    return

            if not (video_data.get("caption") or video_data.get("transcript") or extra_notes):
                self._send_json(
                    {
                        "error": (
                            "TikTok blocked automated metadata access or this video has no written caption/subtitles. "
                            "Try pasting the recipe text into Add notes manually and click Get Recipe again."
                        )
                    },
                    status=HTTPStatus.UNPROCESSABLE_ENTITY,
                )
                return

            structured = recipe_parser.parse_recipe(
                caption=video_data.get("caption", ""),
                transcript=video_data.get("transcript", ""),
                extra_notes=extra_notes,
                author_name=video_data.get("author_name", ""),
            )
            recipe = _build_recipe_payload(structured, video_data)
            recipe_hash = recipe["tiktok_hash"]
            recipe_url = f"/{recipe_hash}/"
            json_url = f"/{recipe_hash}.json"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, f"{self._base_url()}{recipe_url}")

            saved_path = write_static_recipe_json(
                recipe_hash, recipe, json_ld, recipes_dir=self.recipes_dir
            )
            app_logger.info("Saved static recipe JSON: %s -> %s", saved_path, json_url)

            self._send_json(
                {
                    "id": recipe_hash,
                    "tiktok_id": recipe["tiktok_id"],
                    "tiktok_hash": recipe_hash,
                    "recipe": recipe,
                    "recipe_url": recipe_url,
                    "json_url": json_url,
                    "json_ld": json_ld,
                },
                status=HTTPStatus.OK,
            )
            return

        if path == "/api/parse":
            body = self._read_json_body()
            mode = str(body.get("mode") or "encode").strip().lower()
            existing_hash = str(body.get("tiktok_hash") or body.get("id") or "").strip()
            if not HASH_RE.fullmatch(existing_hash):
                src = str(body.get("canonical_url") or body.get("source_url") or uuid.uuid4().hex)
                existing_hash = tiktok_fetcher.hash_tiktok_id(src)

            if mode == "reparse":
                caption = str(body.get("raw_caption") or "")
                transcript = str(body.get("raw_transcript") or "")
                extra_notes = str(body.get("extra_notes") or "")
                author_name = str(body.get("author_name") or "")
                structured = recipe_parser.parse_recipe(
                    caption=caption,
                    transcript=transcript,
                    extra_notes=extra_notes,
                    author_name=author_name,
                )
                recipe = _build_recipe_payload(
                    structured,
                    {
                        "tiktok_id": str(body.get("tiktok_id") or ""),
                        "tiktok_hash": existing_hash,
                        "source_url": str(body.get("source_url") or ""),
                        "canonical_url": str(body.get("canonical_url") or ""),
                        "author_name": author_name,
                        "author_url": str(body.get("author_url") or ""),
                        "thumbnail_url": str(body.get("thumbnail_url") or ""),
                        "caption": caption,
                        "transcript": transcript,
                        "sources_used": [],
                    },
                    recipe_hash=existing_hash,
                )
            else:
                prep_iso = recipe_parser.human_time_to_iso(str(body.get("prep_time") or ""))
                cook_iso = recipe_parser.human_time_to_iso(str(body.get("cook_time") or ""))
                total_iso = _recompute_total_time(prep_iso, cook_iso)
                raw_ingredients = body.get("ingredients") if isinstance(body.get("ingredients"), list) else []
                raw_steps = body.get("instructions") if isinstance(body.get("instructions"), list) else []
                cleaned_steps = []
                for idx, step in enumerate(raw_steps, start=1):
                    if isinstance(step, dict):
                        txt = str(step.get("text") or "").strip()
                        nm = str(step.get("name") or f"Step {idx}").strip()
                    else:
                        txt = str(step).strip()
                        nm = f"Step {idx}"
                    if txt:
                        cleaned_steps.append({"name": nm, "text": txt})

                recipe = {
                    "id": existing_hash,
                    "tiktok_id": str(body.get("tiktok_id") or ""),
                    "tiktok_hash": existing_hash,
                    "source_url": str(body.get("source_url") or ""),
                    "canonical_url": str(body.get("canonical_url") or body.get("source_url") or ""),
                    "author_name": str(body.get("author_name") or ""),
                    "author_url": str(body.get("author_url") or ""),
                    "thumbnail_url": str(body.get("thumbnail_url") or ""),
                    "name": str(body.get("name") or "Untitled Recipe").strip() or "Untitled Recipe",
                    "description": str(body.get("description") or "").strip(),
                    "prep_time": prep_iso,
                    "cook_time": cook_iso,
                    "total_time": total_iso,
                    "recipe_yield": str(body.get("recipe_yield") or "").strip(),
                    "category": str(body.get("category") or "").strip(),
                    "cuisine": str(body.get("cuisine") or "").strip(),
                    "ingredients": [str(x).strip() for x in raw_ingredients if str(x).strip()],
                    "instructions": cleaned_steps,
                    "raw_caption": str(body.get("raw_caption") or ""),
                    "raw_transcript": str(body.get("raw_transcript") or ""),
                    "extraction_source": str(body.get("extraction_source") or ""),
                    "created_at": str(body.get("created_at") or datetime.now(timezone.utc).isoformat()),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }

            recipe_url = f"/{existing_hash}/"
            json_url = f"/{existing_hash}.json"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, f"{self._base_url()}{recipe_url}")
            write_static_recipe_json(existing_hash, recipe, json_ld, recipes_dir=self.recipes_dir)

            self._send_json(
                {
                    "recipe": recipe,
                    "recipe_url": recipe_url,
                    "json_url": json_url,
                    "json_ld": json_ld,
                }
            )
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)


def create_server(
    host: str = "0.0.0.0", port: int = 8000, recipes_dir: Optional[str] = None
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer serving static recipe JSONs."""
    get_recipes_dir(recipes_dir)

    class BoundHandler(RecipeRequestHandler):
        pass

    BoundHandler.recipes_dir = recipes_dir
    return ThreadingHTTPServer((host, port), BoundHandler)


def main() -> None:
    load_dotenv()
    log_settings = logger_config.configure_logging()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    recipes_dir = get_recipes_dir()
    server = create_server(host=host, port=port, recipes_dir=recipes_dir)

    caps = get_capabilities()
    parser_msg = (
        f"AI Parser active ({caps['llm_provider']} {caps['llm_model']})"
        if caps.get("llm")
        else "Built-in Smart Parser (no GEMINI_API_KEY or OPENAI_API_KEY detected)"
    )
    app_logger.info("TikTok -> Apple HomeView Recipe Server running at http://localhost:%d", port)
    app_logger.info("Static JSON directory: %s (served at /<hash>.json and /<hash>/)", recipes_dir)
    app_logger.info("Parser: %s", parser_msg)
    app_logger.info("Logging settings: %s", log_settings)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        app_logger.info("Shutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
