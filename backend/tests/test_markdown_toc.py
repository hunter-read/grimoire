"""The table of contents of a Markdown book, read from its headings."""
import os
import tempfile
import time
import uuid

import pytest
from sqlalchemy import text

from backend.config import SessionLocal
from backend.indexer import index_book_text
from backend.models import Book
from backend.tests.conftest import make_book, make_game_system
from backend.text.markdown_toc import markdown_toc, page_headings


@pytest.mark.parametrize(
    "page, expected",
    [
        ("# Spells\n\n### Fire ###", [(1, "Spells"), (3, "Fire")]),
        ("Spells\n===\n\nFire\n---", [(1, "Spells"), (2, "Fire")]),
        ("```\n# comment\n```\n\n#hashtag\n\n    # code", []),
        # Rules and lists, not underlined titles.
        ("text\n\n---\n\n- item\n---\n\n| a |\n---\n\none\ntwo\n---", []),
        ("## **Bold** _it_ [link](https://a.test) `code`", [(2, "Bold it link code")]),
        (r"## 2 \* snake_case \# 1", [(2, "2 * snake_case # 1")]),
        ("# A &amp; B [text][ref] [wiki](https://a.test/x_(y))", [(1, "A & B text wiki")]),
        ("One\n---\nTwo\n---\n\n---\n---\n\n</div>\n---", [(2, "One"), (2, "Two")]),
        ("# Cats&notes &#38; &copy;", [(1, "Cats&notes & ©")]),
        ("* * *\nOne\n===\n___\nTwo\n---\n\n- - -\n---", [(1, "One"), (2, "Two")]),
        ("One\r\n===\r\n\r\n## Two\r\n", [(1, "One"), (2, "Two")]),
        ("# One<br/>Two\n\n# ![](x.png)", [(1, "One Two")]),
    ],
)
def test_page_headings(page, expected):
    assert page_headings(page) == expected


@pytest.mark.parametrize("run", ["_", "*", "[", "[a](", "`", "\\\\", "<br ", "&", "&a"])
def test_a_long_run_of_marks_is_read_quickly(run):
    started = time.perf_counter()
    page_headings("# a" + run * 50_000 + "b")
    page_headings("* " * 50_000 + "b\n===\n" + "_" * 50_000 + "b\n---")
    assert time.perf_counter() - started < 2


def _shape(toc):
    return [(e["title"], e["page"], e["position"], _shape(e["children"])) for e in toc]


def test_nesting_keeps_a_skipped_level_and_numbers_each_page():
    toc = markdown_toc([(1, "# A\n\n### Deep\n\n## B"), (2, "## C\n\n# D")])
    assert _shape(toc) == [
        ("A", 1, 0, [("Deep", 1, 1, []), ("B", 1, 2, []), ("C", 2, 0, [])]),
        ("D", 2, 1, []),
    ]


def test_frontmatter_is_not_a_heading_but_rules_around_one_are_kept():
    assert _shape(markdown_toc([(1, "---\ntitle: Spells\n---\n\n# A")])) == [("A", 1, 0, [])]
    assert _shape(markdown_toc([(1, "---\n\n# A\n\n---")])) == [("A", 1, 0, [])]
    assert _shape(markdown_toc([(1, "---\nHi\n# A\n\n---")])) == [("A", 1, 0, [])]
    assert _shape(markdown_toc([(1, "---\nHi\n\n# A")])) == [("A", 1, 0, [])]


def _md_book(content=None, mime_type="text/markdown"):
    path = f"/nonexistent/{uuid.uuid4().hex}.md"
    if content is not None:
        path = os.path.join(tempfile.mkdtemp(), "book.md")
        with open(path, "w", newline="") as f:
            f.write(content)
    return make_book(
        system_id=make_game_system(name=f"MD {uuid.uuid4().hex[:6]}").id,
        title="Notes",
        filename=os.path.basename(path),
        filepath=path,
        mime_type=mime_type,
        page_count=1,
    )


def test_endpoint_reads_the_file_until_it_is_indexed(client, admin_headers):
    book = _md_book("# From file\r\n\r\n## Part")
    url = f"/api/books/{book.id}/toc"
    toc = client.get(url, headers=admin_headers).json()["toc"]
    assert _shape(toc) == [("From file", 1, 0, [("Part", 1, 1, [])])]

    with SessionLocal() as db:
        for number, content in ((2, "# Second"), (1, "# First")):
            db.execute(
                text("INSERT INTO book_pages (book_id, page_number, content) VALUES (:b, :n, :c)"),
                {"b": book.id, "n": number, "c": content},
            )
        db.commit()
    toc = client.get(url, headers=admin_headers).json()["toc"]
    assert _shape(toc) == [("First", 1, 0, []), ("Second", 2, 0, [])]


def test_indexing_again_replaces_the_old_pages():
    book_id = _md_book("# One\r\n\r\n" + "word " * 1000 + "\r\n\r\n# Two").id
    with SessionLocal() as db:
        db.execute(
            text("INSERT INTO book_pages (book_id, page_number, content) VALUES (:b, 1, 'old')"),
            {"b": book_id},
        )
        book = db.get(Book, book_id)
        assert index_book_text(book, "", db)
        rows = db.execute(
            text("SELECT page_number, content FROM book_pages WHERE book_id = :b ORDER BY 1"),
            {"b": book_id},
        ).fetchall()
        assert [n for n, _ in rows] == [1, 2, 3] and book.page_count == 3
        assert rows[0][1] == "# One"


def test_endpoint_404s_for_a_lost_file_and_other_text(client, admin_headers):
    for book in (_md_book(), _md_book("# Not Markdown", mime_type="text/plain")):
        assert client.get(f"/api/books/{book.id}/toc", headers=admin_headers).status_code == 404
