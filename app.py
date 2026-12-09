"""Web server and HTTP API for the TikTok-to-Apple-HomeView Recipe Formatter."""

import json
import os
import re
import shutil
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

import recipe_parser
import storage
import templates
import tiktok_fetcher


SAMPLE_TIKTOK_DATA = {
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


def get_capabilities() -> Dict[str, bool]:
    """Report which optional extractors/LLMs are configured on this server."""
    return {
        "oembed": True,
        "ytdlp": bool(shutil.which("yt-dlp")),
        "transcript_api": bool(
            os.environ.get("SUPADATA_API_KEY") or os.environ.get("SOCIALFETCH_API_KEY")
        ),
        "llm": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")),
    }


def _recompute_total_time(prep_iso: str, cook_iso: str) -> str:
    prep_m = recipe_parser._iso_to_minutes(prep_iso)
    cook_m = recipe_parser._iso_to_minutes(cook_iso)
    return recipe_parser.minutes_to_iso_duration(prep_m + cook_m)


class RecipeRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler serving SSR Apple HomeView recipe pages and JSON APIs."""

    db_path: Optional[str] = None

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("QUIET_LOGS") != "1":
            super().log_message(format, *args)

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

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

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
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            recipes = storage.list_recipes(db_path=self.db_path)
            self._send_html(templates.render_home_page(recipes, get_capabilities()))
            return

        if path == "/api/health":
            self._send_json({"status": "ok", "capabilities": get_capabilities()})
            return

        if path == "/api/recipes":
            recipes = storage.list_recipes(db_path=self.db_path)
            self._send_json({"recipes": recipes})
            return

        recipe_page_match = re.match(r"^/recipe/([a-zA-Z0-9_-]+)$", path)
        if recipe_page_match:
            recipe_id = recipe_page_match.group(1)
            recipe = storage.get_recipe(recipe_id, db_path=self.db_path)
            if not recipe:
                self._send_html(
                    "<h1>Recipe not found</h1><p><a href='/'>Back to recipes</a></p>",
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            page_url = f"{self._base_url()}/recipe/{recipe_id}"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, page_url)
            cook_default = query.get("mode", [""])[0] == "cook"
            self._send_html(templates.render_recipe_page(recipe, json_ld, cook_default))
            return

        recipe_api_match = re.match(r"^/api/recipes/([a-zA-Z0-9_-]+)$", path)
        if recipe_api_match:
            recipe_id = recipe_api_match.group(1)
            recipe = storage.get_recipe(recipe_id, db_path=self.db_path)
            if not recipe:
                self._send_json({"error": "Recipe not found"}, status=HTTPStatus.NOT_FOUND)
                return
            page_url = f"{self._base_url()}/recipe/{recipe_id}"
            json_ld = recipe_parser.build_homeview_json_ld(recipe, page_url)
            self._send_json({"recipe": recipe, "json_ld": json_ld})
            return

        self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")

        reparse_match = re.match(r"^/api/recipes/([a-zA-Z0-9_-]+)/reparse$", path)
        if reparse_match:
            recipe_id = reparse_match.group(1)
            existing = storage.get_recipe(recipe_id, db_path=self.db_path)
            if not existing:
                self._send_json({"error": "Recipe not found"}, status=HTTPStatus.NOT_FOUND)
                return
            body = self._read_json_body()
            extra_notes = str(body.get("extra_notes") or "").strip()
            structured = recipe_parser.parse_recipe(
                caption=existing.get("raw_caption", ""),
                transcript=existing.get("raw_transcript", ""),
                extra_notes=extra_notes,
                author_name=existing.get("author_name", ""),
            )
            updated = storage.update_recipe(
                recipe_id,
                {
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
                },
                db_path=self.db_path,
            )
            page_url = f"{self._base_url()}/recipe/{recipe_id}"
            json_ld = recipe_parser.build_homeview_json_ld(updated, page_url)
            self._send_json({"recipe": updated, "json_ld": json_ld})
            return

        if path != "/api/fetch":
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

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
                        "Try pasting the recipe text into the Optional Notes box and click Get Recipe again."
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

        record = {
            "source_url": video_data.get("source_url", ""),
            "canonical_url": video_data.get("canonical_url", ""),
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
                video_data.get("sources_used", []) + [structured.get("parser_used", "")]
            ).strip(", "),
        }
        saved = storage.save_recipe(record, db_path=self.db_path)
        page_url = f"{self._base_url()}/recipe/{saved['id']}"
        json_ld = recipe_parser.build_homeview_json_ld(saved, page_url)
        self._send_json(
            {"id": saved["id"], "recipe": saved, "json_ld": json_ld},
            status=HTTPStatus.CREATED,
        )

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        match = re.match(r"^/api/recipes/([a-zA-Z0-9_-]+)$", path)
        if not match:
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

        recipe_id = match.group(1)
        body = self._read_json_body()

        updates: Dict[str, Any] = {}
        if "name" in body:
            updates["name"] = str(body["name"]).strip() or "Untitled Recipe"
        if "description" in body:
            updates["description"] = str(body["description"]).strip()
        if "prep_time" in body:
            updates["prep_time"] = recipe_parser.human_time_to_iso(str(body["prep_time"]))
        if "cook_time" in body:
            updates["cook_time"] = recipe_parser.human_time_to_iso(str(body["cook_time"]))
        if "prep_time" in updates or "cook_time" in updates:
            existing = storage.get_recipe(recipe_id, db_path=self.db_path) or {}
            p = updates.get("prep_time", existing.get("prep_time", ""))
            c = updates.get("cook_time", existing.get("cook_time", ""))
            updates["total_time"] = _recompute_total_time(p, c)
        if "recipe_yield" in body:
            updates["recipe_yield"] = str(body["recipe_yield"]).strip()
        if "ingredients" in body and isinstance(body["ingredients"], list):
            updates["ingredients"] = [str(x).strip() for x in body["ingredients"] if str(x).strip()]
        if "instructions" in body and isinstance(body["instructions"], list):
            cleaned_steps = []
            for idx, step in enumerate(body["instructions"], start=1):
                if isinstance(step, dict):
                    txt = str(step.get("text") or "").strip()
                    nm = str(step.get("name") or f"Step {idx}").strip()
                else:
                    txt = str(step).strip()
                    nm = f"Step {idx}"
                if txt:
                    cleaned_steps.append({"name": nm, "text": txt})
            updates["instructions"] = cleaned_steps

        updated = storage.update_recipe(recipe_id, updates, db_path=self.db_path)
        if not updated:
            self._send_json({"error": "Recipe not found"}, status=HTTPStatus.NOT_FOUND)
            return

        page_url = f"{self._base_url()}/recipe/{recipe_id}"
        json_ld = recipe_parser.build_homeview_json_ld(updated, page_url)
        self._send_json({"recipe": updated, "json_ld": json_ld})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        match = re.match(r"^/api/recipes/([a-zA-Z0-9_-]+)$", path)
        if not match:
            self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return

        deleted = storage.delete_recipe(match.group(1), db_path=self.db_path)
        if not deleted:
            self._send_json({"error": "Recipe not found"}, status=HTTPStatus.NOT_FOUND)
            return
        self._send_json({"deleted": True})


def create_server(
    host: str = "0.0.0.0", port: int = 8000, db_path: Optional[str] = None
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer instance."""
    storage.init_db(db_path)

    class BoundHandler(RecipeRequestHandler):
        pass

    BoundHandler.db_path = db_path
    return ThreadingHTTPServer((host, port), BoundHandler)


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    server = create_server(host=host, port=port)
    print(f"TikTok -> Apple HomeView Recipe Server running at http://localhost:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.server_close()


if __name__ == "__main__":
    main()
