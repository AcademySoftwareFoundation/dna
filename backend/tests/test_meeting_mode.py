"""Tests for meeting mode config and GET /transcription/capabilities."""

import pytest

from dna.meeting_mode import (
    available_meeting_modes,
    default_meeting_mode,
    in_room_transcription_enabled,
)
from dna.models.transcription import MeetingMode
from dna.models.user_settings import UserSettingsUpdate


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", raising=False)
    monkeypatch.delenv("DNA_DEFAULT_MEETING_MODE", raising=False)
    monkeypatch.delenv("DNA_IN_ROOM_SPEAKER_DETECTION", raising=False)


class TestMeetingModeConfig:
    def test_in_room_is_off_by_default(self):
        assert in_room_transcription_enabled() is False
        assert available_meeting_modes() == [MeetingMode.VIDEO_CONFERENCE]
        assert default_meeting_mode() == MeetingMode.VIDEO_CONFERENCE

    def test_enabling_in_room_adds_the_mode_without_changing_the_default(
        self, monkeypatch
    ):
        monkeypatch.setenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "TRUE")
        assert available_meeting_modes() == [
            MeetingMode.VIDEO_CONFERENCE,
            MeetingMode.IN_ROOM,
        ]
        assert default_meeting_mode() == MeetingMode.VIDEO_CONFERENCE

    def test_default_can_be_in_room_when_enabled(self, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "true")
        monkeypatch.setenv("DNA_DEFAULT_MEETING_MODE", " In_Room ")
        assert default_meeting_mode() == MeetingMode.IN_ROOM

    def test_in_room_default_is_ignored_while_in_room_is_disabled(self, monkeypatch):
        monkeypatch.setenv("DNA_DEFAULT_MEETING_MODE", "in_room")
        assert default_meeting_mode() == MeetingMode.VIDEO_CONFERENCE

    def test_unknown_default_falls_back(self, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "true")
        monkeypatch.setenv("DNA_DEFAULT_MEETING_MODE", "in_person")
        assert default_meeting_mode() == MeetingMode.VIDEO_CONFERENCE


class TestCapabilitiesEndpoint:
    def test_video_conference_only_by_default(self, auth_client):
        response = auth_client.get("/transcription/capabilities")
        assert response.status_code == 200
        assert response.json() == {
            "meeting_modes": ["video_conference"],
            "default_meeting_mode": "video_conference",
            "in_room_speaker_detection": False,
        }

    def test_reports_in_room_when_enabled(self, auth_client, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "true")
        monkeypatch.setenv("DNA_DEFAULT_MEETING_MODE", "in_room")
        response = auth_client.get("/transcription/capabilities")
        assert response.json() == {
            "meeting_modes": ["video_conference", "in_room"],
            "default_meeting_mode": "in_room",
            "in_room_speaker_detection": True,
        }

    def test_reports_speaker_detection_turned_off(self, auth_client, monkeypatch):
        monkeypatch.setenv("DNA_ENABLE_IN_ROOM_TRANSCRIPTION", "true")
        monkeypatch.setenv("DNA_IN_ROOM_SPEAKER_DETECTION", "false")
        response = auth_client.get("/transcription/capabilities")
        assert response.json()["in_room_speaker_detection"] is False


class TestMeetingModeUserSetting:
    def test_accepts_known_modes_and_empty(self):
        for value in ("video_conference", "in_room", ""):
            assert UserSettingsUpdate(meeting_mode=value).meeting_mode == value

    def test_rejects_unknown_mode(self):
        with pytest.raises(ValueError):
            UserSettingsUpdate(meeting_mode="in_person")
