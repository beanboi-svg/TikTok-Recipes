"""Recipe structuring (LLM + smart heuristic parser) and Schema.org JSON-LD builder."""

import base64
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import zlib
from typing import Any, Dict, List, Optional, Tuple


llm_logger = logging.getLogger("llm")


UNIT_WORDS = (
    r"cups?|c\.|tablespoons?|tbsps?|tbsp\.|teaspoons?|tsps?|tsp\.|"
    r"ounces?|oz\.?|pounds?|lbs?\.?|grams?|g|kilograms?|kg|"
    r"milliliters?|ml|liters?|l|pinch(?:es)?|dash(?:es)?|"
    r"cloves?|cans?|jars?|packages?|pkgs?|sticks?|slices?|"
    r"bunches?|heads?|sprigs?|stalks?|pieces?|handfuls?|drops?|bags?|blocks?|fillets?|breasts?|thighs?"
)

QUANTITY_UNIT_RE = re.compile(
    rf"(?P<qty>\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|[\u00bc-\u00be\u2150-\u215e])\s+"
    rf"(?P<unit>{UNIT_WORDS})\b",
    re.IGNORECASE,
)

TITLE_NUMBER_STOPWORDS = (
    "ingredient",
    "ingredients",
    "minute",
    "minutes",
    "min",
    "hour",
    "hours",
    "step",
    "steps",
    "way",
    "ways",
    "day",
    "days",
)

PREP_MODIFIER_WORDS = {
    "chopped",
    "diced",
    "minced",
    "sliced",
    "halved",
    "quartered",
    "softened",
    "melted",
    "divided",
    "to taste",
    "optional",
    "room temperature",
    "patted dry",
    "peeled",
    "seeded",
    "grated",
    "freshly grated",
    "shredded",
    "cubed",
    "crushed",
    "beaten",
    "whisked",
    "drained",
    "rinsed",
    "cooked",
    "uncooked",
    "warm",
    "cold",
    "chilled",
    "thinly sliced",
    "finely chopped",
    "roughly chopped",
}

STEP_PREFIX_RE = re.compile(r"^(?:step\s*\d+[:.)\-]?|\d+[.)])\s*", re.IGNORECASE)

SECTION_INGREDIENT_RE = re.compile(
    r"^(?:ingredients?|what\s+you(?:'ll)?\s+need|you(?:'ll)?\s+(?:will\s+)?need|recipe\s+ingredients|for\s+the\s+[\w\s]+)\s*:?\s*$",
    re.IGNORECASE,
)

SECTION_INSTRUCTION_RE = re.compile(
    r"^(?:instructions?|directions?|steps?|method|how\s+to\s+make(?:\s+it)?|preparation|prep\s+steps)\s*:?\s*$",
    re.IGNORECASE,
)

INLINE_HEADER_RE = re.compile(
    r"\b(ingredients?|what\s+you(?:'ll)?\s+need|you(?:'ll)?\s+(?:will\s+)?need|"
    r"for\s+the\s+[a-z\s]{2,25}|instructions?|directions?|steps?|method|preparation)\s*:\s*",
    re.IGNORECASE,
)

ACTION_VERBS = (
    "preheat",
    "heat",
    "boil",
    "simmer",
    "bake",
    "roast",
    "fry",
    "saute",
    "sauté",
    "sear",
    "grill",
    "air fry",
    "mix",
    "whisk",
    "stir",
    "combine",
    "blend",
    "chop",
    "dice",
    "slice",
    "mince",
    "season",
    "marinate",
    "pour",
    "add",
    "toss",
    "fold",
    "knead",
    "chill",
    "refrigerate",
    "serve",
    "garnish",
    "cook",
    "melt",
    "brown",
    "drain",
    "layer",
    "spread",
    "top",
    "place",
    "put",
    "cut",
    "transfer",
    "let",
    "set",
    "cover",
    "turn",
    "bring",
    "reduce",
    "brush",
    "sprinkle",
    "drizzle",
    "flip",
    "remove",
    "mash",
    "crush",
    "form",
    "roll",
    "shape",
    "grease",
    "grab",
)

CAP_ACTION_START_WORDS = (
    "Preheat",
    "Heat",
    "Boil",
    "Simmer",
    "Bake",
    "Roast",
    "Fry",
    "Saute",
    "Sauté",
    "Sear",
    "Grill",
    "Mix",
    "Whisk",
    "Stir",
    "Combine",
    "Blend",
    "Chop",
    "Dice",
    "Slice",
    "Mince",
    "Season",
    "Marinate",
    "Pour",
    "Add",
    "Toss",
    "Fold",
    "Knead",
    "Chill",
    "Refrigerate",
    "Serve",
    "Garnish",
    "Cook",
    "Melt",
    "Brown",
    "Drain",
    "Layer",
    "Spread",
    "Top",
    "Place",
    "Put",
    "Cut",
    "Transfer",
    "Let",
    "Set",
    "Cover",
    "Turn",
    "Bring",
    "Reduce",
    "Brush",
    "Sprinkle",
    "Drizzle",
    "Flip",
    "Remove",
    "Form",
    "Roll",
    "Shape",
    "Note:",
)

NUMBER_WORDS = {
    "half a": "1/2",
    "half an": "1/2",
    "a half": "1/2",
    "three fourth": "3/4",
    "three fourths": "3/4",
    "three quarter": "3/4",
    "three quarters": "3/4",
    "quarter": "1/4",
    "a quarter": "1/4",
    "a third": "1/3",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "twelve": "12",
}

