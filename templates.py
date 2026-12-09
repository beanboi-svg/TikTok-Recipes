"""Server-rendered HTML templates for client-side saved recipes and Apple HomeView JSON-LD."""

import html
import json
from typing import Any, Dict

from recipe_parser import parse_iso_duration_to_human


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _safe_http_url(url: str) -> str:
    cleaned = (url or "").strip()
    if cleaned.startswith(("https://", "http://")):
        return cleaned
    return ""


def _safe_json_for_script(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2).replace("<", "\\u003c")


FONT_HEAD_LINKS = """
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
"""


SHARED_CSS = """
:root {
  --bg: #f5f5f7;
  --surface: #ffffff;
  --surface-subtle: #fbfbfd;
  --text: #1d1d1f;
  --muted: #6e6e73;
  --accent: #0071e3;
  --accent-hover: #0077ed;
  --green: #1d7a3a;
  --green-bg: #eef7f0;
  --border: rgba(0, 0, 0, 0.08);
  --border-strong: rgba(0, 0, 0, 0.14);
  --shadow: 0 2px 16px rgba(0, 0, 0, 0.04);
  --radius: 18px;
}

* {
  box-sizing: border-box;
  font-kerning: none;
  letter-spacing: 0;
}

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
  font-kerning: none;
  letter-spacing: 0;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}

button, input, textarea {
  font-family: inherit;
  font-kerning: none;
  letter-spacing: 0;
}

a {
  color: var(--accent);
  text-decoration: none;
}
a:hover {
  text-decoration: underline;
}

.container {
  max-width: 920px;
  margin: 0 auto;
  padding: 28px 20px 80px;
}

.topbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 32px;
}

.brand {
  font-weight: 600;
  font-size: 1.05rem;
  color: var(--text);
}

.topbar-meta {
  font-size: 0.875rem;
  color: var(--muted);
  font-weight: 500;
}

.pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 0.85rem;
  font-weight: 500;
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text);
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.pill:hover {
  background: var(--surface-subtle);
  border-color: var(--border-strong);
  text-decoration: none;
}

.pill-green {
  background: var(--green-bg);
  color: var(--green);
  border-color: rgba(29, 122, 58, 0.18);
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 999px;
  padding: 11px 20px;
  font-size: 0.92rem;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s ease, opacity 0.15s ease;
}

.btn:hover {
  text-decoration: none;
}

.btn:disabled {
  opacity: 0.55;
  cursor: wait;
}

.btn-primary {
  background: var(--accent);
  color: #ffffff;
}
.btn-primary:hover {
  background: var(--accent-hover);
}

.btn-secondary {
  background: #e8e8ed;
  color: var(--text);
}
.btn-secondary:hover {
  background: #dcdce2;
}

.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 28px;
}

.hero {
  text-align: center;
  padding: 48px 28px 40px;
  margin-bottom: 32px;
}

.hero h1 {
  margin: 0 0 12px;
  font-size: clamp(1.85rem, 3.8vw, 2.5rem);
  font-weight: 600;
  line-height: 1.15;
  color: var(--text);
}

.hero p {
  margin: 0 auto 28px;
  max-width: 520px;
  color: var(--muted);
  font-size: 1.02rem;
  font-weight: 400;
}

.url-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-width: 660px;
  margin: 0 auto;
}

.input-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  background: var(--bg);
  border: 1px solid var(--border-strong);
  border-radius: 999px;
  padding: 6px 6px 6px 20px;
}

.input-row:focus-within {
  border-color: var(--accent);
  background: var(--surface);
  box-shadow: 0 0 0 3px rgba(0, 113, 227, 0.14);
}

.url-input {
  flex: 1 1 260px;
  border: none;
  background: transparent;
  font-size: 0.96rem;
  color: var(--text);
  outline: none;
  padding: 8px 4px;
}

.url-input::placeholder {
  color: #86868b;
}

textarea.notes-input {
  width: 100%;
  min-height: 108px;
  padding: 14px 16px;
  border-radius: 14px;
  border: 1px solid var(--border-strong);
  background: var(--surface-subtle);
  font-size: 0.94rem;
  color: var(--text);
  resize: vertical;
  outline: none;
}

textarea.notes-input:focus {
  border-color: var(--accent);
  background: var(--surface);
}

.secondary-actions {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  font-size: 0.9rem;
  color: var(--muted);
}

.link-btn {
  background: none;
  border: none;
  color: var(--accent);
  font-size: 0.9rem;
  font-weight: 500;
  cursor: pointer;
  padding: 4px 2px;
}
.link-btn:hover {
  text-decoration: underline;
}

.status-banner {
  margin-top: 8px;
  padding: 12px 16px;
  border-radius: 12px;
  font-size: 0.92rem;
  font-weight: 500;
  display: none;
}

.status-banner.error {
  display: block;
  background: #fff2f2;
  color: #b42318;
  border: 1px solid #f7d4d2;
}

.status-banner.info {
  display: block;
  background: #f2f7fd;
  color: #1858a8;
  border: 1px solid #d5e5fa;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.section-heading {
  font-size: 1.2rem;
  font-weight: 600;
  margin: 0;
}

.recipe-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 18px;
}

.recipe-tile {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: hidden;
  display: flex;
  flex-direction: column;
  box-shadow: var(--shadow);
  transition: transform 0.16s ease, box-shadow 0.16s ease;
}

.recipe-tile:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.07);
}

.recipe-thumb {
  width: 100%;
  height: 164px;
  object-fit: cover;
  background: var(--bg);
  border-bottom: 1px solid var(--border);
  display: grid;
  place-items: center;
  color: var(--muted);
  font-size: 0.85rem;
  font-weight: 500;
}

.recipe-tile-body {
  padding: 18px;
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.recipe-tile-title {
  font-size: 1.02rem;
  font-weight: 600;
  color: var(--text);
  margin: 0;
  line-height: 1.35;
}

.recipe-meta-row {
  font-size: 0.85rem;
  color: var(--muted);
}

.recipe-tile-actions {
  margin-top: auto;
  padding-top: 10px;
  display: flex;
  gap: 8px;
}

.muted {
  color: var(--muted);
}

@media (max-width: 640px) {
  .card { padding: 20px; }
  .hero { padding: 32px 18px; }
  .input-row {
    border-radius: 18px;
    padding: 8px;
  }
  .input-row .btn {
    width: 100%;
  }
}
"""


