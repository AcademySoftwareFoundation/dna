"""Tests for user settings functionality."""

from datetime import datetime, timezone
from unittest import mock

import pytest
from main import app, get_storage_provider_cached

from dna.models.user_settings import (
    UserSettings,
    UserSettingsUpdate,
)
from dna.note_prompt_config import get_default_note_prompt


class TestUserSettingsModels:
    """Tests for UserSettings Pydantic models."""

    def test_user_settings_update_defaults(self):
        """Test UserSettingsUpdate default values."""
        update = UserSettingsUpdate()
        assert update.note_prompt is None
        assert update.preferred_model is None
        assert update.regenerate_on_version_change is None
        assert update.regenerate_on_transcript_update is None
        assert update.sync_prodtrack_tab_on_version_change is None
        assert update.transcription_language is None

    def test_transcription_language_accepts_iso_code_or_auto(self):
        assert (
            UserSettingsUpdate(transcription_language="en").transcription_language
            == "en"
        )
        assert (
            UserSettingsUpdate(transcription_language="").transcription_language == ""
        )

    def test_transcription_language_rejects_garbage(self):
        with pytest.raises(ValueError):
            UserSettingsUpdate(transcription_language="English")
        with pytest.raises(ValueError):
            UserSettingsUpdate(transcription_language="EN")

    def test_user_settings_update_with_values(self):
        """Test UserSettingsUpdate with values."""
        update = UserSettingsUpdate(
            note_prompt="Custom prompt for notes",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=False,
        )
        assert update.note_prompt == "Custom prompt for notes"
        assert update.regenerate_on_version_change is True
        assert update.regenerate_on_transcript_update is False

    def test_user_settings_full_model(self):
        """Test full UserSettings model with alias."""
        now = datetime.now(timezone.utc)
        settings = UserSettings(
            _id="abc123",
            user_email="user@example.com",
            note_prompt="My custom prompt",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=False,
            sync_prodtrack_tab_on_version_change=True,
            updated_at=now,
            created_at=now,
        )
        assert settings.id == "abc123"
        assert settings.user_email == "user@example.com"
        assert settings.note_prompt == "My custom prompt"
        assert settings.regenerate_on_version_change is True
        assert settings.regenerate_on_transcript_update is False
        assert settings.sync_prodtrack_tab_on_version_change is True

    def test_user_settings_defaults(self):
        """Test UserSettings default values."""
        now = datetime.now(timezone.utc)
        settings = UserSettings(
            _id="abc123",
            user_email="user@example.com",
            updated_at=now,
            created_at=now,
        )
        assert settings.note_prompt == ""
        assert settings.preferred_model == ""
        assert settings.regenerate_on_version_change is False
        assert settings.regenerate_on_transcript_update is False
        assert settings.sync_prodtrack_tab_on_version_change is True
        assert settings.transcription_language == "en"

    def test_user_settings_with_preferred_model(self):
        """Test UserSettings with preferred_model set."""
        now = datetime.now(timezone.utc)
        settings = UserSettings(
            _id="abc123",
            user_email="user@example.com",
            preferred_model="gpt-4o",
            updated_at=now,
            created_at=now,
        )
        assert settings.preferred_model == "gpt-4o"

    def test_user_settings_update_with_preferred_model(self):
        """Test UserSettingsUpdate with preferred_model."""
        update = UserSettingsUpdate(preferred_model="gpt-4o")
        assert update.preferred_model == "gpt-4o"


