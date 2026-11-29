from __future__ import annotations

import contextlib
import os
import threading
from collections import OrderedDict
from datetime import date
from typing import TYPE_CHECKING, Any, Callable, Iterator, Optional

if TYPE_CHECKING:
    from dna.models.entity import EntityBase, Playlist, Project, User, Version
    from dna.models.schema import SchemaField


class UserNotFoundError(Exception):
    """Raised when a user is not found in the production tracking system."""

    pass


class ProdtrackPermissionError(Exception):
    """The tracker denied the signed-in user access to a resource (HTTP 403)."""


class ProdtrackAuthError(Exception):
    """The tracker rejected the impersonated user, e.g. deactivated (HTTP 401)."""


class ProdtrackUnavailableError(Exception):
    """The tracker errored or could not be reached (HTTP 503)."""


class ProdtrackProviderBase:
    def __init__(self):
        pass

    @staticmethod
    def build_version_context(version: Version) -> str:
        """Format a Version entity as plain text for LLM prompts."""
        parts: list[str] = []
        if version.name:
            parts.append(f"Version: {version.name}")
        if version.entity:
            entity_type = version.entity.__class__.__name__
            parts.append(f"{entity_type}: {version.entity.name}")
        if version.task:
            if version.task.name:
                parts.append(f"Task: {version.task.name}")
            if version.task.pipeline_step and version.task.pipeline_step.get("name"):
                parts.append(f"Department: {version.task.pipeline_step['name']}")
        if version.status:
            parts.append(f"Status: {version.status}")
        if version.description:
            parts.append(f"Description: {version.description}")
        return "\n".join(parts) if parts else "No version context available."

    def _get_object_type(self, object_type: str) -> type["EntityBase"]:
        """Get the model class from the entity type string."""
        from dna.models.entity import ENTITY_MODELS, EntityBase

        return ENTITY_MODELS.get(object_type, EntityBase)

    def get_entity(
        self,
        entity_type: str,
        entity_id: str,
        resolve_links: bool = True,
        additional_fields: list[str] | None = None,
    ) -> "EntityBase":
        """Get an entity by its ID.

        Args:
            entity_type: The type of entity to fetch
            entity_id: Opaque entity ID. Providers translate this to their
                native ID format.
            resolve_links: If True, recursively fetch linked entities.
                If False, only include shallow links with id/name.
            additional_fields: Provider field codes that are not on the DNA
                model. Returned on the entity's ``additional_fields`` dict.
                Omit to skip the extra read.
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_schema(
        self,
        entity_type: str,
        project_id: str | None = None,
        include_dna_fields: bool = False,
    ) -> list["SchemaField"]:
        """Return the field schema for an entity type.

        Args:
            entity_type: DNA entity type (for example 'shot').
            project_id: Optional project ID. Providers that scope schema
                values per project (status lists) use this.
            include_dna_fields: Also return fields that are on the DNA model,
                tagged ``source="dna"`` and keyed by the DNA attribute name.

        Returns:
            Normalised field descriptions. DNA model fields are omitted unless
            ``include_dna_fields`` is true.
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def update_entity(
        self,
        entity_type: str,
        entity_id: str,
        fields: dict[str, Any],
        additional_fields: dict[str, Any],
    ) -> "EntityBase":
        """Update DNA fields and provider-specific fields on an entity.

        Args:
            entity_type: DNA entity type.
            entity_id: Opaque entity ID.
            fields: DNA field names to write. Linked fields are rejected.
            additional_fields: Provider field codes that are not on the model.

        Returns:
            The entity after the update, with ``additional_fields`` populated
            for the codes that were written.
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def conform_value_to_prodtrack_system(self, value: Any, data_type: str) -> Any:
        """Normalise a field value to the form the production tracking system expects.

        Args:
            value: The value as received from the API (JSON types).
            data_type: The provider data type of the field, for example
                'date_time' or 'checkbox'.

        Returns:
            The value converted for writing. Providers override this to convert
            the types they need; the default returns the value unchanged.

        Raises:
            ValueError: If the value cannot be represented for the data type.
        """
        return value

    def add_entity(self, entity_type: str, entity: "EntityBase") -> "EntityBase":
        """Add an entity to the production tracking system."""
        raise NotImplementedError("Subclasses must implement this method.")

    def find(
        self,
        entity_type: str,
        filters: list[dict[str, Any]],
        limit: int = 0,
        additional_fields: list[str] | None = None,
    ) -> list["EntityBase"]:
        """Find entities matching the given filters.

        Args:
            entity_type: The DNA entity type to search for (e.g., 'shot', 'version')
            filters: List of filter conditions in DNA format
            limit: Maximum number of entities to return. Defaults to 0 (no limit).
            additional_fields: Provider field codes to include on each result.

        Returns:
            List of matching entities
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def search(
        self,
        query: str,
        entity_types: list[str],
        project_id: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search for entities across multiple entity types.

        Args:
            query: Text to search for (searches name field)
            entity_types: List of entity types to search (e.g., ['user', 'shot', 'asset'])
            project_id: Optional project ID to scope non-user entities.
                IDs are opaque strings; providers translate them to their
                native format.
            limit: Maximum results per entity type

        Returns:
            List of lightweight entity representations with type, id, name, and
            type-specific fields (email for users, description for shots/assets/versions)
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_user_by_email(self, user_email: str) -> "User":
        """Get a user by their email address.

        Args:
            user_email: The email address of the user

        Returns:
            User entity with name, email, and login

        Raises:
            ValueError: If user is not found
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_projects_for_user(self, user_email: str) -> list["Project"]:
        """Get projects accessible by a user.

        Args:
            user_email: The email address of the user

        Returns:
            List of Project entities the user has access to
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_playlists_for_project(self, project_id: str) -> list["Playlist"]:
        """Get playlists for a project.

        Args:
            project_id: The ID of the project

        Returns:
            List of Playlist entities for the project
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def create_playlist(self, project_id: str, name: str) -> "Playlist":
        """Create a new playlist in the production tracking system.

        Args:
            project_id: The ID of the project the playlist belongs to
            name: The playlist name/code

        Returns:
            The created Playlist entity
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_versions_for_playlist(self, playlist_id: str) -> list["Version"]:
        """Get versions for a playlist.

        Args:
            playlist_id: The ID of the playlist

        Returns:
            List of Version entities in the playlist
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def add_version_to_playlist(self, playlist_id: str, version_id: str) -> bool:
        """Add an existing version to a playlist.

        Args:
            playlist_id: The ID of the playlist
            version_id: The ID of the version to add

        Returns:
            True on success (including when the version was already present)
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def get_version_statuses(
        self, project_id: str | None = None
    ) -> list[dict[str, str]]:
        """Get valid status values for Versions.

        Args:
            project_id: Optional project ID to scope status values

        Returns:
            List of status dicts with 'code' and 'name' keys
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def publish_note(
        self,
        version_id: str,
        content: str,
        subject: str,
        to_users: list[str],
        cc_users: list[str],
        links: list["EntityBase"],
        author_email: str | None = None,
        version_status: str | None = None,
        author_login: str | None = None,
    ) -> str:
        """Publish a note to the production tracking system.

        Args:
            version_id: The ID of the version (or other entity) to link to
            content: Note content
            subject: Note subject
            to_users: List of opaque user IDs to address
            cc_users: List of opaque user IDs to CC
            links: List of additional entities to link
            author_email: Optional email of the author. If provided, the note
                should be created on behalf of this user.
            version_status: Optional status code to set on the version.
            author_login: Optional tracking-system login for sudo. When set,
                providers should prefer it over looking up ``author_email``.

        Returns:
            The ID of the created note
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def publish_playlist_note(
        self,
        playlist_id: str,
        content: str,
        subject: str,
        to_users: list[str],
        cc_users: list[str],
        links: list["EntityBase"],
        author_email: str | None = None,
        author_login: str | None = None,
    ) -> str:
        """Publish a note linked to a playlist rather than a version.

        Args:
            playlist_id: The ID of the playlist to link to
            content: Note content
            subject: Note subject
            to_users: List of opaque user IDs to address
            cc_users: List of opaque user IDs to CC
            links: List of additional entities to link
            author_email: Optional email of the author. If provided, the note
                should be created on behalf of this user.
            author_login: Optional tracking-system login for sudo. When set,
                providers should prefer it over looking up ``author_email``.

        Returns:
            The ID of the created note
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def update_note(
        self,
        note_id: str,
        content: str,
        subject: str | None = None,
        version_id: str | None = None,
        version_status: str | None = None,
        links: list["EntityBase"] | None = None,
    ) -> bool:
        """Update an already-published note in the production tracking system.

        Args:
            note_id: The ID of the note to update
            content: New note content
            subject: Optional new subject
            version_id: Optional version ID to update status on
            version_status: Optional status code to set on the version
            links: Optional entities to link. Implementations should add
                these to the note's existing links rather than replace them.

        Returns:
            True if the update succeeded, False otherwise
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def update_version_status(self, version_id: str, status: str) -> bool:
        """Update the status of a version without publishing a note.

        Args:
            version_id: The ID of the version to update
            status: The status code to set

        Returns:
            True if the update succeeded, False otherwise
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def attach_file_to_note(
        self, note_id: str, file_path: str, display_name: str
    ) -> bool:
        """Upload a local file as an attachment on an existing note.

        Args:
            note_id: The ID of the note to attach the file to
            file_path: Absolute path to the local file
            display_name: Filename to display in the tracking system

        Returns:
            True if upload succeeded, False otherwise
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def publish_transcript(
        self,
        *,
        project_id: str,
        playlist_id: str,
        version_id: str,
        meeting_id: str,
        meeting_date: date,
        platform: str,
        body: str,
    ) -> str:
        """Create a transcript row in the production tracking system.

        Returns the entity ID of the newly-created row.
        """
        raise NotImplementedError("Subclasses must implement this method.")

    def update_transcript(
        self,
        *,
        entity_type: str,
        entity_id: str,
        body: str,
        meeting_date: date,
    ) -> bool:
        """Update body + meeting_date on an existing transcript entity.

        `entity_type` must come from the caller's bookkeeping (whichever
        custom-entity slot the row was originally created in). Reading the
        current env var here would misfire if studios migrate between slots.

        Only body and meeting_date are touched on purpose; summary and other
        fields are left alone so manual edits on the tracking-system side
        survive a re-publish.
        """
        raise NotImplementedError("Subclasses must implement this method.")


def get_prodtrack_provider(sudo_login: Optional[str] = None) -> ProdtrackProviderBase:
    """Get the production tracking provider.

    Args:
        sudo_login: Tracking-system login to act as (ShotGrid
            ``sudo_as_login``). Without it the provider acts as the script
            account.
    """
    provider_type = os.getenv("PRODTRACK_PROVIDER", "shotgrid")

    if provider_type == "mock":
        from dna.prodtrack_providers.mock_provider import MockProdtrackProvider

        return MockProdtrackProvider()

    if provider_type == "shotgrid":
        sg_url = os.getenv("SHOTGRID_URL")
        sg_script = os.getenv("SHOTGRID_SCRIPT_NAME")
        sg_key = os.getenv("SHOTGRID_API_KEY")
        if not all([sg_url, sg_script, sg_key]):
            raise ValueError(
                "ShotGrid credentials not provided. Set SHOTGRID_URL, "
                "SHOTGRID_SCRIPT_NAME, and SHOTGRID_API_KEY, or use "
                "PRODTRACK_PROVIDER=mock for the mock provider."
            )
        from dna.prodtrack_providers.shotgrid import ShotgridProvider

        if sudo_login is not None and not sudo_login.strip():
            raise ValueError("sudo_login must be a non-empty login")
        return ShotgridProvider(sudo_user=sudo_login)

    raise ValueError(f"Unknown production tracking provider: {provider_type}")


class UserScopedProviderPool:
    """Keeps idle user-scoped providers per login for reuse.

    Opening a ShotGrid connection costs a round trip and a TLS handshake.
    Each provider serves one request at a time (``shotgun_api3`` connections
    are not thread-safe), and one whose request failed is discarded.
    """

    def __init__(
        self,
        factory: Callable[[str], ProdtrackProviderBase],
        max_idle_per_user: int = 4,
        max_users: int = 1000,
    ) -> None:
        self._factory = factory
        self._max_idle_per_user = max_idle_per_user
        self._max_users = max_users
        self._idle: OrderedDict[str, list[ProdtrackProviderBase]] = OrderedDict()
        self._lock = threading.Lock()

    @contextlib.contextmanager
    def acquire(self, login: str) -> Iterator[ProdtrackProviderBase]:
        """Lend a provider acting as ``login`` for the duration of the block."""
        if not login or not login.strip():
            raise ValueError("A login is required for a user-scoped provider")
        with self._lock:
            idle = self._idle.get(login)
            provider = idle.pop() if idle else None
        if provider is None:
            provider = self._factory(login)
        yield provider
        # Reached only when the block finished without an exception.
        with self._lock:
            idle = self._idle.setdefault(login, [])
            if len(idle) < self._max_idle_per_user:
                idle.append(provider)
            self._idle.move_to_end(login)
            while len(self._idle) > self._max_users:
                self._idle.popitem(last=False)
