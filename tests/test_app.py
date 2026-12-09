"""Unit and integration tests for the TikTok-to-Apple-HomeView Recipe app."""

import io
import json
import os
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app
import recipe_parser
import storage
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


class TestRecipeParserAndJsonLd(unittest.TestCase):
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

    def test_build_homeview_json_ld_compliance(self):
        recipe = {
            "id": "abc123",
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
        ld = recipe_parser.build_homeview_json_ld(recipe, "https://recipes.local/recipe/abc123")
        self.assertEqual(ld["@context"], "https://schema.org/")
        self.assertEqual(ld["@type"], "Recipe")
        self.assertEqual(ld["prepTime"], "PT10M")
        self.assertEqual(ld["cookTime"], "PT20M")
        self.assertEqual(ld["recipeIngredient"], ["1 lb pasta", "2 tbsp olive oil"])
        self.assertEqual(ld["recipeInstructions"][0]["@type"], "HowToStep")
        self.assertEqual(ld["recipeInstructions"][0]["url"], "https://recipes.local/recipe/abc123#step-1")


class _InMemoryHandler(app.RecipeRequestHandler):
    """Test harness running RecipeRequestHandler against BytesIO streams without TCP sockets."""

    def __init__(self, method: str, path: str, db_path: str, body=None):
        self.db_path = db_path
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


class TestStorageAndHttpServer(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_recipes.db")
        os.environ["QUIET_LOGS"] = "1"
        storage.init_db(self.db_path)

    def tearDown(self):
        self.tmpdir.cleanup()

    def _request(self, method: str, path: str, body=None):
        handler = _InMemoryHandler(method, path, self.db_path, body=body)
        getattr(handler, f"do_{method}")()
        return handler.status_code, handler.wfile.getvalue().decode("utf-8")

    def test_end_to_end_sample_recipe_homeview_ssr_and_crud(self):
        # 1. Home page renders cleanly
        status, html_home = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Apple HomeView", html_home)

        # 2. Fetch sample recipe
        status, body_str = self._request("POST", "/api/fetch", {"sample": True})
        self.assertEqual(status, 201)
        payload = json.loads(body_str)
        recipe_id = payload["id"]
        self.assertEqual(payload["json_ld"]["@type"], "Recipe")

        # 3. Server-rendered recipe page contains valid schema.org JSON-LD in HTML
        status, html_recipe = self._request("GET", f"/recipe/{recipe_id}")
        self.assertEqual(status, 200)
        ld_match = re.search(
            r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
            html_recipe,
            re.DOTALL,
        )
        self.assertIsNotNone(ld_match)
        embedded_ld = json.loads(ld_match.group(1))
        self.assertEqual(embedded_ld["@type"], "Recipe")
        self.assertEqual(embedded_ld["name"], "Creamy Garlic Tuscan Salmon (25-Minute Dinner!)")
        self.assertGreaterEqual(len(embedded_ld["recipeInstructions"]), 5)

        # 4. Update recipe including XSS script-break attempt
        status, updated_str = self._request(
            "PUT",
            f"/api/recipes/{recipe_id}",
            {
                "name": "Mom's Salmon </script><script>alert(1)</script>",
                "prep_time": "12 min",
                "cook_time": "18 min",
                "ingredients": ["2 salmon fillets", "1 tbsp butter"],
                "instructions": ["Sear for 5 minutes."],
            },
        )
        self.assertEqual(status, 200)
        updated = json.loads(updated_str)["recipe"]
        self.assertEqual(updated["prep_time"], "PT12M")
        self.assertEqual(updated["cook_time"], "PT18M")
        self.assertEqual(updated["total_time"], "PT30M")

        status, html_after_edit = self._request("GET", f"/recipe/{recipe_id}")
        self.assertEqual(status, 200)
        self.assertNotIn("<script>alert(1)</script>", html_after_edit)

        # 5. Delete recipe
        status, del_str = self._request("DELETE", f"/api/recipes/{recipe_id}")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(del_str)["deleted"])

        status, _ = self._request("GET", f"/recipe/{recipe_id}")
        self.assertEqual(status, 404)

    def test_fetch_with_mocked_tiktok_link_and_invalid_url_rejection(self):
        status, err_str = self._request("POST", "/api/fetch", {"url": "http://localhost:9999/bad"})
        self.assertEqual(status, 400)
        self.assertIn("valid TikTok link", json.loads(err_str)["error"])

        mock_video = {
            "source_url": "https://vm.tiktok.com/ZMtest/",
            "canonical_url": "https://www.tiktok.com/@chef/video/987",
            "author_name": "Chef Joy",
            "author_url": "https://www.tiktok.com/@chef",
            "thumbnail_url": "https://example.com/thumb.jpg",
            "caption": "Lemon Pasta\nIngredients:\n- 8 oz spaghetti\n- 1 lemon\nSteps:\n1. Boil pasta for 9 minutes.",
            "transcript": "",
            "sources_used": ["TikTok oEmbed API"],
            "warnings": [],
        }
        with patch("tiktok_fetcher.fetch_tiktok_video", return_value=mock_video):
            status, res_str = self._request(
                "POST", "/api/fetch", {"url": "https://vm.tiktok.com/ZMtest/"}
            )
            self.assertEqual(status, 201)
            data = json.loads(res_str)
            self.assertEqual(data["recipe"]["name"], "Lemon Pasta")
            self.assertEqual(data["json_ld"]["author"]["name"], "Chef Joy")

        # Re-organize endpoint re-runs parser on stored raw caption/transcript
        recipe_id = data["id"]
        status, reparse_str = self._request(
            "POST",
            f"/api/recipes/{recipe_id}/reparse",
            {"extra_notes": "Ingredients:\n- 1 tbsp butter"},
        )
        self.assertEqual(status, 200)
        reparsed = json.loads(reparse_str)["recipe"]
        self.assertIn("1 tbsp butter", reparsed["ingredients"])


if __name__ == "__main__":
    unittest.main()
