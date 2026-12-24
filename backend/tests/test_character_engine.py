"""Tests for the character sheet engine: expressions, layouts, styles, schemas.

The hostile-input tests are the point of this file. A schema arrives from a
stranger, so "a malicious schema cannot do anything worse than look ugly" is a
property that has to be asserted, not assumed.
"""
import pytest

from backend.services import characters as svc
from backend.services.characters.schema.base import MAX_COMPUTED, MAX_FIELDS


# ---------------------------------------------------------------------------
# Expression language
# ---------------------------------------------------------------------------


class TestExpressions:
    @pytest.mark.parametrize(
        "formula,expected",
        [
            ("1 + 2", 3),
            ("10 - 4 * 2", 2),
            ("(10 - 4) * 2", 12),
            ("7 / 2", 3.5),
            ("8 / 2", 4),
            ("7 % 3", 1),
            ("-5 + 2", -3),
            ("floor(3.7)", 3),
            ("ceil(3.2)", 4),
            ("round(3.456, 1)", 3.5),
            ("abs(-4)", 4),
            ("min(3, 1, 2)", 1),
            ("max(3, 1, 2)", 3),
            ("clamp(15, 1, 10)", 10),
            ("sum(1, 2, 3)", 6),
            ("signed(3)", "+3"),
            ("signed(-2)", "-2"),
            ("signed(0)", "+0"),
        ],
    )
    def test_arithmetic_and_functions(self, formula, expected):
        assert svc.evaluate(formula, {}) == expected

    @pytest.mark.parametrize(
        "formula,expected",
        [
            ("2 > 1", True),
            ("1 >= 1", True),
            ("2 == 2", True),
            ("2 != 3", True),
            ("1 > 2 or 2 > 1", True),
            ("1 > 2 and 2 > 1", False),
            ("not (1 > 2)", True),
            ("2 > 1 ? 'yes' : 'no'", "yes"),
            ("1 > 2 ? 'yes' : 'no'", "no"),
            ("if(2 > 1, 10, 20)", 10),
        ],
    )
    def test_logic(self, formula, expected):
        assert svc.evaluate(formula, {}) == expected

    def test_reads_context_values(self):
        assert svc.evaluate("floor((strength - 10) / 2)", {"strength": 16}) == 3
        assert svc.evaluate("floor((strength - 10) / 2)", {"strength": 8}) == -1

    def test_dotted_paths_read_nested_dicts(self):
        assert svc.evaluate("a.b.c", {"a": {"b": {"c": 42}}}) == 42

    def test_string_equality_is_case_insensitive(self):
        assert svc.evaluate("race == 'Elf'", {"race": "elf"}) is True

    @pytest.mark.parametrize(
        "formula,context",
        [
            ("missing + 1", {}),
            ("strength / 0", {"strength": 10}),
            ("strength % 0", {"strength": 10}),
            ("level + 1", {"level": ""}),
            ("level + 1", {"level": "not a number"}),
        ],
    )
    def test_nonsense_reads_as_zero_rather_than_raising(self, formula, context):
        """A sheet being edited is routinely half-filled; it must still render."""
        assert svc.evaluate(formula, context) is not None

    def test_division_by_zero_is_zero(self):
        assert svc.evaluate("10 / 0", {}) == 0

    def test_unparseable_formula_returns_default(self):
        assert svc.evaluate("1 +", {}, default=-1) == -1

    # -- the sandbox

    @pytest.mark.parametrize(
        "formula",
        [
            "__import__('os').system('id')",
            "open('/etc/passwd')",
            "eval('1+1')",
            "exec('x=1')",
            "globals()",
            "1; import os",
            "lambda: 1",
        ],
    )
    def test_rejects_code_execution_attempts(self, formula):
        with pytest.raises(svc.ExpressionError):
            svc.parse(formula)

    def test_dotted_path_cannot_reach_python_attributes(self):
        """`x.__class__` parses as a *path*, and paths only ever index dicts."""
        assert svc.evaluate("strength.__class__", {"strength": 16}) == 0
        assert svc.evaluate("strength.__class__.__mro__", {"strength": 16}) == 0

    def test_referenced_names_finds_dependencies(self):
        ast = svc.parse("floor((strength + dex_bonus) / 2)")
        assert svc.referenced_names(ast) == {"strength", "dex_bonus"}


# ---------------------------------------------------------------------------
# HTML layouts
# ---------------------------------------------------------------------------


class TestLayoutHtml:
    def test_parses_structural_markup_to_an_ast(self):
        ast = svc.parse_layout_html(
            '<div class="sheet"><h2>Abilities</h2><g-field name="strength"/></div>'
        )
        assert ast[0]["tag"] == "div"
        assert ast[0]["attrs"]["class"] == "sheet"
        children = ast[0]["children"]
        assert children[0]["tag"] == "h2"
        assert children[1]["tag"] == "g-field"
        assert children[1]["attrs"]["name"] == "strength"

    def test_keeps_text_nodes(self):
        ast = svc.parse_layout_html("<p>Hit Points</p>")
        assert ast[0]["children"][0]["text"] == "Hit Points"

    def test_allows_directives(self):
        source = (
            '<g-repeat over="attacks"><g-field name="weapon"/></g-repeat>'
            '<g-if test="is_caster"><g-computed name="spell_dc"/></g-if>'
        )
        ast = svc.parse_layout_html(source)
        assert [node["tag"] for node in ast] == ["g-repeat", "g-if"]

    def test_tolerates_unclosed_tags(self):
        """A stray tag should not fail a whole sheet, as in a browser."""
        assert svc.parse_layout_html("<div><p>text</div>")

    @pytest.mark.parametrize(
        "source",
        [
            '<div onclick="alert(1)">x</div>',
            '<div onerror="alert(1)">x</div>',
            "<div ONCLICK='alert(1)'>x</div>",
            '<div onmouseover="x">y</div>',
        ],
    )
    def test_rejects_event_handlers(self, source):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html(source)

    @pytest.mark.parametrize(
        "source",
        [
            "<script>alert(1)</script>",
            "<style>body{}</style>",
            '<iframe src="https://evil.example"></iframe>',
            "<object data='x'></object>",
            "<embed src='x'>",
            "<svg onload=alert(1)></svg>",
            "<form><input name='x'></form>",
            "<input type='text'>",
            "<button>go</button>",
            "<textarea></textarea>",
            "<link rel=stylesheet href=x>",
            "<meta http-equiv=refresh content=0>",
            "<base href='https://evil.example'>",
        ],
    )
    def test_rejects_dangerous_tags(self, source):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html(source)

    @pytest.mark.parametrize(
        "source",
        [
            '<img src="javascript:alert(1)">',
            '<img src="data:text/html,<script>alert(1)</script>">',
            '<img src="vbscript:alert(1)">',
            '<img src="JaVaScRiPt:alert(1)">',
        ],
    )
    def test_rejects_unsafe_urls(self, source):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html(source)

    def test_allows_relative_and_https_images(self):
        assert svc.parse_layout_html('<img src="/api/portrait/1.png" alt="">')
        assert svc.parse_layout_html('<img src="https://example.com/a.png" alt="">')

    def test_rejects_inline_style_attribute(self):
        """Inline CSS is the escape hatch the scoped stylesheet exists to close."""
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html('<div style="position:fixed">x</div>')

    def test_rejects_doctype_and_processing_instructions(self):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html("<!DOCTYPE html><div></div>")

    def test_drops_comments(self):
        ast = svc.parse_layout_html("<div><!-- sneaky --><p>ok</p></div>")
        assert [c.get("tag") for c in ast[0]["children"]] == ["p"]

    def test_rejects_oversized_layout(self):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html("<div>x</div>" * 60000)

    def test_rejects_unknown_attributes(self):
        with pytest.raises(svc.LayoutHtmlError):
            svc.parse_layout_html('<div srcdoc="x">y</div>')

    def test_allows_data_attributes(self):
        ast = svc.parse_layout_html('<div data-slot="header">x</div>')
        assert ast[0]["attrs"]["data-slot"] == "header"


# ---------------------------------------------------------------------------
# Stylesheets
# ---------------------------------------------------------------------------


