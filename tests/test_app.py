"""Unit and integration tests for the stateless TikTok-to-Apple-HomeView Recipe app."""

import io
import json
import logging
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app
import logger_config
import recipe_parser
import tiktok_fetcher


class TestTikTokFetcher(unittest.TestCase):
    def test_validate_tiktok_url_accepts_standard_and_short_links(self):
        self.assertEqual(
            tiktok_fetcher.validate_tiktok_url("https://www.tiktok.com/@chef/video/123"),
            "https://www.tiktok.com/@chef/video/123",
        )
        self.assertEqual(
            tiktok_fetcher.validate_tiktok_url("vm.tiktok.com/ZM123abc/"),
            "https://vm.tiktok.com/ZM123abc/",
        )
        self.assertEqual(
            tiktok_fetcher.validate_tiktok_url("https://vt.tiktok.com/ZS999/"),
            "https://vt.tiktok.com/ZS999/",
        )

    def test_validate_tiktok_url_rejects_non_tiktok_ssrf(self):
        for bad in (
            "",
            "http://127.0.0.1:8080/admin",
            "http://169.254.169.254/latest/meta-data/",
            "https://evil-tiktok.com/@user/video/1",
            "ftp://tiktok.com/file",
            "https://user:pass@tiktok.com/@a/video/1",
        ):
            with self.assertRaises(tiktok_fetcher.TikTokFetchError):
                tiktok_fetcher.validate_tiktok_url(bad)

    def test_parse_vtt_or_srt_deduplicates_and_strips_cues(self):
        vtt = """WEBVTT

1
00:00:00.000 --> 00:00:02.500
Preheat the oven to 400 degrees.

2
00:00:02.500 --> 00:00:04.000
Preheat the oven to 400 degrees.
<c>Add two tablespoons of olive oil.</c>
"""
        parsed = tiktok_fetcher.parse_vtt_or_srt(vtt)
        self.assertEqual(
            parsed,
            "Preheat the oven to 400 degrees. Add two tablespoons of olive oil.",
        )

    def test_extract_rehydration_item(self):
        fake_html = """
        <html><head></head><body>
        <script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
        {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {"desc": "Garlic Butter Shrimp"}}}}}
        </script>
        </body></html>
        """
        item = tiktok_fetcher._extract_rehydration_item(fake_html)
        self.assertIsNotNone(item)
        self.assertEqual(item["desc"], "Garlic Butter Shrimp")

    def test_extract_and_hash_tiktok_id(self):
        vid_id = tiktok_fetcher.extract_tiktok_id("https://www.tiktok.com/@revi/video/7412345678901234567")
        photo_id = tiktok_fetcher.extract_tiktok_id("https://www.tiktok.com/@revi/photo/7412345678901234567?is_copy=1")
        mobile_id = tiktok_fetcher.extract_tiktok_id("https://m.tiktok.com/v/7412345678901234567.html")
        self.assertEqual(vid_id, "7412345678901234567")
        self.assertEqual(photo_id, "7412345678901234567")
        self.assertEqual(mobile_id, "7412345678901234567")

        h1 = tiktok_fetcher.hash_tiktok_id("https://www.tiktok.com/@revi/video/7412345678901234567")
        h2 = tiktok_fetcher.hash_tiktok_id("7412345678901234567")
        self.assertEqual(h1, h2)
        self.assertRegex(h1, r"^[a-f0-9]{16}$")


