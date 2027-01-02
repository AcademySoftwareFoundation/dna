"""Tests for ShotgridProvider refactoring."""

import os
from unittest import mock

import pytest

from dna.prodtrack_providers.prodtrack_provider_base import UserNotFoundError
from dna.prodtrack_providers.shotgrid import ShotgridProvider


class TestShotgridProviderRefactor:
    """Tests for ShotgridProvider refactoring (sudo support)."""

    @pytest.fixture
    def mock_shotgun(self):
        """Mock shotgun_api3.Shotgun class."""
        with mock.patch("dna.prodtrack_providers.shotgrid.Shotgun") as mock_sg:
            yield mock_sg

    @pytest.fixture
    def provider(self, mock_shotgun):
        """Create a ShotgridProvider instance."""
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            return ShotgridProvider(connect=True)

    def test_init_connects_by_default(self, mock_shotgun):
        """Test that __init__ connects by default."""
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            provider = ShotgridProvider()
            mock_shotgun.assert_called_once_with(
                "https://test.shotgunstudio.com",
                "test_script",
                "test_key",
                sudo_as_login=None,
            )
            assert provider.sg is not None

    def test_init_with_sudo_user(self, mock_shotgun):
        """Test that __init__ accepts sudo_user."""
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            provider = ShotgridProvider(sudo_user="admin")
            mock_shotgun.assert_called_once_with(
                "https://test.shotgunstudio.com",
                "test_script",
                "test_key",
                sudo_as_login="admin",
            )
            assert provider.sudo_user == "admin"

    def test_set_sudo_user_reconnects(self, provider, mock_shotgun):
        """Test that set_sudo_user updates sudo_user and reconnects."""
        # Reset mock to clear init call
        mock_shotgun.reset_mock()

        provider.set_sudo_user("new_admin")

        assert provider.sudo_user == "new_admin"
        mock_shotgun.assert_called_once_with(
            "https://test.shotgunstudio.com",
            "test_script",
            "test_key",
            sudo_as_login="new_admin",
        )

    def test_sudo_context_manager(self, provider, mock_shotgun):
        """Test that sudo context manager temporarily switches user."""
        # Main connection
        assert provider._sg == provider.sg

        # Configure mock_shotgun to return valid mocks that are different
        # We need this because provider.sudo() creates a NEW Shotgun instance
        # and we leverage that reference equality to check if we switched connections
        mock_shotgun.side_effect = [mock.MagicMock(), mock.MagicMock()]

        # Reset mock to clear previous calls
        mock_shotgun.reset_mock()

        with provider.sudo("temp_user"):
            # Inside context, _sg should be the temporary connection
            assert provider._sg != provider.sg
            assert provider._sudo_connection is not None

            # Verify temporary connection was created with correct user
            mock_shotgun.assert_called_with(
                "https://test.shotgunstudio.com",
                "test_script",
                "test_key",
                sudo_as_login="temp_user",
            )

            # Verify logic uses _sg (mocked Find call)
            provider._sg.find.return_value = []
            provider.find("shot", [])
            provider._sg.find.assert_called()

        # After context, should revert to main connection
        assert provider._sg == provider.sg
        assert provider._sudo_connection is None

    def test_sudo_context_manager_nested_or_exception(self, provider, mock_shotgun):
        """Test sudo context manager cleanup on exception."""
        original_sg = provider.sg

        try:
            with provider.sudo("error_user"):
                raise ValueError("Oops")
        except ValueError:
            pass

        # Should cleanly revert
        assert provider._sg == original_sg
        assert provider._sudo_connection is None

    def test_publish_note_creates_note(self, provider, mock_shotgun):
        """Test publish_note creates a note with correct data."""
        # Setup mocks
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance

        # Mock version find
        mock_sg_instance.find_one.side_effect = [
            # 1. Version lookup
            {"id": 101, "project": {"type": "Project", "id": 1}},
            # 2. Duplicate check (None = no duplicate)
            None,
            # 3. User lookup (if applicable) - skipped if email is None
            # 3. Transcript lookup (None = no transcript to link)
            None,
        ]

        mock_sg_instance.create.return_value = {"id": 200}

        # Execute
        note_id = provider.publish_note(
            version_id="101",
            content="Test content",
            subject="Test subject",
            to_users=[],
            cc_users=[],
            links=[],
        )

        assert note_id == "200"
        mock_sg_instance.create.assert_called_once()
        call_args = mock_sg_instance.create.call_args
        assert call_args[0][0] == "Note"
        data = call_args[0][1]
        assert data["content"] == "Test content"
        assert data["subject"] == "Test subject"
        assert data["project"] == {"type": "Project", "id": 1}

    def test_publish_note_handles_duplicate(self, provider, mock_shotgun):
        """Test publish_note returns existing ID if duplicate found."""
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance

        mock_sg_instance.find_one.side_effect = [
            # 1. Version lookup
            {"id": 101, "project": {"type": "Project", "id": 1}},
            # 2. Duplicate check (Finds existing)
            {"id": 999},
            # 3. Transcript lookup
            None,
        ]

        note_id = provider.publish_note(
            version_id="101",
            content="Check",
            subject="Check",
            to_users=[],
            cc_users=[],
            links=[],
        )

        assert note_id == "999"
        mock_sg_instance.create.assert_not_called()

    def test_publish_note_with_author(self, provider, mock_shotgun):
        """Test publish_note uses sudo when author is provided."""
        # Reset side effect connection mocking issues
        # provider._sg accesses self._sudo_connection or self.sg.
        # self.sg comes from init.
        # We need to ensure logic flow works.

        # Mock find calls
        # We need flexible side_effect because sudo() might trigger new Shotgun() calls

        # Let's mock the main connection's methods
        provider.sg.find_one.side_effect = [
            # 1. Version lookup (main conn)
            {"id": 101, "project": {"type": "Project", "id": 1}},
            # 2. Duplicate check (main conn)
            None,
            # 3. Transcript lookup (main conn)
            None,
        ]

        # Mock get_user_by_email
        with mock.patch.object(provider, "get_user_by_email") as mock_get_user:
            mock_user = mock.Mock()
            mock_user.login = "author_login"
            mock_get_user.return_value = mock_user

            # Use real sudo logic which creates new Shotgun instance
            # We want to verify that create is called on the NEW instance

            provider.publish_note(
                version_id="101",
                content="C",
                subject="S",
                to_users=[],
                cc_users=[],
                links=[],
                author_email="auth@ex.com",
            )

            # verify sudo call
            # mock_shotgun was called for init, then for sudo.
            # last call to Shotgun class should have sudo_as_login='author_login'
            assert mock_shotgun.call_args[1]["sudo_as_login"] == "author_login"

            # Verify create called on the returned instance
            sudo_instance = mock_shotgun.return_value
            sudo_instance.create.assert_called()

    def test_publish_note_raises_error_when_author_not_found(
        self, provider, mock_shotgun
    ):
        """Test publish_note raises error when author email is not found."""
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance

        # Mock find calls
        provider.sg.find_one.side_effect = [
            # 1. Version lookup
            {"id": 101, "project": {"type": "Project", "id": 1}},
            # 2. Duplicate check (None = no duplicate)
            None,
            # 3. User lookup (raising ValueError)
        ]

        # Mock get_user_by_email to raise ValueError
        with mock.patch.object(provider, "get_user_by_email") as mock_get_user:
            mock_get_user.side_effect = ValueError("User not found")

            # Expect UserNotFoundError (which wraps the ValueError)
            with pytest.raises(
                UserNotFoundError,
                match="Author not found in ShotGrid: unknown@example.com",
            ):
                provider.publish_note(
                    version_id="101",
                    content="Test",
                    subject="Test",
                    to_users=[],
                    cc_users=[],
                    links=[],
                    author_email="unknown@example.com",
                )

    def test_update_version_status_success(self, provider, mock_shotgun):
        """Test update_version_status calls ShotGrid update and returns True."""
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        provider._sudo_connection = None

        result = provider.update_version_status(101, "rev")

        assert result is True
        mock_sg_instance.update.assert_called_once_with(
            "Version", 101, {"sg_status_list": "rev"}
        )

    def test_update_note_without_links_leaves_note_links_alone(
        self, provider, mock_shotgun
    ):
        """No links argument means note_links is not touched."""
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        provider._sudo_connection = None

        result = provider.update_note(note_id="505", content="Body", subject="Sub")

        assert result is True
        mock_sg_instance.find_one.assert_not_called()
        mock_sg_instance.update.assert_called_once_with(
            "Note", 505, {"content": "Body", "subject": "Sub"}
        )

    def test_update_note_merges_links_with_existing(self, provider, mock_shotgun):
        """Requested links are unioned with the note's current links (#222)."""
        from dna.models.entity import Playlist, Shot

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        provider._sudo_connection = None
        mock_sg_instance.find_one.side_effect = [
            # 1. Current note_links
            {
                "id": 505,
                "note_links": [
                    {"type": "Version", "id": 104, "name": "v001"},
                    {"type": "Shot", "id": 7, "name": "added_by_hand"},
                ],
            },
            # 2. Transcript lookup (none to link)
            None,
        ]

        result = provider.update_note(
            note_id="505",
            content="Body",
            version_id="104",
            links=[Shot(id="42"), Playlist(id="100"), Shot(id="7")],
        )

        assert result is True
        assert mock_sg_instance.find_one.call_args_list[0] == mock.call(
            "Note", [["id", "is", 505]], ["note_links"]
        )
        mock_sg_instance.update.assert_called_once_with(
            "Note",
            505,
            {
                "content": "Body",
                "note_links": [
                    {"type": "Version", "id": 104},
                    {"type": "Shot", "id": 7},
                    {"type": "Shot", "id": 42},
                    {"type": "Playlist", "id": 100},
                ],
            },
        )

    def test_update_version_status_failure(self, provider, mock_shotgun):
        """Test update_version_status returns False when ShotGrid raises."""
        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        provider._sudo_connection = None
        mock_sg_instance.update.side_effect = Exception("ShotGrid error")

        result = provider.update_version_status(101, "rev")

        assert result is False

    def test_update_version_status_not_connected(self, provider, mock_shotgun):
        """Test update_version_status raises when not connected."""
        provider.sg = None
        provider._sudo_connection = None

        with pytest.raises(ValueError, match="Not connected to ShotGrid"):
            provider.update_version_status(101, "rev")