class TestUserSettingsEndpoints:
    """Tests for user settings API endpoints."""

    @pytest.fixture
    def mock_storage_provider(self):
        """Create a mock storage provider."""
        return mock.AsyncMock()

    def test_get_user_settings_returns_200(self, mock_storage_provider, auth_client):
        """Test GET /users/{user_email}/settings returns settings."""
        now = datetime.now(timezone.utc)
        mock_storage_provider.get_user_settings.return_value = UserSettings(
            _id="settings1",
            user_email="test@example.com",
            note_prompt="Custom prompt",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=False,
            updated_at=now,
            created_at=now,
        )

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.get("/users/test@example.com/settings")
            assert response.status_code == 200
            data = response.json()
            assert data["user_email"] == "test@example.com"
            assert data["note_prompt"] == "Custom prompt"
            assert data["default_note_prompt"] == get_default_note_prompt()
            assert data["regenerate_on_version_change"] is True
            assert data["regenerate_on_transcript_update"] is False
            assert data["sync_prodtrack_tab_on_version_change"] is True
            assert data["transcription_language"] == "en"
            mock_storage_provider.get_user_settings.assert_called_once_with(
                "test@example.com"
            )
        finally:
            app.dependency_overrides.clear()

    def test_get_user_settings_no_document_returns_defaults(
        self, mock_storage_provider, auth_client
    ):
        """Test GET returns defaults and configured default prompt when user has no doc."""
        mock_storage_provider.get_user_settings.return_value = None

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.get("/users/test@example.com/settings")
            assert response.status_code == 200
            data = response.json()
            assert data["user_email"] == "test@example.com"
            assert data["note_prompt"] == ""
            assert data["default_note_prompt"] == get_default_note_prompt()
            assert data["regenerate_on_version_change"] is False
            assert data["regenerate_on_transcript_update"] is False
        finally:
            app.dependency_overrides.clear()

    def test_upsert_user_settings_returns_200(self, mock_storage_provider, auth_client):
        """Test PUT creates or updates user settings."""
        now = datetime.now(timezone.utc)
        mock_storage_provider.upsert_user_settings.return_value = UserSettings(
            _id="settings1",
            user_email="test@example.com",
            note_prompt="Updated prompt",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=True,
            updated_at=now,
            created_at=now,
        )

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.put(
                "/users/test@example.com/settings",
                json={
                    "note_prompt": "Updated prompt",
                    "regenerate_on_version_change": True,
                    "regenerate_on_transcript_update": True,
                },
            )
            assert response.status_code == 200
            data = response.json()
            assert data["note_prompt"] == "Updated prompt"
            assert data["default_note_prompt"] == get_default_note_prompt()
            assert data["regenerate_on_version_change"] is True
            assert data["regenerate_on_transcript_update"] is True
            mock_storage_provider.upsert_user_settings.assert_called_once()
        finally:
            app.dependency_overrides.clear()

    def test_upsert_user_settings_partial_update(
        self, mock_storage_provider, auth_client
    ):
        """Test PUT with partial settings update."""
        now = datetime.now(timezone.utc)
        mock_storage_provider.upsert_user_settings.return_value = UserSettings(
            _id="settings1",
            user_email="test@example.com",
            note_prompt="",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=False,
            updated_at=now,
            created_at=now,
        )

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.put(
                "/users/test@example.com/settings",
                json={
                    "regenerate_on_version_change": True,
                },
            )
            assert response.status_code == 200
            data = response.json()
            assert data["regenerate_on_version_change"] is True
            assert data["default_note_prompt"] == get_default_note_prompt()
            mock_storage_provider.upsert_user_settings.assert_called_once()
        finally:
            app.dependency_overrides.clear()

    def test_get_user_settings_empty_saved_prompt_includes_default_field(
        self, mock_storage_provider, auth_client
    ):
        """Stored user with empty note_prompt still receives default_note_prompt."""
        now = datetime.now(timezone.utc)
        mock_storage_provider.get_user_settings.return_value = UserSettings(
            _id="settings1",
            user_email="test@example.com",
            note_prompt="",
            regenerate_on_version_change=False,
            regenerate_on_transcript_update=False,
            updated_at=now,
            created_at=now,
        )

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.get("/users/test@example.com/settings")
            assert response.status_code == 200
            data = response.json()
            assert data["note_prompt"] == ""
            assert data["default_note_prompt"] == get_default_note_prompt()
        finally:
            app.dependency_overrides.clear()

    def test_delete_user_settings_returns_true(
        self, mock_storage_provider, auth_client
    ):
        """Test DELETE returns true when settings are deleted."""
        mock_storage_provider.delete_user_settings.return_value = True

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.delete("/users/test@example.com/settings")
            assert response.status_code == 200
            assert response.json() is True
            mock_storage_provider.delete_user_settings.assert_called_once_with(
                "test@example.com"
            )
        finally:
            app.dependency_overrides.clear()

    def test_delete_user_settings_returns_404(self, mock_storage_provider, auth_client):
        """Test DELETE returns 404 when settings not found."""
        mock_storage_provider.delete_user_settings.return_value = False

        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )

        try:
            response = auth_client.delete("/users/test@example.com/settings")
            assert response.status_code == 404
            data = response.json()
            assert "User settings not found" in data["detail"]
        finally:
            app.dependency_overrides.clear()

    def test_get_user_settings_returns_403_when_path_user_mismatch(
        self, mock_storage_provider, auth_client
    ):
        """Test GET returns 403 when path user_email does not match authenticated user."""
        app.dependency_overrides[get_storage_provider_cached] = (
            lambda: mock_storage_provider
        )
        try:
            response = auth_client.get("/users/other@example.com/settings")
            assert response.status_code == 403
            assert response.json()["detail"] == "Forbidden"
        finally:
            app.dependency_overrides.clear()