SPOKEN_INGREDIENT_RE = re.compile(
    rf"\b(?P<qty>(?:three\s+fourths?|three\s+quarters?|half\s+an?|a\s+half|a\s+quarter|a\s+third|"
    rf"one|two|three|four|five|six|seven|eight|nine|ten|twelve|"
    rf"\d+(?:\s+\d+/\d+|/\d+|\.\d+)?|a|an))\s+"
    rf"(?P<unit>{UNIT_WORDS})\s+(?:of\s+)?"
    rf"(?P<item>[a-zA-Z][a-zA-Z\s\-]{{1,36}}?)"
    rf"(?=(?:\s+(?:and\s+(?:then\s+)?|then\s+|into\s+|over\s+|until\s+|to\s+(?:the|some)\b|in\s+a\b|on\s+a\b|for\s+\d+|"
    rf"mix|stir|whisk|fold|knead|let|add|pour|cover|bake|boil|roast|cook|"
    rf",|and\s+\d+|and\s+(?:half|one|two|three|four|five|six|a)\b)|[.!?;]|$))",
    re.IGNORECASE,
)

EMOJI_RE = re.compile(r"[\U00010000-\U0010FFFF\u2600-\u27BF\uFE0F\u200D]+")


def minutes_to_iso_duration(minutes: int) -> str:
    """Convert integer minutes to ISO 8601 duration string (e.g. PT1H20M)."""
    if minutes <= 0:
        return ""
    hours, mins = divmod(minutes, 60)
    parts = ["PT"]
    if hours:
        parts.append(f"{hours}H")
    if mins:
        parts.append(f"{mins}M")
    return "".join(parts)


def parse_iso_duration_to_human(iso_duration: str) -> str:
    """Format an ISO 8601 duration like PT1H20M as '1 hr 20 min'."""
    if not iso_duration:
        return ""
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", iso_duration.strip(), re.IGNORECASE)
    if not match:
        return iso_duration
    hours = int(match.group(1) or 0)
    mins = int(match.group(2) or 0)
    secs = int(match.group(3) or 0)
    chunks = []
    if hours:
        chunks.append(f"{hours} hr")
    if mins:
        chunks.append(f"{mins} min")
    if secs and not hours and not mins:
        chunks.append(f"{secs} sec")
    return " ".join(chunks)


