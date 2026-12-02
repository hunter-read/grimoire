"""Entries that sort the same come back in one fixed order, whatever order the
database returned them in, so paging never repeats or skips one."""
import itertools

from backend.services.characters.catalog_query import CatalogRow, sort_entries


def _row(entry_id: str, origin: str = "srd", name: str = "Same", **data) -> CatalogRow:
    return CatalogRow(
        id=f"{origin}:{entry_id}",
        entry_id=entry_id,
        source="srd",
        name=name,
        data={"name": name, **data},
        content_type="spell",
        schema_id="s",
        origin=origin,
    )


ROWS = [_row("b"), _row("a"), _row("a", origin="other"), _row("c", level=1)]


def test_ties_sort_the_same_from_any_starting_order():
    for fields in ([], ["meta"], ["level", "name"]):
        orders = {
            tuple(r.id for r in sort_entries(list(start), fields))
            for start in itertools.permutations(ROWS)
        }
        assert len(orders) == 1, fields


def test_the_sort_fields_still_come_first():
    rows = [_row("z", name="Alpha"), _row("a", name="Beta")]
    assert [r.entry_id for r in sort_entries(rows, [])] == ["z", "a"]
