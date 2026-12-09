"""TikTok video metadata, caption, and subtitle/transcript extraction.

Combines multiple extraction layers so recipes can be fetched without a gated
TikTok Research/Display API key, while supporting optional third-party
transcript APIs or yt-dlp when available:
1. Official TikTok oEmbed API (public, no key required)
2. Direct TikTok webpage JSON rehydration + WebVTT/SRT subtitle track fetch
3. Optional yt-dlp binary fallback (if installed)
4. Optional third-party transcript API (Supadata or Social Fetch)
"""

import hashlib
import html
import http.cookiejar
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple


logger = logging.getLogger("tiktok")


BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ALLOWED_TIKTOK_DOMAINS = (
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
)


class TikTokFetchError(Exception):
    """Raised when a TikTok URL is invalid or could not be fetched."""


def is_allowed_tiktok_host(hostname: Optional[str]) -> bool:
    """Return True if hostname belongs to TikTok."""
    if not hostname:
        return False
    host = hostname.lower().rstrip(".")
    return host in ALLOWED_TIKTOK_DOMAINS or host.endswith(".tiktok.com")


def validate_tiktok_url(raw_url: str) -> str:
    """Validate and normalize a pasted TikTok URL, preventing non-TikTok SSRF."""
    cleaned = (raw_url or "").strip()
    if not cleaned:
        raise TikTokFetchError("Please paste a TikTok video link.")

    if not re.match(r"^https?://", cleaned, re.IGNORECASE):
        cleaned = "https://" + cleaned

    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise TikTokFetchError("Only http and https links are supported.")
    if parsed.username or parsed.password:
        raise TikTokFetchError("Invalid URL format.")
    if not is_allowed_tiktok_host(parsed.hostname):
        raise TikTokFetchError(
            "Please paste a valid TikTok link (for example tiktok.com or vm.tiktok.com)."
        )
    return cleaned


class _TikTokRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Ensure redirects stay on TikTok domains."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        absolute = urllib.parse.urljoin(req.full_url, newurl)
        parsed = urllib.parse.urlparse(absolute)
        if not is_allowed_tiktok_host(parsed.hostname):
            raise TikTokFetchError("Redirected away from TikTok; aborted for safety.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(jar),
        _TikTokRedirectHandler(),
    )