class TestStorageProviderUserSettings:
    """Tests for StorageProviderBase user settings methods."""

    @pytest.mark.asyncio
    async def test_base_class_user_settings_methods_raise_not_implemented(self):
        """Test that base class user settings methods raise NotImplementedError."""
        from dna.storage_providers.storage_provider_base import StorageProviderBase

        provider = StorageProviderBase()

        with pytest.raises(NotImplementedError):
            await provider.get_user_settings("user@example.com")

        with pytest.raises(NotImplementedError):
            await provider.upsert_user_settings(
                "user@example.com", UserSettingsUpdate()
            )

        with pytest.raises(NotImplementedError):
            await provider.delete_user_settings("user@example.com")


class TestMongoDBUserSettingsProvider:
    """Tests for MongoDBStorageProvider user settings implementation."""

    @pytest.fixture
    def mock_collection(self):
        """Create a mock MongoDB collection."""
        collection = mock.MagicMock()
        collection.find_one = mock.AsyncMock()
        collection.find_one_and_update = mock.AsyncMock()
        collection.delete_one = mock.AsyncMock()
        return collection

    @pytest.fixture
    def provider_with_mock(self, mock_collection):
        """Create a MongoDB provider with mocked collection."""
        pytest.importorskip("pymongo", reason="pymongo not installed")
        from dna.storage_providers.mongodb import MongoDBStorageProvider

        provider = MongoDBStorageProvider()
        mock_client = mock.MagicMock()
        mock_db = mock.MagicMock()
        mock_db.user_settings = mock_collection
        mock_client.dna = mock_db
        provider._client = mock_client
        return provider

    @pytest.mark.asyncio
    async def test_get_user_settings_returns_settings(
        self, provider_with_mock, mock_collection
    ):
        """Test get_user_settings returns settings when found."""
        from bson import ObjectId

        now = datetime.now(timezone.utc)
        mock_doc = {
            "_id": ObjectId(),
            "user_email": "user@example.com",
            "note_prompt": "Custom prompt",
            "regenerate_on_version_change": True,
            "regenerate_on_transcript_update": False,
            "sync_prodtrack_tab_on_version_change": False,
            "updated_at": now,
            "created_at": now,
        }
        mock_collection.find_one.return_value = mock_doc

        result = await provider_with_mock.get_user_settings("user@example.com")

        assert result is not None
        assert result.user_email == "user@example.com"
        assert result.note_prompt == "Custom prompt"
        assert result.regenerate_on_version_change is True
        assert result.regenerate_on_transcript_update is False
        assert result.sync_prodtrack_tab_on_version_change is False

    @pytest.mark.asyncio
    async def test_get_user_settings_returns_none(
        self, provider_with_mock, mock_collection
    ):
        """Test get_user_settings returns None when not found."""
        mock_collection.find_one.return_value = None

        result = await provider_with_mock.get_user_settings("user@example.com")

        assert result is None

    @pytest.mark.asyncio
    async def test_upsert_user_settings(self, provider_with_mock, mock_collection):
        """Test upsert_user_settings creates or updates settings."""
        from bson import ObjectId

        now = datetime.now(timezone.utc)
        mock_result = {
            "_id": ObjectId(),
            "user_email": "user@example.com",
            "note_prompt": "Updated prompt",
            "regenerate_on_version_change": True,
            "regenerate_on_transcript_update": True,
            "sync_prodtrack_tab_on_version_change": False,
            "updated_at": now,
            "created_at": now,
        }
        mock_collection.find_one_and_update.return_value = mock_result

        update_data = UserSettingsUpdate(
            note_prompt="Updated prompt",
            regenerate_on_version_change=True,
            regenerate_on_transcript_update=True,
        )
        result = await provider_with_mock.upsert_user_settings(
            "user@example.com", update_data
        )

        assert result.note_prompt == "Updated prompt"
        assert result.regenerate_on_version_change is True
        assert result.regenerate_on_transcript_update is True
        assert result.sync_prodtrack_tab_on_version_change is False
        mock_collection.find_one_and_update.assert_called_once()
        # Unset fields get their defaults only on insert; language defaults to
        # English so existing users keep today's behaviour.
        update_doc = mock_collection.find_one_and_update.call_args.args[1]
        assert update_doc["$setOnInsert"]["transcription_language"] == "en"
        assert "transcription_language" not in update_doc["$set"]

    @pytest.mark.asyncio
    async def test_upsert_user_settings_stores_auto_detect_as_empty_string(
        self, provider_with_mock, mock_collection
    ):
        """'' (auto-detect) must survive the None filter and be written."""
        from bson import ObjectId

        now = datetime.now(timezone.utc)
        mock_collection.find_one_and_update.return_value = {
            "_id": ObjectId(),
            "user_email": "user@example.com",
            "transcription_language": "",
            "updated_at": now,
            "created_at": now,
        }

        result = await provider_with_mock.upsert_user_settings(
            "user@example.com", UserSettingsUpdate(transcription_language="")
        )

        assert result.transcription_language == ""
        update_doc = mock_collection.find_one_and_update.call_args.args[1]
        assert update_doc["$set"]["transcription_language"] == ""
        assert "transcription_language" not in update_doc["$setOnInsert"]

    @pytest.mark.asyncio
    async def test_delete_user_settings_returns_true(
        self, provider_with_mock, mock_collection
    ):
        """Test delete_user_settings returns True when deleted."""
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 1
        mock_collection.delete_one.return_value = mock_result

        result = await provider_with_mock.delete_user_settings("user@example.com")

        assert result is True

    @pytest.mark.asyncio
    async def test_delete_user_settings_returns_false(
        self, provider_with_mock, mock_collection
    ):
        """Test delete_user_settings returns False when not found."""
        mock_result = mock.MagicMock()
        mock_result.deleted_count = 0
        mock_collection.delete_one.return_value = mock_result

        result = await provider_with_mock.delete_user_settings("user@example.com")

        assert result is False