class TestStyles:
    def test_scopes_selectors(self):
        assert svc.scope_styles(".ability { color: red }", "gc-x") == (
            ".gc-x .ability { color: red }"
        )

    def test_rewrites_root_and_body_to_the_scope(self):
        assert svc.scope_styles(":root { --ink: red }", "gc-x") == ".gc-x { --ink: red }"
        assert svc.scope_styles("body { color: red }", "gc-x") == ".gc-x { color: red }"

    def test_scopes_every_selector_in_a_list(self):
        out = svc.scope_styles(".a, .b { color: red }", "gc-x")
        assert out == ".gc-x .a, .gc-x .b { color: red }"

    def test_scopes_inside_media_queries(self):
        out = svc.scope_styles("@media (max-width: 600px) { .a { color: red } }", "gc-x")
        assert "@media (max-width: 600px)" in out
        assert ".gc-x .a { color: red }" in out

    @pytest.mark.parametrize(
        "css",
        [
            ".a { position: fixed }",
            ".a { position: absolute }",
            ".a { background: url(https://evil.example/t.png) }",
            ".a { behavior: url(x.htc) }",
            ".a { -moz-binding: url(x) }",
            ".a { width: expression(alert(1)) }",
            "@font-face { font-family: x }",
            "@keyframes spin { from { opacity: 0 } }",
        ],
    )
    def test_rejects_dangerous_css(self, css):
        with pytest.raises(svc.StylesError):
            svc.scope_styles(css, "gc-x")

    def test_rejects_url_in_an_allowed_property(self):
        with pytest.raises(svc.StylesError):
            svc.scope_styles(".a { background-color: url(https://evil.example) }", "gc-x")

    def test_allows_custom_properties(self):
        assert "--ink: #333" in svc.scope_styles(".a { --ink: #333 }", "gc-x")

    def test_allows_page_breaks_in_a_print_rule(self):
        out = svc.scope_styles(
            "@media print { .a { break-before: page; break-after: avoid; "
            "break-inside: avoid; orphans: 2; widows: 2 } }",
            "gc-x",
        )
        assert out.startswith("@media print")
        for rule in ("break-before: page", "break-after: avoid", "break-inside: avoid",
                     "orphans: 2", "widows: 2"):
            assert rule in out

    def test_strips_comments(self):
        assert svc.scope_styles("/* note */ .a { color: red }", "gc-x") == (
            ".gc-x .a { color: red }"
        )

    def test_rejects_oversized_styles(self):
        with pytest.raises(svc.StylesError):
            svc.scope_styles(".a { color: red }" * 20000, "gc-x")

    @pytest.mark.parametrize(
        "css",
        [
            # A value that is really a nested rule reaching the whole page.
            ".a { color:not(q), :root:has(&) #root > * { position: fixed } }",
            ".a { color: red; & ~ * { display: none } }",
            # Sibling combinators applied to the sheet itself.
            "& ~ * { display: none }",
            "&~* { display: none }",
            "&.wide + div { display: none }",
            "~ * { display: none }",
            "+ div { display: none }",
            # `&` anywhere but the start, including inside a selector function.
            ":is(.a, & ~ *) { display: none }",
            ":is(.x,&) ~ * { display: none }",
            ".a & { color: red }",
            "a } b { color: red }",
        ],
    )
    def test_keeps_every_selector_inside_the_sheet(self, css):
        with pytest.raises(svc.StylesError):
            svc.scope_styles(css, "gc-x")

    @pytest.mark.parametrize(
        "css",
        [
            ".a { background: image-set('https://example.test/i.png' 1x) }",
            ".a { background: -webkit-image-set('https://example.test/i.png' 1x) }",
            ".a { background: image('https://example.test/i.png') }",
            ".a { background: cross-fade(red, blue) }",
            ".a { width: attr(data-w px) }",
            # Escapes spell `url(` as far as the browser is concerned.
            ".a { background: u\\rl(https://example.test/i.png) }",
            ".a { background: \\75 rl(https://example.test/i.png) }",
            # A custom property cannot hold what a property could not.
            ".a { --img: url(https://example.test/i.png) }",
            ".a { --img: image-set('https://example.test/i.png' 1x) }",
            ".a { --block: { color: red } }",
            ".a { color: @import }",
        ],
    )
    def test_rejects_values_that_reach_out(self, css):
        with pytest.raises(svc.StylesError):
            svc.scope_styles(css, "gc-x")

    def test_reads_an_escaped_property_name_as_the_browser_does(self):
        with pytest.raises(svc.StylesError, match="'position'"):
            svc.scope_styles(".a { p\\osition: fixed }", "gc-x")

    @pytest.mark.parametrize(
        "css, expected",
        [
            ("& { color: red }", ".gc-x { color: red }"),
            ("&.wide > .a { color: red }", ".gc-x.wide > .a { color: red }"),
            ("& .a ~ .b { color: red }", ".gc-x .a ~ .b { color: red }"),
            ("> .a { color: red }", ".gc-x > .a { color: red }"),
            (".a ~ .b, .c + .d { color: red }", ".gc-x .a ~ .b, .gc-x .c + .d { color: red }"),
            (".a:not(.b, .c) { color: red }", ".gc-x .a:not(.b, .c) { color: red }"),
        ],
    )
    def test_allows_selectors_that_stay_inside_the_sheet(self, css, expected):
        assert svc.scope_styles(css, "gc-x") == expected

    @pytest.mark.parametrize(
        "css, expected",
        [
            (".a { color: red !important }", ".gc-x .a { color: red !important }"),
            (
                '.a { font-family: "Odd; Name}", serif }',
                '.gc-x .a { font-family: "Odd; Name}", serif }',
            ),
            (
                ".a { background: linear-gradient(rgba(0, 0, 0, .5), transparent) }",
                ".gc-x .a { background: linear-gradient(rgba(0, 0, 0, .5), transparent) }",
            ),
            (
                ".a { grid-template-columns: repeat(2, minmax(0, 1fr)) }",
                ".gc-x .a { grid-template-columns: repeat(2, minmax(0, 1fr)) }",
            ),
            (".a { width: calc(var(--w) * 2) }", ".gc-x .a { width: calc(var(--w) * 2) }"),
            (".a { --Ink: #333 }", ".gc-x .a { --Ink: #333 }"),
        ],
    )
    def test_keeps_ordinary_values(self, css, expected):
        assert svc.scope_styles(css, "gc-x") == expected

    def test_scopes_inside_layers_and_supports(self):
        out = svc.scope_styles(
            "@layer { @supports (display: grid) { .a { display: grid } } }", "gc-x"
        )
        assert out == "@layer {\n@supports (display: grid) {\n.gc-x .a { display: grid }\n}\n}"

    @pytest.mark.parametrize(
        "css, message",
        [
            (".a { color: red } junk", "Malformed stylesheet"),
            (".a { color red }", "Malformed declaration"),
            ("{ color: red }", "Empty selector"),
            (".a, { color: red }", "Empty selector"),
            ("@media screen;", "needs a block"),
            ("@media a {" * 10 + "}" * 10, "nested too deeply"),
            (".a { width: calc(" + "(" * 1000 + ") }", "nested too deeply"),
            (".a" + ":is(" * 1000 + ")" * 1000 + " { color: red }", "nested too deeply"),
        ],
    )
    def test_rejects_malformed_styles(self, css, message):
        with pytest.raises(svc.StylesError, match=message):
            svc.scope_styles(css, "gc-x")


# ---------------------------------------------------------------------------
# Schema validation and evaluation
# ---------------------------------------------------------------------------


def _schema(**overrides):
    document = {
        "id": "test-system",
        "name": "Test System",
        "fields": {
            "strength": {"type": "number", "label": "Strength", "min": 1, "max": 20,
                         "default": 10},
            "name": {"type": "text", "label": "Name"},
        },
        "computed": {
            "str_mod": {"formula": "floor((strength - 10) / 2)"},
        },
    }
    document.update(overrides)
    return document


class TestSchemaValidation:
    def test_accepts_a_minimal_schema(self):
        validated = svc.validate_schema(_schema())
        assert validated["id"] == "test-system"

    def test_defaults_the_layout_when_none_is_given(self):
        validated = svc.validate_schema(_schema())
        assert validated["layout"][0]["fields"] == ["strength", "name"]

    @pytest.mark.parametrize("bad_id", ["", "Has Spaces", "UPPER", "trailing-", None, 5])
    def test_rejects_a_bad_id(self, bad_id):
        with pytest.raises(svc.SchemaError):
            svc.validate_schema(_schema(id=bad_id))

    def test_rejects_a_missing_name(self):
        document = _schema()
        del document["name"]
        with pytest.raises(svc.SchemaError):
            svc.validate_schema(document)

    def test_rejects_an_unknown_field_type(self):
        with pytest.raises(svc.SchemaError, match="unknown type"):
            svc.validate_schema(_schema(fields={"x": {"type": "wormhole"}}))

    def test_rejects_a_select_without_options(self):
        with pytest.raises(svc.SchemaError, match="options"):
            svc.validate_schema(_schema(fields={"x": {"type": "select"}}))

    def test_rejects_an_invalid_formula(self):
        with pytest.raises(svc.SchemaError, match="invalid formula"):
            svc.validate_schema(_schema(computed={"x": {"formula": "1 +"}}))

    def test_rejects_a_formula_referencing_an_unknown_name(self):
        with pytest.raises(svc.SchemaError, match="unknown name"):
            svc.validate_schema(_schema(computed={"x": {"formula": "nonexistent + 1"}}))

    def test_rejects_a_name_that_is_both_field_and_computed(self):
        with pytest.raises(svc.SchemaError, match="ambiguous"):
            svc.validate_schema(
                _schema(computed={"strength": {"formula": "1"}})
            )

    def test_rejects_a_layout_naming_an_unknown_field(self):
        with pytest.raises(svc.SchemaError, match="unknown field"):
            svc.validate_schema(_schema(layout=[{"title": "x", "fields": ["nope"]}]))

    def test_rejects_min_above_max(self):
        with pytest.raises(svc.SchemaError, match="min greater than max"):
            svc.validate_schema(
                _schema(fields={"x": {"type": "number", "min": 10, "max": 1}})
            )

    def test_derives_layout_ast_and_scoped_css(self):
        validated = svc.validate_schema(
            _schema(
                layout_html='<div class="s"><g-field name="strength"/></div>',
                styles=".s { color: red }",
            ),
            scope="gc-test",
        )
        assert validated["layout_ast"][0]["tag"] == "div"
        assert validated["styles_css"] == ".gc-test .s { color: red }"

    def test_ignores_derived_keys_the_document_supplies(self):
        """The four derived keys come only from their source fields."""
        supplied = {
            "layout_ast": [
                {"tag": "div", "attrs": {"dangerouslySetInnerHTML": {"__html": "<form>"}}}
            ],
            "styles_css": "body { display: none }",
            "mobile_layout_ast": [{"tag": "div", "attrs": {}, "children": []}],
            "mobile_styles_css": "body { display: none }",
        }
        validated = svc.validate_schema(_schema(**supplied))
        for key in supplied:
            assert key not in validated

    def test_rebuilds_derived_keys_rather_than_keeping_supplied_ones(self):
        validated = svc.validate_schema(
            _schema(
                layout_html='<div class="s"></div>',
                styles=".s { color: red }",
                layout_ast=[{"tag": "form"}],
                styles_css="body { display: none }",
            ),
            scope="gc-test",
        )
        assert validated["layout_ast"][0]["tag"] == "div"
        assert validated["styles_css"] == ".gc-test .s { color: red }"

    def test_rejects_a_schema_whose_layout_html_is_hostile(self):
        with pytest.raises(svc.SchemaError, match="Invalid layout_html"):
            svc.validate_schema(_schema(layout_html="<script>alert(1)</script>"))

    def test_rejects_a_schema_whose_styles_are_hostile(self):
        with pytest.raises(svc.SchemaError, match="Invalid styles"):
            svc.validate_schema(_schema(styles=".a { position: fixed }"))


