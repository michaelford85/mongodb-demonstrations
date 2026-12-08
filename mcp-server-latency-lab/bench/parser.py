"""Robust parsing of MCP `find` tool responses for mongodb-mcp-server 3.4.0.

Verified against the installed package
(node_modules/@mongodb-js/mcp-tools-mongodb/dist/tools/read/find.js and
@mongodb-js/mcp-core/dist/toolBase.js):

- When the untrusted-data wrapper is on (the default), content is two text
  blocks: [0] a human summary line, [1] the documents joined inside
  <untrusted-user-data-<uuid>> ... </untrusted-user-data-<uuid>> tags.
- The summary line reads:
    Query on collection "X" resulted in N documents. Returning M documents...
  N is the total match count (the tool runs an unlimited countDocuments in
  parallel with the cursor); it is "indeterminable number of" when the count
  step timed out or failed.
- structuredContent (when the client supports it) carries
  { documents, queryResultsCount?, appliedLimits } directly.
"""

from __future__ import annotations

import json
import re

_UNTRUSTED_TAG_RE = re.compile(
    r"<untrusted-user-data-[0-9a-f-]+>(.*?)</untrusted-user-data-[0-9a-f-]+>", re.DOTALL
)
_SUMMARY_RE = re.compile(
    r'Query on collection "(?P<collection>[^"]+)" resulted in '
    r"(?P<count>indeterminable number of|\d+) documents\. "
    r"Returning (?P<returned>\d+) documents",
    re.DOTALL,
)


class FindResponse:
    def __init__(self, documents: list, total_count: int | None, returned: int | None,
                 raw_text: str, parsed_from: str):
        self.documents = documents
        self.total_count = total_count
        self.returned = returned
        self.raw_text = raw_text
        self.parsed_from = parsed_from

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"FindResponse(docs={len(self.documents)}, total={self.total_count}, "
            f"returned={self.returned}, bytes={len(self.raw_text)}, from={self.parsed_from})"
        )


def parse_find_response(result) -> FindResponse:
    """Parse a CallToolResult from the MCP `find` tool.

    Prefers structuredContent, falls back to the untrusted-data text wrapper,
    and finally to the raw summary line alone.
    """
    raw_texts = []
    structured = getattr(result, "structuredContent", None)
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            raw_texts.append(text)
    raw_text = "\n".join(raw_texts)

    if structured is not None and isinstance(structured, dict) and "documents" in structured:
        return FindResponse(
            documents=structured.get("documents", []),
            total_count=structured.get("queryResultsCount"),
            returned=len(structured.get("documents", [])),
            raw_text=raw_text,
            parsed_from="structuredContent",
        )

    for match in _UNTRUSTED_TAG_RE.finditer(raw_text):
        inner = match.group(1).strip()
        if not inner:
            continue
        try:
            documents = json.loads(inner)
        except json.JSONDecodeError:
            continue
        if isinstance(documents, list):
            summary = _SUMMARY_RE.search(raw_text)
            total = None
            if summary and summary.group("count") != "indeterminable number of":
                total = int(summary.group("count"))
            return FindResponse(
                documents=documents,
                total_count=total,
                returned=len(documents),
                raw_text=raw_text,
                parsed_from="untrusted_wrapper",
            )

    summary = _SUMMARY_RE.search(raw_text)
    if summary:
        total = None
        if summary.group("count") != "indeterminable number of":
            total = int(summary.group("count"))
        return FindResponse(
            documents=[],
            total_count=total,
            returned=int(summary.group("returned")),
            raw_text=raw_text,
            parsed_from="summary_line",
        )

    raise ValueError(f"Unrecognized find response format: {raw_text[:200]!r}")