class TestShotgridProviderPublishTranscript:
    """publish_transcript / update_transcript write transcripts to the configured SG custom entity."""

    @pytest.fixture
    def mock_shotgun(self):
        with mock.patch("dna.prodtrack_providers.shotgrid.Shotgun") as mock_sg:
            yield mock_sg

    @pytest.fixture
    def provider(self, mock_shotgun):
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            return ShotgridProvider(connect=True)

    def test_publish_transcript_creates_row_with_default_entity_type(
        self, provider, mock_shotgun
    ):
        """Default entity slot is CustomEntity01."""
        from datetime import date as date_

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        mock_sg_instance.create.return_value = {"id": 9001}

        entity_id = provider.publish_transcript(
            project_id=1,
            playlist_id=42,
            version_id=101,
            meeting_id="m-abc",
            meeting_date=date_(2026, 4, 15),
            platform="google_meet",
            body="Cameron: hello",
        )

        assert entity_id == "9001"
        call_args = mock_sg_instance.create.call_args
        assert call_args[0][0] == "CustomEntity01"
        payload = call_args[0][1]
        assert payload["project"] == {"type": "Project", "id": 1}
        assert payload["sg_playlist"] == {"type": "Playlist", "id": 42}
        assert payload["sg_version_in_review"] == {"type": "Version", "id": 101}
        assert payload["sg_meeting_id"] == "m-abc"
        assert payload["sg_platform"] == "google_meet"
        assert payload["sg_transcript_body"] == "Cameron: hello"
        assert payload["sg_meeting_date"] == "2026-04-15"
        assert "code" in payload and payload["code"]

    def test_publish_transcript_honours_env_override(self, provider, mock_shotgun):
        """SHOTGRID_TRANSCRIPT_ENTITY env var switches the target slot."""
        from datetime import date as date_

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        mock_sg_instance.create.return_value = {"id": 9002}

        with mock.patch.dict(
            os.environ, {"SHOTGRID_TRANSCRIPT_ENTITY": "CustomEntity05"}
        ):
            provider.publish_transcript(
                project_id=1,
                playlist_id=42,
                version_id=101,
                meeting_id="m-abc",
                meeting_date=date_(2026, 4, 15),
                platform="google_meet",
                body="hello",
            )

        assert mock_sg_instance.create.call_args[0][0] == "CustomEntity05"

    def test_publish_transcript_not_connected_raises(self, provider, mock_shotgun):
        """When not connected, raise a clear error rather than leaking AttributeError."""
        from datetime import date as date_

        provider.sg = None
        provider._sudo_connection = None
        with pytest.raises(ValueError, match="Not connected to ShotGrid"):
            provider.publish_transcript(
                project_id=1,
                playlist_id=42,
                version_id=101,
                meeting_id="m-abc",
                meeting_date=date_(2026, 4, 15),
                platform="google_meet",
                body="hello",
            )

    def test_update_transcript_only_patches_body_and_date(self, provider, mock_shotgun):
        """Update only patches body and meeting_date; other fields stay untouched."""
        from datetime import date as date_

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance

        ok = provider.update_transcript(
            entity_type="CustomEntity01",
            entity_id=9001,
            body="Cameron: updated",
            meeting_date=date_(2026, 4, 16),
        )

        assert ok is True
        call_args = mock_sg_instance.update.call_args
        assert call_args[0][0] == "CustomEntity01"
        assert call_args[0][1] == 9001
        patch = call_args[0][2]
        assert patch == {
            "sg_transcript_body": "Cameron: updated",
            "sg_meeting_date": "2026-04-16",
        }

    def test_update_transcript_uses_caller_supplied_entity_type(
        self, provider, mock_shotgun
    ):
        """entity_type must come from the caller, not from the current env."""
        from datetime import date as date_

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance

        with mock.patch.dict(
            os.environ, {"SHOTGRID_TRANSCRIPT_ENTITY": "CustomEntity99"}
        ):
            provider.update_transcript(
                entity_type="CustomEntity01",
                entity_id=9001,
                body="x",
                meeting_date=date_(2026, 4, 16),
            )

        assert mock_sg_instance.update.call_args[0][0] == "CustomEntity01"

    def test_update_transcript_swallows_sg_errors_and_returns_false(
        self, provider, mock_shotgun
    ):
        """Swallow SG write errors and return False so the endpoint can decide based on body_hash."""
        from datetime import date as date_

        mock_sg_instance = mock_shotgun.return_value
        provider.sg = mock_sg_instance
        mock_sg_instance.update.side_effect = Exception("sg boom")

        ok = provider.update_transcript(
            entity_type="CustomEntity01",
            entity_id=9001,
            body="x",
            meeting_date=date_(2026, 4, 16),
        )

        assert ok is False