class TestMobileLayout:
    """A phone layout: the same parser, allowlist, scope and caps as desktop."""

    def test_derives_mobile_layout_ast_and_scoped_css(self):
        validated = svc.validate_schema(
            _schema(
                layout_html='<div class="s"><g-field name="strength"/></div>',
                styles=".s { color: red }",
                mobile_layout_html='<section class="m"><g-field name="strength"/></section>',
                mobile_styles=".m { color: blue }",
            ),
            scope="gc-test",
        )
        assert validated["mobile_layout_ast"][0]["tag"] == "section"
        assert validated["mobile_styles_css"] == ".gc-test .m { color: blue }"
        # The desktop pair is untouched by the phone one.
        assert validated["layout_ast"][0]["tag"] == "div"
        assert validated["styles_css"] == ".gc-test .s { color: red }"

    def test_absent_keys_derive_nothing(self):
        validated = svc.validate_schema(_schema())
        assert "mobile_layout_ast" not in validated
        assert "mobile_styles_css" not in validated

    def test_a_mobile_layout_needs_no_desktop_html(self):
        """A sheet with a JSON layout can still add a phone layout."""
        validated = svc.validate_schema(
            _schema(
                layout=[{"title": "Stats", "fields": ["strength"]}],
                mobile_layout_html="<div><g-field name='strength'/></div>",
            )
        )
        assert validated["layout"] == [{"title": "Stats", "fields": ["strength"]}]
        assert "layout_ast" not in validated
        assert validated["mobile_layout_ast"][0]["tag"] == "div"

    def test_mobile_alone_keeps_the_default_desktop_layout(self):
        validated = svc.validate_schema(
            _schema(mobile_layout_html="<div><g-field name='strength'/></div>")
        )
        assert validated["layout"][0]["fields"] == ["strength", "name"]

    def test_mobile_styles_without_a_mobile_layout_is_refused(self):
        with pytest.raises(svc.SchemaError, match="mobile_styles needs a mobile_layout_html"):
            svc.validate_schema(
                _schema(layout_html="<div></div>", mobile_styles=".a { color: red }")
            )

    def test_rejects_a_hostile_mobile_layout(self):
        with pytest.raises(svc.SchemaError, match="Invalid mobile_layout_html"):
            svc.validate_schema(_schema(mobile_layout_html="<script>alert(1)</script>"))

    def test_rejects_a_mobile_layout_that_is_not_a_string(self):
        with pytest.raises(svc.SchemaError, match="Invalid mobile_layout_html"):
            svc.validate_schema(_schema(mobile_layout_html=["<div></div>"]))

    def test_rejects_hostile_mobile_styles(self):
        with pytest.raises(svc.SchemaError, match="Invalid mobile_styles"):
            svc.validate_schema(
                _schema(
                    mobile_layout_html="<div></div>",
                    mobile_styles=".a { position: fixed }",
                )
            )

    def test_mobile_styles_are_capped_like_the_desktop_ones(self):
        with pytest.raises(svc.SchemaError, match="Invalid mobile_styles: styles exceeds"):
            svc.validate_schema(
                _schema(
                    mobile_layout_html="<div></div>",
                    mobile_styles="a { color: red }" * 20000,
                )
            )


class TestComputeValues:
    def test_computes_from_data(self):
        document = svc.validate_schema(_schema())
        assert svc.compute_values(document, {"strength": 16}) == {"str_mod": 3}

    def test_uses_declared_defaults_for_missing_values(self):
        document = svc.validate_schema(_schema())
        assert svc.compute_values(document, {}) == {"str_mod": 0}

    def test_resolves_chained_dependencies_regardless_of_order(self):
        """An author should not have to declare computed values in order."""
        document = svc.validate_schema(
            _schema(
                computed={
                    "total": {"formula": "doubled + 1"},
                    "doubled": {"formula": "strength * 2"},
                }
            )
        )
        assert svc.compute_values(document, {"strength": 5}) == {
            "doubled": 10,
            "total": 11,
        }

    def test_a_cyclic_schema_terminates(self):
        document = {
            "id": "cyclic",
            "name": "Cyclic",
            "fields": {},
            "computed": {"a": {"formula": "b + 1"}, "b": {"formula": "a + 1"}},
        }
        assert svc.compute_values(document, {}) is not None


class TestCoerceValue:
    def test_clamps_numbers_into_range(self):
        definition = {"type": "number", "min": 1, "max": 20}
        assert svc.coerce_value(definition, 30) == 20
        assert svc.coerce_value(definition, -5) == 1

    def test_reads_numeric_strings(self):
        assert svc.coerce_value({"type": "number"}, "12") == 12

    def test_unparseable_number_becomes_none(self):
        assert svc.coerce_value({"type": "number"}, "abc") is None

    @pytest.mark.parametrize("value", ["true", "1", "yes", "on", True])
    def test_checkbox_truthy(self, value):
        assert svc.coerce_value({"type": "checkbox"}, value) is True

    @pytest.mark.parametrize("value", ["false", "0", "", False, None])
    def test_checkbox_falsey(self, value):
        assert svc.coerce_value({"type": "checkbox"}, value) is False

    def test_select_rejects_a_value_outside_its_options(self):
        definition = {"type": "select", "options": ["a", "b"]}
        assert svc.coerce_value(definition, "a") == "a"
        assert svc.coerce_value(definition, "z") == ""

    def test_text_stringifies(self):
        assert svc.coerce_value({"type": "text"}, 5) == "5"
        assert svc.coerce_value({"type": "text"}, None) == ""


# ---------------------------------------------------------------------------
# Phase 2: list / multiselect fields, validators, visible_if
# ---------------------------------------------------------------------------


EQUIPMENT = {
    "type": "list",
    "label": "Equipment",
    "columns": [
        {"key": "name", "type": "text", "label": "Name", "flex": 3},
        {"key": "qty", "type": "number", "label": "Qty", "default": 1, "min": 0},
        {"key": "equipped", "type": "checkbox", "label": "Eq."},
    ],
}


def _phase2_schema(**overrides):
    document = {
        "id": "phase-two",
        "name": "Phase Two",
        "fields": {
            "level": {"type": "number", "label": "Level", "min": 1, "max": 20, "default": 1},
            "is_caster": {"type": "checkbox", "label": "Caster"},
            "spell_dc": {"type": "number", "label": "Spell DC", "visible_if": "is_caster"},
            "languages": {
                "type": "multiselect",
                "label": "Languages",
                "options": ["common", "elvish", "dwarvish"],
            },
            "equipment": EQUIPMENT,
        },
        "computed": {
            "carried": {"formula": "sum_where(equipment, 'qty')", "label": "Items carried"},
        },
    }
    document.update(overrides)
    return document


def _with_record(columns):
    document = _phase2_schema()
    document["fields"] = {**document["fields"], "record": {"type": "list", "columns": columns}}
    return document


