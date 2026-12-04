import json
import logging

import pytest

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from reportipyr.footnotes import (
    _make_bookmark_name,
    load_metadata,
    create_meta_text_lines,
    format_metadata_line,
    create_formatted_run,
    create_formatted_runs,
    create_footnote_paragraph,
    remove_footnotes,
    _new_bookmark_ids,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

def _make_metadata(
    source_path="prog.R",
    latest_time="2026-01-01",
    obj_path="output/fig.png",
    obj_creation_time="2026-01-02",
    meta_type="efficacy",
    notes=None,
    abbreviations=None,
):
    """Build a metadata dict matching the JSON structure the package expects."""
    return {
        "source_meta": {
            "path": source_path,
            "latest_time": latest_time,
        },
        "object_meta": {
            "path": obj_path,
            "creation_time": obj_creation_time,
            "meta_type": meta_type,
            "footnotes": {
                "notes": notes or [],
                "abbreviations": abbreviations or [],
            },
        },
    }


def _make_footnotes():
    """Build a minimal footnotes dict matching standard_footnotes.yaml."""
    return {
        "figure_footnotes": {
            "efficacy": "Efficacy population.",
        },
        "table_footnotes": {
            "efficacy": "Efficacy population.",
        },
        "abbreviations": {
            "PK": "pharmacokinetics",
            "CI": "confidence interval",
        },
    }


def _default_config():
    return {
        "footnotes_font": "Arial Narrow",
        "footnotes_font_size": 10,
        "wrap_path_in_[]": True,
    }


# ---------------------------------------------------------------------------
# load_metadata
# ---------------------------------------------------------------------------

def test_load_metadata_returns_dict(tmp_path):
    meta = {"source_meta": {"path": "x.R"}}
    meta_file = tmp_path / "figure_png_metadata.json"
    meta_file.write_text(json.dumps(meta))

    result = load_metadata(str(tmp_path), "figure.png")
    assert result == meta


def test_load_metadata_missing_file_returns_none(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="rpfy"):
        result = load_metadata(str(tmp_path), "missing.png")

    assert result is None
    assert "Could not load metadata" in caplog.text


def test_load_metadata_malformed_json_returns_none(tmp_path, caplog):
    """Bug N5 fix: JSONDecodeError is now caught and returns None."""
    meta_file = tmp_path / "bad_png_metadata.json"
    meta_file.write_text("{not valid json")

    with caplog.at_level(logging.WARNING, logger="rpfy"):
        result = load_metadata(str(tmp_path), "bad.png")

    assert result is None
    assert "Could not load metadata" in caplog.text


# ---------------------------------------------------------------------------
# create_meta_text_lines
# ---------------------------------------------------------------------------

def test_create_meta_text_lines_basic():
    metadata = _make_metadata(notes=["First note"], abbreviations=["PK"])
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert "Source" in result
    assert "prog.R" in result["Source"]
    assert "Notes" in result
    assert "Efficacy population." in result["Notes"]
    assert "First note." in result["Notes"]
    assert "Abbreviations" in result
    assert "PK: pharmacokinetics." in result["Abbreviations"]
    # Object excluded when include_object_path=False
    assert "Object" not in result


def test_create_meta_text_lines_include_object_path():
    metadata = _make_metadata()
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, True, "figure", config)

    assert "Object" in result
    assert "output/fig.png" in result["Object"]


def test_create_meta_text_lines_use_object_as_source():
    metadata = _make_metadata()
    footnotes = _make_footnotes()
    config = {**_default_config(), "use_object_path_as_source": True}

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert "Source" in result
    assert "output/fig.png" in result["Source"]
    assert "Object" not in result


def test_create_meta_text_lines_no_notes():
    metadata = _make_metadata(meta_type="NA", notes=[], abbreviations=[])
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert "Notes" not in result
    assert "Abbreviations" not in result


@pytest.mark.parametrize("artifact_type", ["figure", "table"])
@pytest.mark.parametrize(
    "missing",
    [None, [], [None], "", "  ", "NA", "NULL", ["NA", None, "NULL", ""],
     [float("nan")]],
)
def test_missing_footnotes_are_omitted(missing, artifact_type):
    metadata = _make_metadata(meta_type=None)
    # Assign directly so the fixture does not convert null values to empty lists.
    metadata["object_meta"]["footnotes"] = {
        "notes": missing, "abbreviations": missing
    }
    result = create_meta_text_lines(
        _make_footnotes(), metadata, False, artifact_type, _default_config()
    )
    assert "Notes" not in result
    assert "Abbreviations" not in result
    paragraph = create_footnote_paragraph(result, "artifact", 1, _default_config())
    text = "".join(t.text for t in paragraph.findall(f".//{qn('w:t')}") if t.text)
    assert "Notes:" not in text
    assert "Abbreviations:" not in text
    assert not paragraph.findall(f".//{qn('w:br')}")