class TestShotgridProviderNoteTranscriptLink:
    """Published notes point at their version's transcript row via sg_linked_transcript.

    The row is found in ShotGrid, not DNA's bookkeeping, and linking is best
    effort: it never fails the note itself.
    """

    VERSION = {"id": 101, "project": {"type": "Project", "id": 1}}
    TRANSCRIPT = {"type": "CustomEntity01", "id": 9001}
    LINK = {"sg_linked_transcript": {"type": "CustomEntity01", "id": 9001}}

    @pytest.fixture
    def mock_shotgun(self):
        with mock.patch("dna.prodtrack_providers.shotgrid.Shotgun") as mock_sg:
            yield mock_sg

    @pytest.fixture
    def provider(self, mock_shotgun):
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            return ShotgridProvider(connect=True)

    def _publish(self, provider, **kwargs):
        return provider.publish_note(
            version_id="101",
            content="Body",
            subject="Sub",
            to_users=[],
            cc_users=[],
            links=[],
            **kwargs,
        )

    def test_publish_note_links_newest_transcript_for_version(
        self, provider, mock_shotgun
    ):
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.side_effect = [self.VERSION, None, self.TRANSCRIPT]
        sg.create.return_value = {"id": 200}

        assert self._publish(provider) == "200"

        assert sg.find_one.call_args_list[2] == mock.call(
            "CustomEntity01",
            [["sg_version_in_review", "is", {"type": "Version", "id": 101}]],
            ["id"],
            order=[{"field_name": "updated_at", "direction": "desc"}],
        )
        sg.update.assert_called_once_with("Note", 200, self.LINK)

    def test_publish_note_looks_up_configured_transcript_entity(
        self, provider, mock_shotgun
    ):
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.side_effect = [self.VERSION, None, None]
        sg.create.return_value = {"id": 200}

        with mock.patch.dict(
            os.environ, {"SHOTGRID_TRANSCRIPT_ENTITY": "CustomEntity05"}
        ):
            self._publish(provider)

        assert sg.find_one.call_args_list[2][0][0] == "CustomEntity05"

    def test_publish_note_without_transcript_leaves_field_alone(
        self, provider, mock_shotgun
    ):
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.side_effect = [self.VERSION, None, None]
        sg.create.return_value = {"id": 200}

        assert self._publish(provider) == "200"
        sg.update.assert_not_called()

    def test_publish_note_still_succeeds_when_linking_fails(
        self, provider, mock_shotgun, caplog
    ):
        """No transcript entity / no Note field on the site: warn, don't fail."""
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.side_effect = [self.VERSION, None, Exception("no such entity")]
        sg.create.return_value = {"id": 200}

        with caplog.at_level("WARNING"):
            assert self._publish(provider) == "200"

        sg.update.assert_not_called()
        assert "Could not link note 200" in caplog.text

    def test_publish_note_links_as_script_user_after_sudo_create(
        self, provider, mock_shotgun
    ):
        """The create runs as the author; the link write must not."""
        script_sg = mock_shotgun.return_value
        provider.sg = script_sg
        script_sg.find_one.side_effect = [self.VERSION, None, self.TRANSCRIPT]
        author_sg = mock.MagicMock()
        author_sg.create.return_value = {"id": 200}
        mock_shotgun.side_effect = [author_sg]

        with mock.patch.object(provider, "get_user_by_email") as get_user:
            get_user.return_value = mock.Mock(login="author_login")
            self._publish(provider, author_email="auth@ex.com")

        author_sg.create.assert_called_once()
        author_sg.update.assert_not_called()
        script_sg.update.assert_called_once_with("Note", 200, self.LINK)

    def test_publish_note_duplicate_is_linked_too(self, provider, mock_shotgun):
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.side_effect = [self.VERSION, {"id": 999}, self.TRANSCRIPT]

        assert self._publish(provider) == "999"

        sg.create.assert_not_called()
        sg.update.assert_called_once_with("Note", 999, self.LINK)

    def test_update_note_links_transcript_on_republish(self, provider, mock_shotgun):
        sg = mock_shotgun.return_value
        provider.sg = sg
        sg.find_one.return_value = self.TRANSCRIPT

        assert provider.update_note(note_id="505", content="Body", version_id="101")

        assert sg.update.call_args_list == [
            mock.call("Note", 505, {"content": "Body"}),
            mock.call("Note", 505, self.LINK),
        ]