class TestListFields:
    def test_accepts_a_list_field(self):
        assert svc.validate_schema(_phase2_schema())

    @pytest.mark.parametrize("flag", [True, False])
    def test_accepts_a_readonly_column(self, flag):
        columns = [{"key": "gained", "type": "text", "readonly": flag}]
        assert svc.validate_schema(
            _with_record(columns)
        )

    @pytest.mark.parametrize("flag", ["yes", 1, None])
    def test_rejects_a_readonly_that_is_not_a_boolean(self, flag):
        columns = [{"key": "gained", "type": "text", "readonly": flag}]
        with pytest.raises(svc.SchemaError, match="readonly must be true or false"):
            svc.validate_schema(
                _with_record(columns)
            )

    def test_a_readonly_column_still_takes_what_is_written(self):
        definition = {"type": "list", "columns": [{"key": "gained", "readonly": True}]}
        assert svc.coerce_value(definition, [{"gained": "Feat: Alert"}]) == [
            {"gained": "Feat: Alert"}
        ]

    def test_rejects_a_list_with_no_columns(self):
        with pytest.raises(svc.SchemaError, match="needs a non-empty 'columns'"):
            svc.validate_schema(_phase2_schema(fields={"x": {"type": "list"}}))

    def test_rejects_a_column_with_no_key(self):
        with pytest.raises(svc.SchemaError, match="needs a 'key'"):
            svc.validate_schema(
                _phase2_schema(fields={"x": {"type": "list", "columns": [{"type": "text"}]}})
            )

    def test_rejects_duplicate_column_keys(self):
        with pytest.raises(svc.SchemaError, match="two columns keyed"):
            svc.validate_schema(
                _phase2_schema(
                    fields={
                        "x": {
                            "type": "list",
                            "columns": [{"key": "a", "type": "text"}, {"key": "a", "type": "text"}],
                        }
                    }
                )
            )

    def test_rejects_a_nested_list_column(self):
        """A sheet nesting tables two deep has outgrown being a sheet."""
        with pytest.raises(svc.SchemaError, match="unknown type 'list'"):
            svc.validate_schema(
                _phase2_schema(
                    fields={"x": {"type": "list", "columns": [{"key": "a", "type": "list"}]}}
                )
            )

    def test_rejects_a_select_column_without_options(self):
        with pytest.raises(svc.SchemaError, match="needs a non-empty 'options'"):
            svc.validate_schema(
                _phase2_schema(
                    fields={"x": {"type": "list", "columns": [{"key": "a", "type": "select"}]}}
                )
            )

    def test_coerces_rows_column_by_column(self):
        rows = svc.coerce_value(EQUIPMENT, [{"name": "Sword", "qty": "2", "equipped": "yes"}])
        assert rows == [{"name": "Sword", "qty": 2, "equipped": True}]

    def test_fills_missing_cells_from_column_defaults(self):
        assert svc.coerce_value(EQUIPMENT, [{"name": "Rope"}]) == [
            {"name": "Rope", "qty": 1, "equipped": False}
        ]

    def test_drops_keys_the_schema_does_not_declare(self):
        rows = svc.coerce_value(EQUIPMENT, [{"name": "X", "sneaky": "payload"}])
        assert "sneaky" not in rows[0]

    def test_drops_rows_that_are_not_objects(self):
        assert svc.coerce_value(EQUIPMENT, ["nope", 5, None]) == []

    def test_a_non_list_value_becomes_an_empty_list(self):
        assert svc.coerce_value(EQUIPMENT, "not a list") == []

    def test_caps_the_number_of_rows(self):
        rows = svc.coerce_value(EQUIPMENT, [{"name": str(i)} for i in range(svc.MAX_ROWS + 50)])
        assert len(rows) == svc.MAX_ROWS

    def test_clamps_a_column_to_its_bounds(self):
        assert svc.coerce_value(EQUIPMENT, [{"name": "X", "qty": -5}])[0]["qty"] == 0

    def test_computed_reads_across_rows(self):
        document = svc.validate_schema(_phase2_schema())
        data = {"equipment": [{"qty": 2}, {"qty": 3}]}
        assert svc.compute_values(document, data) == {"carried": 5}

    def test_an_empty_list_reads_as_empty_not_zero(self):
        """`len(equipment)` must be 0 on a new sheet, not count a zero."""
        document = svc.validate_schema(
            _phase2_schema(computed={"count": {"formula": "len(equipment)"}})
        )
        assert svc.compute_values(document, {}) == {"count": 0}


class TestMultiSelect:
    def test_rejects_a_multiselect_without_options(self):
        with pytest.raises(svc.SchemaError, match="needs a non-empty 'options'"):
            svc.validate_schema(_phase2_schema(fields={"x": {"type": "multiselect"}}))

    def test_keeps_only_declared_options(self):
        definition = {"type": "multiselect", "options": ["a", "b"]}
        assert svc.coerce_value(definition, ["a", "zzz"]) == ["a"]

    def test_stores_in_schema_order_not_click_order(self):
        definition = {"type": "multiselect", "options": ["a", "b", "c"]}
        assert svc.coerce_value(definition, ["c", "a"]) == ["a", "c"]

    def test_collapses_duplicates(self):
        definition = {"type": "multiselect", "options": ["a", "b"]}
        assert svc.coerce_value(definition, ["a", "a", "b"]) == ["a", "b"]

    def test_a_non_list_becomes_empty(self):
        assert svc.coerce_value({"type": "multiselect", "options": ["a"]}, "a") == []


class TestValidators:
    def _with_validators(self, validators):
        return svc.validate_schema(_phase2_schema(validators=validators))

    def test_a_passing_rule_does_not_fire(self):
        document = self._with_validators(
            [{"rule": "level >= 1", "severity": "error", "message": "Too low"}]
        )
        assert svc.run_validators(document, {"level": 5}) == []

    def test_a_failing_rule_fires_with_its_message(self):
        document = self._with_validators(
            [{"rule": "level >= 3", "severity": "error", "message": "Too low"}]
        )
        fired = svc.run_validators(document, {"level": 1})
        assert len(fired) == 1
        assert fired[0]["message"] == "Too low"
        assert fired[0]["severity"] == "error"

    def test_rules_can_read_lists(self):
        document = self._with_validators(
            [
                {
                    "rule": "count_where(equipment, 'equipped') <= 2",
                    "severity": "warning",
                    "message": "Too much equipped",
                }
            ]
        )
        data = {"equipment": [{"equipped": True}] * 3}
        assert svc.run_validators(document, data)[0]["severity"] == "warning"
        assert svc.run_validators(document, {"equipment": [{"equipped": True}]}) == []

    def test_a_rule_may_read_a_computed_value(self):
        document = self._with_validators(
            [{"rule": "carried <= 3", "severity": "warning", "message": "Overloaded"}]
        )
        assert svc.run_validators(document, {"equipment": [{"qty": 9}]})

    def test_defaults_to_warning(self):
        document = self._with_validators([{"rule": "level >= 3", "message": "Hmm"}])
        assert svc.run_validators(document, {"level": 1})[0]["severity"] == "warning"

    def test_waits_while_its_field_is_hidden(self):
        """Issue #765: a warning on a hidden field has nothing to act on."""
        document = self._with_validators(
            [
                {"rule": "spell_dc >= 8", "field": "spell_dc", "message": "DC too low"},
                {"rule": "spell_dc >= 8", "message": "Sheet-wide"},
            ]
        )
        hidden = svc.run_validators(document, {"is_caster": False, "spell_dc": 0})
        assert [v["message"] for v in hidden] == ["Sheet-wide"]
        shown = svc.run_validators(document, {"is_caster": True, "spell_dc": 0})
        assert [v["message"] for v in shown] == ["DC too low", "Sheet-wide"]

    def test_a_field_without_a_condition_still_fires(self):
        document = self._with_validators(
            [{"rule": "level >= 3", "field": "level", "message": "Too low"}]
        )
        assert svc.run_validators(document, {"level": 1})

    def test_rejects_a_rule_that_does_not_parse(self):
        with pytest.raises(svc.SchemaError, match="not a valid expression"):
            self._with_validators([{"rule": "level >=", "message": "x"}])

    def test_rejects_a_rule_naming_an_unknown_field(self):
        with pytest.raises(svc.SchemaError, match="unknown name"):
            self._with_validators([{"rule": "nonexistent > 1", "message": "x"}])

    def test_rejects_a_validator_with_no_message(self):
        with pytest.raises(svc.SchemaError, match="needs a 'message'"):
            self._with_validators([{"rule": "level >= 1"}])

    def test_rejects_an_unknown_severity(self):
        with pytest.raises(svc.SchemaError, match="expected 'warning' or 'error'"):
            self._with_validators(
                [{"rule": "level >= 1", "message": "x", "severity": "catastrophe"}]
            )

    def test_rejects_non_list_validators(self):
        with pytest.raises(svc.SchemaError, match="'validators' must be a list"):
            svc.validate_schema(_phase2_schema(validators={"rule": "level >= 1"}))

    def test_a_schema_with_no_validators_reports_none(self):
        assert svc.run_validators(svc.validate_schema(_phase2_schema()), {}) == []


