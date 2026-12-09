"""SQLite persistence layer for saved TikTok recipes."""

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


DEFAULT_DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def get_db_path() -> str:
    """Return the configured SQLite database file path."""
    data_dir = os.environ.get("DATA_DIR", DEFAULT_DATA_DIR)
    os.makedirs(data_dir, exist_ok=True)
    return os.path.join(data_dir, "recipes.db")


@contextmanager
def _connect(db_path: Optional[str] = None):
    path = db_path or get_db_path()
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize the recipes table if it does not already exist."""
    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS recipes (
                id TEXT PRIMARY KEY,
                source_url TEXT NOT NULL,
                canonical_url TEXT,
                author_name TEXT,
                author_url TEXT,
                thumbnail_url TEXT,
                name TEXT NOT NULL,
                description TEXT,
                prep_time TEXT,
                cook_time TEXT,
                total_time TEXT,
                recipe_yield TEXT,
                category TEXT,
                cuisine TEXT,
                ingredients_json TEXT NOT NULL,
                instructions_json TEXT NOT NULL,
                raw_caption TEXT,
                raw_transcript TEXT,
                extraction_source TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "source_url": row["source_url"],
        "canonical_url": row["canonical_url"] or row["source_url"],
        "author_name": row["author_name"] or "",
        "author_url": row["author_url"] or "",
        "thumbnail_url": row["thumbnail_url"] or "",
        "name": row["name"],
        "description": row["description"] or "",
        "prep_time": row["prep_time"] or "",
        "cook_time": row["cook_time"] or "",
        "total_time": row["total_time"] or "",
        "recipe_yield": row["recipe_yield"] or "",
        "category": row["category"] or "",
        "cuisine": row["cuisine"] or "",
        "ingredients": json.loads(row["ingredients_json"]),
        "instructions": json.loads(row["instructions_json"]),
        "raw_caption": row["raw_caption"] or "",
        "raw_transcript": row["raw_transcript"] or "",
        "extraction_source": row["extraction_source"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def save_recipe(recipe: Dict[str, Any], db_path: Optional[str] = None) -> Dict[str, Any]:
    """Insert a new recipe and return the stored record."""
    init_db(db_path)
    recipe_id = recipe.get("id") or uuid.uuid4().hex[:10]
    now = datetime.now(timezone.utc).isoformat()
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO recipes (
                id, source_url, canonical_url, author_name, author_url,
                thumbnail_url, name, description, prep_time, cook_time,
                total_time, recipe_yield, category, cuisine,
                ingredients_json, instructions_json, raw_caption,
                raw_transcript, extraction_source, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                recipe_id,
                recipe.get("source_url", ""),
                recipe.get("canonical_url", ""),
                recipe.get("author_name", ""),
                recipe.get("author_url", ""),
                recipe.get("thumbnail_url", ""),
                recipe.get("name", "Untitled TikTok Recipe"),
                recipe.get("description", ""),
                recipe.get("prep_time", ""),
                recipe.get("cook_time", ""),
                recipe.get("total_time", ""),
                recipe.get("recipe_yield", ""),
                recipe.get("category", ""),
                recipe.get("cuisine", ""),
                json.dumps(recipe.get("ingredients", [])),
                json.dumps(recipe.get("instructions", [])),
                recipe.get("raw_caption", ""),
                recipe.get("raw_transcript", ""),
                recipe.get("extraction_source", ""),
                now,
                now,
            ),
        )
    saved = get_recipe(recipe_id, db_path=db_path)
    assert saved is not None
    return saved


def get_recipe(recipe_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Fetch a single recipe by ID."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        return _row_to_dict(row) if row else None


def list_recipes(limit: int = 50, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return recently saved recipes ordered newest first."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM recipes ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_row_to_dict(row) for row in rows]


def update_recipe(
    recipe_id: str, updates: Dict[str, Any], db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Update editable fields of a saved recipe and return the updated record."""
    existing = get_recipe(recipe_id, db_path=db_path)
    if not existing:
        return None

    now = datetime.now(timezone.utc).isoformat()
    ingredients = updates.get("ingredients", existing["ingredients"])
    instructions = updates.get("instructions", existing["instructions"])

    with _connect(db_path) as conn:
        conn.execute(
            """
            UPDATE recipes SET
                name = ?,
                description = ?,
                prep_time = ?,
                cook_time = ?,
                total_time = ?,
                recipe_yield = ?,
                category = ?,
                cuisine = ?,
                ingredients_json = ?,
                instructions_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                updates.get("name", existing["name"]),
                updates.get("description", existing["description"]),
                updates.get("prep_time", existing["prep_time"]),
                updates.get("cook_time", existing["cook_time"]),
                updates.get("total_time", existing["total_time"]),
                updates.get("recipe_yield", existing["recipe_yield"]),
                updates.get("category", existing["category"]),
                updates.get("cuisine", existing["cuisine"]),
                json.dumps(ingredients),
                json.dumps(instructions),
                now,
                recipe_id,
            ),
        )
    return get_recipe(recipe_id, db_path=db_path)


def delete_recipe(recipe_id: str, db_path: Optional[str] = None) -> bool:
    """Delete a recipe by ID. Return True if a row was removed."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cursor = conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        return cursor.rowcount > 0
