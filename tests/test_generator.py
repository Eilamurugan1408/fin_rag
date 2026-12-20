import pytest
from finsight.query import generator


@pytest.fixture(autouse=True)
def force_mock_mode(monkeypatch):
    """Every test in this module exercises the deterministic mock-mode path,
    regardless of whether a real OPENAI_API_KEY is configured locally."""
    monkeypatch.setattr(generator, "MOCK_MODE", True)


def test_build_messages_includes_system_prompt_and_context(chunk_factory):
    chunks = [chunk_factory("c1", "Revenue grew 10%.", ticker="AAPL", year=2024, form_type="10-K", page=5)]
    messages = generator._build_messages("What was revenue growth?", chunks)

    assert messages[0]["role"] == "system"
    assert "Insufficient data in index." in messages[0]["content"]

    assert messages[1]["role"] == "user"
    assert "Revenue grew 10%." in messages[1]["content"]
    assert "[Source: 1]" in messages[1]["content"]
    assert "AAPL 2024 10-K, Page 5" in messages[1]["content"]
    assert "What was revenue growth?" in messages[1]["content"]


def test_build_mock_answer_cites_every_chunk(chunk_factory):
    chunks = [
        chunk_factory("c1", "First fact. Extra detail.", ticker="AAPL", year=2024, form_type="10-K", page=3),
        chunk_factory("c2", "Second fact. More detail.", ticker="AAPL", year=2024, form_type="10-K", page=7),
    ]
    answer = generator._build_mock_answer("What are the key facts?", chunks)

    assert "First fact. Extra detail. [Source: 1]" in answer
    assert "Second fact. More detail. [Source: 2]" in answer


def test_build_mock_answer_caps_at_four_chunks(chunk_factory):
    chunks = [chunk_factory(f"c{i}", f"Fact number {i}.", page=i) for i in range(10)]
    answer = generator._build_mock_answer("query", chunks)

    # Only the first 4 retrieved chunks are summarized into the mock answer.
    assert answer.count("[Source:") == 4


def test_generate_answer_mock_mode_no_chunks_returns_grounding_fallback():
    assert generator.generate_answer("anything", []) == "Insufficient data in index."


def test_generate_answer_mock_mode_with_chunks(chunk_factory):
    chunks = [chunk_factory("c1", "Cash flow was strong.", page=2)]
    answer = generator.generate_answer("How was cash flow?", chunks)

    assert "MOCK RESPONSE" in answer
    assert "[Source: 1]" in answer


def test_generate_answer_stream_mock_mode_reassembles_to_same_text(chunk_factory):
    chunks = [chunk_factory("c1", "Operating margin improved.", page=9)]

    full_answer = generator.generate_answer("query", chunks)
    streamed = "".join(generator.generate_answer_stream("query", chunks)).strip()

    assert streamed == full_answer


def test_generate_answer_stream_mock_mode_no_chunks_yields_fallback():
    deltas = list(generator.generate_answer_stream("anything", []))
    assert deltas == ["Insufficient data in index."]