class TestVisibleIf:
    def test_a_field_is_hidden_when_its_condition_is_false(self):
        document = svc.validate_schema(_phase2_schema())
        assert svc.visible_fields(document, {"is_caster": False}) == {"spell_dc": False}
        assert svc.visible_fields(document, {"is_caster": True}) == {"spell_dc": True}

    def test_fields_without_a_condition_are_not_listed(self):
        document = svc.validate_schema(_phase2_schema())
        assert set(svc.visible_fields(document, {})) == {"spell_dc"}

    def test_a_condition_may_read_a_computed_value(self):
        document = svc.validate_schema(
            _phase2_schema(
                fields={
                    **_phase2_schema()["fields"],
                    "overloaded_note": {"type": "text", "visible_if": "carried > 5"},
                }
            )
        )
        visible = svc.visible_fields(document, {"equipment": [{"qty": 9}]})
        assert visible["overloaded_note"] is True

    def test_rejects_a_condition_that_does_not_parse(self):
        fields = {**_phase2_schema()["fields"], "x": {"type": "text", "visible_if": "1 +"}}
        with pytest.raises(svc.SchemaError, match="not a valid expression"):
            svc.validate_schema(_phase2_schema(fields=fields))

    def test_rejects_a_condition_naming_an_unknown_field(self):
        fields = {**_phase2_schema()["fields"], "x": {"type": "text", "visible_if": "ghost"}}
        with pytest.raises(svc.SchemaError, match="unknown name"):
            svc.validate_schema(_phase2_schema(fields=fields))

    def test_a_layout_section_may_carry_a_condition(self):
        assert svc.validate_schema(
            _phase2_schema(
                layout=[{"title": "Spells", "visible_if": "is_caster", "fields": ["spell_dc"]}]
            )
        )

    def test_rejects_a_bad_section_condition(self):
        with pytest.raises(svc.SchemaError, match="unknown name"):
            svc.validate_schema(
                _phase2_schema(layout=[{"title": "x", "visible_if": "ghost", "fields": []}])
            )


class TestListExpressions:
    ROWS = [
        {"name": "Sword", "qty": 1, "equipped": True},
        {"name": "Rope", "qty": 2, "equipped": False},
        {"name": "Torch", "qty": 5, "equipped": True},
    ]

    @pytest.mark.parametrize(
        "formula,expected",
        [
            ("count_where(kit, 'equipped')", 2),
            ("count_where(kit, 'equipped', false)", 1),
            ("sum_where(kit, 'qty')", 8),
            ("sum_where(kit, 'qty', 'equipped', true)", 6),
            ("any_where(kit, 'equipped')", True),
            ("sum(column(kit, 'qty'))", 8),
            ("max(column(kit, 'qty'))", 5),
            ("min(column(kit, 'qty'))", 1),
            ("len(kit)", 3),
        ],
    )
    def test_list_functions(self, formula, expected):
        assert svc.evaluate(formula, {"kit": self.ROWS}) == expected

    def test_contains_matches_a_multiselect(self):
        assert svc.evaluate("contains(langs, 'Elvish')", {"langs": ["elvish"]}) is True
        assert svc.evaluate("contains(langs, 'orcish')", {"langs": ["elvish"]}) is False

    def test_list_functions_tolerate_a_non_list(self):
        assert svc.evaluate("count_where(kit, 'equipped')", {"kit": "nonsense"}) == 0


class TestSumQty:
    """Mirrors the frontend's sum_qty cases: the two evaluators must agree."""

    KIT = [
        {"mass": 3, "qty": 2, "count": 1},
        {"mass": 5, "qty": 1, "count": 0},
        {"mass": 4, "qty": "", "count": 1.5},
        {"mass": 7, "qty": 0},
    ]

    @pytest.mark.parametrize(
        "formula,expected",
        [
            # 2 x 3 + 1 x 5 + a blank quantity counting once: 4.
            ("sum_qty(kit, 'mass')", 15),
            ("sum_qty(kit, 'mass', 'count')", 16),
            ("sum_qty(nothing, 'mass')", 0),
        ],
    )
    def test_weights_each_row_by_its_quantity(self, formula, expected):
        assert svc.evaluate(formula, {"kit": self.KIT}) == expected

    def test_reads_picked_entries_with_the_characters_quantity(self):
        context = {
            "gear": [
                {"_ref": "rope", "_per": {"qty": 2}},
                {"_ref": "torch"},
                {"_inline": True, "name": "Idol", "weight": 3, "_per": {"qty": 2}},
            ],
            "_entries": {"rope": {"weight": 5}, "torch": {"weight": 1}},
        }
        assert svc.evaluate("sum_qty(gear, 'weight')", context) == 17

    def test_a_freeform_entrys_own_notes_are_read(self):
        context = {
            "spells": [
                {"_ref": "shield", "_per": {"prepared": True}},
                {"_inline": True, "name": "Homebrew", "_per": {"prepared": True}},
            ],
            "_entries": {"shield": {"level": 1}},
        }
        assert svc.evaluate("count_refs(spells, 'prepared')", context) == 2


class TestAt:
    """Mirrors the frontend's at() cases: the two evaluators must agree."""

    CONTEXT = {
        "levels": [
            {"class": "wizard", "die": 6},
            {"class": "wizard", "die": 4},
            {"class": "fighter", "die": 10},
        ],
        "classes": [
            {"_ref": "wizard", "_per": {"subclass": "evoker"}},
            {"_inline": True, "name": "Homebrew", "hit_die": 8},
            {"_ref": "not-installed"},
        ],
        "langs": ["Elvish", "Dwarvish"],
        "_entries": {"wizard": {"name": "Wizard", "hit_die": 6}},
    }

    @pytest.mark.parametrize(
        "formula,expected",
        [
            ("at(levels, 0, 'die')", 6),
            ("at(levels, -1, 'class')", "fighter"),
            # A fractional index is floored, as floor() would.
            ("at(levels, 1.7, 'die')", 4),
            ("at(levels, 3, 'die')", ""),
            ("at(levels, -4, 'die')", ""),
            ("at(levels, 0, 'missing')", ""),
            ("at(langs, 1)", "Dwarvish"),
            ("at(langs, 0, 'name')", ""),
            ("at(nothing, 0)", ""),
            ("at(classes, 0, 'hit_die')", 6),
            ("at(classes, 0, 'subclass')", "evoker"),
            ("at(classes, 1, 'hit_die')", 8),
            ("at(classes, 2, 'hit_die')", ""),
            ("ref(at(classes, 0), 'name')", "Wizard"),
            ("at(levels, 0, 'die') + at(levels, 1, 'die')", 10),
            ("at(levels, 5, 'die') + 1", 1),
            ("count_where(levels, 'class', at(levels, 0, 'class'))", 2),
        ],
    )
    def test_reads_one_item_by_position(self, formula, expected):
        assert svc.evaluate(formula, self.CONTEXT) == expected


# --- derived defaults and picks ----------------------------------------------

from backend.services.characters.schema import _build_context  # noqa: E402

PICK_SCHEMA = {
    "id": "pick-demo",
    "name": "Pick Demo",
    "fields": {
        "klass": {
            "type": "content_ref",
            "content_type": "class",
            "on_pick": [
                {"choose": "skills", "count": "skill_choices", "from": "skill_options"}
            ],
        },
        "background": {
            "type": "content_ref",
            "content_type": "background",
            "on_pick": [
                {"grant": "skills", "from": "skill_proficiencies"},
                {"grant": "feats", "ref": "feat_id", "name": "feat"},
            ],
        },
        "species": {"type": "content_ref", "content_type": "species"},
        "skills": {"type": "multiselect", "options": ["Arcana", "History", "Insight"]},
        "feats": {"type": "content_list", "content_type": "feat"},
        "constitution": {"type": "number", "default": 10},
        "is_caster": {
            "type": "checkbox",
            "label": "Spellcaster",
            "default_from": "ref(klass, 'spellcasting') != ''",
        },
        "speed": {"type": "number", "default": 30, "default_from": "ref(species, 'speed')"},
    },
    "content_types": {
        "class": {
            "identity_field": "name",
            "fields": {
                "name": {"type": "text"},
                "spellcasting": {"type": "text"},
                "skill_choices": {"type": "number"},
                "skill_options": {
                    "type": "multiselect",
                    "options": ["Arcana", "History", "Insight"],
                },
            },
        },
        "background": {
            "identity_field": "name",
            "fields": {
                "name": {"type": "text"},
                "feat": {"type": "text"},
                "feat_id": {"type": "text"},
                "skill_proficiencies": {
                    "type": "multiselect",
                    "options": ["Arcana", "History", "Insight"],
                },
            },
        },
        "species": {
            "identity_field": "name",
            "fields": {"name": {"type": "text"}, "speed": {"type": "number"}},
        },
        "feat": {"identity_field": "name", "fields": {"name": {"type": "text"}}},
    },
    "computed": {"con_mod": {"formula": "floor((constitution - 10) / 2)"}},
}

ENTRIES = {
    "wizard": {"name": "Wizard", "spellcasting": "intelligence"},
    "fighter": {"name": "Fighter", "spellcasting": ""},
    "dwarf": {"name": "Dwarf", "speed": 25},
    "snail": {"name": "Snail", "speed": 0},
}


def _pick_schema(**field_overrides):
    document = {**PICK_SCHEMA, "fields": {**PICK_SCHEMA["fields"], **field_overrides}}
    return svc.validate_schema(document)


