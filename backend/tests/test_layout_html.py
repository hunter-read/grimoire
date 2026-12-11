"""Tests for the layout directives that give a sheet pages and per-option boxes."""
import os
import re

import pytest

from backend.services.characters.layout_html import (
    ALLOWED_TAGS,
    DIRECTIVE_TAGS,
    LayoutHtmlError,
    parse_layout_html,
)


class TestPagesAndOptions:
    """Tabs for a multi-page sheet, and a checkbox per multiselect option."""

    def test_tabs_parse_with_their_titles(self):
        ast = parse_layout_html(
            '<g-tabs><g-tab title="Character"><p>one</p></g-tab>'
            '<g-tab title="Spells"><p>two</p></g-tab></g-tabs>'
        )
        tabs = ast[0]
        assert tabs["tag"] == "g-tabs"
        assert [child["attrs"]["title"] for child in tabs["children"]] == ["Character", "Spells"]

    def test_a_tab_may_carry_a_condition(self):
        ast = parse_layout_html('<g-tabs><g-tab title="Spells" visible_if="is_caster"></g-tab></g-tabs>')
        assert ast[0]["children"][0]["attrs"]["visible_if"] == "is_caster"

    def test_a_tab_may_take_its_title_from_a_field(self):
        ast = parse_layout_html(
            '<g-tabs><g-tab title="Squire" title_from="squire_name"></g-tab></g-tabs>'
        )
        assert ast[0]["children"][0]["attrs"] == {"title": "Squire", "title_from": "squire_name"}

    def test_an_option_parses(self):
        ast = parse_layout_html('<g-option field="skill_profs" value="Athletics" label="Athletics" />')
        assert ast[0]["attrs"] == {
            "field": "skill_profs",
            "value": "Athletics",
            "label": "Athletics",
        }

    @pytest.mark.parametrize(
        "html",
        [
            '<g-tabs onclick="x()"></g-tabs>',
            '<g-tab title="A" onmouseover="x()"></g-tab>',
            '<g-option field="a" value="b" onchange="x()" />',
            '<g-option field="a" value="b" style="color:red" />',
        ],
    )
    def test_they_take_no_handlers_or_styles(self, html):
        with pytest.raises(LayoutHtmlError):
            parse_layout_html(html)


class TestBrowserAllowlistMatches:
    """The browser's tag lists must mirror the server's, both ways.

    They drifted once: `details` and `summary` were allowed here but not in the
    renderer, so every collapsible section was silently unwrapped - drawn open,
    with no box and no way to fold it. The server check passed, so nothing
    failed until someone looked at a sheet.
    """

    RENDERER = os.path.join(
        os.path.dirname(__file__), "..", "..", "frontend", "src",
        "components", "characters", "LayoutRenderer.tsx",
    )

    def _js_set(self, name: str) -> set[str]:
        with open(self.RENDERER, encoding="utf-8") as handle:
            source = handle.read()
        match = re.search(rf"const {name} = new Set\(\[(.*?)\]\)", source, re.S)
        assert match, f"{name} not found in LayoutRenderer.tsx"
        # Strip comments before collecting the quoted tag names.
        body = re.sub(r"//[^\n]*", "", match.group(1))
        return set(re.findall(r"'([a-z0-9-]+)'", body))

    def test_structural_tags_match(self):
        assert self._js_set("ALLOWED_TAGS") == set(ALLOWED_TAGS)

    def test_directives_match(self):
        assert self._js_set("DIRECTIVES") == set(DIRECTIVE_TAGS)


class TestTiersAndPips:
    def test_a_tier_parses_with_its_ladder_and_labels(self):
        ast = parse_layout_html(
            '<g-tier value="Stealth" fields="skill_profs skill_expertise" '
            'labels="—|Prof|Exp" titles="None|Proficient|Expertise" label="Stealth" />'
        )
        assert ast[0]["attrs"]["fields"] == "skill_profs skill_expertise"

    def test_pips_parse(self):
        ast = parse_layout_html('<g-pips count="slots_1_total" value="slots_1_used" label="Slot" />')
        assert ast[0]["tag"] == "g-pips"

    @pytest.mark.parametrize(
        "html",
        ['<g-tier value="a" onchange="x()" />', '<g-pips count="3" onclick="x()" />'],
    )
    def test_they_take_no_handlers(self, html):
        with pytest.raises(LayoutHtmlError):
            parse_layout_html(html)


class TestValueMarkdown:
    def test_a_value_may_be_drawn_as_markdown(self):
        ast = parse_layout_html('<g-value name="description" markdown />')
        assert ast[0]["attrs"] == {"name": "description", "markdown": ""}

    def test_it_takes_no_handlers(self):
        with pytest.raises(LayoutHtmlError):
            parse_layout_html('<g-value name="description" markdown onclick="x()" />')


class TestSizeBounds:
    """A full-featured sheet's layout fits; a hostile one is still refused."""

    def test_a_layout_past_the_old_caps_parses(self):
        # Over the old 256 KiB and 8000-element caps, under the new ones.
        source = "<p>" + "a computed value per row" + "</p>"
        source *= 12000
        assert len(source.encode()) > 256 * 1024
        assert len(parse_layout_html(source)) == 12000

    def test_the_element_cap_scales_with_the_byte_cap(self):
        from backend.services.characters import layout_html

        # Real layouts run 30-50 bytes an element: one that fits the byte cap
        # must not then be refused for its element count.
        assert layout_html.MAX_NODES * 35 >= layout_html.MAX_HTML_BYTES

    def test_a_layout_over_the_byte_cap_is_refused(self):
        from backend.services.characters import layout_html

        with pytest.raises(LayoutHtmlError, match="exceeds"):
            parse_layout_html("x" * (layout_html.MAX_HTML_BYTES + 1))

    def test_a_layout_over_the_element_cap_is_refused(self):
        from backend.services.characters import layout_html

        with pytest.raises(LayoutHtmlError, match="elements"):
            parse_layout_html("<br>" * (layout_html.MAX_NODES + 1))