CLIENT_STORE_JS = """
    const STORE_KEY = 'homeview_recipes_v1';

    function loadSavedRecipes() {
      try {
        const raw = localStorage.getItem(STORE_KEY);
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed : [];
      } catch (e) {
        return [];
      }
    }

    function persistSavedRecipes(list) {
      try {
        localStorage.setItem(STORE_KEY, JSON.stringify(list));
      } catch (e) {}
    }

    function upsertSavedRecipe(recipe, meta) {
      const list = loadSavedRecipes();
      const info = meta || {};
      const fallbackUrl = recipe && recipe.tiktok_hash ? '/' + recipe.tiktok_hash + '/' : '';
      const entry = Object.assign({}, recipe, {
        recipe_url: info.recipe_url || fallbackUrl || recipe.recipe_url || '',
        json_url: info.json_url || (recipe && recipe.tiktok_hash ? '/' + recipe.tiktok_hash + '.json' : '') || recipe.json_url || '',
        share_token: info.share_token || recipe.share_token || '',
        updated_at: new Date().toISOString(),
      });
      const idx = list.findIndex(item => item && item.id === entry.id);
      if (idx >= 0) {
        list[idx] = entry;
      } else {
        list.unshift(entry);
      }
      persistSavedRecipes(list);
      return entry;
    }

    function removeSavedRecipe(id) {
      const list = loadSavedRecipes().filter(item => item && item.id !== id);
      persistSavedRecipes(list);
    }

    function formatIsoToHumanClient(iso) {
      if (!iso) return '';
      const m = /^PT(?:(\\d+)H)?(?:(\\d+)M)?(?:(\\d+)S)?$/i.exec(iso.trim());
      if (!m) return iso;
      const h = parseInt(m[1] || '0', 10);
      const mins = parseInt(m[2] || '0', 10);
      const secs = parseInt(m[3] || '0', 10);
      const parts = [];
      if (h) parts.push(h + ' hr');
      if (mins) parts.push(mins + ' min');
      if (secs && !h && !mins) parts.push(secs + ' sec');
      return parts.join(' ');
    }
"""