def human_time_to_iso(text: str) -> str:
    """Convert free-text time like '1 hr 20 mins' or 'PT15M' into ISO 8601 duration."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    if re.match(r"^PT(?:\d+[HMS])+$", cleaned, re.IGNORECASE):
        return cleaned.upper()

    total_minutes = 0
    hr_match = re.search(r"(\d+)\s*(?:hours?|hrs?|h)\b", cleaned, re.IGNORECASE)
    min_match = re.search(r"(\d+)\s*(?:minutes?|mins?|m)\b", cleaned, re.IGNORECASE)
    if hr_match:
        total_minutes += int(hr_match.group(1)) * 60
    if min_match:
        total_minutes += int(min_match.group(1))
    if not hr_match and not min_match and cleaned.isdigit():
        total_minutes = int(cleaned)
    return minutes_to_iso_duration(total_minutes)


def _strip_hashtags_and_cta(text: str, preserve_breaks: bool = False) -> str:
    """Remove hashtags, emojis, and social CTA clutter while optionally preserving break structure."""
    if not text:
        return ""
    lines = []
    for raw_line in text.splitlines():
        # Replace emojis with newline boundaries if preserving caption structure
        line = EMOJI_RE.sub("\n" if preserve_breaks else " ", raw_line)
        for sub_line in line.splitlines():
            sub_line = sub_line.strip()
            if not sub_line:
                continue
            no_tags = re.sub(r"(?:^|\s)#[\w\d_]+", "", sub_line).strip()
            if not no_tags:
                continue
            if re.search(
                r"^(?:follow\s+for\s+more|link\s+in\s+bio|save\s+this|comment\s+below|like\s+and\s+follow|check\s+out\s+my)",
                no_tags,
                re.IGNORECASE,
            ):
                continue
            if preserve_breaks:
                # TikTok oEmbed collapses newlines into double spaces; restore them as newlines
                no_tags = re.sub(r"\s{2,}", "\n", no_tags)
                for chunk in no_tags.splitlines():
                    chunk = chunk.strip()
                    if chunk:
                        lines.append(chunk)
            else:
                lines.append(re.sub(r"\s{2,}", " ", no_tags))
    return "\n".join(lines).strip()


def _split_inline_action_sentences(line: str) -> List[str]:
    """Break unpunctuated capitalized cooking steps on a single line into separate lines."""
    if len(line) < 60:
        return [line]
    cap_alt = "|".join(re.escape(w) for w in CAP_ACTION_START_WORDS)
    # Split on ". NextAction" or before Capitalized cooking verb after lowercase/closing-paren word
    broken = re.sub(rf"(?<=[a-z\)\.])\s+(?=(?:{cap_alt})\b)", "\n", line)
    return [ln.strip() for ln in broken.splitlines() if ln.strip()]


def _split_run_on_ingredient_line(line: str) -> List[str]:
    """Split a line containing multiple space-separated '<qty> <unit> <ingredient>' items."""
    if len(line) > 160 and _looks_like_instruction(line):
        return [line]
    matches = list(QUANTITY_UNIT_RE.finditer(line))
    if len(matches) < 2:
        return [line]

    # Do not split inside instructions like "Bring 6 cups of water to a boil, then add 1/3 cup baking soda..."
    if _looks_like_instruction(line) and not QUANTITY_UNIT_RE.match(line.lstrip("-•* ")):
        return [line]

    split_positions: List[int] = []
    for m in matches[1:]:
        start = m.start()
        prefix = line[:start]
        # Skip quantities inside parentheses or time/size phrases like "(110 degrees F)" or "about 1 inch"
        if prefix.count("(") > prefix.count(")"):
            continue
        if re.search(r"\b(?:for|about|at|to|into|per|or)\s+$", prefix, re.IGNORECASE):
            continue
        split_positions.append(start)

    if not split_positions:
        return [line]

    parts: List[str] = []
    prev = 0
    for pos in split_positions:
        chunk = line[prev:pos].strip(" ,;-")
        if chunk:
            parts.append(chunk)
        prev = pos
    tail = line[prev:].strip(" ,;-")
    if tail:
        parts.append(tail)
    return parts or [line]


def _preprocess_caption_lines(text: str) -> List[str]:
    """Break inline section headers, bullets, numbered steps, and inline ingredient runs onto lines."""
    if not text:
        return []
    normalized = re.sub(r"[•▪︎▪◦●‣]+", "\n- ", text)
    normalized = INLINE_HEADER_RE.sub(lambda m: f"\n{m.group(1).strip()}:\n", normalized)
    normalized = re.sub(r"(?<!\d)(?<!\n)\s+(\d{1,2}[.)]\s+[A-Za-z])", r"\n\1", normalized)

    out: List[str] = []
    for raw_line in normalized.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for sub in _split_inline_action_sentences(line):
            out.extend(_split_run_on_ingredient_line(sub))
    return out


def _clean_ingredient_item(item: str) -> str:
    cleaned = re.sub(r"^[•\-*▪︎◦●]+\s*", "", item).strip()
    return cleaned.rstrip(" .;,")


def _looks_like_title_hook(line: str) -> bool:
    lower = line.strip().lower()
    if re.match(rf"^\d+\s+(?:{'|'.join(TITLE_NUMBER_STOPWORDS)})\b", lower):
        return True
    if re.search(r"\b(?:homemade|easy|best|viral|quick|simple|favorite)\b", lower) and not QUANTITY_UNIT_RE.search(lower):
        return True
    return False


def _looks_like_measured_ingredient(line: str) -> bool:
    """Return True only if line genuinely looks like an ingredient, never a title or instruction."""
    cleaned = _clean_ingredient_item(line)
    if not cleaned or len(cleaned) > 95:
        return False
    if _looks_like_title_hook(cleaned):
        return False
    if _looks_like_instruction(cleaned):
        return False
    if QUANTITY_UNIT_RE.match(cleaned):
        return True
    if re.match(r"^(?:\d+(?:\s+\d+/\d+|/\d+)?|[\u00bc-\u00be\u2150-\u215e])\s+[a-zA-Z]", cleaned):
        return len(cleaned.split()) <= 7
    if re.match(r"^(?:salt|black pepper|pepper|kosher salt|olive oil|butter|egg wash|water|flour|sugar)\b", cleaned, re.IGNORECASE):
        return len(cleaned.split()) <= 6
    return False


def _looks_like_ingredient_chunk_for_csv(chunk: str) -> bool:
    s = chunk.strip().lower()
    if not s or s in PREP_MODIFIER_WORDS:
        return False
    if any(s.startswith(mod) for mod in PREP_MODIFIER_WORDS):
        return False
    return _looks_like_measured_ingredient(chunk)


def _split_inline_ingredients(line: str) -> List[str]:
    """Split comma/semicolon-separated ingredient lists only when parts are distinct ingredients."""
    cleaned = _clean_ingredient_item(line)
    if ";" in cleaned:
        parts = [_clean_ingredient_item(p) for p in cleaned.split(";") if _clean_ingredient_item(p)]
        if len(parts) >= 2 and all(_looks_like_measured_ingredient(p) for p in parts):
            return parts

    if "," in cleaned and len(cleaned) > 22:
        parts = [_clean_ingredient_item(p) for p in cleaned.split(",") if _clean_ingredient_item(p)]
        ing_like_count = sum(1 for p in parts if _looks_like_ingredient_chunk_for_csv(p))
        if len(parts) >= 2 and ing_like_count == len(parts):
            return parts

    return [cleaned] if cleaned else []


def _looks_like_instruction(line: str) -> bool:
    """Return True when a line reads like a cooking action or note rather than an ingredient."""
    cleaned = re.sub(r"^[•\-*▪︎◦●]+\s*", "", line).strip()
    lower = cleaned.lower()
    if lower.startswith("note:"):
        return True
    if STEP_PREFIX_RE.match(cleaned) and (
        any(re.search(rf"\b{re.escape(v)}\b", lower) for v in ACTION_VERBS) or len(cleaned.split()) >= 5
    ):
        return True
    if any(lower.startswith(v + " ") for v in ACTION_VERBS):
        return True
    if re.match(
        r"^(?:in\s+a\s+|on\s+a\s+|into\s+a\s+|once\s+|then\s+|next\s+|finally\s+|after\s+|meanwhile\s+|when\s+|if\s+you\s+)",
        lower,
    ):
        return True
    if re.search(
        r"(?:\bfor\s+\d+(?:-\d+)?\s*(?:minutes?|mins?|seconds?|secs?|hours?|hrs?)\b|\buntil\s+(?:golden|crispy|tender|smooth|thickened|melted|cooked|done)\b|\bto\s+a\s+boil\b)",
        lower,
    ) and not QUANTITY_UNIT_RE.match(lower):
        return True
    return False


def _infer_step_title(step_text: str, index: int) -> str:
    """Create a concise 1-2 word title for a HowToStep."""
    lower = step_text.lower()
    if lower.startswith("note:"):
        return "Note"
    for verb in ACTION_VERBS:
        if lower.startswith(verb + " "):
            return verb.capitalize()
    for verb in ACTION_VERBS:
        if f" {verb} " in lower[:35]:
            return verb.capitalize()
    return f"Step {index}"


def _extract_times_from_text(text: str) -> Tuple[str, str, str]:
    """Heuristically extract prep, cook, and total ISO 8601 times from text."""
    prep_iso = ""
    cook_iso = ""

    prep_m = re.search(
        r"prep(?:\s+time)?\s*[:\-]?\s*(\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m)(?:\s+\d+\s*(?:minutes?|mins?|m))?)",
        text,
        re.IGNORECASE,
    )
    if prep_m:
        prep_iso = human_time_to_iso(prep_m.group(1))

    cook_m = re.search(
        r"cook(?:\s+time)?\s*[:\-]?\s*(\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m)(?:\s+\d+\s*(?:minutes?|mins?|m))?)",
        text,
        re.IGNORECASE,
    )
    if cook_m:
        cook_iso = human_time_to_iso(cook_m.group(1))

    if not cook_iso:
        durations = re.findall(
            r"(?:bake|roast|simmer|cook|air\s*fry|boil|sear|fry|grill)\b[^.!?\n]{0,35}?\bfor\s+(\d+)(?:-\d+)?\s*(hours?|hrs?|minutes?|mins?)",
            text,
            re.IGNORECASE,
        )
        total_mins = 0
        for num, unit in durations:
            val = int(num)
            total_mins += val * 60 if unit.lower().startswith("h") else val
        if total_mins:
            cook_iso = minutes_to_iso_duration(total_mins)

    total_m = re.search(
        r"total(?:\s+time)?\s*[:\-]?\s*(\d+\s*(?:hours?|hrs?|h|minutes?|mins?|m)(?:\s+\d+\s*(?:minutes?|mins?|m))?)",
        text,
        re.IGNORECASE,
    )
    total_iso = human_time_to_iso(total_m.group(1)) if total_m else ""
    if not total_iso and (prep_iso or cook_iso):
        total_mins = _iso_to_minutes(prep_iso) + _iso_to_minutes(cook_iso)
        total_iso = minutes_to_iso_duration(total_mins)

    return prep_iso, cook_iso, total_iso


def _iso_to_minutes(iso_str: str) -> int:
    if not iso_str:
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?", iso_str, re.IGNORECASE)
    if not m:
        return 0
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _extract_ingredients_from_text(text: str) -> List[str]:
    """Extract '<qty> <unit> <ingredient>' phrases from prose/transcript."""
    if not text:
        return []
    found: List[str] = []
    seen_keys = set()
    for match in SPOKEN_INGREDIENT_RE.finditer(text):
        qty_raw = match.group("qty").strip().lower()
        qty = NUMBER_WORDS.get(qty_raw, "1" if qty_raw in ("a", "an") else qty_raw)
        unit = match.group("unit").strip()
        item = match.group("item").strip(" ,.")
        item = re.sub(r"\s+(?:right\s+here|in\s+here|into|onto|to\s+a\s+boil)$", "", item, flags=re.IGNORECASE).strip()
        if len(item) < 2:
            continue
        candidate = f"{qty} {unit} {item}".strip()
        dedup_key = re.sub(r"[^a-z0-9]", "", item.lower())
        if dedup_key and dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            found.append(candidate)
    return found


def _clean_step_sentence(step: str) -> str:
    """Clean spoken filler prefixes and ensure proper capitalization and punctuation."""
    s = STEP_PREFIX_RE.sub("", step.strip())
    s = re.sub(
        r"^(?:okay\s+so|alright\s+so|so\s+first|okay|alright|so|and\s+then|then|next|now|after\s+that|finally|lastly|and)\b[\s,]*",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    if s[-1] not in ".!?":
        s += "."
    return s


def _split_transcript_into_steps(transcript: str) -> List[str]:
    """Split punctuated or unpunctuated spoken transcripts into clear cooking steps."""
    normalized = re.sub(r"\s+", " ", transcript).strip()
    if not normalized:
        return []

    normalized = re.sub(
        r"^(?:hey\s+guys|hi\s+everyone|i(?:'m|\s+am)\s+gonna\s+show\s+you\s+how\s+to\s+make\s+[^.!?]+?|today\s+we(?:'re|\s+are)\s+making\s+[^.!?]+?)\s+(?=(?:so\s+)?(?:first|start|preheat|grab|heat|boil|mix|in\s+a|\d|one|two|three|half)\b)",
        "",
        normalized,
        flags=re.IGNORECASE,
    )

    chunks = re.split(r"(?<=[.!?])\s+", normalized)

    verb_alt = "|".join(re.escape(v) for v in ACTION_VERBS)
    transition_re = re.compile(
        rf"(?:,\s*(?:and\s+)?|\s+)(?=(?:\bthen\b|\bnext\b|\bafter\s+that\b|\bmeanwhile\b|\bfinally\b|\blastly\b|\bsecond\b|\bthird\b|"
        rf"\bonce\s+(?:that(?:'s|\s+is)|it(?:'s|\s+is)|the\s+\w+\s+(?:is|are))|"
        rf"\band\s+(?:{verb_alt})\b))",
        re.IGNORECASE,
    )

    refined: List[str] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        if len(chunk.split()) > 12:
            sub_parts = transition_re.split(chunk)
            for part in sub_parts:
                cleaned = _clean_step_sentence(part)
                if len(cleaned) >= 12 and (
                    any(re.search(rf"\b{v}\b", cleaned.lower()) for v in ACTION_VERBS)
                    or re.search(r"\b\d+\s*(?:minutes?|mins?|seconds?|secs?|°|degrees)\b", cleaned.lower())
                    or len(cleaned.split()) >= 5
                ):
                    refined.append(cleaned)
        else:
            cleaned = _clean_step_sentence(chunk)
            if len(cleaned) >= 10:
                refined.append(cleaned)

    return refined


def _extract_title_from_transcript(transcript: str) -> str:
    """Try to extract dish name from spoken intro like 'Today we're making ...'."""
    m = re.search(
        r"(?:show\s+you\s+how\s+to\s+make|today\s+we(?:'re|\s+are)\s+making|we(?:'re|\s+are)\s+making|how\s+to\s+make|let(?:'s|\s+us)\s+make)\s+(?:my\s+|this\s+|the\s+)?([a-zA-Z0-9\s\-']{3,45}?)(?=[.!?,]|\s+(?:so|first|and|with|in\s+just|this\s+is|three|two|one|\d)\b|$)",
        transcript,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip().title()
        if len(candidate) >= 3:
            return candidate
    return ""


def _merge_ingredients(primary: List[str], secondary: List[str]) -> List[str]:
    """Combine primary ingredients with additional unique items found in steps/transcript."""
    merged = list(primary)
    primary_blob = " ".join(primary).lower()
    stop_units = {
        "cup", "cups", "tbsp", "tsp", "tablespoon", "tablespoons", "teaspoon",
        "teaspoons", "ounce", "ounces", "oz", "pound", "pounds", "lb", "lbs",
        "clove", "cloves", "large", "small", "medium", "fresh", "warm", "boiling",
    }
    for item in secondary:
        words = [w for w in re.findall(r"[a-z]+", item.lower()) if len(w) > 2]
        core_words = [w for w in words if w not in stop_units]
        if core_words and not any(w in primary_blob for w in core_words):
            merged.append(item)
            primary_blob += " " + item.lower()
    return merged


def deterministic_parse_recipe(
    caption: str,
    transcript: str = "",
    extra_notes: str = "",
    author_name: str = "",
) -> Dict[str, Any]:
    """Parse TikTok caption, transcript, and optional user notes into clean ingredients and steps."""
    combined_written = "\n".join(
        part
        for part in (
            _strip_hashtags_and_cta(caption, preserve_breaks=True),
            _strip_hashtags_and_cta(extra_notes, preserve_breaks=True),
        )
        if part
    )
    cleaned_transcript = _strip_hashtags_and_cta(transcript, preserve_breaks=False)
    lines = _preprocess_caption_lines(combined_written)

    title = ""
    description = ""
    recipe_yield = ""
    ingredients: List[str] = []
    raw_steps: List[str] = []

    mode = "intro"
    intro_lines: List[str] = []

    for line in lines:
        if SECTION_INGREDIENT_RE.match(line):
            mode = "ingredients"
            continue
        if SECTION_INSTRUCTION_RE.match(line):
            mode = "instructions"
            continue

        yield_match = re.search(
            r"(?:serves|servings|yield|makes)\s*[:\-]?\s*(\d+(?:\s*-\s*\d+)?(?:\s+\w+)?)",
            line,
            re.IGNORECASE,
        )
        if yield_match and len(line) < 45:
            recipe_yield = yield_match.group(1).strip()
            if not any(ch.isdigit() for ch in recipe_yield):
                recipe_yield += " servings"
            elif recipe_yield.isdigit():
                recipe_yield += " servings"
            continue

        if mode == "intro" and re.match(
            r"^(?:prep|cook|baking|bake|total)(?:\s+time)?\s*[:\-]",
            line,
            re.IGNORECASE,
        ):
            continue

        if mode == "ingredients":
            if _looks_like_instruction(line):
                mode = "instructions"
                cleaned_step = _clean_step_sentence(re.sub(r"^[•\-*▪︎◦●]+\s*", "", line))
                if cleaned_step:
                    raw_steps.append(cleaned_step)
            else:
                for item in _split_inline_ingredients(line):
                    if item and not _looks_like_title_hook(item):
                        ingredients.append(item)
            continue

        if mode == "instructions":
            cleaned_step = _clean_step_sentence(re.sub(r"^[•\-*▪︎◦●]+\s*", "", line))
            if cleaned_step:
                raw_steps.append(cleaned_step)
            continue

        # mode == "intro"
        if _looks_like_title_hook(line) and not title:
            intro_lines.append(line)
        elif _looks_like_instruction(line):
            cleaned_step = _clean_step_sentence(re.sub(r"^[•\-*▪︎◦●]+\s*", "", line))
            if cleaned_step:
                raw_steps.append(cleaned_step)
        elif _looks_like_measured_ingredient(line):
            ingredients.extend(_split_inline_ingredients(line))
        else:
            split_parts = _split_inline_ingredients(line)
            if len(split_parts) >= 2:
                ingredients.extend(split_parts)
            else:
                intro_lines.append(line)

    if intro_lines:
        first = intro_lines[0].rstrip(":!.")
        first = re.sub(r"^[^\w\d]+", "", first).strip()
        if 3 <= len(first) <= 85 and not _looks_like_instruction(first):
            title = first
        elif len(first) > 85:
            short_hook = re.split(r"[.!?\-–—]", first)[0].strip()
            if 3 <= len(short_hook) <= 85:
                title = short_hook
            remainder = first[len(short_hook) :].lstrip(".!?-–— ").strip()
            if remainder:
                intro_lines.insert(1, remainder)

        for line in intro_lines[1:]:
            if _looks_like_instruction(line):
                raw_steps.extend(_split_transcript_into_steps(line))
            elif not description and len(line) <= 180:
                description = line

    # Also pull any measured ingredients mentioned inside steps (e.g. "add 1/3 cup baking soda")
    if raw_steps:
        step_ingredients = _extract_ingredients_from_text(" ".join(raw_steps))
        if step_ingredients:
            ingredients = _merge_ingredients(ingredients, step_ingredients)

    # Pull spoken ingredients from transcript if needed
    spoken_ingredients = _extract_ingredients_from_text(cleaned_transcript)
    if spoken_ingredients:
        ingredients = _merge_ingredients(ingredients, spoken_ingredients)

    # Only use spoken transcript for instructions when the written caption had fewer than 2 steps
    if len(raw_steps) < 2 and cleaned_transcript:
        transcript_steps = _split_transcript_into_steps(cleaned_transcript)
        if len(transcript_steps) > len(raw_steps):
            raw_steps = transcript_steps

    if not raw_steps and description:
        parsed_desc_steps = _split_transcript_into_steps(description)
        if parsed_desc_steps:
            raw_steps = parsed_desc_steps

    if not title or re.match(r"^(?:recipe\s+below|link\s+in\s+bio|must\s+try|save\s+this)", title, re.IGNORECASE):
        spoken_title = _extract_title_from_transcript(cleaned_transcript)
        if spoken_title:
            title = spoken_title

    if not title:
        title = f"{author_name}'s TikTok Recipe" if author_name else "TikTok Recipe"

    if not description or description == title:
        if author_name:
            description = f"TikTok recipe by {author_name}, formatted for Apple HomeView."
        else:
            description = "TikTok recipe formatted for Apple HomeView."

    if not ingredients:
        ingredients = [
            "No written ingredient list was found in this video. Tap Edit to add exact measurements."
        ]

    if not raw_steps:
        raw_steps = [
            "No step-by-step instructions were found in this video. Tap Edit to add steps."
        ]

    instructions = [
        {"name": _infer_step_title(step, idx), "text": step}
        for idx, step in enumerate(raw_steps, start=1)
    ]

    full_text_for_times = "\n".join([combined_written, cleaned_transcript])
    prep_time, cook_time, total_time = _extract_times_from_text(full_text_for_times)

    return {
        "name": title,
        "description": description,
        "prep_time": prep_time,
        "cook_time": cook_time,
        "total_time": total_time,
        "recipe_yield": recipe_yield,
        "category": "",
        "cuisine": "",
        "ingredients": ingredients,
        "instructions": instructions,
        "parser_used": "Built-in Smart Parser",
    }


GEMINI_RECIPE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "name": {"type": "STRING"},
        "description": {"type": "STRING"},
        "prep_time": {"type": "STRING"},
        "cook_time": {"type": "STRING"},
        "total_time": {"type": "STRING"},
        "recipe_yield": {"type": "STRING"},
        "category": {"type": "STRING"},
        "cuisine": {"type": "STRING"},
        "ingredients": {"type": "ARRAY", "items": {"type": "STRING"}},
        "instructions": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "name": {"type": "STRING"},
                    "text": {"type": "STRING"},
                },
                "required": ["name", "text"],
            },
        },
    },
    "required": ["name", "description", "ingredients", "instructions"],
}


