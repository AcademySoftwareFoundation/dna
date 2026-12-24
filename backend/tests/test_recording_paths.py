"""Tests for where recordings are kept and what the files are called."""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from dna.recording.paths import (
    allow_any_recording_path,
    clip_filename,
    clip_name,
    recording_root,
    resolve_recording_folder,
    safe_name,
    session_folder,
)

DAY = date(2026, 10, 14)
STARTED = datetime(2026, 10, 14, 17, 5, 3, tzinfo=timezone.utc)


class TestRecordingRoot:
    def test_defaults_to_a_recordings_folder(self, monkeypatch, tmp_path):
        monkeypatch.delenv("DNA_RECORDING_ROOT", raising=False)
        monkeypatch.chdir(tmp_path)
        assert recording_root() == (tmp_path / "recordings").resolve()

    def test_reads_the_environment(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DNA_RECORDING_ROOT", str(tmp_path / "share"))
        assert recording_root() == (tmp_path / "share").resolve()


class TestSafeName:
    def test_plain_names_are_kept(self):
        assert safe_name("mk020_0010_comp_v003") == "mk020_0010_comp_v003"

    def test_separators_cannot_climb_out_of_the_folder(self):
        assert "/" not in safe_name("../../etc/passwd")
        assert "\\" not in safe_name("..\\..\\windows")
        assert safe_name("..") == "untitled"

    def test_reserved_characters_and_whitespace(self):
        assert safe_name('a:b*c?"d"') == "a_b_c__d_"
        assert safe_name("  Morning   dailies  ") == "Morning dailies"

    def test_empty_uses_the_fallback(self):
        assert safe_name("", fallback="session") == "session"


class TestLayout:
    def test_session_folder(self):
        folder = session_folder(Path("/data"), "Mako", "Morning dailies", DAY)
        assert folder == Path("/data/Mako/Morning dailies_2026-10-14")

    def test_clip_name_and_filename(self):
        assert (
            clip_name("mk020_0010_comp_v003", STARTED, 1)
            == "mk020_0010_comp_v003_recording_2026-10-14_170503_clip01"
        )
        assert clip_filename("mk020_0010_comp_v003", STARTED, 12).endswith(
            "_clip12.mp4"
        )


class TestResolveRecordingFolder:
    @pytest.fixture
    def root(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DNA_RECORDING_ROOT", str(tmp_path / "share"))
        monkeypatch.delenv("DNA_RECORDING_ALLOW_ANY_PATH", raising=False)
        return (tmp_path / "share").resolve()

    def test_no_choice_is_the_root(self, root):
        assert resolve_recording_folder("") == root
        assert resolve_recording_folder("   ") == root

    def test_a_relative_choice_is_inside_the_root(self, root):
        assert resolve_recording_folder("dailies/ada") == root / "dailies" / "ada"

    def test_an_absolute_choice_inside_the_root_is_kept(self, root):
        assert resolve_recording_folder(str(root / "ada")) == root / "ada"
        assert resolve_recording_folder(str(root)) == root

    @pytest.mark.parametrize("choice", ["../elsewhere", "a/../../b", "/etc"])
    def test_anything_outside_the_root_is_refused(self, root, choice):
        with pytest.raises(ValueError, match="must be inside"):
            resolve_recording_folder(choice)

    def test_a_sibling_whose_name_starts_like_the_root_is_refused(self, root):
        with pytest.raises(ValueError, match="must be inside"):
            resolve_recording_folder(str(root) + "-private")

    def test_a_null_byte_is_refused(self, root):
        with pytest.raises(ValueError, match="not a valid path"):
            resolve_recording_folder("a\x00b")

    def test_any_absolute_path_when_the_deployment_allows_it(
        self, root, monkeypatch, tmp_path
    ):
        monkeypatch.setenv("DNA_RECORDING_ALLOW_ANY_PATH", "true")
        assert allow_any_recording_path() is True
        elsewhere = tmp_path / "elsewhere"
        assert resolve_recording_folder(str(elsewhere)) == elsewhere.resolve()

    def test_a_relative_path_is_refused_when_any_path_is_allowed(
        self, root, monkeypatch
    ):
        monkeypatch.setenv("DNA_RECORDING_ALLOW_ANY_PATH", "true")
        with pytest.raises(ValueError, match="absolute"):
            resolve_recording_folder("dailies")