@pytest.mark.parametrize("meta_type", [None, "NA", "NULL", "", "  "])
def test_missing_meta_type_does_not_add_notes(meta_type):
    result = create_meta_text_lines(
        _make_footnotes(), _make_metadata(meta_type=meta_type),
        False, "figure", _default_config()
    )
    assert "Notes" not in result


def test_missing_values_are_removed_without_losing_valid_content():
    metadata = _make_metadata(
        notes=[None, "NA", " Keep this note ", "NULL", ""],
        abbreviations=[None, "NA", " PK ", "NULL", "", "CI"],
    )
    result = create_meta_text_lines(
        _make_footnotes(), metadata, False, "figure", _default_config()
    )
    assert result["Notes"] == "Efficacy population. Keep this note. "
    assert result["Abbreviations"] == "PK: pharmacokinetics, CI: confidence interval."


def test_standard_notes_are_preserved_when_custom_notes_are_null():
    metadata = _make_metadata()
    metadata["object_meta"]["footnotes"]["notes"] = None
    result = create_meta_text_lines(
        _make_footnotes(), metadata, False, "table", _default_config()
    )
    assert result["Notes"] == "Efficacy population. "


@pytest.mark.parametrize("missing", [None, "", "  ", "NA", "NULL"])
def test_missing_yaml_definitions_do_not_create_empty_sections(missing):
    footnotes = _make_footnotes()
    footnotes["figure_footnotes"]["efficacy"] = missing
    footnotes["abbreviations"]["PK"] = missing
    result = create_meta_text_lines(
        footnotes, _make_metadata(abbreviations=["PK"]),
        False, "figure", _default_config()
    )
    assert "Notes" not in result
    assert "Abbreviations" not in result


@pytest.mark.parametrize("field", ["meta_type", "abbreviations"])
def test_unknown_nonmissing_footnote_keys_still_raise(field):
    metadata = _make_metadata()
    if field == "meta_type":
        metadata["object_meta"]["meta_type"] = "unknown"
    else:
        metadata["object_meta"]["footnotes"]["abbreviations"] = ["unknown"]
    with pytest.raises(KeyError, match="not found"):
        create_meta_text_lines(
            _make_footnotes(), metadata, False, "figure", _default_config()
        )


def test_abbreviation_separator_defaults_to_colon():
    result = create_meta_text_lines(
        _make_footnotes(),
        _make_metadata(abbreviations=["PK"]),
        False,
        "figure",
        _default_config(),
    )
    assert result["Abbreviations"] == "PK: pharmacokinetics."


def test_abbreviation_separator_is_configurable():
    config = {**_default_config(), "abbreviation_separator": " = "}
    result = create_meta_text_lines(
        _make_footnotes(),
        _make_metadata(notes=["Note: keep colon"], abbreviations=["PK", "CI"]),
        False,
        "figure",
        config,
    )
    assert result["Abbreviations"] == (
        "PK = pharmacokinetics, CI = confidence interval."
    )
    assert "Note: keep colon." in result["Notes"]


def test_create_meta_text_lines_table_type():
    metadata = _make_metadata(meta_type="efficacy")
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "table", config)

    assert "Efficacy population." in result["Notes"]


def test_create_meta_text_lines_note_with_trailing_dot():
    """Notes that already end with '.' should not get a double dot."""
    metadata = _make_metadata(notes=["Already has dot."])
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert ".." not in result["Notes"]


def test_create_meta_text_lines_script_source():
    """Script shape: path + latest_time → 'path latest_time'."""
    metadata = _make_metadata(source_path="prog.R", latest_time="2026-01-01")
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == "prog.R 2026-01-01"


def test_create_meta_text_lines_text_source():
    """Free-form `text` key is rendered verbatim."""
    metadata = _make_metadata()
    metadata["source_meta"] = {"text": "Manual analysis 2026-04-15"}
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == "Manual analysis 2026-04-15"


def test_create_meta_text_lines_shiny_source():
    """Shiny shape: app fields + object_meta.creation_time."""
    metadata = _make_metadata(obj_creation_time="2026-01-02")
    metadata["source_meta"] = {
        "type": "shiny",
        "app_name": "myapp",
        "app_version": "1.2.0",
    }
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == "myapp v1.2.0 2026-01-02"


