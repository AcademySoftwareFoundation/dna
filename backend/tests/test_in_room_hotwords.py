"""Tests for turning glossaries into hotwords for the transcriber."""

from dna.glossary_config import get_default_glossary_global
from dna.transcription_providers.hotwords import build_hotwords, glossary_terms


class TestGlossaryTerms:
    def test_takes_the_term_before_each_kind_of_separator(self):
        text = (
            "mk020 - the market sequence\n"
            "DPEL: Digital Production Example Library\n"
            "plate \u2014 the scanned live-action background\n"
            "CBB = could be better\n"
        )
        assert glossary_terms(text) == ["mk020", "DPEL", "plate", "CBB"]

    def test_keeps_hyphenated_terms_whole(self):
        assert glossary_terms("digi-doubles: CG replicas of actors") == ["digi-doubles"]

    def test_skips_comments_blank_lines_and_bullets(self):
        text = "# Project terms\n\n- roto: rotoscoping\n* comp - compositing\n1. FG: foreground"
        assert glossary_terms(text) == ["roto", "comp", "FG"]

    def test_bare_lines_count_only_when_short(self):
        text = (
            "roto\n"
            "this line is a whole sentence with no separator, so it is not a term\n"
        )
        assert glossary_terms(text) == ["roto"]

    def test_drops_terms_containing_the_hotword_separator(self):
        assert glossary_terms("BG, FG: background and foreground") == []

    def test_reads_the_shipped_global_glossary(self):
        terms = glossary_terms(get_default_glossary_global())
        assert "comp" in terms and "digi-doubles" in terms
        assert all(len(term) <= 40 for term in terms)


class TestBuildHotwords:
    def test_project_terms_come_first_and_duplicates_are_dropped(self):
        hotwords = build_hotwords("mk020 - market\nComp - ours", "comp: x\nroto: y")
        assert hotwords == "mk020, Comp, roto"

    def test_nothing_to_send_is_none(self):
        assert build_hotwords("", "") is None
        assert build_hotwords("# only a comment", "") is None

    def test_budget_cuts_global_terms_before_project_terms(self):
        project = "\n".join(f"shot{i:03d} - a shot" for i in range(5))
        hotwords = build_hotwords(project, "comp: x\nroto: y", max_chars=40)
        assert hotwords == "shot000, shot001, shot002, shot003, comp"
        assert len(hotwords) <= 40

    def test_default_budget_is_respected(self):
        project = "\n".join(f"sequence{i:04d} - a sequence" for i in range(200))
        assert len(build_hotwords(project, "")) <= 500