class TestRecipeParserGeminiAndTokens(unittest.TestCase):
    def test_deterministic_parse_structured_caption(self):
        caption = (
            "Crispy Honey Garlic Tofu\n"
            "Serves 2\n"
            "Prep: 10 minutes\n"
            "Cook: 15 minutes\n\n"
            "Ingredients:\n"
            "- 1 block extra-firm tofu, cubed\n"
            "- 2 tbsp cornstarch\n"
            "- 3 tbsp soy sauce\n"
            "- 2 tbsp honey\n\n"
            "Instructions:\n"
            "1. Toss tofu cubes with cornstarch until evenly coated.\n"
            "2. Pan fry for 8 minutes until crispy.\n"
            "3. Pour in soy sauce and honey and simmer for 2 minutes.\n"
            "#tofu #veganrecipes"
        )
        parsed = recipe_parser.deterministic_parse_recipe(caption=caption, author_name="Chef Sam")
        self.assertEqual(parsed["name"], "Crispy Honey Garlic Tofu")
        self.assertEqual(parsed["recipe_yield"], "2 servings")
        self.assertEqual(parsed["prep_time"], "PT10M")
        self.assertEqual(parsed["cook_time"], "PT15M")
        self.assertEqual(parsed["total_time"], "PT25M")
        self.assertEqual(len(parsed["ingredients"]), 4)
        self.assertEqual(len(parsed["instructions"]), 3)
        self.assertEqual(parsed["instructions"][0]["name"], "Toss")

    def test_transcript_fallback_when_caption_lacks_steps(self):
        caption = "Quick Berry Smoothie\nIngredients:\n- 1 cup berries\n- 1 banana\n- 1 cup milk"
        transcript = "First add the berries and banana to your blender. Pour in the milk and blend for 45 seconds until smooth."
        parsed = recipe_parser.deterministic_parse_recipe(caption=caption, transcript=transcript)
        self.assertEqual(len(parsed["ingredients"]), 3)
        self.assertEqual(len(parsed["instructions"]), 2)
        self.assertIn("blender", parsed["instructions"][0]["text"])

    def test_inline_single_paragraph_caption_with_emojis(self):
        caption = (
            "🧄 Garlic Butter Pasta! Ingredients: 8 oz spaghetti, 3 tbsp butter, "
            "4 cloves garlic, 1/2 cup parmesan. Instructions: 1. Boil pasta for 9 minutes. "
            "2. Melt butter and sauté garlic for 2 minutes. 3. Toss together and serve."
        )
        parsed = recipe_parser.deterministic_parse_recipe(caption=caption)
        self.assertEqual(parsed["name"], "Garlic Butter Pasta")
        self.assertEqual(
            parsed["ingredients"],
            ["8 oz spaghetti", "3 tbsp butter", "4 cloves garlic", "1/2 cup parmesan"],
        )
        self.assertEqual(len(parsed["instructions"]), 3)
        self.assertIn("Boil pasta", parsed["instructions"][0]["text"])

    def test_unpunctuated_transcript_extracts_ingredients_and_steps(self):
        caption = "Save this for dinner! #potatoes #easyrecipes"
        transcript = (
            "today we're making crispy garlic potatoes so first grab two pounds of baby potatoes "
            "and cut them in half then toss with two tablespoons of olive oil and one teaspoon of salt "
            "and roast at 425 for 25 minutes until golden and crispy"
        )
        parsed = recipe_parser.deterministic_parse_recipe(caption=caption, transcript=transcript)
        self.assertGreaterEqual(len(parsed["ingredients"]), 3)
        joined_ings = " | ".join(parsed["ingredients"]).lower()
        self.assertIn("2 pounds baby potatoes", joined_ings)
        self.assertIn("2 tablespoons olive oil", joined_ings)
        self.assertIn("1 teaspoon salt", joined_ings)
        self.assertGreaterEqual(len(parsed["instructions"]), 3)
        self.assertEqual(parsed["cook_time"], "PT25M")

    def test_oembed_interleaved_pretzel_bites_recipe(self):
        caption = (
            "6 ingredient homemade pretzel bites 🥨😋 "
            "3/4 cup warm water (110 degrees F) 2 tsp active dry yeast 1 tsp sugar  "
            "Mix and let sit for 10 minutes  "
            "2 cups all purpose flour 1/2 tsp salt 1 tbsp melted butter  "
            "Knead with the dough hook for 5 minutes, then knead by hand 2-3 minutes  "
            "Note: if you don’t have a stand mixer, combine all ingredients with a wooden spoon or silicone scraper, then knead by hand for 10 minutes  "
            "Add dough to a greased bowl and cover for 1 hour (in a warm area)  "
            "Form the dough into logs and cut into about 1 inch pieces  "
            "Bring 6 cups of water to a boil, then add 1/3 cup baking soda and boil the dough for 30-40 seconds. "
            "Add the dough directly onto a baking sheet with parchment paper "
            "Brush with an egg wash and sprinkle kosher salt "
            "Bake at 425 for 16-20 minutes (can vary depending on size)  "
            "#easyrecipe #recipes #pretzel"
        )
        transcript = (
            "I'm gonna show you how to make homemade pretzel bites and beer cheese "
            "three fourth cup warm water 2 teaspoons active dry yeast and 1 teaspoon sugar "
            "mix let it sit for 10 minutes"
        )
        parsed = recipe_parser.deterministic_parse_recipe(caption=caption, transcript=transcript)
        self.assertEqual(parsed["name"], "6 ingredient homemade pretzel bites")
        self.assertEqual(
            parsed["ingredients"],
            [
                "3/4 cup warm water (110 degrees F)",
                "2 tsp active dry yeast",
                "1 tsp sugar",
                "2 cups all purpose flour",
                "1/2 tsp salt",
                "1 tbsp melted butter",
                "1/3 cup baking soda",
            ],
        )
        self.assertGreaterEqual(len(parsed["instructions"]), 8)
        self.assertEqual(parsed["instructions"][0]["text"], "Mix and let sit for 10 minutes.")
        self.assertIn("Bake at 425", parsed["instructions"][-1]["text"])

    def test_gemini_4_hydrogen_payload_and_thought_part_handling(self):
        captured = {}

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {"thought": True, "text": "Filtering out commentary..."},
                                        {
                                            "text": json.dumps(
                                                {
                                                    "name": "Homemade Pretzel Bites",
                                                    "description": "Soft golden pretzel bites.",
                                                    "prep_time": "PT15M",
                                                    "cook_time": "PT18M",
                                                    "total_time": "PT33M",
                                                    "recipe_yield": "24 bites",
                                                    "category": "Snack",
                                                    "cuisine": "German",
                                                    "ingredients": ["3/4 cup warm water", "2 cups flour"],
                                                    "instructions": [
                                                        {"name": "Bloom yeast", "text": "Mix warm water, yeast, and sugar for 10 minutes."}
                                                    ],
                                                }
                                            )
                                        },
                                    ]
                                }
                            }
                        ],
                        "usageMetadata": {"promptTokenCount": 410, "candidatesTokenCount": 120},
                    }
                ).encode("utf-8")

        def fake_urlopen(req, timeout=30):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return _FakeResp()

        with patch.dict(os.environ, {"GEMINI_API_KEY": "secret-test-key"}, clear=False):
            os.environ.pop("GEMINI_MODEL", None)
            os.environ.pop("GEMINI_THINKING_LEVEL", None)
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                res = recipe_parser.parse_recipe(caption="pretzels", transcript="commentary here")

        self.assertIn("/models/gemini-4-hydrogen:generateContent", captured["url"])
        self.assertNotIn("secret-test-key", captured["url"])
        headers_lower = {k.lower(): v for k, v in captured["headers"].items()}
        self.assertEqual(headers_lower.get("x-goog-api-key"), "secret-test-key")
        gen_cfg = captured["body"]["generationConfig"]
        self.assertEqual(gen_cfg["responseMimeType"], "application/json")
        self.assertIn("responseSchema", gen_cfg)
        self.assertEqual(gen_cfg["thinkingConfig"]["thinkingLevel"], "LOW")
        self.assertEqual(res["parser_used"], "Gemini (gemini-4-hydrogen)")
        self.assertEqual(res["name"], "Homemade Pretzel Bites")

    def test_stateless_recipe_token_roundtrip_and_json_ld(self):
        recipe = {
            "id": "abc123",
            "source_url": "https://www.tiktok.com/@mom/video/1",
            "canonical_url": "https://www.tiktok.com/@mom/video/1",
            "name": "Test Pasta",
            "description": "Simple weeknight pasta.",
            "author_name": "Mom",
            "author_url": "https://www.tiktok.com/@mom",
            "thumbnail_url": "https://example.com/pasta.jpg",
            "prep_time": "PT10M",
            "cook_time": "PT20M",
            "total_time": "PT30M",
            "recipe_yield": "4 servings",
            "ingredients": ["1 lb pasta", "2 tbsp olive oil"],
            "instructions": [
                {"name": "Boil", "text": "Boil salted water and cook pasta for 10 minutes."},
                {"name": "Serve", "text": "Toss with olive oil and serve."},
            ],
            "created_at": "2026-12-08T10:00:00Z",
        }
        token = recipe_parser.encode_recipe_token(recipe)
        decoded = recipe_parser.decode_recipe_token(token)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["name"], "Test Pasta")
        self.assertEqual(decoded["ingredients"], ["1 lb pasta", "2 tbsp olive oil"])
        self.assertIsNone(recipe_parser.decode_recipe_token("not-valid-token!!"))

        ld = recipe_parser.build_homeview_json_ld(decoded, f"https://recipes.local/recipe?d={token}")
        self.assertEqual(ld["@context"], "https://schema.org/")
        self.assertEqual(ld["@type"], "Recipe")
        self.assertEqual(ld["prepTime"], "PT10M")
        self.assertEqual(ld["recipeInstructions"][0]["@type"], "HowToStep")


