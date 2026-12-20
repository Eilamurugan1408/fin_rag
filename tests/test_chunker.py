from unittest.mock import MagicMock

from finsight.ingestion.chunker import chunk_text
from finsight.ingestion.parser import parse_document


def words(n, prefix="word"):
    return " ".join(f"{prefix}{i}" for i in range(n))


def test_pdf_chunks_preserve_page_boundaries_and_skip_blank_pages(tmp_path, monkeypatch):
    from finsight.ingestion import parser

    path = tmp_path / "transcript.pdf"
    path.touch()
    pdf = MagicMock()
    pdf.__enter__.return_value.pages = [
        MagicMock(extract_text=lambda: "Revenue grew.\nMargins improved."),
        MagicMock(extract_text=lambda: None),
        MagicMock(extract_text=lambda: "Operating cash flow increased."),
    ]
    monkeypatch.setattr(parser.pdfplumber, "open", lambda _path: pdf)

    chunks = chunk_text(parse_document(str(path)), "AAPL", "TRANSCRIPT", 2024, "DOC1")

    assert [(chunk["page"], chunk["text"]) for chunk in chunks] == [
        (1, "Revenue grew. Margins improved."),
        (3, "Operating cash flow increased."),
    ]


def test_empty_text_yields_no_chunks():
    assert chunk_text("", ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1") == []


def test_short_text_yields_single_chunk():
    text = words(50)
    chunks = chunk_text(text, ticker="aapl", form_type="10-k", year=2024, doc_id="DOC1")
    assert len(chunks) == 1
    assert chunks[0]["id"] == "DOC1_chunk_0"
    assert chunks[0]["text"] == text
    # ticker/form_type are normalized to uppercase regardless of input casing
    assert chunks[0]["ticker"] == "AAPL"
    assert chunks[0]["form_type"] == "10-K"


def test_paragraphs_split_into_multiple_chunks_when_exceeding_target():
    # Three 300-word paragraphs with a 400-word target: para1 alone fits (300),
    # para2 pushes the running total to 600 > 400, so it flushes chunk 0 and starts chunk 1.
    paragraphs = [words(300, prefix=f"p{i}_w") for i in range(3)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1", target_words=400, overlap_paragraphs=0)

    assert len(chunks) >= 2
    # No paragraph's content should ever disappear across the split.
    combined = "\n\n".join(c["text"] for c in chunks)
    for p in paragraphs:
        assert p in combined


def test_overlap_paragraphs_carried_into_next_chunk():
    paragraphs = [words(250, prefix=f"p{i}_w") for i in range(3)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1", target_words=400, overlap_paragraphs=1)

    assert len(chunks) >= 2
    # The last paragraph of chunk 0 should reappear at the start of chunk 1 (1-paragraph overlap).
    first_chunk_paragraphs = chunks[0]["text"].split("\n\n")
    second_chunk_paragraphs = chunks[1]["text"].split("\n\n")
    assert first_chunk_paragraphs[-1] == second_chunk_paragraphs[0]


def test_chunk_indices_are_sequential():
    paragraphs = [words(300, prefix=f"p{i}_w") for i in range(4)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1", target_words=400, overlap_paragraphs=0)

    assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))
    assert [c["id"] for c in chunks] == [f"DOC1_chunk_{i}" for i in range(len(chunks))]


def test_page_markers_are_stripped_and_tracked():
    text = "--- PAGE 1 ---\n\nFirst page content here.\n\n--- PAGE 2 ---\n\nSecond page content here."

    chunks = chunk_text(text, ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1", target_words=400, overlap_paragraphs=0)

    combined = "\n\n".join(c["text"] for c in chunks)
    assert "--- PAGE" not in combined
    assert "First page content here." in combined
    assert "Second page content here." in combined
    # Both paragraphs are small enough to land in a single flushed chunk, whose page
    # reflects whatever page marker was most recently seen at flush time.
    assert chunks[-1]["page"] == 2


def test_blank_paragraphs_are_skipped():
    text = "First paragraph.\n\n\n\n   \n\nSecond paragraph."
    chunks = chunk_text(text, ticker="AAPL", form_type="10-K", year=2024, doc_id="DOC1")
    assert len(chunks) == 1
    assert chunks[0]["text"] == "First paragraph.\n\nSecond paragraph."