def _build_llm_prompt(caption: str, transcript: str, extra_notes: str, author_name: str) -> str:
    return (
        "You extract clean, accurate cooking recipes from TikTok videos for Apple HomeView.\n"
        "Carefully analyze BOTH the video caption/description and the spoken transcript.\n"
        "IMPORTANT: Strip out all casual video commentary, intros/outros, jokes, creator chatter, "
        "unrelated side remarks (like mentioning tomorrow's video), hashtags, and calls-to-action.\n"
        "Organize ONLY the actual dish into a clean ingredients list (each with exact quantity + unit + item) "
        "and clear, concise step-by-step cooking instructions (preserving exact times and temperatures).\n"
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "name": "Short clean dish title",\n'
        '  "description": "1-2 sentence summary",\n'
        '  "prep_time": "ISO 8601 duration like PT15M or empty string",\n'
        '  "cook_time": "ISO 8601 duration like PT25M or empty string",\n'
        '  "total_time": "ISO 8601 duration like PT40M or empty string",\n'
        '  "recipe_yield": "e.g. 4 servings or empty string",\n'
        '  "category": "e.g. Dinner, Dessert, Breakfast or empty string",\n'
        '  "cuisine": "e.g. Italian, Mexican or empty string",\n'
        '  "ingredients": ["1 tbsp olive oil", "..."],\n'
        '  "instructions": [{"name": "Short Step Title", "text": "Clear instruction including exact times and temperatures."}]\n'
        "}\n\n"
        f"Creator: {author_name or 'Unknown'}\n"
        f"Video Caption:\n{caption or '(none)'}\n\n"
        f"Spoken Transcript:\n{transcript or '(none)'}\n\n"
        f"Additional Notes:\n{extra_notes or '(none)'}\n"
    )