class TestDefaultFrom:
    """A value derived from a choice is a starting point, never a lock."""

    def test_derives_from_the_picked_entry(self):
        context = _build_context(_pick_schema(), {"klass": {"_ref": "wizard"}}, ENTRIES)
        assert context["is_caster"] is True

    def test_a_class_without_spellcasting_derives_false(self):
        context = _build_context(_pick_schema(), {"klass": {"_ref": "fighter"}}, ENTRIES)
        assert context["is_caster"] is False

    def test_nothing_picked_falls_back_to_the_plain_default(self):
        context = _build_context(_pick_schema(), {}, ENTRIES)
        assert context["is_caster"] is False
        assert context["speed"] == 30

    def test_a_derived_zero_is_kept_rather_than_replaced_by_the_default(self):
        """0 is a real answer; only an empty one falls back."""
        context = _build_context(_pick_schema(), {"species": {"_ref": "snail"}}, ENTRIES)
        assert context["speed"] == 0

    def test_the_players_own_value_wins(self):
        """The point of the feature: a fighter can still be a caster."""
        context = _build_context(
            _pick_schema(), {"klass": {"_ref": "fighter"}, "is_caster": True}, ENTRIES
        )
        assert context["is_caster"] is True

    def test_the_player_can_turn_a_derived_value_off(self):
        context = _build_context(
            _pick_schema(), {"klass": {"_ref": "wizard"}, "is_caster": False}, ENTRIES
        )
        assert context["is_caster"] is False

    def test_works_with_no_content_installed(self):
        """Homebrew never loaded into Grimoire must still be fully playable."""
        context = _build_context(_pick_schema(), {"is_caster": True, "speed": 35}, {})
        assert context["is_caster"] is True
        assert context["speed"] == 35

    def test_reads_a_freeform_entry_the_player_typed(self):
        """An inline homebrew class derives exactly as an installed one does."""
        context = _build_context(
            _pick_schema(),
            {"klass": {"_inline": True, "name": "Warden", "spellcasting": "wisdom"}},
            {},
        )
        assert context["is_caster"] is True

    def test_computed_values_see_the_derived_value(self):
        document = _pick_schema()
        document["computed"]["caster_bonus"] = {"formula": "is_caster ? 2 : 0"}
        document = svc.validate_schema(document)
        computed = svc.compute_values(document, {"klass": {"_ref": "wizard"}}, ENTRIES)
        assert computed["caster_bonus"] == 2

    def test_is_validated_like_any_formula(self):
        with pytest.raises(svc.SchemaError, match="default_from"):
            _pick_schema(speed={"type": "number", "default_from": "ref(species,"})

    def test_may_not_read_a_computed_value(self):
        """Defaults are worked out before computed values exist."""
        with pytest.raises(svc.SchemaError, match="computed values"):
            _pick_schema(speed={"type": "number", "default_from": "con_mod + 30"})


class TestRefReadsEmptyWhenMissing:
    """`ref()` used to return 0 for a missing entry, and 0 != '' is true."""

    def test_an_unpicked_reference_reads_as_empty(self):
        assert svc.evaluate("ref(klass, 'spellcasting')", {"klass": None}) == ""

    def test_a_missing_property_reads_as_empty(self):
        context = {"klass": {"_ref": "wizard"}, "_entries": ENTRIES}
        assert svc.evaluate("ref(klass, 'nonexistent')", context) == ""

    def test_empty_still_counts_as_zero_in_arithmetic(self):
        assert svc.evaluate("ref(klass, 'hit_die') + 2", {"klass": None}) == 2

    def test_an_unpicked_reference_does_not_compare_as_text(self):
        assert svc.evaluate("ref(klass, 'spellcasting') != ''", {"klass": None}) is False


class TestConcat:
    def test_joins_values_as_text(self):
        assert svc.evaluate("concat(level, 'd', 8)", {"level": 5}) == "5d8"

    def test_prints_a_whole_float_without_a_decimal(self):
        assert svc.evaluate("concat(10 / 2, 'd6')", {}) == "5d6"

    def test_skips_empty_values(self):
        assert svc.evaluate("concat('d', ref(klass, 'hit_die'))", {"klass": None}) == "d"

    def test_leaves_plus_as_arithmetic(self):
        assert svc.evaluate("'2' + 3", {}) == 5


class TestEntryNote:
    """A note beside each entry in the browser, worked out from the entry and the sheet."""

    def test_a_content_list_takes_a_note_reading_the_entry_and_the_sheet(self):
        document = _pick_schema(
            feats={
                "type": "content_list",
                "content_type": "feat",
                "entry_note": "concat(entry.name, ' / ', con_mod)",
            }
        )
        assert document["fields"]["feats"]["entry_note"]

    def test_a_content_ref_takes_one(self):
        assert _pick_schema(
            species={"type": "content_ref", "content_type": "species", "entry_note": "entry.speed"}
        )

    def test_a_per_entry_picker_takes_one(self):
        per = {"type": "content_ref", "content_type": "species", "entry_note": "entry.speed"}
        assert _pick_schema(
            feats={
                "type": "content_list",
                "content_type": "feat",
                "per_entry_fields": {"origin": per},
            }
        )

    def test_a_note_naming_something_unknown_is_refused(self):
        with pytest.raises(svc.SchemaError, match="entry_note references unknown name: nope"):
            _pick_schema(feats={"type": "content_list", "content_type": "feat", "entry_note": "nope"})

    def test_a_per_entry_note_naming_something_unknown_is_refused(self):
        per = {"type": "content_ref", "content_type": "species", "entry_note": "nope.x"}
        with pytest.raises(svc.SchemaError, match="per-entry field 'origin' entry_note"):
            _pick_schema(
                feats={
                    "type": "content_list",
                    "content_type": "feat",
                    "per_entry_fields": {"origin": per},
                }
            )

    def test_a_note_that_does_not_parse_is_refused(self):
        with pytest.raises(svc.SchemaError, match="not a valid expression"):
            _pick_schema(
                feats={"type": "content_list", "content_type": "feat", "entry_note": "entry.("}
            )

    @pytest.mark.parametrize("note", ["", "  ", 3])
    def test_an_empty_note_is_refused(self, note):
        with pytest.raises(svc.SchemaError, match="entry_note must be a non-empty expression"):
            _pick_schema(feats={"type": "content_list", "content_type": "feat", "entry_note": note})

    @pytest.mark.parametrize(
        "definition",
        [
            {"type": "text", "entry_note": "entry.name"},
            {"type": "multiselect", "options": ["a"], "entry_note": "entry.name"},
        ],
    )
    def test_a_field_that_does_not_pick_from_the_catalog_is_refused(self, definition):
        with pytest.raises(svc.SchemaError, match="only a content_ref or content_list"):
            _pick_schema(notes=definition)

    def test_a_per_entry_field_that_does_not_pick_is_refused(self):
        with pytest.raises(svc.SchemaError, match="only a content_ref or content_list"):
            _pick_schema(
                feats={
                    "type": "content_list",
                    "content_type": "feat",
                    "per_entry_fields": {"note": {"type": "text", "entry_note": "entry.name"}},
                }
            )

    def test_a_list_column_is_refused(self):
        column = {"key": "name", "type": "text", "entry_note": "entry.name"}
        with pytest.raises(svc.SchemaError, match="only a content_ref or content_list"):
            _pick_schema(kit={"type": "list", "columns": [column]})


class TestOnPickValidation:
    """A typo in a rule would otherwise grant nothing with no sign of why."""

    def test_accepts_the_rules_a_real_sheet_uses(self):
        assert _pick_schema()["fields"]["background"]["on_pick"]

    def test_only_a_content_ref_may_carry_rules(self):
        with pytest.raises(svc.SchemaError, match="only applies to a content_ref"):
            _pick_schema(
                feats={
                    "type": "content_list",
                    "content_type": "feat",
                    "on_pick": [{"grant": "skills", "from": "name"}],
                }
            )

    @pytest.mark.parametrize(
        "rule, message",
        [
            ({"grant": "nowhere", "from": "skill_proficiencies"}, "unknown field"),
            ({"grant": "skills", "from": "not_a_property"}, "does not declare"),
            ({"grant": "constitution", "from": "feat"}, "multiselect or a content_list"),
            ({"grant": "skills", "choose": "skills", "from": "feat"}, "exactly one"),
            ({"from": "feat"}, "exactly one"),
            ({"grant": "background", "from": "feat"}, "its own field"),
            ({"grant": "feats"}, "property name"),
            ({"choose": "feats", "from": "skill_proficiencies"}, "must be a multiselect"),
            ({"choose": "skills", "from": "skill_proficiencies", "count": 0}, "count"),
            ({"choose": "skills", "from": "skill_proficiencies", "count": 99}, "count"),
            ({"choose": "skills", "from": "skill_proficiencies", "count": True}, "count"),
            ({"choose": "skills", "from": "skill_proficiencies", "count": "nope"}, "declare"),
            ({"choose": "skills", "from": "skill_proficiencies", "label": 5}, "label"),
            ("not a rule", "must be an object"),
        ],
    )
    def test_rejects_a_malformed_rule(self, rule, message):
        with pytest.raises(svc.SchemaError, match=message):
            _pick_schema(
                background={
                    "type": "content_ref",
                    "content_type": "background",
                    "on_pick": [rule],
                }
            )

    def test_rules_must_be_a_list(self):
        with pytest.raises(svc.SchemaError, match="list of rules"):
            _pick_schema(
                background={
                    "type": "content_ref",
                    "content_type": "background",
                    "on_pick": {"grant": "skills"},
                }
            )

    def test_a_content_list_grant_may_use_a_name_alone(self):
        """For a catalog with no ids, a named entry is still worth granting."""
        document = _pick_schema(
            background={
                "type": "content_ref",
                "content_type": "background",
                "on_pick": [{"grant": "feats", "name": "feat"}],
            }
        )
        assert document["fields"]["background"]["on_pick"]