class TestRecordingFolderSetting:
    """The recording location is checked against what the deployment allows."""

    @pytest.fixture
    def storage(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DNA_RECORDING_ROOT", str(tmp_path / "share"))
        monkeypatch.delenv("DNA_RECORDING_ALLOW_ANY_PATH", raising=False)
        storage = mock.AsyncMock()
        now = datetime.now(timezone.utc)

        async def upsert(user_email, data):
            return UserSettings(
                _id="settings1",
                user_email=user_email,
                recording_folder=data.recording_folder or "",
                updated_at=now,
                created_at=now,
            )

        storage.upsert_user_settings.side_effect = upsert
        app.dependency_overrides[get_storage_provider_cached] = lambda: storage
        yield storage
        app.dependency_overrides.clear()

    def test_a_folder_inside_the_root_is_saved_trimmed(self, storage, auth_client):
        response = auth_client.put(
            "/users/test@example.com/settings",
            json={"recording_folder": "  dailies/ada "},
        )

        assert response.status_code == 200
        assert response.json()["recording_folder"] == "dailies/ada"

    def test_a_folder_outside_the_root_is_422_and_not_saved(self, storage, auth_client):
        response = auth_client.put(
            "/users/test@example.com/settings", json={"recording_folder": "/etc"}
        )

        assert response.status_code == 422
        assert "must be inside" in response.json()["detail"]
        storage.upsert_user_settings.assert_not_awaited()

    def test_an_empty_folder_returns_to_the_default(self, storage, auth_client):
        response = auth_client.put(
            "/users/test@example.com/settings", json={"recording_folder": ""}
        )

        assert response.status_code == 200
        assert response.json()["recording_folder"] == ""

    def test_other_settings_are_unaffected(self, storage, auth_client):
        response = auth_client.put(
            "/users/test@example.com/settings", json={"note_prompt": "Be brief"}
        )

        assert response.status_code == 200