def test_create_meta_text_lines_empty_source_when_nothing_resolvable():
    """Empty source_meta → empty Source string."""
    metadata = _make_metadata()
    metadata["source_meta"] = {}
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == ""


def test_create_meta_text_lines_non_dict_source_meta_does_not_crash():
    """Malformed source_meta (e.g. a scalar) falls through to empty, not a crash."""
    metadata = _make_metadata()
    metadata["source_meta"] = 42
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == ""


def test_create_meta_text_lines_addl_meta_does_not_affect_source():
    """addl_meta is purely informational and never touches the Source line."""
    metadata = _make_metadata(source_path="prog.R", latest_time="2026-01-01")
    metadata["addl_meta"] = {
        "analyst": "jake",
        "reviewer": "anne",
    }
    footnotes = _make_footnotes()
    config = _default_config()

    result = create_meta_text_lines(footnotes, metadata, False, "figure", config)

    assert result["Source"] == "prog.R 2026-01-01"


# ---------------------------------------------------------------------------
# format_metadata_line
# ---------------------------------------------------------------------------

def test_format_metadata_line_source_wrapped():
    config = {"wrap_path_in_[]": True}
    assert format_metadata_line("Source", "prog.R", config) == "[Source: prog.R]"


def test_format_metadata_line_source_unwrapped():
    config = {"wrap_path_in_[]": False}
    assert format_metadata_line("Source", "prog.R", config) == "Source: prog.R"


def test_format_metadata_line_object_wrapped():
    config = {"wrap_path_in_[]": True}
    assert format_metadata_line("Object", "out.png", config) == "[Object: out.png]"


def test_format_metadata_line_notes():
    assert format_metadata_line("Notes", "some note", {}) == "Notes: some note"


def test_format_metadata_line_abbreviations():
    assert (
        format_metadata_line("Abbreviations", "PK: pharma", {})
        == "Abbreviations: PK: pharma"
    )


def test_format_metadata_line_custom_prefixes():
    config = {"notes_prefix": "Note - ", "abbreviations_prefix": "Abbrev. "}
    assert format_metadata_line("Notes", "n", config) == "Note - n"
    assert format_metadata_line("Abbreviations", "PK", config) == "Abbrev. PK"
    # Other labels are unaffected by the prefix options
    assert format_metadata_line("Hash", "abc", config) == "Hash: abc"


def test_footnote_paragraph_uses_custom_prefixes():
    config = {
        **_default_config(),
        "notes_prefix": "Note: ",
        "abbreviations_prefix": "Abbrev: ",
    }
    p = create_footnote_paragraph(
        {"Notes": ["n"], "Abbreviations": ["PK = x."]}, "fig", 1, config
    )
    text = "".join(t.text for t in p.findall(f".//{qn('w:t')}") if t.text)
    assert "Note: n" in text
    assert "Abbrev: PK = x." in text
    assert "Notes:" not in text
    assert "Abbreviations:" not in text


def test_format_metadata_line_unknown_key():
    assert format_metadata_line("Custom", "value", {}) == "Custom: value"


# ---------------------------------------------------------------------------
# create_formatted_run
# ---------------------------------------------------------------------------

def test_create_formatted_run_basic():
    config = {"footnotes_font": "Courier", "footnotes_font_size": 12}
    r = create_formatted_run("hello", config)

    # Check text
    t = r.find(qn("w:t"))
    assert t.text == "hello"

    # Check font
    rPr = r.find(qn("w:rPr"))
    rFonts = rPr.find(qn("w:rFonts"))
    assert rFonts.get(qn("w:ascii")) == "Courier"

    # Check size (half-points: 12 * 2 = 24)
    sz = rPr.find(qn("w:sz"))
    assert sz.get(qn("w:val")) == "24"


def test_create_formatted_run_default_font():
    r = create_formatted_run("x", {})

    rPr = r.find(qn("w:rPr"))
    rFonts = rPr.find(qn("w:rFonts"))
    assert rFonts.get(qn("w:ascii")) == "Arial Narrow"

    sz = rPr.find(qn("w:sz"))
    assert sz.get(qn("w:val")) == "20"  # default 10 * 2


def test_create_formatted_run_font_size_string_cast():
    """Regression guard for bug #2: font_size was string, causing str * int."""
    config = {"footnotes_font_size": "8"}
    r = create_formatted_run("x", config)

    sz = r.find(qn("w:rPr")).find(qn("w:sz"))
    assert sz.get(qn("w:val")) == "16"  # 8 * 2, not "88"