class TestOverridingComputedValues:
    """The player can override any value, calculated ones included."""

    DOC = {
        "id": "override-demo",
        "name": "Override Demo",
        "fields": {"dexterity": {"type": "number", "default": 14}},
        "computed": {
            "dex_mod": {"formula": "floor((dexterity - 10) / 2)"},
            "armor_class": {"formula": "10 + dex_mod"},
            "initiative": {"formula": "dex_mod"},
        },
    }

    def _compute(self, data):
        return svc.compute_values(svc.validate_schema(self.DOC), data)

    def test_an_override_replaces_the_formula(self):
        assert self._compute({"_overrides": {"armor_class": 18}})["armor_class"] == 18

    def test_what_depends_on_an_override_follows_it(self):
        """Override the modifier and everything built on it moves with it."""
        computed = self._compute({"_overrides": {"dex_mod": 5}})
        assert computed["armor_class"] == 15
        assert computed["initiative"] == 5

    def test_the_rest_still_calculates(self):
        computed = self._compute({"_overrides": {"armor_class": 18}})
        assert computed["initiative"] == 2

    def test_no_override_is_the_formula(self):
        assert self._compute({})["armor_class"] == 12

    def test_an_override_of_something_not_computed_is_ignored(self):
        """A stale override must not resurrect a name that shadows a field."""
        overrides = svc.computed_overrides(
            svc.validate_schema(self.DOC), {"_overrides": {"dexterity": 99, "gone": 1}}
        )
        assert overrides == {}

    def test_validators_see_the_override(self):
        doc = {**self.DOC, "validators": [{"rule": "armor_class < 20", "message": "High AC"}]}
        results = svc.run_validators(svc.validate_schema(doc), {"_overrides": {"armor_class": 25}})
        assert [r["message"] for r in results] == ["High AC"]


class TestGrantingSeveralEntries:
    """A species granting its traits: several entries, with a carried source."""

    def _schema(self, rule):
        document = {
            "id": "multi-demo",
            "name": "Multi",
            "fields": {
                "species": {"type": "content_ref", "content_type": "species", "on_pick": [rule]},
                "traits": {"type": "content_list", "content_type": "trait"},
                "skills": {"type": "multiselect", "options": ["A"]},
            },
            "content_types": {
                "species": {
                    "identity_field": "name",
                    "fields": {
                        "name": {"type": "text"},
                        "trait_ids": {"type": "text"},
                        "traits": {"type": "text"},
                    },
                },
                "trait": {
                    "identity_field": "name",
                    "fields": {"name": {"type": "text"}, "species": {"type": "text"}},
                },
            },
        }
        return svc.validate_schema(document)

    def test_accepts_ids_names_and_a_carried_source(self):
        assert self._schema(
            {"grant": "traits", "from": "trait_ids", "names": "traits", "carry": {"species": "name"}}
        )

    @pytest.mark.parametrize(
        "rule, message",
        [
            ({"grant": "traits", "from": "nope"}, "does not declare"),
            ({"grant": "traits", "from": "trait_ids", "names": "nope"}, "does not declare"),
            ({"grant": "traits", "from": "trait_ids", "carry": {"nowhere": "name"}}, "carries into"),
            ({"grant": "traits", "from": "trait_ids", "carry": {"species": "nope"}}, "carries 'nope'"),
            ({"grant": "traits", "from": "trait_ids", "carry": "name"}, "carry needs"),
            ({"grant": "skills", "from": "traits", "carry": {"species": "name"}}, "carry needs"),
        ],
    )
    def test_rejects_a_malformed_rule(self, rule, message):
        with pytest.raises(svc.SchemaError, match=message):
            self._schema(rule)