def _normalize_llm_recipe(data: Dict[str, Any]) -> Dict[str, Any]:
    raw_ingredients = data.get("ingredients") or []
    ingredients = [str(item).strip() for item in raw_ingredients if str(item).strip()]

    raw_instructions = data.get("instructions") or []
    instructions: List[Dict[str, str]] = []
    for idx, step in enumerate(raw_instructions, start=1):
        if isinstance(step, dict):
            text = str(step.get("text") or "").strip()
            name = str(step.get("name") or "").strip() or _infer_step_title(text, idx)
        else:
            text = str(step).strip()
            name = _infer_step_title(text, idx)
        if text:
            instructions.append({"name": name, "text": text})

    return {
        "name": str(data.get("name") or "TikTok Recipe").strip(),
        "description": str(data.get("description") or "").strip(),
        "prep_time": human_time_to_iso(str(data.get("prep_time") or "")),
        "cook_time": human_time_to_iso(str(data.get("cook_time") or "")),
        "total_time": human_time_to_iso(str(data.get("total_time") or "")),
        "recipe_yield": str(data.get("recipe_yield") or "").strip(),
        "category": str(data.get("category") or "").strip(),
        "cuisine": str(data.get("cuisine") or "").strip(),
        "ingredients": ingredients or ["See video for exact ingredients"],
        "instructions": instructions or [{"name": "Step 1", "text": "See video for steps."}],
    }


