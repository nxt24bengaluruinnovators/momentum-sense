"""Any MCP server that exposes a search-like tool becomes a source. Configured in MCP_SOURCES_FILE
(default data/mcp_sources.json, {meta, rows} envelope; see data/mcp_sources.example.json).

Row fields:
  name, enabled, transport ("stdio" | "http"), command, args, env (stdio), url, headers (http),
  tool, arguments ({competitor} is expanded once per competitor when per_competitor is true),
  items_path (dotted path to the list in the tool result), fields (RawItem field -> dotted path in an item),
  channel (default social), tier (optional 1|2|3 override), official (bool), timeout (seconds)
${ENV_VAR} in env, headers, url and arguments is replaced from the environment, so secrets stay in .env.
The `mcp` package is imported only when an MCP source is actually polled.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re

from ..base import RawItem, SourceAdapter, SourceError, iso, parse_time
from ..domain import COMPETITOR_ALIASES

VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")


def expand_env(value):
    if isinstance(value, str):
        return VAR.sub(lambda m: os.environ.get(m.group(1), ""), value)
    if isinstance(value, dict):
        return {k: expand_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_env(v) for v in value]
    return value


def expand_competitor(value, competitor):
    if isinstance(value, str):
        return value.replace("{competitor}", competitor)
    if isinstance(value, dict):
        return {k: expand_competitor(v, competitor) for k, v in value.items()}
    if isinstance(value, list):
        return [expand_competitor(v, competitor) for v in value]
    return value


def dig(obj, path):
    if not path:
        return obj
    for part in str(path).split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def load_entries(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except ValueError:
        raise SourceError(f"{path.name} is not valid JSON") from None
    rows = data.get("rows", []) if isinstance(data, dict) else data
    return [r for r in rows if isinstance(r, dict) and r.get("name")]


async def _call_async(entry, tool, arguments):
    try:
        from mcp import ClientSession
    except ImportError:
        raise SourceError("the 'mcp' package is not installed (pip install mcp)") from None
    transport = entry.get("transport", "stdio")
    if transport == "stdio":
        from mcp import StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=entry["command"], args=expand_env(entry.get("args", [])),
                                       env={**os.environ, **expand_env(entry.get("env", {}))})
        ctx = stdio_client(params)
    elif transport == "http":
        from mcp.client.streamable_http import streamablehttp_client
        ctx = streamablehttp_client(expand_env(entry["url"]), headers=expand_env(entry.get("headers", {})))
    else:
        raise SourceError(f"unknown MCP transport: {transport}")
    async with ctx as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            res = await session.call_tool(tool, arguments)
    if getattr(res, "isError", False):
        raise SourceError(f"MCP tool {tool} returned an error")
    structured = getattr(res, "structuredContent", None)
    if structured is not None:
        return structured
    for c in getattr(res, "content", []) or []:
        text = getattr(c, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return {"items": [{"text": text}]}
    return {}


def _call_tool(entry, tool, arguments):
    """Patched in tests. Runs one MCP tool call to completion with a timeout."""
    timeout = float(entry.get("timeout", 60))
    try:
        return asyncio.run(asyncio.wait_for(_call_async(entry, tool, arguments), timeout))
    except asyncio.TimeoutError:
        raise SourceError(f"MCP source {entry.get('name')} timed out after {timeout:.0f}s") from None


class MCPSource(SourceAdapter):
    kind = "mcp"

    def __init__(self, cfg, store, entry):
        super().__init__(cfg, store)
        self.entry = entry
        self.name = f"mcp:{entry['name']}"

    def enabled(self):
        return bool(self.entry.get("enabled", True)) and self.cfg.live_enabled

    def fetch(self, since):
        e = self.entry
        args = expand_env(e.get("arguments", {}))
        calls = [(c, expand_competitor(args, c)) for c in COMPETITOR_ALIASES] if e.get("per_competitor") else [(None, args)]
        fields = e.get("fields", {})
        out = []
        for competitor, a in calls:
            result = _call_tool(e, e["tool"], a)
            items = dig(result, e.get("items_path"))
            if isinstance(items, dict):
                items = [items]
            for it in items or []:
                text = dig(it, fields.get("text", "text")) or ""
                pub = parse_time(dig(it, fields.get("published_at", "published_at")))
                if since and pub and pub <= since:
                    continue
                iid = dig(it, fields.get("id", "id")) or hashlib.sha1(json.dumps(it, sort_keys=True, default=str).encode()).hexdigest()[:16]
                imgs = dig(it, fields.get("image_urls", "image_urls")) or []
                raw = {"official": bool(e.get("official")), "location_hint": dig(it, fields.get("location", "location"))}
                if e.get("tier") in (1, 2, 3):
                    raw["tier"] = e["tier"]
                if e.get("official") and competitor:
                    raw["brand_hint"] = competitor
                out.append(RawItem(id=str(iid), source=self.name, channel=e.get("channel", "social"),
                                   url=dig(it, fields.get("url", "url")), author=dig(it, fields.get("author", "author")),
                                   published_at=iso(pub), title=dig(it, fields.get("title", "title")), text=str(text),
                                   image_urls=[imgs] if isinstance(imgs, str) else list(imgs), raw=raw))
                if len(out) >= self.cfg.max_items_per_source:
                    return out
        return out


def build(cfg, store):
    return [MCPSource(cfg, store, e) for e in load_entries(cfg.mcp_sources_file)]
