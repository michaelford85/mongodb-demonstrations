"""Fixture-based tests for the MCP find response parser.

Fixtures mirror the actual wire formats emitted by mongodb-mcp-server 3.4.0:
- structuredContent with documents + queryResultsCount
- untrusted-data wrapper text with a UUID tag pair
- "indeterminable number of documents" when the count step times out
"""

from types import SimpleNamespace

from bench.parser import parse_find_response


def _result(content_texts, structured=None):
    content = [SimpleNamespace(text=t) for t in content_texts]
    return SimpleNamespace(content=content, structuredContent=structured)


SUMMARY = (
    'Query on collection "routing_rules" resulted in 7 documents. '
    "Returning 2 documents."
)

WRAPPED = [
    SUMMARY,
    "<untrusted-user-data-6f2a1b3c-0000-4000-8000-aaaaaaaaaaaa>\n"
    '[{"_id": "a", "accountId": "acct1"}, {"_id": "b", "accountId": "acct1"}]\n'
    "</untrusted-user-data-6f2a1b3c-0000-4000-8000-aaaaaaaaaaaa>",
]


def test_parses_structured_content_first():
    result = _result(WRAPPED, structured={
        "documents": [{"_id": "a"}, {"_id": "b"}],
        "queryResultsCount": 7,
        "appliedLimits": [],
    })
    parsed = parse_find_response(result)
    assert parsed.parsed_from == "structuredContent"
    assert parsed.doc_count if hasattr(parsed, "doc_count") else len(parsed.documents) == 2
    assert parsed.total_count == 7
    assert parsed.returned == 2


def test_parses_untrusted_wrapper():
    parsed = parse_find_response(_result(WRAPPED))
    assert parsed.parsed_from == "untrusted_wrapper"
    assert len(parsed.documents) == 2
    assert parsed.documents[0]["accountId"] == "acct1"
    assert parsed.total_count == 7
    assert parsed.returned == 2


def test_parses_indeterminable_count():
    summary = (
        'Query on collection "routing_rules" resulted in indeterminable number '
        "of documents. Returning 2 documents."
    )
    wrapped = [
        summary,
        "<untrusted-user-data-6f2a1b3c-0000-4000-8000-aaaaaaaaaaaa>\n"
        '[{"_id": "a"}]\n'
        "</untrusted-user-data-6f2a1b3c-0000-4000-8000-aaaaaaaaaaaa>",
    ]
    parsed = parse_find_response(_result(wrapped))
    assert parsed.total_count is None
    assert len(parsed.documents) == 1


def test_parses_summary_line_only():
    parsed = parse_find_response(_result([SUMMARY]))
    assert parsed.parsed_from == "summary_line"
    assert parsed.total_count == 7
    assert parsed.returned == 2
    assert parsed.documents == []


def test_raw_text_length_reported():
    parsed = parse_find_response(_result(WRAPPED))
    assert parsed.raw_text == "\n".join(WRAPPED)
    assert len(parsed.raw_text) > len(SUMMARY)


def test_unrecognized_format_raises():
    import pytest

    with pytest.raises(ValueError):
        parse_find_response(_result(["completely different text"]))
