"""Tests for where recordings are kept and what the files are called."""

from datetime import date, datetime, timezone
from pathlib import Path

from dna.recording.paths import (
    clip_filename,
    clip_name,
    recording_root,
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