def render_home_page(capabilities: Dict[str, Any]) -> str:
    """Render the TikTok link paste page with client-side localStorage recipe library."""
    provider = capabilities.get("llm_provider") or ""
    model = capabilities.get("llm_model") or ""
    if capabilities.get("llm"):
        parser_label = f"AI Parser ({provider}: {model})" if model else f"AI Parser ({provider})"
    else:
        parser_label = "Smart Parser (No API Key)"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Recipes for Apple HomeView</title>
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-title" content="HomeView Recipes">
  {FONT_HEAD_LINKS}
  <style>{SHARED_CSS}</style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <div class="brand">Recipes for HomeView</div>
      <div class="topbar-meta">{_esc(parser_label)}</div>
    </header>

    <section class="card hero">
      <h1>TikTok recipes, formatted for HomeView.</h1>
      <p>
        Paste a TikTok video link to strip commentary, organize ingredients and steps, and
        render Schema.org markup for Apple HomeView. Saved recipes stay in this browser.
      </p>

      <form id="fetchForm" class="url-form">
        <div class="input-row">
          <input
            id="tiktokUrl"
            class="url-input"
            type="url"
            inputmode="url"
            placeholder="https://www.tiktok.com/@chef/video/..."
            required
          >
          <button type="button" id="pasteBtn" class="btn btn-secondary" style="padding:10px 16px;font-size:0.9rem;">
            Paste
          </button>
          <button type="submit" id="fetchBtn" class="btn btn-primary" style="padding:10px 20px;font-size:0.9rem;">
            Get Recipe
          </button>
        </div>

        <div class="secondary-actions">
          <button type="button" id="toggleNotesBtn" class="link-btn">Add notes manually</button>
          <span>&middot;</span>
          <button type="button" id="sampleBtn" class="link-btn">Try sample recipe</button>
        </div>

        <div id="notesWrap" style="display:none;text-align:left;">
          <textarea
            id="extraNotes"
            class="notes-input"
            placeholder="Optional: paste ingredients or instructions from video comments or on-screen text."
          ></textarea>
        </div>

        <div id="statusBanner" class="status-banner" role="status" aria-live="polite"></div>
      </form>
    </section>

    <section>
      <div class="section-header">
        <h2 id="savedHeading" class="section-heading">Saved Recipes (0)</h2>
        <button type="button" id="clearAllBtn" class="link-btn" style="display:none;">Clear All</button>
      </div>
      <div id="savedRecipesContainer"></div>
    </section>
  </div>

  <script>
    {CLIENT_STORE_JS}

    const form = document.getElementById('fetchForm');
    const urlInput = document.getElementById('tiktokUrl');
    const extraNotes = document.getElementById('extraNotes');
    const notesWrap = document.getElementById('notesWrap');
    const toggleNotesBtn = document.getElementById('toggleNotesBtn');
    const fetchBtn = document.getElementById('fetchBtn');
    const pasteBtn = document.getElementById('pasteBtn');
    const sampleBtn = document.getElementById('sampleBtn');
    const banner = document.getElementById('statusBanner');
    const savedHeading = document.getElementById('savedHeading');
    const savedContainer = document.getElementById('savedRecipesContainer');
    const clearAllBtn = document.getElementById('clearAllBtn');

    function renderSavedLibrary() {{
      const recipes = loadSavedRecipes();
      savedHeading.textContent = 'Saved Recipes (' + recipes.length + ')';
      clearAllBtn.style.display = recipes.length ? 'inline-block' : 'none';
      savedContainer.innerHTML = '';

      if (!recipes.length) {{
        const empty = document.createElement('div');
        empty.className = 'card';
        empty.style.textAlign = 'center';
        empty.style.color = 'var(--muted)';
        empty.style.padding = '36px';
        empty.textContent = 'No saved recipes yet in this browser. Paste a TikTok link above to get started.';
        savedContainer.appendChild(empty);
        return;
      }}

      const grid = document.createElement('div');
      grid.className = 'recipe-grid';

      recipes.forEach(r => {{
        const targetUrl = (r.tiktok_hash ? '/' + r.tiktok_hash + '/' : '') || r.recipe_url || ('/recipe?d=' + encodeURIComponent(r.share_token || ''));
        const tile = document.createElement('article');
        tile.className = 'recipe-tile';

        const thumbLink = document.createElement('a');
        thumbLink.href = targetUrl;
        if (r.thumbnail_url && /^https?:\\/\\//i.test(r.thumbnail_url)) {{
          const img = document.createElement('img');
          img.className = 'recipe-thumb';
          img.src = r.thumbnail_url;
          img.alt = r.name || 'Recipe';
          img.loading = 'lazy';
          thumbLink.appendChild(img);
        }} else {{
          const ph = document.createElement('div');
          ph.className = 'recipe-thumb';
          ph.textContent = 'Recipe';
          thumbLink.appendChild(ph);
        }}
        tile.appendChild(thumbLink);

        const body = document.createElement('div');
        body.className = 'recipe-tile-body';

        const titleLink = document.createElement('a');
        titleLink.href = targetUrl;
        const h3 = document.createElement('h3');
        h3.className = 'recipe-tile-title';
        h3.textContent = r.name || 'Untitled Recipe';
        titleLink.appendChild(h3);
        body.appendChild(titleLink);

        const metaBits = [];
        const timeStr = formatIsoToHumanClient(r.total_time || r.cook_time || '');
        if (timeStr) metaBits.push(timeStr);
        if (r.recipe_yield) metaBits.push(r.recipe_yield);
        if (r.author_name) metaBits.push(r.author_name);

        if (metaBits.length) {{
          const metaRow = document.createElement('div');
          metaRow.className = 'recipe-meta-row';
          metaRow.textContent = metaBits.join(' \u00b7 ');
          body.appendChild(metaRow);
        }}

        const actions = document.createElement('div');
        actions.className = 'recipe-tile-actions';

        const openLink = document.createElement('a');
        openLink.className = 'btn btn-primary';
        openLink.style.flex = '1';
        openLink.style.padding = '9px 14px';
        openLink.style.fontSize = '0.88rem';
        openLink.href = targetUrl;
        openLink.textContent = 'Open Recipe';
        actions.appendChild(openLink);

        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'btn btn-secondary';
        delBtn.style.padding = '9px 14px';
        delBtn.style.fontSize = '0.88rem';
        delBtn.textContent = 'Remove';
        delBtn.onclick = () => {{
          removeSavedRecipe(r.id);
          renderSavedLibrary();
        }};
        actions.appendChild(delBtn);

        body.appendChild(actions);
        tile.appendChild(body);
        grid.appendChild(tile);
      }});

      savedContainer.appendChild(grid);
    }}

    clearAllBtn.addEventListener('click', () => {{
      if (!confirm('Remove all saved recipes from this browser?')) return;
      persistSavedRecipes([]);
      renderSavedLibrary();
    }});

    toggleNotesBtn.addEventListener('click', () => {{
      const open = notesWrap.style.display === 'none';
      notesWrap.style.display = open ? 'block' : 'none';
      toggleNotesBtn.textContent = open ? 'Hide manual notes' : 'Add notes manually';
    }});

    function showStatus(message, type) {{
      banner.textContent = message;
      banner.className = 'status-banner ' + type;
    }}

    pasteBtn.addEventListener('click', async () => {{
      try {{
        const text = await navigator.clipboard.readText();
        if (text) {{
          urlInput.value = text.trim();
          urlInput.focus();
        }} else {{
          showStatus('Clipboard is empty. Copy a TikTok link first.', 'info');
        }}
      }} catch (err) {{
        urlInput.focus();
        showStatus('Tap the input field and choose Paste.', 'info');
      }}
    }});

    async function submitFetch(payload) {{
      fetchBtn.disabled = true;
      fetchBtn.textContent = 'Fetching...';
      showStatus('Fetching TikTok video and formatting recipe...', 'info');
      try {{
        const res = await fetch('/api/fetch', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify(payload),
        }});
        const data = await res.json();
        if (!res.ok) {{
          showStatus(data.error || 'Could not fetch this TikTok video.', 'error');
          return;
        }}
        const saved = upsertSavedRecipe(data.recipe, {{
          recipe_url: data.recipe_url,
          json_url: data.json_url,
          share_token: data.share_token || '',
        }});
        window.location.href = saved.recipe_url;
      }} catch (err) {{
        showStatus('Network error while fetching recipe. Please try again.', 'error');
      }} finally {{
        fetchBtn.disabled = false;
        fetchBtn.textContent = 'Get Recipe';
      }}
    }}

    form.addEventListener('submit', (e) => {{
      e.preventDefault();
      submitFetch({{
        url: urlInput.value.trim(),
        extra_notes: extraNotes.value.trim(),
      }});
    }});

    sampleBtn.addEventListener('click', () => {{
      submitFetch({{ sample: true }});
    }});

    renderSavedLibrary();
  </script>