def test_create_formatted_run_subscript():
    r = create_formatted_run("2", {}, subscript=True)

    rPr = r.find(qn("w:rPr"))
    vert = rPr.find(qn("w:vertAlign"))
    assert vert is not None
    assert vert.get(qn("w:val")) == "subscript"


def test_create_formatted_run_superscript():
    r = create_formatted_run("2", {}, superscript=True)

    rPr = r.find(qn("w:rPr"))
    vert = rPr.find(qn("w:vertAlign"))
    assert vert is not None
    assert vert.get(qn("w:val")) == "superscript"


def test_create_formatted_run_no_vert_align_by_default():
    r = create_formatted_run("x", {})

    rPr = r.find(qn("w:rPr"))
    vert = rPr.find(qn("w:vertAlign"))
    assert vert is None


def test_create_formatted_run_preserves_spaces():
    r = create_formatted_run(" leading", {})

    t = r.find(qn("w:t"))
    assert t.get(qn("xml:space")) == "preserve"


def test_create_formatted_run_no_space_preserve():
    r = create_formatted_run("nospace", {})

    t = r.find(qn("w:t"))
    assert t.get(qn("xml:space")) is None


# ---------------------------------------------------------------------------
# create_formatted_runs
# ---------------------------------------------------------------------------

def test_create_formatted_runs_plain_text():
    runs = create_formatted_runs("plain text", {})
    assert len(runs) == 1

    t = runs[0].find(qn("w:t"))
    assert t.text == "plain text"


def test_create_formatted_runs_subscript():
    runs = create_formatted_runs("H_{2}O", {})

    assert len(runs) == 3
    texts = [r.find(qn("w:t")).text for r in runs]
    assert texts == ["H", "2", "O"]

    # Middle run should be subscript
    vert = runs[1].find(qn("w:rPr")).find(qn("w:vertAlign"))
    assert vert.get(qn("w:val")) == "subscript"


def test_create_formatted_runs_superscript():
    runs = create_formatted_runs("x^{2}", {})

    assert len(runs) == 2
    texts = [r.find(qn("w:t")).text for r in runs]
    assert texts == ["x", "2"]

    vert = runs[1].find(qn("w:rPr")).find(qn("w:vertAlign"))
    assert vert.get(qn("w:val")) == "superscript"


def test_create_formatted_runs_mixed():
    runs = create_formatted_runs("a_{sub}b^{sup}c", {})

    texts = [r.find(qn("w:t")).text for r in runs]
    assert texts == ["a", "sub", "b", "sup", "c"]

    # subscript
    assert runs[1].find(qn("w:rPr")).find(qn("w:vertAlign")).get(qn("w:val")) == "subscript"
    # superscript
    assert runs[3].find(qn("w:rPr")).find(qn("w:vertAlign")).get(qn("w:val")) == "superscript"


# ---------------------------------------------------------------------------
# create_footnote_paragraph
# ---------------------------------------------------------------------------

def test_create_footnote_paragraph_structure():
    meta_text_dict = {
        "Source": ["prog.R 2026-01-01"],
        "Notes": ["Efficacy population."],
        "Abbreviations": ["PK: pharmacokinetics."],
    }
    config = _default_config()

    p = create_footnote_paragraph(meta_text_dict, "figure1", 42, config)

    # Bookmark start/end exist with matching IDs
    bk_start = p.find(qn("w:bookmarkStart"))
    bk_end = p.find(qn("w:bookmarkEnd"))
    assert bk_start is not None
    assert bk_end is not None
    assert bk_start.get(qn("w:id")) == "42"
    assert bk_end.get(qn("w:id")) == "42"
    assert bk_start.get(qn("w:name")) == _make_bookmark_name("figure1")

    # Runs contain the expected text
    all_text = "".join(
        t.text for t in p.findall(f".//{qn('w:t')}") if t.text
    )
    assert "Source:" in all_text
    assert "Notes:" in all_text
    assert "Abbreviations:" in all_text


def test_create_footnote_paragraph_line_breaks():
    meta_text_dict = {
        "Source": ["src"],
        "Notes": ["note"],
    }
    config = _default_config()

    p = create_footnote_paragraph(meta_text_dict, "fig", 1, config)

    # One line break between two entries, none after the last
    breaks = p.findall(f".//{qn('w:br')}")
    assert len(breaks) == 1