def _parse_llm_json(text: str) -> Dict[str, Any]:
    """Parse JSON from an LLM response, stripping optional markdown code fences."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return json.loads(cleaned)


def _extract_gemini_text(body: Dict[str, Any]) -> str:
    """Extract the non-thought text payload from Gemini generateContent JSON."""
    parts = body["candidates"][0]["content"]["parts"]
    for part in parts:
        if isinstance(part, dict) and not part.get("thought") and "text" in part:
            return str(part["text"])
    return str(parts[0]["text"])


def _call_gemini(prompt: str, api_key: str) -> Optional[Dict[str, Any]]:
    model = os.environ.get("GEMINI_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
    thinking_level = os.environ.get("GEMINI_THINKING_LEVEL", "low").strip().upper()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    generation_config: Dict[str, Any] = {
        "responseMimeType": "application/json",
        "responseSchema": GEMINI_RECIPE_SCHEMA,
    }
    if thinking_level in ("LOW", "MEDIUM", "HIGH", "XHIGH") and (
        "gemini-4" in model or "gemini-3" in model
    ):
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}

    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = int((time.monotonic() - started) * 1000)
    usage = body.get("usageMetadata") or {}
    llm_logger.info(
        "Gemini parsed recipe model=%s thinking=%s elapsed_ms=%d prompt_tokens=%s output_tokens=%s",
        model,
        thinking_level or "default",
        elapsed_ms,
        usage.get("promptTokenCount"),
        usage.get("candidatesTokenCount"),
    )
    text = _extract_gemini_text(body)
    parsed = _normalize_llm_recipe(_parse_llm_json(text))
    parsed["parser_used"] = f"Gemini ({model})"
    return parsed


def _call_openai(prompt: str, api_key: str) -> Optional[Dict[str, Any]]:
    model = os.environ.get("OPENAI_MODEL", "gpt-5-nano").strip() or "gpt-5-nano"
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You output only valid JSON."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = int((time.monotonic() - started) * 1000)
    usage = body.get("usage") or {}
    llm_logger.info(
        "OpenAI parsed recipe model=%s elapsed_ms=%d prompt_tokens=%s output_tokens=%s",
        model,
        elapsed_ms,
        usage.get("prompt_tokens"),
        usage.get("completion_tokens"),
    )
    text = body["choices"][0]["message"]["content"]
    parsed = _normalize_llm_recipe(_parse_llm_json(text))
    parsed["parser_used"] = f"OpenAI ({model})"
    return parsed


def _log_llm_error(provider: str, exc: Exception) -> None:
    if isinstance(exc, urllib.error.HTTPError):
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        llm_logger.error("%s API HTTP %s: %s", provider, exc.code, detail)
    else:
        llm_logger.error("%s API call failed: %s", provider, exc)


def parse_recipe(
    caption: str,
    transcript: str = "",
    extra_notes: str = "",
    author_name: str = "",
) -> Dict[str, Any]:
    """Structure raw TikTok text into a HomeView-ready recipe using LLM if configured, else heuristic."""
    has_text = any((caption.strip(), transcript.strip(), extra_notes.strip()))
    if has_text:
        prompt = _build_llm_prompt(caption, transcript, extra_notes, author_name)
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if gemini_key:
            try:
                result = _call_gemini(prompt, gemini_key)
                if result:
                    return result
            except Exception as exc:
                _log_llm_error("Gemini", exc)

        openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if openai_key:
            try:
                result = _call_openai(prompt, openai_key)
                if result:
                    return result
            except Exception as exc:
                _log_llm_error("OpenAI", exc)

    llm_logger.info("Using deterministic fallback parser")
    return deterministic_parse_recipe(
        caption=caption,
        transcript=transcript,
        extra_notes=extra_notes,
        author_name=author_name,
    )


def build_homeview_json_ld(recipe: Dict[str, Any], page_url: str) -> Dict[str, Any]:
    """Build Schema.org Recipe JSON-LD specifically formatted for Apple HomeView Safari."""
    json_ld: Dict[str, Any] = {
        "@context": "https://schema.org/",
        "@type": "Recipe",
        "name": recipe.get("name") or "TikTok Recipe",
        "description": recipe.get("description") or "",
        "recipeIngredient": [
            str(ing).strip() for ing in recipe.get("ingredients", []) if str(ing).strip()
        ],
        "recipeInstructions": [],
    }

    if page_url:
        json_ld["mainEntityOfPage"] = {"@type": "WebPage", "@id": page_url}

    if recipe.get("thumbnail_url"):
        json_ld["image"] = [recipe["thumbnail_url"]]

    if recipe.get("author_name"):
        author_obj: Dict[str, Any] = {"@type": "Person", "name": recipe["author_name"]}
        if recipe.get("author_url"):
            author_obj["url"] = recipe["author_url"]
        json_ld["author"] = author_obj

    if recipe.get("created_at"):
        json_ld["datePublished"] = str(recipe["created_at"])[:10]

    for field, schema_key in (
        ("prep_time", "prepTime"),
        ("cook_time", "cookTime"),
        ("total_time", "totalTime"),
        ("recipe_yield", "recipeYield"),
        ("category", "recipeCategory"),
        ("cuisine", "recipeCuisine"),
    ):
        val = (recipe.get(field) or "").strip()
        if val:
            json_ld[schema_key] = val

    for idx, step in enumerate(recipe.get("instructions", []), start=1):
        if isinstance(step, dict):
            text = (step.get("text") or "").strip()
            name = (step.get("name") or f"Step {idx}").strip()
        else:
            text = str(step).strip()
            name = f"Step {idx}"
        if text:
            step_obj: Dict[str, Any] = {
                "@type": "HowToStep",
                "name": name,
                "text": text,
            }
            if page_url:
                step_obj["url"] = f"{page_url}#step-{idx}"
            json_ld["recipeInstructions"].append(step_obj)

    return json_ld


SHARE_TOKEN_FIELDS = (
    "id",
    "source_url",
    "canonical_url",
    "author_name",
    "author_url",
    "thumbnail_url",
    "name",
    "description",
    "prep_time",
    "cook_time",
    "total_time",
    "recipe_yield",
    "category",
    "cuisine",
    "ingredients",
    "instructions",
    "extraction_source",
    "created_at",
)


def encode_recipe_token(recipe: Dict[str, Any]) -> str:
    """Encode a recipe dictionary into a compact URL-safe compressed token (no DB required)."""
    compact = {k: recipe[k] for k in SHARE_TOKEN_FIELDS if recipe.get(k)}
    raw_bytes = json.dumps(compact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compressed = zlib.compress(raw_bytes, level=9)
    return base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=")


def decode_recipe_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode a recipe token from ?d=... back into a normalized recipe dict."""
    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > 16000:
        return None
    try:
        padding = "=" * (-len(cleaned) % 4)
        compressed = base64.urlsafe_b64decode(cleaned + padding)
        raw_bytes = zlib.decompress(compressed, bufsize=65536)
        if len(raw_bytes) > 65536:
            return None
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict) or not data.get("name"):
            return None
        return {
            "id": str(data.get("id") or ""),
            "source_url": str(data.get("source_url") or ""),
            "canonical_url": str(data.get("canonical_url") or data.get("source_url") or ""),
            "author_name": str(data.get("author_name") or ""),
            "author_url": str(data.get("author_url") or ""),
            "thumbnail_url": str(data.get("thumbnail_url") or ""),
            "name": str(data.get("name") or "TikTok Recipe"),
            "description": str(data.get("description") or ""),
            "prep_time": str(data.get("prep_time") or ""),
            "cook_time": str(data.get("cook_time") or ""),
            "total_time": str(data.get("total_time") or ""),
            "recipe_yield": str(data.get("recipe_yield") or ""),
            "category": str(data.get("category") or ""),
            "cuisine": str(data.get("cuisine") or ""),
            "ingredients": list(data.get("ingredients") or []),
            "instructions": list(data.get("instructions") or []),
            "raw_caption": "",
            "raw_transcript": "",
            "extraction_source": str(data.get("extraction_source") or ""),
            "created_at": str(data.get("created_at") or ""),
        }
    except Exception:
        return None