</body>
</html>
"""


def render_recipe_page(
    recipe: Dict[str, Any],
    json_ld: Dict[str, Any],
    json_url: str = "",
    recipe_url: str = "",
    share_token: str = "",
) -> str:
    """Render a recipe page with server-rendered HomeView Schema.org JSON-LD."""
    json_ld_script = _safe_json_for_script(json_ld)
    recipe_json_for_js = _safe_json_for_script(recipe)
    token_json_for_js = _safe_json_for_script(share_token)
    json_url_for_js = _safe_json_for_script(json_url)
    recipe_url_for_js = _safe_json_for_script(recipe_url)

    thumb = _safe_http_url(recipe.get("thumbnail_url", ""))
    author_url = _safe_http_url(recipe.get("author_url", ""))
    source_url = _safe_http_url(recipe.get("canonical_url") or recipe.get("source_url", ""))

    prep_h = parse_iso_duration_to_human(recipe.get("prep_time", ""))
    cook_h = parse_iso_duration_to_human(recipe.get("cook_time", ""))
    total_h = parse_iso_duration_to_human(recipe.get("total_time", ""))

    meta_items = []
    if prep_h:
        meta_items.append(f"Prep {_esc(prep_h)}")
    if cook_h:
        meta_items.append(f"Cook {_esc(cook_h)}")
    if total_h:
        meta_items.append(f"Total {_esc(total_h)}")
    if recipe.get("recipe_yield"):
        meta_items.append(_esc(recipe["recipe_yield"]))
    if recipe.get("category"):
        meta_items.append(_esc(recipe["category"]))

    if recipe.get("author_name"):
        if author_url:
            meta_items.append(
                f'By <a href="{_esc(author_url)}" target="_blank" rel="noopener">{_esc(recipe["author_name"])}</a>'
            )
        else:
            meta_items.append(f'By {_esc(recipe["author_name"])}')

    if source_url:
        meta_items.append(
            f'<a href="{_esc(source_url)}" target="_blank" rel="noopener">Original TikTok</a>'
        )

    meta_line = " &middot; ".join(meta_items)

    ingredients_items = []
    for idx, ing in enumerate(recipe.get("ingredients", [])):
        ingredients_items.append(
            f"""
            <li class="ing-item">
              <label class="ing-label">
                <input type="checkbox" class="ing-check" data-idx="{idx}">
                <span>{_esc(ing)}</span>
              </label>
            </li>
            """
        )

    steps_items = []
    for idx, step in enumerate(recipe.get("instructions", []), start=1):
        step_name = step.get("name") or f"Step {idx}"
        step_text = step.get("text") or ""
        steps_items.append(
            f"""
            <li id="step-{idx}" class="step-row">
              <div class="step-badge">Step {idx} &middot; {_esc(step_name)}</div>
              <p class="step-row-text">{_esc(step_text)}</p>
            </li>
            """
        )

    header_media = (
        f'<img src="{_esc(thumb)}" alt="{_esc(recipe["name"])}" class="recipe-hero-img">'
        if thumb
        else ""
    )
    header_class = "recipe-header has-thumb" if thumb else "recipe-header"

    extra_css = """
    .recipe-header {
      display: grid;
      grid-template-columns: 1fr;
      gap: 22px;
      align-items: center;
    }
    .recipe-header.has-thumb {
      grid-template-columns: 148px 1fr;
    }
    .recipe-hero-img {
      width: 148px;
      height: 148px;
      object-fit: cover;
      border-radius: 14px;
      border: 1px solid var(--border);
    }
    .recipe-title {
      margin: 0 0 8px;
      font-size: clamp(1.5rem, 3vw, 2.05rem);
      font-weight: 600;
      line-height: 1.18;
    }
    .recipe-meta-line {
      font-size: 0.9rem;
      color: var(--muted);
      margin-top: 10px;
    }
    .two-col {
      display: grid;
      grid-template-columns: 1fr 1.45fr;
      gap: 20px;
    }
    .col-heading {
      margin: 0 0 14px;
      font-size: 1.1rem;
      font-weight: 600;
    }
    .ing-list, .step-list {
      list-style: none;
      padding: 0;
      margin: 0;
    }
    .ing-item {
      border-bottom: 1px solid var(--border);
      padding: 10px 0;
    }
    .ing-item:last-child {
      border-bottom: none;
    }
    .ing-label {
      display: flex;
      align-items: flex-start;
      gap: 12px;
      cursor: pointer;
      font-size: 0.96rem;
    }
    .ing-check {
      width: 18px;
      height: 18px;
      margin-top: 3px;
      accent-color: var(--accent);
      flex-shrink: 0;
    }
    .ing-label input:checked + span {
      text-decoration: line-through;
      color: var(--muted);
    }
    .step-row {
      padding: 16px 0;
      border-bottom: 1px solid var(--border);
    }
    .step-row:first-child {
      padding-top: 2px;
    }
    .step-row:last-child {
      border-bottom: none;
      padding-bottom: 2px;
    }
    .step-badge {
      font-weight: 600;
      color: var(--muted);
      font-size: 0.84rem;
      margin-bottom: 4px;
    }
    .step-row-text {
      margin: 0;
      font-size: 0.98rem;
      line-height: 1.6;
    }

    dialog.modal {
      border: 1px solid var(--border);
      border-radius: 20px;
      padding: 26px;
      max-width: 660px;
      width: 94%;
      background: var(--surface);
      color: var(--text);
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.18);
    }
    dialog.modal::backdrop {
      background: rgba(0, 0, 0, 0.35);
      backdrop-filter: blur(4px);
    }
    .form-field {
      margin-bottom: 14px;
    }
    .form-field label {
      display: block;
      font-size: 0.88rem;
      font-weight: 600;
      margin-bottom: 6px;
    }
    .form-field input, .form-field textarea {
      width: 100%;
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid var(--border-strong);
      background: var(--surface-subtle);
      color: var(--text);
      font-size: 0.94rem;
    }

    @media (max-width: 720px) {
      .recipe-header.has-thumb {
        grid-template-columns: 1fr;
      }
      .two-col {
        grid-template-columns: 1fr;
      }
    }
    """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{_esc(recipe['name'])} - HomeView Recipe</title>
  <meta name="description" content="{_esc(recipe.get('description', ''))}">
  <meta property="og:type" content="article">
  <meta property="og:title" content="{_esc(recipe['name'])}">
  <meta property="og:description" content="{_esc(recipe.get('description', ''))}">
  {f'<meta property="og:image" content="{_esc(thumb)}">' if thumb else ''}
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-title" content="{_esc(recipe['name'][:24])}">
  {FONT_HEAD_LINKS}
  <script type="application/ld+json">
{json_ld_script}
  </script>
  <style>{SHARED_CSS}{extra_css}</style>
</head>
<body>
  <div class="container">
    <header class="topbar">
      <a class="pill" href="/">All Recipes</a>
      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
        <button type="button" id="schemaBtn" class="pill pill-green">HomeView Schema Ready</button>
        {f'<a class="pill" href="{_esc(json_url)}" target="_blank" rel="noopener">Static JSON</a>' if json_url else ''}
        <button type="button" id="saveLocalBtn" class="pill" style="display:none;">Save to Browser</button>
        <button type="button" id="copyLinkBtn" class="pill">Copy Link</button>
        <button type="button" id="reparseBtn" class="pill" style="display:none;">Re-parse</button>
        <button type="button" id="editBtn" class="pill">Edit</button>
        <button type="button" id="deleteBtn" class="pill">Remove</button>
      </div>
    </header>

    <section class="card" style="margin-bottom:20px;">
      <div class="{header_class}">
        {header_media}
        <div>
          <h1 class="recipe-title">{_esc(recipe['name'])}</h1>
          <p class="muted" style="margin:0;font-size:0.98rem;">{_esc(recipe.get('description', ''))}</p>
          {f'<div class="recipe-meta-line">{meta_line}</div>' if meta_line else ''}
        </div>
      </div>
    </section>

    <div class="two-col">
      <section class="card">
        <h2 class="col-heading">Ingredients</h2>
        <ul class="ing-list">
          {''.join(ingredients_items)}
        </ul>
      </section>

      <section class="card">
        <h2 class="col-heading">Instructions</h2>
        <ol class="step-list">
          {''.join(steps_items)}
        </ol>
      </section>
    </div>

    <details id="rawSourceDetails" class="card" style="margin-top:20px;display:none;">
      <summary style="cursor:pointer;font-weight:600;font-size:0.92rem;">Source Caption and Transcript</summary>
      <div id="rawCaptionWrap" style="display:none;margin-top:12px;">
        <h4 style="margin-bottom:6px;">Video Caption</h4>
        <pre id="rawCaptionPre" style="white-space:pre-wrap;font-family:inherit;color:var(--muted);margin-top:0;"></pre>
      </div>
      <div id="rawTranscriptWrap" style="display:none;margin-top:12px;">
        <h4 style="margin-bottom:6px;">Spoken Transcript</h4>
        <pre id="rawTranscriptPre" style="white-space:pre-wrap;font-family:inherit;color:var(--muted);margin-top:0;"></pre>
      </div>
    </details>
  </div>

  <!-- Edit Modal -->
  <dialog id="editModal" class="modal">
    <form id="editForm" method="dialog">
      <h2 style="margin-top:0;font-size:1.2rem;font-weight:600;">Edit Recipe</h2>
      <div class="form-field">
        <label for="editName">Recipe Name</label>
        <input id="editName" type="text" required>
      </div>
      <div class="form-field">
        <label for="editDesc">Description</label>
        <input id="editDesc" type="text">
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px;">
        <div class="form-field">
          <label for="editPrep">Prep Time</label>
          <input id="editPrep" type="text" placeholder="15 min">
        </div>
        <div class="form-field">
          <label for="editCook">Cook Time</label>
          <input id="editCook" type="text" placeholder="25 min">
        </div>
        <div class="form-field">
          <label for="editYield">Servings</label>
          <input id="editYield" type="text">
        </div>
      </div>
      <div class="form-field">
        <label for="editIngredients">Ingredients (one per line)</label>
        <textarea id="editIngredients" rows="6"></textarea>
      </div>
      <div class="form-field">
        <label for="editInstructions">Instructions (one step per line)</label>
        <textarea id="editInstructions" rows="7"></textarea>
      </div>
      <div style="display:flex;justify-content:flex-end;gap:10px;margin-top:16px;">
        <button type="button" id="cancelEditBtn" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">Save</button>
      </div>
    </form>
  </dialog>

  <!-- JSON-LD Inspector Modal -->
  <dialog id="schemaModal" class="modal">
    <h2 style="margin-top:0;font-size:1.15rem;font-weight:600;">Apple HomeView Schema.org JSON-LD</h2>
    <p class="muted" style="font-size:0.9rem;">
      Open this URL on Apple HomeView (or hand off from iPhone) and Safari reads this metadata to render the recipe natively.
    </p>
    <pre style="background:var(--bg);padding:14px;border-radius:12px;border:1px solid var(--border);overflow:auto;max-height:360px;font-size:0.84rem;">{_esc(json.dumps(json_ld, ensure_ascii=False, indent=2))}</pre>
    <div style="text-align:right;margin-top:14px;">
      <button type="button" id="closeSchemaBtn" class="btn btn-primary">Close</button>
    </div>
  </dialog>

  <script>
    {CLIENT_STORE_JS}

    const SERVER_RECIPE = {recipe_json_for_js};
    const SHARE_TOKEN = {token_json_for_js};
    const JSON_URL = {json_url_for_js};
    const RECIPE_URL = {recipe_url_for_js};
    const savedList = loadSavedRecipes();
    const localMatch = savedList.find(item => item && (item.id === SERVER_RECIPE.id || (SHARE_TOKEN && item.share_token === SHARE_TOKEN)));
    const RECIPE = Object.assign({{}}, SERVER_RECIPE, localMatch || {{}});

    const STORAGE_KEY = 'tiktok_homeview_checks_' + (RECIPE.id || SHARE_TOKEN.slice(0, 12));
    const checks = document.querySelectorAll('.ing-check');
    let savedChecks = {{}};
    try {{ savedChecks = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{{}}'); }} catch (e) {{}}
    checks.forEach(cb => {{
      const idx = cb.dataset.idx;
      cb.checked = !!savedChecks[idx];
      cb.addEventListener('change', () => {{
        savedChecks[idx] = cb.checked;
        localStorage.setItem(STORAGE_KEY, JSON.stringify(savedChecks));
      }});
    }});

    const saveLocalBtn = document.getElementById('saveLocalBtn');
    if (!localMatch) {{
      saveLocalBtn.style.display = 'inline-flex';
      saveLocalBtn.onclick = () => {{
        upsertSavedRecipe(RECIPE, {{
          recipe_url: RECIPE_URL,
          json_url: JSON_URL,
          share_token: SHARE_TOKEN,
        }});
        saveLocalBtn.textContent = 'Saved';
        setTimeout(() => {{ saveLocalBtn.style.display = 'none'; }}, 1200);
      }};
    }}

    const reparseBtn = document.getElementById('reparseBtn');
    if (RECIPE.raw_caption || RECIPE.raw_transcript) {{
      document.getElementById('rawSourceDetails').style.display = 'block';
      if (RECIPE.raw_caption) {{
        document.getElementById('rawCaptionWrap').style.display = 'block';
        document.getElementById('rawCaptionPre').textContent = RECIPE.raw_caption;
      }}
      if (RECIPE.raw_transcript) {{
        document.getElementById('rawTranscriptWrap').style.display = 'block';
        document.getElementById('rawTranscriptPre').textContent = RECIPE.raw_transcript;
      }}
      reparseBtn.style.display = 'inline-flex';
      reparseBtn.onclick = async () => {{
        reparseBtn.disabled = true;
        reparseBtn.textContent = 'Parsing...';
        try {{
          const res = await fetch('/api/parse', {{
            method: 'POST',
            headers: {{ 'Content-Type': 'application/json' }},
            body: JSON.stringify(Object.assign({{}}, RECIPE, {{ mode: 'reparse' }})),
          }});
          const data = await res.json();
          if (res.ok && data.recipe_url) {{
            upsertSavedRecipe(data.recipe, {{
              recipe_url: data.recipe_url,
              json_url: data.json_url,
              share_token: data.share_token || '',
            }});
            window.location.href = data.recipe_url;
          }}
        }} finally {{
          reparseBtn.disabled = false;
          reparseBtn.textContent = 'Re-parse';
        }}
      }};
    }}

    document.getElementById('copyLinkBtn').onclick = async (e) => {{
      try {{
        await navigator.clipboard.writeText(window.location.href);
        e.target.textContent = 'Copied';
        setTimeout(() => {{ e.target.textContent = 'Copy Link'; }}, 2000);
      }} catch (err) {{}}
    }};

    const schemaModal = document.getElementById('schemaModal');
    document.getElementById('schemaBtn').onclick = () => schemaModal.showModal();
    document.getElementById('closeSchemaBtn').onclick = () => schemaModal.close();

    const editModal = document.getElementById('editModal');
    document.getElementById('editBtn').onclick = () => {{
      document.getElementById('editName').value = RECIPE.name || '';
      document.getElementById('editDesc').value = RECIPE.description || '';
      document.getElementById('editPrep').value = RECIPE.prep_time || '';
      document.getElementById('editCook').value = RECIPE.cook_time || '';
      document.getElementById('editYield').value = RECIPE.recipe_yield || '';
      document.getElementById('editIngredients').value = (RECIPE.ingredients || []).join('\\n');
      document.getElementById('editInstructions').value = (RECIPE.instructions || [])
        .map(s => s.text || '')
        .join('\\n');
      editModal.showModal();
    }};
    document.getElementById('cancelEditBtn').onclick = () => editModal.close();

    document.getElementById('editForm').addEventListener('submit', async (e) => {{
      e.preventDefault();
      const ingredients = document.getElementById('editIngredients').value
        .split('\\n').map(x => x.trim()).filter(Boolean);
      const instructions = document.getElementById('editInstructions').value
        .split('\\n').map(x => x.trim()).filter(Boolean)
        .map((txt, idx) => ({{ name: 'Step ' + (idx + 1), text: txt }}));

      const payload = Object.assign({{}}, RECIPE, {{
        mode: 'encode',
        name: document.getElementById('editName').value.trim(),
        description: document.getElementById('editDesc').value.trim(),
        prep_time: document.getElementById('editPrep').value.trim(),
        cook_time: document.getElementById('editCook').value.trim(),
        recipe_yield: document.getElementById('editYield').value.trim(),
        ingredients,
        instructions,
      }});

      const res = await fetch('/api/parse', {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify(payload),
      }});
      const data = await res.json();
      if (res.ok && data.recipe_url) {{
        upsertSavedRecipe(data.recipe, {{
          recipe_url: data.recipe_url,
          json_url: data.json_url,
          share_token: data.share_token || '',
        }});
        window.location.href = data.recipe_url;
      }}
    }});

    document.getElementById('deleteBtn').onclick = () => {{
      if (!confirm('Remove this recipe from your browser?')) return;
      removeSavedRecipe(RECIPE.id);
      window.location.href = '/';
    }};
  </script>
</body>
</html>
"""