def test_create_footnote_paragraph_respects_order():
    meta_text_dict = {
        "Notes": ["note"],
        "Source": ["src"],
        "Abbreviations": ["abbr"],
    }
    config = {
        **_default_config(),
        "footnote_order": ["Abbreviations", "Notes", "Source"],
    }

    p = create_footnote_paragraph(meta_text_dict, "fig", 1, config)

    texts = [t.text for t in p.findall(f".//{qn('w:t')}") if t.text]
    full = " ".join(texts)
    # Abbreviations should come before Notes, Notes before Source
    assert full.index("Abbreviations:") < full.index("Notes:")
    assert full.index("Notes:") < full.index("Source:")


def test_create_footnote_paragraph_skips_missing_keys():
    """Keys in footnote_order that aren't in meta_text_dict are skipped."""
    meta_text_dict = {
        "Notes": ["note"],
    }
    config = {
        **_default_config(),
        "footnote_order": ["Source", "Notes", "Abbreviations"],
    }

    p = create_footnote_paragraph(meta_text_dict, "fig", 1, config)

    all_text = "".join(
        t.text for t in p.findall(f".//{qn('w:t')}") if t.text
    )
    assert "Notes:" in all_text
    assert "Source:" not in all_text
    assert "Abbreviations:" not in all_text

    # No line breaks when only one entry
    breaks = p.findall(f".//{qn('w:br')}")
    assert len(breaks) == 0


# ---------------------------------------------------------------------------
# _make_bookmark_name
# ---------------------------------------------------------------------------

def test_make_bookmark_name_always_hashed():
    """Every name -- short or long -- becomes fp_ + 32 hex chars (35 total)."""
    short = _make_bookmark_name("figure1")
    assert short.startswith("fp_")
    assert len(short) == 35
    assert short != "fp_figure1"  # not the legacy short-name format

    long_name = _make_bookmark_name("a" * 100)
    assert len(long_name) == 35


def test_make_bookmark_name_deterministic():
    """The same name always produces the same hash."""
    name = "pk/theoph-pk-concentration-over-time.png"
    assert _make_bookmark_name(name) == _make_bookmark_name(name)


def test_make_bookmark_name_no_collision():
    """Different names produce different hashes."""
    name1 = "pk/theoph-pk-concentration-over-time.png"
    name2 = "pk/theoph-pk-exposure-over-time-long.png"
    assert _make_bookmark_name(name1) != _make_bookmark_name(name2)


# ---------------------------------------------------------------------------
# remove_footnotes
# ---------------------------------------------------------------------------

def _wrap_in_bookmark(paragraph, name, bookmark_id):
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), bookmark_id)
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), bookmark_id)
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def test_remove_footnotes_shared_bookmark_id(tmp_path):
    """An fp_ id equal to an earlier bookmark's id removes only the footnote.

    fp_ ids are paragraph indices, so they can collide with Word's own
    bookmarks (_Toc, _Ref) or any other bookmark in the document.
    """
    doc = Document()
    heading = doc.add_paragraph("Template heading")
    _wrap_in_bookmark(heading, "_Toc123", "3")
    footnote = doc.add_paragraph("Footnote text")
    _wrap_in_bookmark(footnote, _make_bookmark_name("figure1"), "3")
    doc.add_paragraph("After")
    docx_in = tmp_path / "in.docx"
    docx_out = tmp_path / "out.docx"
    doc.save(docx_in)

    remove_footnotes(str(docx_in), str(docx_out))

    out = Document(docx_out)
    assert [p.text for p in out.paragraphs] == ["Template heading", "After"]
    names = [
        b.get(qn("w:name"))
        for b in out.element.xpath("//w:bookmarkStart")
    ]
    assert names == ["_Toc123"]
    assert len(out.element.xpath('//w:bookmarkEnd[@w:id="3"]')) == 1


# ---------------------------------------------------------------------------
# _new_bookmark_ids
# ---------------------------------------------------------------------------

def test_new_bookmark_ids_start_above_existing_ids():
    doc = Document()
    _wrap_in_bookmark(doc.add_paragraph("a"), "_Toc1", "0")
    _wrap_in_bookmark(doc.add_paragraph("b"), "_Ref2", "7")
    # officer writes UUID ids; they are not numbers and are skipped
    _wrap_in_bookmark(
        doc.add_paragraph("c"), "user", "5f0c2a8e-1b2c-4d3e-8f90-123456789abc"
    )
    ids = _new_bookmark_ids(doc)
    assert [next(ids), next(ids)] == [8, 9]


def test_new_bookmark_ids_empty_document_starts_at_zero():
    assert next(_new_bookmark_ids(Document())) == 0