class TestLoggingConfigAndDotenv(unittest.TestCase):
    def test_logging_options_from_env_json_and_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = os.path.join(tmpdir, "app.log")
            env_vars = {
                "LOG_LEVEL": "DEBUG",
                "LOG_FORMAT": "json",
                "LOG_FILE": log_path,
                "LOG_HTTP_REQUESTS": "false",
                "LOG_TIKTOK_FETCH": "true",
                "LOG_LLM": "false",
            }
            with patch.dict(os.environ, env_vars, clear=False):
                settings = logger_config.configure_logging()
                self.assertEqual(settings["level"], "DEBUG")
                self.assertEqual(settings["format"], "json")
                self.assertFalse(settings["http_requests"])
                self.assertFalse(settings["llm"])

                logging.getLogger("tiktok").info("tiktok fetch trace")
                logging.getLogger("llm").info("suppressed llm info")

                # Flush handlers before reading file
                for h in logging.getLogger().handlers:
                    h.flush()

                with open(log_path, "r", encoding="utf-8") as fh:
                    lines = [ln.strip() for ln in fh.readlines() if ln.strip()]

                # Reset handlers before temp dir cleanup
                for h in list(logging.getLogger().handlers):
                    logging.getLogger().removeHandler(h)
                    h.close()

            self.assertEqual(len(lines), 1)
            parsed_line = json.loads(lines[0])
            self.assertEqual(parsed_line["logger"], "tiktok")
            self.assertEqual(parsed_line["message"], "tiktok fetch trace")

    def test_dotenv_loads_key_value_pairs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_file = os.path.join(tmpdir, ".env")
            with open(env_file, "w", encoding="utf-8") as fh:
                fh.write('TEST_RECIPE_ENV_KEY="abc123"\n')
            os.environ.pop("TEST_RECIPE_ENV_KEY", None)
            app.load_dotenv(env_file)
            self.assertEqual(os.environ.get("TEST_RECIPE_ENV_KEY"), "abc123")
            os.environ.pop("TEST_RECIPE_ENV_KEY", None)