def _http_get_text(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 12,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> Tuple[str, str]:
    req_headers = {
        "User-Agent": BROWSER_USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    active_opener = opener or _build_opener()
    with active_opener.open(req, timeout=timeout) as resp:
        final_url = resp.geturl()
        charset = resp.headers.get_content_charset() or "utf-8"
        body = resp.read().decode(charset, errors="replace")
    return body, final_url


def resolve_canonical_url(url: str, opener: Optional[urllib.request.OpenerDirector] = None) -> str:
    """Resolve short links (vm.tiktok.com, vt.tiktok.com, /t/) to canonical video URLs."""
    validated = validate_tiktok_url(url)
    parsed = urllib.parse.urlparse(validated)
    needs_resolution = (
        parsed.hostname in ("vm.tiktok.com", "vt.tiktok.com")
        or parsed.path.startswith("/t/")
    )
    if not needs_resolution:
        # Strip noisy tracking query parameters from canonical video URLs
        clean_parsed = parsed._replace(query="", fragment="")
        return urllib.parse.urlunparse(clean_parsed)

    try:
        _, final_url = _http_get_text(validated, timeout=10, opener=opener)
        final_parsed = urllib.parse.urlparse(final_url)
        if is_allowed_tiktok_host(final_parsed.hostname):
            return urllib.parse.urlunparse(final_parsed._replace(query="", fragment=""))
    except Exception:
        pass
    return validated


def extract_tiktok_id(url_or_id: str) -> str:
    """Extract the numeric TikTok video/photo ID from a URL, or return normalized input."""
    cleaned = (url_or_id or "").strip()
    if re.fullmatch(r"\d{8,25}", cleaned):
        return cleaned
    match = re.search(r"/(?:video|photo|v)/(\d{8,25})(?:\.html)?(?:/|\?|$)", cleaned)
    if match:
        return match.group(1)
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme and parsed.netloc:
        return urllib.parse.urlunparse(parsed._replace(query="", fragment=""))
    return cleaned


def hash_tiktok_id(url_or_id: str) -> str:
    """Return a deterministic 16-character SHA-256 hex hash of the TikTok ID."""
    tiktok_id = extract_tiktok_id(url_or_id)
    return hashlib.sha256(tiktok_id.encode("utf-8")).hexdigest()[:16]


def fetch_oembed(url: str) -> Dict[str, Any]:
    """Fetch public video metadata from TikTok's official oEmbed API."""
    endpoint = "https://www.tiktok.com/oembed?url=" + urllib.parse.quote(url, safe="")
    body, _ = _http_get_text(endpoint, headers={"Accept": "application/json"}, timeout=10)
    data = json.loads(body)
    return {
        "title": (data.get("title") or "").strip(),
        "author_name": (data.get("author_name") or "").strip(),
        "author_url": (data.get("author_url") or "").strip(),
        "thumbnail_url": (data.get("thumbnail_url") or "").strip(),
        "html": data.get("html") or "",
    }


def parse_vtt_or_srt(raw_text: str) -> str:
    """Convert WebVTT, SRT, or TikTok JSON subtitle text into clean deduplicated spoken lines."""
    if not raw_text:
        return ""
    stripped_payload = raw_text.lstrip()
    if stripped_payload.startswith("{"):
        try:
            data = json.loads(stripped_payload)
            utterances = data.get("utterances") or data.get("events") or []
            if isinstance(utterances, list) and utterances:
                parts = []
                for item in utterances:
                    if isinstance(item, dict):
                        txt = (item.get("text") or "").strip()
                        if txt:
                            parts.append(txt)
                if parts:
                    return " ".join(parts)
        except json.JSONDecodeError:
            pass

    lines: List[str] = []
    seen = set()
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("WEBVTT") or stripped.startswith("NOTE"):
            continue
        if re.match(r"^\d+$", stripped):
            continue
        if "-->" in stripped:
            continue
        # Remove WebVTT inline cue tags like <c> or <00:00:01.000>
        cleaned = re.sub(r"<[^>]+>", "", stripped)
        cleaned = html.unescape(cleaned).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            lines.append(cleaned)
    return " ".join(lines)


def _extract_rehydration_item(page_html: str) -> Optional[Dict[str, Any]]:
    """Extract TikTok's itemStruct from __UNIVERSAL_DATA_FOR_REHYDRATION__ or SIGI_STATE."""
    universal_match = re.search(
        r'<script[^>]*id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
        page_html,
        re.DOTALL,
    )
    if universal_match:
        try:
            payload = json.loads(universal_match.group(1))
            default_scope = payload.get("__DEFAULT_SCOPE__", {})
            video_detail = default_scope.get("webapp.video-detail", {})
            item = video_detail.get("itemInfo", {}).get("itemStruct")
            if isinstance(item, dict):
                return item
        except json.JSONDecodeError:
            pass

    sigi_match = re.search(
        r'<script[^>]*id="SIGI_STATE"[^>]*>(.*?)</script>',
        page_html,
        re.DOTALL,
    )
    if sigi_match:
        try:
            payload = json.loads(sigi_match.group(1))
            item_module = payload.get("ItemModule", {})
            if isinstance(item_module, dict) and item_module:
                first_key = next(iter(item_module))
                item = item_module.get(first_key)
                if isinstance(item, dict):
                    return item
        except json.JSONDecodeError:
            pass

    return None


def _pick_caption_url(caption_infos: List[Dict[str, Any]]) -> Optional[str]:
    """Select the best available caption URL (preferring English WebVTT/SRT)."""
    if not caption_infos:
        return None
    scored: List[Tuple[int, str]] = []
    for info in caption_infos:
        url = info.get("url") or ""
        if not url:
            url_list = info.get("urlList") or info.get("UrlList") or []
            if isinstance(url_list, list) and url_list:
                url = url_list[0] or ""
        if not url:
            continue
        lang = (info.get("language") or info.get("languageCode") or info.get("lang") or "").lower()
        fmt = (info.get("format") or "").lower()
        score = 0
        if lang.startswith("en"):
            score += 10
        if "webvtt" in fmt or "vtt" in fmt:
            score += 3
        elif "srt" in fmt:
            score += 2
        scored.append((score, url))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[0][1]


def fetch_page_details(url: str) -> Dict[str, Any]:
    """Fetch TikTok page HTML and extract description, cover image, and native captions."""
    opener = _build_opener()
    page_html, final_url = _http_get_text(url, timeout=12, opener=opener)
    result: Dict[str, Any] = {
        "canonical_url": final_url.split("?")[0],
        "description": "",
        "author_name": "",
        "author_url": "",
        "thumbnail_url": "",
        "transcript": "",
    }

    item = _extract_rehydration_item(page_html)
    if item:
        if item.get("id"):
            result["tiktok_id"] = str(item["id"]).strip()
        result["description"] = (item.get("desc") or "").strip()
        author = item.get("author") or {}
        if isinstance(author, dict):
            unique_id = author.get("uniqueId") or ""
            result["author_name"] = (author.get("nickname") or unique_id).strip()
            if unique_id:
                result["author_url"] = f"https://www.tiktok.com/@{unique_id}"

        video = item.get("video") or {}
        if isinstance(video, dict):
            result["thumbnail_url"] = (
                video.get("originCover")
                or video.get("cover")
                or video.get("dynamicCover")
                or ""
            )
            cla_info = video.get("claInfo") or {}
            caption_infos = cla_info.get("captionInfos") or []
            if isinstance(caption_infos, list):
                caption_url = _pick_caption_url(caption_infos)
                if caption_url:
                    try:
                        sub_text, _ = _http_get_text(caption_url, timeout=10, opener=opener)
                        result["transcript"] = parse_vtt_or_srt(sub_text)
                    except Exception:
                        pass

    if not result["description"]:
        og_desc = re.search(
            r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']',
            page_html,
            re.IGNORECASE,
        )
        if og_desc:
            result["description"] = html.unescape(og_desc.group(1)).strip()

    if not result["thumbnail_url"]:
        og_img = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](.*?)["\']',
            page_html,
            re.IGNORECASE,
        )
        if og_img:
            result["thumbnail_url"] = html.unescape(og_img.group(1)).strip()

    return result


def fetch_with_ytdlp(url: str) -> Dict[str, Any]:
    """Use yt-dlp (if installed) to extract metadata and auto-captions without API keys."""
    ytdlp_bin = shutil.which("yt-dlp")
    if not ytdlp_bin:
        return {}

    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = [
            ytdlp_bin,
            "--skip-download",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            "en.*,en",
            "--sub-format",
            "vtt/srt",
            "--dump-single-json",
            "-o",
            os.path.join(tmpdir, "video.%(ext)s"),
            url,
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        try:
            info = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return {}

        transcript = ""
        for fname in sorted(os.listdir(tmpdir)):
            if fname.endswith((".vtt", ".srt")):
                with open(os.path.join(tmpdir, fname), "r", encoding="utf-8", errors="replace") as fh:
                    transcript = parse_vtt_or_srt(fh.read())
                if transcript:
                    break

        return {
            "description": (info.get("description") or info.get("title") or "").strip(),
            "author_name": (info.get("uploader") or info.get("creator") or "").strip(),
            "author_url": (info.get("uploader_url") or "").strip(),
            "thumbnail_url": (info.get("thumbnail") or "").strip(),
            "transcript": transcript,
        }


def fetch_third_party_transcript(url: str) -> str:
    """Optionally call Supadata or Social Fetch transcript API if keys are configured."""
    supadata_key = os.environ.get("SUPADATA_API_KEY", "").strip()
    if supadata_key:
        endpoint = (
            "https://api.supadata.ai/v1/transcript?url="
            + urllib.parse.quote(url, safe="")
            + "&text=true"
        )
        try:
            body, _ = _http_get_text(
                endpoint,
                headers={"x-api-key": supadata_key, "Accept": "application/json"},
                timeout=15,
            )
            data = json.loads(body)
            content = data.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                return " ".join(
                    seg.get("text", "").strip() for seg in content if isinstance(seg, dict)
                ).strip()
        except Exception:
            pass

    socialfetch_key = os.environ.get("SOCIALFETCH_API_KEY", "").strip()
    if socialfetch_key:
        endpoint = (
            "https://api.socialfetch.dev/v1/tiktok/videos/transcript?url="
            + urllib.parse.quote(url, safe="")
            + "&useAiFallback=true"
        )
        try:
            body, _ = _http_get_text(
                endpoint,
                headers={"x-api-key": socialfetch_key, "Accept": "application/json"},
                timeout=20,
            )
            data = json.loads(body)
            segments = data.get("segments") or []
            if isinstance(segments, list) and segments:
                return " ".join(
                    seg.get("text", "").strip() for seg in segments if isinstance(seg, dict)
                ).strip()
        except Exception:
            pass

    return ""


def fetch_tiktok_video(raw_url: str) -> Dict[str, Any]:
    """Fetch combined metadata, caption, and spoken transcript for a TikTok video URL."""
    validated_url = validate_tiktok_url(raw_url)
    canonical_url = resolve_canonical_url(validated_url)
    logger.info("Fetching TikTok URL: %s", canonical_url)

    sources_used: List[str] = []
    warnings: List[str] = []

    caption = ""
    transcript = ""
    author_name = ""
    author_url = ""
    thumbnail_url = ""
    tiktok_id = extract_tiktok_id(canonical_url)

    # Layer 1: Official TikTok oEmbed API
    try:
        oembed = fetch_oembed(canonical_url)
        if oembed.get("title"):
            caption = oembed["title"]
        author_name = oembed.get("author_name", "")
        author_url = oembed.get("author_url", "")
        thumbnail_url = oembed.get("thumbnail_url", "")
        sources_used.append("TikTok oEmbed API")
        logger.debug("oEmbed fetched caption_len=%d author=%s", len(caption), author_name)
    except Exception as exc:
        logger.warning("TikTok oEmbed failed for %s: %s", canonical_url, exc)
        warnings.append("TikTok oEmbed endpoint was unavailable for this link.")

    # Layer 2: Direct page rehydration JSON + native WebVTT subtitles
    try:
        page_data = fetch_page_details(canonical_url)
        canonical_url = page_data.get("canonical_url") or canonical_url
        if page_data.get("tiktok_id"):
            tiktok_id = page_data["tiktok_id"]
        elif not re.fullmatch(r"\d{8,25}", tiktok_id):
            tiktok_id = extract_tiktok_id(canonical_url)
        if page_data.get("description") and len(page_data["description"]) >= len(caption):
            caption = page_data["description"]
        if not author_name and page_data.get("author_name"):
            author_name = page_data["author_name"]
        if not author_url and page_data.get("author_url"):
            author_url = page_data["author_url"]
        if not thumbnail_url and page_data.get("thumbnail_url"):
            thumbnail_url = page_data["thumbnail_url"]
        if page_data.get("transcript"):
            transcript = page_data["transcript"]
            sources_used.append("TikTok Native Subtitles")
        elif page_data.get("description"):
            sources_used.append("TikTok Page Metadata")
        logger.debug(
            "Page scrape done desc_len=%d transcript_len=%d",
            len(page_data.get("description", "")),
            len(transcript),
        )
    except Exception as exc:
        logger.warning("TikTok page scrape failed for %s: %s", canonical_url, exc)
        warnings.append("Direct TikTok page metadata could not be scraped.")

    # Layer 3: yt-dlp fallback if caption or transcript is still missing
    if (not caption or not transcript) and shutil.which("yt-dlp"):
        try:
            yt_data = fetch_with_ytdlp(canonical_url)
            if yt_data:
                if not caption and yt_data.get("description"):
                    caption = yt_data["description"]
                if not transcript and yt_data.get("transcript"):
                    transcript = yt_data["transcript"]
                if not author_name and yt_data.get("author_name"):
                    author_name = yt_data["author_name"]
                if not thumbnail_url and yt_data.get("thumbnail_url"):
                    thumbnail_url = yt_data["thumbnail_url"]
                sources_used.append("yt-dlp")
                logger.debug("yt-dlp fallback succeeded transcript_len=%d", len(transcript))
        except Exception as exc:
            logger.warning("yt-dlp fallback failed: %s", exc)

    # Layer 4: Optional third-party transcript API when spoken transcript is still missing
    if not transcript and (
        os.environ.get("SUPADATA_API_KEY") or os.environ.get("SOCIALFETCH_API_KEY")
    ):
        ext_transcript = fetch_third_party_transcript(canonical_url)
        if ext_transcript:
            transcript = ext_transcript
            sources_used.append("Third-Party Transcript API")
            logger.debug("Third-party transcript fetched len=%d", len(transcript))

    logger.info(
        "TikTok fetch complete sources=%s caption_len=%d transcript_len=%d",
        sources_used,
        len(caption),
        len(transcript),
    )

    return {
        "tiktok_id": tiktok_id,
        "tiktok_hash": hash_tiktok_id(tiktok_id),
        "source_url": raw_url.strip(),
        "canonical_url": canonical_url,
        "author_name": author_name,
        "author_url": author_url,
        "thumbnail_url": thumbnail_url,
        "caption": caption,
        "transcript": transcript,
        "sources_used": sources_used,
        "warnings": warnings,
    }