class TestShotgridProviderTranscriptWithoutPlatform:
    """An in-room review has no platform; sg_platform must not be sent."""

    def test_platform_is_left_off_the_row(self):
        from datetime import date as date_

        with mock.patch("dna.prodtrack_providers.shotgrid.Shotgun") as mock_shotgun:
            with mock.patch.dict(
                os.environ,
                {
                    "SHOTGRID_URL": "https://test.shotgunstudio.com",
                    "SHOTGRID_SCRIPT_NAME": "test_script",
                    "SHOTGRID_API_KEY": "test_key",
                },
            ):
                provider = ShotgridProvider(connect=True)
            sg = mock_shotgun.return_value
            provider.sg = sg
            sg.create.return_value = {"id": 312}

            provider.publish_transcript(
                project_id="124",
                playlist_id="45",
                version_id="6990",
                meeting_id="dna-session-abc",
                meeting_date=date_(2026, 10, 14),
                platform=None,
                body="Sam: looks good",
            )

        payload = sg.create.call_args.args[1]
        assert "sg_platform" not in payload
        assert payload["sg_meeting_id"] == "dna-session-abc"


class TestShotgridProviderRecordingClips:
    """Recording clips become Versions linked only from the transcript row."""

    @pytest.fixture
    def mock_shotgun(self):
        with mock.patch("dna.prodtrack_providers.shotgrid.Shotgun") as mock_sg:
            yield mock_sg

    @pytest.fixture
    def sg(self, mock_shotgun):
        return mock_shotgun.return_value

    @pytest.fixture
    def provider(self, mock_shotgun, sg):
        with mock.patch.dict(
            os.environ,
            {
                "SHOTGRID_URL": "https://test.shotgunstudio.com",
                "SHOTGRID_SCRIPT_NAME": "test_script",
                "SHOTGRID_API_KEY": "test_key",
            },
        ):
            provider = ShotgridProvider(connect=True)
        provider.sg = sg
        return provider

    def test_clip_version_has_no_link_to_a_shot_or_the_reviewed_version(
        self, provider, sg
    ):
        sg.find_one.return_value = {"type": "HumanUser", "id": 17}
        sg.create.return_value = {"type": "Version", "id": 9001}

        version_id = provider.publish_recording_clip(
            project_id="124",
            name="mk020_0010_comp_v003_recording_2026-10-14_170000_clip01",
            path="/recordings/clip01.mp4",
            author_email="ada@example.com",
        )

        assert version_id == "9001"
        entity_type, payload = sg.create.call_args.args
        assert entity_type == "Version"
        assert payload["code"] == (
            "mk020_0010_comp_v003_recording_2026-10-14_170000_clip01"
        )
        assert payload["project"] == {"type": "Project", "id": 124}
        assert payload["user"] == {"type": "HumanUser", "id": 17}
        assert "entity" not in payload
        assert not any("version" in key for key in payload)
        sg.upload.assert_called_once_with(
            "Version", 9001, "/recordings/clip01.mp4", field_name="sg_uploaded_movie"
        )

    def test_an_unknown_author_is_left_off(self, provider, sg):
        sg.find_one.return_value = None
        sg.create.return_value = {"type": "Version", "id": 9001}

        provider.publish_recording_clip(
            project_id="124", name="clip", path="/c.mp4", author_email="x@example.com"
        )

        assert "user" not in sg.create.call_args.args[1]

    def test_no_author_means_no_user_lookup(self, provider, sg):
        sg.create.return_value = {"type": "Version", "id": 9001}

        provider.publish_recording_clip(project_id="124", name="clip", path="/c.mp4")

        sg.find_one.assert_not_called()

    def test_a_failed_upload_removes_the_empty_version(self, provider, sg):
        sg.create.return_value = {"type": "Version", "id": 9001}
        sg.upload.side_effect = RuntimeError("timeout")

        with pytest.raises(RuntimeError, match="timeout"):
            provider.publish_recording_clip(
                project_id="124", name="clip", path="/c.mp4"
            )

        sg.delete.assert_called_once_with("Version", 9001)

    def test_a_failed_cleanup_still_reports_the_upload_error(self, provider, sg):
        sg.create.return_value = {"type": "Version", "id": 9001}
        sg.upload.side_effect = RuntimeError("timeout")
        sg.delete.side_effect = RuntimeError("also down")

        with pytest.raises(RuntimeError, match="timeout"):
            provider.publish_recording_clip(
                project_id="124", name="clip", path="/c.mp4"
            )

    def test_link_adds_to_the_rows_recordings_without_replacing_them(
        self, provider, sg
    ):
        provider.link_recording_clip(
            entity_type="CustomEntity14", entity_id="312", clip_version_id="9001"
        )

        sg.update.assert_called_once_with(
            "CustomEntity14",
            312,
            {"sg_versions": [{"type": "Version", "id": 9001}]},
            multi_entity_update_modes={"sg_versions": "add"},
        )

    def test_not_connected(self, provider):
        provider.sg = None
        provider._sudo_connection = None

        with pytest.raises(ValueError, match="Not connected"):
            provider.publish_recording_clip(
                project_id="124", name="clip", path="/c.mp4"
            )
        with pytest.raises(ValueError, match="Not connected"):
            provider.link_recording_clip(
                entity_type="CustomEntity14", entity_id="312", clip_version_id="1"
            )
