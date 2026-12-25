"""Unit tests for the incremental streaming JSON-action parser."""

from freefall.llm.parser import IncrementalActionParser


def test_incremental_streaming_emits_before_completion():
    parser = IncrementalActionParser()
    chunks = [
        '{"op":"click_',
        'id","id":14}\n{"op":',
        '"type","text":"hello \\"world\\"","enter":true}',
        '\n{"op":"done","summary":"ok"}',
    ]

    assert parser.feed(chunks[0]) == []

    first = parser.feed(chunks[1])
    assert first == [{"op": "click_id", "id": 14}]

    second = parser.feed(chunks[2])
    assert second == [{"op": "type", "text": 'hello "world"', "enter": True}]

    third = parser.feed(chunks[3])
    assert third == [{"op": "done", "summary": "ok"}]
    assert parser.finish() == []


def test_strips_think_blocks_across_chunks():
    parser = IncrementalActionParser()
    assert parser.feed("<thi") == []
    assert parser.feed('nk>Let me think {"op":"click","x":1,"y":1} wait no</th') == []
    out = parser.feed('ink>\n{"op":"open_app","name":"calc"}')
    assert out == [{"op": "open_app", "name": "calc"}]


def test_handles_wrapper_and_markdown_fences():
    parser = IncrementalActionParser()
    text = '```json\n{"actions":[{"action":"hotkey","keys":"ctrl+l"},{"op":"type","text":"openai.com"}]}\n```'
    out = parser.feed(text) + parser.finish()
    assert out == [
        {"op": "hotkey", "keys": "ctrl+l"},
        {"op": "type", "text": "openai.com"},
    ]