class _InMemoryHandler(app.RecipeRequestHandler):
    """Test harness running RecipeRequestHandler against BytesIO streams without TCP sockets."""

    def __init__(self, method: str, path: str, recipes_dir: str, body=None):
        self.recipes_dir = recipes_dir
        self.command = method
        self.path = path
        self.request_version = "HTTP/1.1"
        self.server = SimpleNamespace(server_port=8000)
        self.client_address = ("127.0.0.1", 0)
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        self.rfile = io.BytesIO(raw_body)
        self.wfile = io.BytesIO()
        self.headers = {"Host": "recipes.local"}
        if body is not None:
            self.headers["Content-Type"] = "application/json"
            self.headers["Content-Length"] = str(len(raw_body))
        self.status_code = 200
        self.response_headers = {}

    def send_response(self, code, message=None):
        self.status_code = int(code)

    def send_header(self, keyword, value):
        self.response_headers[keyword] = value

    def end_headers(self):
        pass


class TestStaticJsonAndHttpRoutes(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.recipes_dir = self.tmpdir.name

    def tearDown(self):
        self.tmpdir.cleanup()

    def _request(self, method: str, path: str, body=None):
        handler = _InMemoryHandler(method, path, self.recipes_dir, body=body)
        getattr(handler, f"do_{method}")()
        return handler.status_code, handler.wfile.getvalue().decode("utf-8"), handler.response_headers

    def test_sample_fetch_writes_static_hashed_json_and_serves_homeview_ssr(self):
        status, health_str, _ = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        health = json.loads(health_str)
        self.assertEqual(health["storage"], "static-json-client-list")

        status, html_home, _ = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("localStorage", html_home)

        status, body_str, _ = self._request("POST", "/api/fetch", {"sample": True})
        self.assertEqual(status, 200)
        payload = json.loads(body_str)
        expected_hash = tiktok_fetcher.hash_tiktok_id("7400000000000000001")
        self.assertEqual(payload["tiktok_hash"], expected_hash)
        self.assertEqual(payload["json_url"], f"/{expected_hash}.json")
        self.assertEqual(payload["recipe_url"], f"/{expected_hash}/")

        # Verify static JSON file exists on disk and is served directly at /<hash>.json
        static_file = os.path.join(self.recipes_dir, f"{expected_hash}.json")
        self.assertTrue(os.path.isfile(static_file))

        status, raw_static_json, headers = self._request("GET", payload["json_url"])
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/json; charset=utf-8")
        static_doc = json.loads(raw_static_json)
        self.assertEqual(static_doc["json_ld"]["@type"], "Recipe")
        self.assertEqual(static_doc["recipe"]["name"], "Creamy Garlic Tuscan Salmon (25-Minute Dinner!)")

        # Verify path traversal is rejected
        status, _, _ = self._request("GET", "/../../etc/passwd.json")
        self.assertEqual(status, 404)

        # Verify /<hash>/ renders HTML with Schema.org JSON-LD in <head>
        status, html_recipe, _ = self._request("GET", payload["recipe_url"])
        self.assertEqual(status, 200)
        self.assertIn(payload["json_url"], html_recipe)
        ld_match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            html_recipe,
            re.DOTALL,
        )
        self.assertIsNotNone(ld_match)
        embedded_ld = json.loads(ld_match.group(1))
        self.assertEqual(embedded_ld["@type"], "Recipe")
        self.assertEqual(embedded_ld["name"], "Creamy Garlic Tuscan Salmon (25-Minute Dinner!)")

        # Edit updates static <hash>.json and escapes XSS
        status, edited_str, _ = self._request(
            "POST",
            "/api/parse",
            {
                "mode": "encode",
                "id": expected_hash,
                "tiktok_hash": expected_hash,
                "name": "Mom's Salmon </script><script>alert(1)</script>",
                "prep_time": "12 min",
                "cook_time": "18 min",
                "ingredients": ["2 salmon fillets", "1 tbsp butter"],
                "instructions": ["Sear for 5 minutes."],
            },
        )
        self.assertEqual(status, 200)
        edited = json.loads(edited_str)
        self.assertEqual(edited["recipe"]["total_time"], "PT30M")

        status, html_after_edit, _ = self._request("GET", edited["recipe_url"])
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert(1)</script>", html_after_edit)

    def test_fetch_with_mocked_tiktok_link_and_invalid_url_rejection(self):
        status, err_str, _ = self._request("POST", "/api/fetch", {"url": "http://localhost:9999/bad"})
        self.assertEqual(status, 400)
        self.assertIn("valid TikTok link", json.loads(err_str)["error"])

        mock_video = {
            "tiktok_id": "7498765432100000987",
            "tiktok_hash": tiktok_fetcher.hash_tiktok_id("7498765432100000987"),
            "source_url": "https://vm.tiktok.com/ZMtest/",
            "canonical_url": "https://www.tiktok.com/@chef/video/7498765432100000987",
            "author_name": "Chef Joy",
            "author_url": "https://www.tiktok.com/@chef",
            "thumbnail_url": "https://example.com/thumb.jpg",
            "caption": "Lemon Pasta\nIngredients:\n- 8 oz spaghetti\n- 1 lemon\nSteps:\n1. Boil pasta for 9 minutes.",
            "transcript": "",
            "sources_used": ["TikTok oEmbed API"],
            "warnings": [],
        }
        with patch("tiktok_fetcher.fetch_tiktok_video", return_value=mock_video):
            status, res_str, _ = self._request(
                "POST", "/api/fetch", {"url": "https://vm.tiktok.com/ZMtest/"}
            )
            self.assertEqual(status, 200)
            data = json.loads(res_str)
            self.assertEqual(data["tiktok_hash"], mock_video["tiktok_hash"])
            self.assertEqual(data["json_url"], f"/{mock_video['tiktok_hash']}.json")
            self.assertEqual(data["recipe_url"], f"/{mock_video['tiktok_hash']}/")
            self.assertEqual(data["recipe"]["name"], "Lemon Pasta")
            self.assertEqual(data["json_ld"]["author"]["name"], "Chef Joy")

            # Re-parse mode updates the same hashed static JSON file
            status, reparse_str, _ = self._request(
                "POST",
                "/api/parse",
                {
                    "mode": "reparse",
                    "id": data["tiktok_hash"],
                    "tiktok_hash": data["tiktok_hash"],
                    "tiktok_id": mock_video["tiktok_id"],
                    "raw_caption": mock_video["caption"],
                    "extra_notes": "Ingredients:\n- 1 tbsp butter",
                },
            )
            self.assertEqual(status, 200)
            reparsed = json.loads(reparse_str)["recipe"]
            self.assertIn("1 tbsp butter", reparsed["ingredients"])


if __name__ == "__main__":
    unittest.main()