def test_an_expression_past_the_length_limit_is_refused():
    from backend.services.characters import expressions

    long_sum = " + ".join(["1"] * (expressions.MAX_EXPRESSION_LENGTH // 4 + 1))
    with pytest.raises(expressions.ExpressionError, match="longer than"):
        expressions.parse(long_sum)
    assert expressions.evaluate(long_sum, {}, default=None) is None
    assert expressions.parse(" + ".join(["1"] * 1000))


# ---------------------------------------------------------------------------
# Per-row forms: sum_each / max_each / min_each / count_each
# ---------------------------------------------------------------------------

_GEAR_ENTRIES = {
    "chain-mail": {"name": "Chain Mail", "ac_base": 16, "dex_cap": 0},
    "scale-mail": {"name": "Scale Mail", "ac_base": 14, "dex_cap": 2},
    "leather": {"name": "Leather Armor", "ac_base": 11},
    "shield": {"name": "Shield", "ac_bonus": 2},
}


def _gear(*picks):
    return [{"_ref": ref, "_per": {"equipped": equipped}} for ref, equipped in picks]


class TestEachForms:
    def _context(self, **values):
        return {"dexterity_mod": 3, "_entries": _GEAR_ENTRIES, **values}

    def test_sum_each_filters_by_a_row_condition(self):
        context = self._context(gear=_gear(("shield", True), ("leather", True)))
        assert svc.evaluate("sum_each(gear, row.ac_bonus, row.equipped)", context) == 2
        context = self._context(gear=_gear(("shield", False), ("leather", True)))
        assert svc.evaluate("sum_each(gear, row.ac_bonus, row.equipped)", context) == 0

    def test_a_row_formula_mixes_the_row_and_the_character(self):
        context = self._context(gear=_gear(("scale-mail", True), ("leather", True)))
        formula = (
            "max_each(gear, row.ac_base + (row.dex_cap == 0 ? dexterity_mod "
            ": min(dexterity_mod, row.dex_cap)), row.equipped && row.ac_base > 0, "
            "10 + dexterity_mod)"
        )
        assert svc.evaluate(formula, context) == 16  # 14 + min(3, 2) beats 11 + 3

    def test_max_each_falls_back_when_no_row_matches(self):
        context = self._context(gear=_gear(("chain-mail", False)))
        assert svc.evaluate(
            "max_each(gear, row.ac_base, row.equipped, 10 + dexterity_mod)", context
        ) == 13
        assert svc.evaluate("max_each(gear, row.ac_base, row.equipped)", context) == 0
        assert svc.evaluate("min_each(gear, row.ac_base)", context) == 16

    def test_count_each_counts_matching_rows(self):
        context = self._context(gear=_gear(("chain-mail", True), ("shield", True)))
        assert svc.evaluate("count_each(gear, row.ac_base > 0)", context) == 1
        assert svc.evaluate("count_each(gear)", context) == 2

    def test_plain_list_rows_are_read_as_they_are(self):
        context = {"attacks": [{"bonus": 5, "magic": True}, {"bonus": 3}, "junk"]}
        assert svc.evaluate("sum_each(attacks, row.bonus * 2, row.magic)", context) == 10
        assert svc.evaluate("max_each(attacks, row.bonus)", context) == 5

    def test_a_single_reference_is_one_row(self):
        context = self._context(armor={"_ref": "leather"})
        assert svc.evaluate("sum_each(armor, row.ac_base)", context) == 11

    def test_nonsense_reads_as_zero(self):
        assert svc.evaluate("sum_each(missing, row.x)", {}) == 0
        assert svc.evaluate("sum_each(5, row.x)", {}) == 0
        assert svc.evaluate("sum_each()", {}) == 0
        assert svc.evaluate("sum_each(gear)", {"gear": [{"x": 1}]}) == 0
        assert svc.evaluate("sum_each(gear, row.x, true, 1)", {"gear": [{"x": 1}]}) == 0

    def test_row_shadows_a_field_only_inside_the_form(self):
        context = {"row": 7, "gear": [{"x": 1}, {"x": 2}]}
        assert svc.evaluate("row + sum_each(gear, row.x)", context) == 10

    def test_nested_forms_see_their_own_row(self):
        context = {"groups": [{"items": [{"x": 1}, {"x": 2}]}, {"items": [{"x": 5}]}]}
        assert svc.evaluate("sum_each(groups, max_each(row.items, row.x))", context) == 7

    def test_rows_past_the_limit_are_ignored(self):
        from backend.services.characters import expressions

        rows = [{"x": 1}] * (expressions.MAX_EACH_ROWS + 50)
        assert svc.evaluate("sum_each(gear, row.x)", {"gear": rows}) == expressions.MAX_EACH_ROWS

    def test_referenced_names_skip_row_inside_the_form_only(self):
        ast = svc.parse("max_each(gear, row.ac_base + dexterity_mod, row.equipped, base)")
        assert svc.referenced_names(ast) == {"gear", "dexterity_mod", "base"}
        assert svc.referenced_names(svc.parse("row.x + 1")) == {"row"}

    def test_a_schema_may_use_row_inside_a_form(self):
        document = _schema(
            fields={
                "dex": {"type": "number", "label": "Dex"},
                "gear": {"type": "list", "label": "Gear",
                         "columns": [{"key": "ac", "label": "AC", "type": "number"}]},
            },
            computed={"ac": {"formula": "max_each(gear, row.ac + dex, true, 10 + dex)"}},
        )
        svc.validate_schema(document)
        with pytest.raises(svc.SchemaError, match="unknown name"):
            svc.validate_schema(_schema(computed={"x": {"formula": "row.ac + 1"}}))


class TestEachWorkBudget:
    """Mirrors the frontend's budget cases: the two evaluators must agree."""

    @staticmethod
    def _nested(depth):
        formula = "row.x"
        for _ in range(depth):
            formula = f"sum_each(g, {formula})"
        return formula

    def test_nested_forms_stop_at_the_budget(self):
        context = {"g": [{"x": 1}] * 10}
        assert svc.evaluate(self._nested(4), context) == 10_000
        assert svc.evaluate(self._nested(6), context, default=None) is None

    def test_a_row_formula_that_rescans_the_list_is_charged_for_it(self):
        context = {"g": [{"x": 1}] * 500}
        scans = " + ".join(["count_where(g, 'x')"] * 50)
        assert svc.evaluate(f"sum_each(g, {scans})", context, default=None) is None
        assert svc.evaluate("sum_each(g, count_where(g, 'x'))", context) == 250_000

    def test_every_form_in_one_formula_shares_the_budget(self):
        context = {"g": [{"x": 1}] * 1000}
        assert svc.evaluate("sum_each(g, row.x)", context) == 1000
        siblings = " + ".join(["sum_each(g, row.x)"] * 600)
        assert svc.evaluate(siblings, context, default=None) is None
        # A fresh evaluation starts with a fresh budget.
        assert svc.evaluate("sum_each(g, row.x)", context) == 1000

    def test_a_realistic_nested_form_fits(self):
        groups = [{"items": [{"x": 1}] * 50}] * 20
        assert svc.evaluate("sum_each(groups, sum_each(row.items, row.x))", {"groups": groups}) == 1000

    def test_the_walker_alone_still_gets_a_budget(self):
        from backend.services.characters import expressions

        node = svc.parse("sum_each(g, row.x)")
        assert expressions._eval_node(node, {"g": [{"x": 2}] * 3}) == 6
        assert expressions._each_work.get() is None
        with pytest.raises(svc.ExpressionError):
            expressions._eval_node(svc.parse(self._nested(6)), {"g": [{"x": 1}] * 10})
        assert expressions._each_work.get() is None

    def test_reading_a_whole_list_or_a_long_string_is_paid_for(self):
        rows = [{"name": f"item{i}", "w": i} for i in range(350)]
        context = {"M": rows, "notes": " " * 300_000 + "x"}
        assert svc.evaluate("count_each(M, count_each(M, '' == M))", context, default=None) is None
        assert svc.evaluate("count_each(M, count_each(M, notes))", context, default=None) is None

    def test_a_list_past_the_row_cap_is_cut_before_it_is_walked(self):
        from backend.services.characters import expressions

        context = {"M": [{}] * 100_000}
        assert svc.evaluate("count_each(M)", context) == expressions.MAX_EACH_ROWS
        assert svc.evaluate("count_each(M, count_each(M, false))", context, default=None) is None

    def test_one_budget_covers_a_whole_sheet(self):
        from backend.services.characters import expressions
        from backend.services.characters.schema import compute_values

        formula = self._nested(4)  # 10,000 rows, about 22,000 units
        fields = {"g": {"type": "list", "columns": [{"key": "x", "type": "number"}]}}
        data = {"g": [{"x": 1}] * 10}
        one = compute_values({"fields": fields, "computed": {"c": formula}}, data)
        assert one == {"c": 10_000}
        many = compute_values(
            {"fields": fields, "computed": {f"c{i}": formula for i in range(100)}}, data
        )
        assert many["c0"] == 10_000
        assert many["c99"] == 0  # the sheet's budget ran out before it got here
        with expressions.each_work_budget():
            costly = "sum_each(g, " + " + ".join(["count_where(g, 'x')"] * 20) + ")"
            big = {"g": [{"x": 1}] * 150}
            assert svc.evaluate(costly, big, default=None) == 150 * 20 * 150
            assert svc.evaluate(costly, big, default=None) is None

    def test_one_budget_covers_every_pass(self):
        from backend.services.characters.schema import compute_values

        formula = self._nested(4)  # 25 of these fit in one budget once, not twice
        fields = {"g": {"type": "list", "columns": [{"key": "x", "type": "number"}]}}
        computed = {"a": "b + 1", "b": "a + 1", **{f"c{i}": formula for i in range(25)}}
        values = compute_values({"fields": fields, "computed": computed}, {"g": [{"x": 1}] * 10})
        assert values["a"] == 23  # the pair never settles, so every pass ran
        # Refused on the second pass, each keeps what the first worked out.
        assert all(values[f"c{i}"] == 10_000 for i in range(25))

    def test_a_schema_that_never_settles_costs_one_budget(self, monkeypatch):
        import json

        from backend.services.characters import expressions
        from backend.services.characters.schema import compute_values

        # Counted rather than timed, so the bound holds on a slow or traced run:
        # about 0.3 s of work here, where a budget per pass was 12 times that.
        spent = []
        spend = expressions._EachWork.spend

        def counting(self, amount):
            spend(self, amount)
            spent.append(amount)  # work the budget let through

        monkeypatch.setattr(expressions._EachWork, "spend", counting)
        fields = {"g": {"type": "list", "columns": [{"key": "x", "type": "number"}]}}
        computed = {"a": "b + 1", "b": "a + 1"}
        computed.update({f"c{i}": self._nested(5) for i in range(20)})
        document = {"fields": fields, "computed": computed}
        assert len(json.dumps(document)) < 4000
        values = compute_values(document, {"g": [{"x": 1}] * 10})
        assert values["c0"] == 100_000
        assert values["a"] == 23  # every pass ran
        assert sum(spent) <= expressions.MAX_EACH_WORK

    def test_a_list_is_never_equal_to_text(self):
        context = {"L": [{"tags": []}, {"tags": ["x"]}]}
        assert svc.evaluate("count_each(L, row.tags == '')", context) == 0
        assert svc.evaluate("count_each(L, row.tags == 0)", context) == 1
        assert svc.evaluate("L == ''", context) is False


class TestAtArity:
    """Mirrors the frontend: a wrong number of arguments reads as 0 in both."""

    @pytest.mark.parametrize(
        "formula,expected",
        [
            ("at(L)", 0),
            ("at()", 0),
            ("at(L, 0, 'a', 'zz')", 0),
            ("at(L, 0, 'constructor')", ""),
            ("ref(L, 'a', 'b')", 0),
        ],
    )
    def test_reads(self, formula, expected):
        assert svc.evaluate(formula, {"L": [{"a": 1}]}) == expected


class TestFieldCap:
    """A sheet with thousands of fields fits; a hostile one is still refused."""

    @staticmethod
    def _with_fields(count):
        fields = {f"f{i}": {"type": "number"} for i in range(count)}
        return {"id": "many", "name": "Many", "version": "1.0.0", "fields": fields}

    def test_a_sheet_past_the_old_cap_validates(self):
        assert MAX_FIELDS == 4000
        validated = svc.validate_schema(self._with_fields(1001))
        assert len(validated["fields"]) == 1001

    def test_a_sheet_at_the_cap_validates(self):
        validated = svc.validate_schema(self._with_fields(MAX_FIELDS))
        assert len(validated["fields"]) == MAX_FIELDS

    def test_a_sheet_over_the_cap_is_refused(self):
        with pytest.raises(svc.SchemaError, match="more than 4000 fields"):
            svc.validate_schema(self._with_fields(MAX_FIELDS + 1))

    def test_a_content_type_over_the_cap_is_refused(self):
        doc = self._with_fields(1)
        doc["content_types"] = {
            "spell": {"fields": {f"f{i}": {"type": "text"} for i in range(4001)}}
        }
        with pytest.raises(svc.SchemaError, match="more than 4000 fields"):
            svc.validate_schema(doc)


class TestComputedCap:
    """A sheet with thousands of computed values fits; a hostile one does not."""

    @staticmethod
    def _with_computed(count):
        computed = {f"c{i}": {"formula": "a + 1"} for i in range(count)}
        return {"id": "many", "name": "Many", "version": "1.0.0",
                "fields": {"a": {"type": "number"}}, "computed": computed}

    def test_a_sheet_past_the_old_cap_validates(self):
        assert MAX_COMPUTED == 6000
        validated = svc.validate_schema(self._with_computed(1501))
        assert len(validated["computed"]) == 1501

    def test_a_sheet_at_the_cap_validates_and_computes(self):
        validated = svc.validate_schema(self._with_computed(MAX_COMPUTED))
        values = svc.compute_values(validated, {"a": 2})
        assert len(values) == MAX_COMPUTED
        assert values[f"c{MAX_COMPUTED - 1}"] == 3

    def test_a_sheet_over_the_cap_is_refused(self):
        with pytest.raises(svc.SchemaError, match="more than 6000 computed values"):
            svc.validate_schema(self._with_computed(MAX_COMPUTED + 1))
