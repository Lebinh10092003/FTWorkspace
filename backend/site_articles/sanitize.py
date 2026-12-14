"""Allowlist HTML sanitizer for public website articles (no third-party deps)."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

ALLOWED_TAGS = {
    "p", "br", "hr", "h1", "h2", "h3", "h4", "mark", "sub", "sup", "colgroup", "col", "iframe", "strong", "b", "em", "i", "u", "s",
    "ul", "ol", "li", "blockquote", "a", "img", "figure", "figcaption",
    "table", "thead", "tbody", "tr", "th", "td", "code", "pre", "span", "div",
}

VOID_TAGS = {"br", "hr", "img", "col"}

ALLOWED_ATTRS = {
    "a": {"href", "title", "target", "rel", "download"},
    "iframe": {"src", "width", "height", "title", "allowfullscreen", "loading", "allow"},
    "col": {"span"},
    "div": {"data-youtube-video"},
    "img": {"src", "alt", "title", "width", "height", "loading"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}

GLOBAL_ATTRS = {"class", "style"}

# Chỉ cho phép một số thuộc tính style an toàn (giữ định dạng bài cũ).
ALLOWED_STYLE_PROPS = {
    "font-size", "font-weight", "font-style", "text-align", "text-decoration",
    "color", "background-color", "border-left", "border-color", "padding-left",
    "margin", "line-height", "list-style-type",
    "opacity", "border-top", "padding-top", "margin-top",
}

DROP_WITH_CONTENT = {"script", "style", "object", "embed", "form", "input", "button", "svg", "math"}

_SAFE_URL_SCHEMES = {"http", "https", "mailto", "tel"}


def _safe_url(value: str | None) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    lowered = value.lower()
    if lowered.startswith(("javascript:", "data:", "vbscript:")):
        return ""
    parsed = urlparse(value)
    if parsed.scheme and parsed.scheme.lower() not in _SAFE_URL_SCHEMES:
        return ""
    return value


def _clean_style(value: str | None) -> str:
    kept = []
    for decl in (value or "").split(";"):
        if ":" not in decl:
            continue
        prop, _, val = decl.partition(":")
        prop = prop.strip().lower()
        val = val.strip()
        if prop not in ALLOWED_STYLE_PROPS or not val:
            continue
        if re.search(r"expression|url\s*\(|javascript:", val, re.I):
            continue
        kept.append(f"{prop}: {val}")
    return "; ".join(kept)


_YOUTUBE_EMBED = re.compile(r"^https://(www\.)?(youtube\.com|youtube-nocookie\.com)/embed/[A-Za-z0-9_-]{6,20}(\?[A-Za-z0-9_=&%.-]*)?$")


def _safe_embed_src(value: str | None) -> str:
    """iframe chỉ được trỏ tới trình phát nhúng của YouTube."""
    value = (value or "").strip()
    return value if _YOUTUBE_EMBED.match(value) else ""


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._drop_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            self._drop_depth += 1
            return
        if self._drop_depth or tag not in ALLOWED_TAGS:
            return
        if tag == "iframe":
            src = _safe_embed_src(dict(attrs).get("src"))
            if not src:
                self._drop_depth += 1
                return
            self.out.append(
                f'<iframe src="{html.escape(src, quote=True)}" width="560" height="315" '
                'title="Video" loading="lazy" allowfullscreen></iframe>'
            )
            self._drop_depth += 1  # bỏ mọi nội dung bên trong iframe
            return
        parts = [tag]
        allowed = set(GLOBAL_ATTRS) | ALLOWED_ATTRS.get(tag, set())
        for name, value in attrs:
            name = (name or "").lower()
            if name.startswith("on") or name not in allowed:
                continue
            if name in {"href", "src"}:
                value = _safe_url(value)
                if not value:
                    continue
            if name == "style":
                value = _clean_style(value)
                if not value:
                    continue
            parts.append(f'{name}="{html.escape(str(value), quote=True)}"')
        if tag == "a" and 'target="_blank"' in " ".join(parts):
            if not any(p.startswith("rel=") for p in parts):
                parts.append('rel="noopener noreferrer"')
        self.out.append("<" + " ".join(parts) + ">")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() == "iframe":
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in DROP_WITH_CONTENT:
            if self._drop_depth:
                self._drop_depth -= 1
            return
        if tag == "iframe":
            if self._drop_depth:
                self._drop_depth -= 1
            return
        if self._drop_depth or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if self._drop_depth:
            return
        self.out.append(html.escape(data, quote=False))


def sanitize_html(raw: str) -> str:
    """Trả về HTML an toàn để hiển thị công khai (bỏ script/style/on*/javascript:)."""
    if not raw:
        return ""
    parser = _Sanitizer()
    parser.feed(str(raw))
    parser.close()
    return "".join(parser.out).strip()
