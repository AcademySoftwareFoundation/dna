"""ShotGrid production tracking provider implementation."""

import contextlib
import logging
import os
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional, cast

from shotgun_api3 import Shotgun

from dna.models.entity import (
    ENTITY_MODELS,
    EntityBase,
    Playlist,
    Project,
    User,
    Version,
)
from dna.models.schema import SchemaField, SchemaFieldOption
from dna.prodtrack_providers.prodtrack_provider_base import (
    ProdtrackProviderBase,
    UserNotFoundError,
)
from dna.transcription_publish import transcript_entity_name

logger = logging.getLogger(__name__)

# Note field that points a published note at its version's transcript row.
# Site setup: backend/docs/SHOTGRID_SETUP.md, step 3.
NOTE_TRANSCRIPT_FIELD = "sg_linked_transcript"

# Multi-entity field on the transcript entity that holds a version's recording
# clips. Only read or written when recordings are published.
RECORDING_CLIPS_FIELD = "sg_versions"

# Field Mappings map the DNA entity to the SG entity.
# Key: DNA entity Name
#   Entity_id: The SG entity Type.
#   Fields: A mapping between the SG field ID and the DNA field ID. These
#      Are used as fields in the find query. Source->Destination.
#   Linked_fields: Like the fields mapping key except these ref to entities. We
#       TODO: This may not be needed if we use a schema field read.
FIELD_MAPPING = {
    "project": {
        "entity_id": "Project",
        "fields": {
            "id": "id",
            "name": "name",
        },
        "linked_fields": {},
    },
    "shot": {
        "entity_id": "Shot",
        "fields": {
            "id": "id",
            "code": "name",
            "description": "description",
            "project": "project",
        },
        "linked_fields": {"tasks": "tasks"},
    },
    "asset": {
        "entity_id": "Asset",
        "fields": {
            "id": "id",
            "code": "name",
            "description": "description",
            "project": "project",
        },
        "linked_fields": {"tasks": "tasks"},
    },
    "note": {
        "entity_id": "Note",
        "fields": {
            "id": "id",
            "subject": "subject",
            "content": "content",
            "project": "project",
        },
        "linked_fields": {"note_links": "note_links", "created_by": "author"},
    },
    "task": {
        "entity_id": "Task",
        "fields": {
            "id": "id",
            "sg_status_list": "status",
            "step": "pipeline_step",
            "content": "name",
            "project": "project",
        },
        "linked_fields": {"entity": "entity"},
    },
    "version": {
        "entity_id": "Version",
        "fields": {
            "id": "id",
            "code": "name",
            "description": "description",
            "sg_status_list": "status",
            "user": "user",
            "created_at": "created_at",
            "updated_at": "updated_at",
            "sg_path_to_movie": "movie_path",
            "sg_path_to_frames": "frame_path",
            "project": "project",
            "image": "thumbnail",
        },
        "linked_fields": {"entity": "entity", "sg_task": "task", "notes": "notes"},
    },
    "playlist": {
        "entity_id": "Playlist",
        "fields": {
            "id": "id",
            "code": "code",
            "description": "description",
            "project": "project",
            "created_at": "created_at",
            "updated_at": "updated_at",
        },
        "linked_fields": {"versions": "versions"},
    },
    "user": {
        "entity_id": "HumanUser",
        "fields": {
            "id": "id",
            "name": "name",
            "email": "email",
            "login": "login",
        },
        "linked_fields": {},
    },
}


class ShotgridProvider(ProdtrackProviderBase):
    """ShotGrid provider for production tracking operations."""

    def __init__(
        self,
        url: Optional[str] = None,
        script_name: Optional[str] = None,
        api_key: Optional[str] = None,
        sudo_user: Optional[str] = None,
        connect: bool = True,
    ):
        """Initialize the ShotGrid connection.

        Args:
            url: ShotGrid server URL. Defaults to SHOTGRID_URL env var.
            script_name: API script name. Defaults to SHOTGRID_SCRIPT_NAME env var.
            api_key: API key for authentication. Defaults to SHOTGRID_API_KEY env var.
            sudo_user: Optional user login to perform actions as.
            connect: Whether to connect immediately.
        """
        super().__init__()

        self.url = url or os.getenv("SHOTGRID_URL")
        self.script_name = script_name or os.getenv("SHOTGRID_SCRIPT_NAME")
        self.api_key = api_key or os.getenv("SHOTGRID_API_KEY")
        self.sudo_user = sudo_user or os.getenv("SHOTGRID_SUDO_USER")

        if not all([self.url, self.script_name, self.api_key]):
            raise ValueError(
                "ShotGrid credentials not provided. Set SHOTGRID_URL, "
                "SHOTGRID_SCRIPT_NAME, and SHOTGRID_API_KEY environment variables."
            )

        self.sg = None
        self._sudo_connection = None
        if connect:
            self.connect()

    def connect(self, sudo_user: Optional[str] = None):
        """Connect to ShotGrid.

        Args:
            sudo_user: Optional user login to perform actions as.
                If provided, overrides the instance's sudo_user.
        """
        # Close existing connection if any (though Shotgun API doesn't really require explicit close)
        self.sg = Shotgun(
            self.url,
            self.script_name,
            self.api_key,
            sudo_as_login=sudo_user or self.sudo_user,
        )

    def set_sudo_user(self, sudo_user: str):
        """Set the sudo user and re-initialize the connection.

        Args:
            sudo_user: The user login to perform actions as.
        """
        self.sudo_user = sudo_user
        self.connect()

    @contextlib.contextmanager
    def sudo(self, user_login: str):
        """Context manager to perform actions as a specific user.

        This creates a temporary connection for the duration of the context.

        Args:
            user_login: The user login to perform actions as.
        """
        original_connection = self._sudo_connection
        try:
            # Create a temporary connection for this user
            self._sudo_connection = Shotgun(
                self.url,
                self.script_name,
                self.api_key,
                sudo_as_login=user_login,
            )
            yield
        finally:
            self._sudo_connection = original_connection

    @property
    def _sg(self):
        """Get the active ShotGrid connection (sudo or main)."""
        return self._sudo_connection or self.sg

    def _convert_sg_entity_to_dna_entity(
        self,
        sg_entity: dict,
        entity_mapping: Optional[dict] = None,
        entity_type: Optional[str] = None,
        resolve_links: bool = True,
        additional_fields: Optional[list[str]] = None,
    ) -> EntityBase:
        if entity_mapping is None:
            entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"No field mapping found for entity type: {entity_type}")

        linked_fields_map = entity_mapping.get("linked_fields", {})

        # Build DNA field values dict from SG response
        entity_data: dict = {}
        for sg_name, dna_name in entity_mapping["fields"].items():
            value = sg_entity.get(sg_name)
            if dna_name == "id" and value is not None:
                value = str(value)
            elif isinstance(value, dict):
                value = _to_dna_link(value)
            entity_data[dna_name] = value

        # Populate linked fields
        for sg_field_name, dna_field_name in linked_fields_map.items():
            linked_data = sg_entity.get(sg_field_name)
            if resolve_links:
                entity_data[dna_field_name] = self._resolve_linked_field(linked_data)
            else:
                entity_data[dna_field_name] = self._convert_shallow_link(linked_data)

        if additional_fields:
            entity_data["additional_fields"] = {
                code: _stringify_schema_value(sg_entity.get(code))
                for code in additional_fields
            }

        # Instantiate the Pydantic model
        model_class = ENTITY_MODELS[entity_type]

        return model_class(**entity_data)

    def _convert_shallow_link(self, data):
        """Convert linked entity data to shallow DNA entity without recursive fetch.

        This includes basic info (id, name) from the SG response without
        making additional API calls to fetch the full entity.
        """
        if data is None:
            return None
        if isinstance(data, dict):
            return self._create_shallow_entity(data)
        elif isinstance(data, list):
            return [self._create_shallow_entity(item) for item in data if item]
        return None

    def _create_shallow_entity(self, sg_link: dict) -> EntityBase:
        """Create a shallow DNA entity from a ShotGrid link dict."""
        sg_type = sg_link.get("type")
        entity_id = sg_link.get("id")
        name = sg_link.get("name")

        dna_type = _get_dna_entity_type(sg_type)
        model_class = ENTITY_MODELS[dna_type]
        dna_id = str(entity_id) if entity_id is not None else ""

        if dna_type == "playlist":
            return model_class(id=dna_id, code=name)
        return model_class(id=dna_id, name=name)

    def get_entity(
        self,
        entity_type: str,
        entity_id: str,
        resolve_links: bool = True,
        additional_fields: Optional[list[str]] = None,
    ) -> EntityBase:
        """
        Get an entity by its ID.

        Using the field mapping, we get the entity from ShotGrid and then
        create the Pydantic entity object.

        Args:
            entity_type: The type of entity to fetch
            entity_id: The ID of the entity
            resolve_links: If True, recursively fetch linked entities.
                If False, only include shallow links with id/name.
            additional_fields: Provider field codes to copy onto the entity.
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        # Get the field mapping for this entity type
        entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"Unknown entity type: {entity_type}")

        # Compose all field names from fields and linked fields
        fields = list(entity_mapping["fields"].keys())
        linked_fields_map = entity_mapping.get("linked_fields", {})
        linked_field_sg_names = list(linked_fields_map.keys())
        all_field_names = list(
            set(fields + linked_field_sg_names + list(additional_fields or []))
        )

        # Query entity from ShotGrid
        sg_entity = self._sg.find_one(
            entity_mapping["entity_id"],
            filters=[["id", "is", _to_sg_id(entity_id)]],
            fields=all_field_names,
        )

        if not sg_entity:
            raise ValueError(f"Entity not found: {entity_type} {entity_id}")

        entity = self._convert_sg_entity_to_dna_entity(
            sg_entity,
            entity_mapping,
            entity_type,
            resolve_links=resolve_links,
            additional_fields=additional_fields,
        )
        if entity_type == "version":
            version = cast(Version, entity)
            base = (self.url or "").rstrip("/")
            if base:
                version.prodtrack_detail_url = f"{base}/detail/Version/{version.id}"
                if version.entity:
                    version.prodtrack_entity_detail_url = (
                        f"{base}/detail/{version.entity.type}/{version.entity.id}"
                    )
        return entity

    def _resolve_linked_field(self, data):
        """Resolve linked entity data by fetching the full entity."""
        if isinstance(data, dict):
            dna_type = _get_dna_entity_type(data["type"])
            return self.get_entity(dna_type, str(data["id"]), resolve_links=False)
        elif isinstance(data, list):
            return [
                self.get_entity(
                    _get_dna_entity_type(item["type"]),
                    str(item["id"]),
                    resolve_links=False,
                )
                for item in data
            ]
        return None

    def _convert_entities_to_sg_links(self, entities):
        """Convert DNA entities to ShotGrid link format for creation."""
        if isinstance(entities, EntityBase):
            return {"type": entities.__class__.__name__, "id": _to_sg_id(entities.id)}
        elif isinstance(entities, list):
            return [
                {"type": e.__class__.__name__, "id": _to_sg_id(e.id)}
                for e in entities
                if isinstance(e, EntityBase)
            ]
        return None

    def add_entity(self, entity_type: str, entity: EntityBase) -> EntityBase:
        """Add an entity to the production tracking system."""

        entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"Unknown entity type: {entity_type}")

        # Map the entity fields to SG fields, skipping 'id' which is auto-generated
        sg_entity_data = {}
        for sg_field_name, dna_field_name in entity_mapping["fields"].items():
            if sg_field_name == "id":
                continue
            value = entity.model_dump().get(dna_field_name)
            if value is not None:
                sg_entity_data[sg_field_name] = value

        # Convert linked entities to SG format for creation
        linked_fields_to_preserve = {}
        for sg_field_name, dna_field_name in entity_mapping.get(
            "linked_fields", {}
        ).items():
            linked_entities = getattr(entity, dna_field_name, None)
            if linked_entities is None:
                continue

            linked_fields_to_preserve[dna_field_name] = linked_entities
            sg_linked = self._convert_entities_to_sg_links(linked_entities)
            if sg_linked:
                sg_entity_data[sg_field_name] = sg_linked

        for code, value in (entity.additional_fields or {}).items():
            if value is not None:
                sg_entity_data[code] = _to_sg_additional_value(value)

        # Create the entity in ShotGrid
        result = self._sg.create(entity_mapping["entity_id"], sg_entity_data)

        # Convert result and preserve linked entities from input
        created_entity = self._convert_sg_entity_to_dna_entity(
            result, entity_mapping, entity_type, resolve_links=False
        )

        # Restore linked fields from the input entity since SG doesn't return them
        for dna_field_name, linked_entities in linked_fields_to_preserve.items():
            setattr(created_entity, dna_field_name, linked_entities)

        return created_entity

    def get_schema(
        self,
        entity_type: str,
        project_id: str | None = None,
        include_dna_fields: bool = False,
    ) -> list[SchemaField]:
        """Read the ShotGrid field schema.

        DNA model fields are dropped unless ``include_dna_fields`` is set, in
        which case they are returned keyed by DNA name. Linked fields are
        read-only because they cannot be written through ``update_entity``.
        """
        if not self.sg:
            raise ValueError("Not connected to ShotGrid")

        entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"Unknown entity type: {entity_type}")

        project_entity = (
            {"type": "Project", "id": _to_sg_id(project_id)} if project_id else None
        )
        schema = self.sg.schema_field_read(
            entity_mapping["entity_id"], project_entity=project_entity
        )
        if not schema:
            return []

        linked = entity_mapping.get("linked_fields", {})
        sg_to_dna = entity_mapping["fields"]
        fields: list[SchemaField] = []
        for code, info in schema.items():
            if not isinstance(info, dict):
                continue
            if code in sg_to_dna or code in linked:
                if include_dna_fields:
                    field = _to_schema_field(
                        linked.get(code) or sg_to_dna[code], info, source="dna"
                    )
                    if code in linked:
                        field = field.model_copy(update={"editable": False})
                    fields.append(field)
                continue
            visible = info.get("visible")
            if isinstance(visible, dict) and visible.get("value") is False:
                continue
            fields.append(_to_schema_field(code, info))
        fields.sort(key=lambda field: field.code)
        return fields

    def conform_value_to_prodtrack_system(self, value: Any, data_type: str) -> Any:
        if data_type == "date_time":
            return _to_sg_datetime(value)
        return value

    def _conform_sg_data(self, sg_entity: str, sg_data: dict[str, Any]) -> None:
        """Convert each value in ``sg_data`` to the type of its ShotGrid field."""
        schema = self._sg.schema_field_read(sg_entity)
        if not isinstance(schema, dict):
            return
        for code, value in sg_data.items():
            info = schema.get(code)
            data_type = (
                (info.get("data_type") or {}).get("value")
                if isinstance(info, dict)
                else None
            )
            if data_type:
                sg_data[code] = self.conform_value_to_prodtrack_system(value, data_type)

    def update_entity(
        self,
        entity_type: str,
        entity_id: str,
        fields: dict[str, Any],
        additional_fields: dict[str, Any],
    ) -> EntityBase:
        """Update DNA fields and extra ShotGrid fields, then re-read the entity."""
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"Unknown entity type: {entity_type}")

        dna_to_sg = {dna: sg for sg, dna in entity_mapping["fields"].items()}
        linked_names = set(entity_mapping.get("linked_fields", {}).values())
        sg_data: dict[str, Any] = {}
        for dna_name, value in fields.items():
            if dna_name in linked_names:
                raise ValueError(
                    f"Linked field '{dna_name}' cannot be updated through fields"
                )
            sg_field = dna_to_sg.get(dna_name)
            if sg_field is None or sg_field == "id":
                raise ValueError(
                    f"Unknown field '{dna_name}' for entity type '{entity_type}'"
                )
            sg_data[sg_field] = _to_sg_additional_value(value)
        for code, value in additional_fields.items():
            sg_data[code] = _to_sg_additional_value(value)

        if sg_data:
            self._conform_sg_data(entity_mapping["entity_id"], sg_data)
            self._sg.update(entity_mapping["entity_id"], _to_sg_id(entity_id), sg_data)

        return self.get_entity(
            entity_type,
            entity_id,
            resolve_links=False,
            additional_fields=list(additional_fields),
        )

    def find(
        self,
        entity_type: str,
        filters: list[dict[str, Any]],
        limit: int = 0,
        additional_fields: Optional[list[str]] = None,
    ) -> list[EntityBase]:
        """Find entities matching the given filters.

        Args:
            entity_type: The DNA entity type to search for
            filters: List of filter conditions in DNA format.
                Each filter is a dict with 'field', 'operator', and 'value' keys.
            limit: Maximum number of entities to return. Defaults to 0 (no limit).
            additional_fields: Provider field codes to copy onto each entity.

        Returns:
            List of matching DNA entities
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        entity_mapping = FIELD_MAPPING.get(entity_type)
        if entity_mapping is None:
            raise ValueError(f"Unsupported entity type: {entity_type}")

        # Build reverse mapping from DNA field names to SG field names
        dna_to_sg_fields = {v: k for k, v in entity_mapping["fields"].items()}
        linked_fields_map = entity_mapping.get("linked_fields", {})
        dna_to_sg_fields.update({v: k for k, v in linked_fields_map.items()})

        # Convert DNA filters to SG filters
        sg_filters = []
        for f in filters:
            dna_field = f.get("field")
            operator = f.get("operator")
            value = f.get("value")

            sg_field = dna_to_sg_fields.get(dna_field)
            if sg_field is None:
                raise ValueError(
                    f"Unknown field '{dna_field}' for entity type '{entity_type}'"
                )

            sg_filters.append(
                [sg_field, operator, _to_sg_filter_value(dna_field, value)]
            )

        # Get all DNA fields to request from SG
        sg_fields = list(entity_mapping["fields"].keys())
        linked_fields_map = entity_mapping.get("linked_fields", {})
        sg_fields.extend(linked_fields_map.keys())
        sg_fields.extend(additional_fields or [])

        # Query ShotGrid
        sg_results = self._sg.find(
            entity_mapping["entity_id"],
            filters=sg_filters,
            fields=sg_fields,
            limit=limit,
        )

        # Convert SG entities to DNA entities
        return [
            self._convert_sg_entity_to_dna_entity(
                sg_entity,
                entity_mapping,
                entity_type,
                additional_fields=additional_fields,
            )
            for sg_entity in sg_results
        ]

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
            project_id: Optional project ID to scope non-user entities
            limit: Maximum results per entity type

        Returns:
            List of lightweight entity representations with type, id, name, and
            type-specific fields (email for users, description for shots/assets/versions)
        """
        if not self.sg:
            raise ValueError("Not connected to ShotGrid")

        results = []

        for entity_type in entity_types:
            # Validate entity type
            entity_mapping = FIELD_MAPPING.get(entity_type)
            if entity_mapping is None:
                raise ValueError(f"Unsupported entity type: {entity_type}")

            sg_entity_type = entity_mapping["entity_id"]

            # Determine the name field for this entity type (code or name)
            # and build minimal fields list for performance
            fields_mapping = entity_mapping["fields"]
            name_sg_field = None
            for sg_field, dna_field in fields_mapping.items():
                if dna_field == "name":
                    name_sg_field = sg_field
                    break

            if name_sg_field is None:
                continue

            # Build minimal fields list: only what we need for search results
            sg_fields = ["id", name_sg_field]
            if entity_type == "user":
                sg_fields.append("email")
            else:
                if "description" in fields_mapping:
                    sg_fields.append("description")
                if "project" in fields_mapping:
                    sg_fields.append("project")

            # Build ShotGrid filters (empty query = prefetch up to limit, no name filter)
            q = (query or "").strip()
            sg_filters: list[list[Any]] = []
            if q:
                sg_filters.append([name_sg_field, "contains", q])

            # Add project filter for non-user entities
            if entity_type != "user" and project_id is not None:
                sg_filters.append(
                    ["project", "is", {"type": "Project", "id": _to_sg_id(project_id)}]
                )

            # Query ShotGrid directly with minimal fields for performance
            sg_results = self.sg.find(
                sg_entity_type,
                filters=sg_filters,
                fields=sg_fields,
                limit=limit,
            )

            # Convert to lightweight search results directly from SG response
            # Use DNA model class name for proper type mapping
            model_class = ENTITY_MODELS.get(entity_type)
            dna_type = model_class.__name__ if model_class else entity_type.capitalize()
            for sg_entity in sg_results:
                sg_id = sg_entity.get("id")
                result = {
                    "type": dna_type,
                    "id": str(sg_id) if sg_id is not None else None,
                    "name": sg_entity.get(name_sg_field),
                }

                # Add type-specific fields
                if entity_type == "user":
                    result["email"] = sg_entity.get("email")
                else:
                    # Add description if present
                    if "description" in sg_entity:
                        result["description"] = sg_entity.get("description")

                    # Add project reference if present
                    project_data = sg_entity.get("project")
                    if project_data:
                        result["project"] = {
                            "type": project_data.get("type"),
                            "id": str(project_data.get("id")),
                        }

                results.append(result)

        return results

    def get_user_by_email(self, user_email: str) -> User:
        """Get a user by their email address.

        Args:
            user_email: The email address of the user

        Returns:
            User entity with name, email, and login

        Raises:
            ValueError: If user is not found
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        sg_user = self._sg.find_one(
            "HumanUser",
            filters=[["email", "is", user_email]],
            fields=["id", "name", "email", "login"],
        )

        if not sg_user:
            raise ValueError(f"User not found: {user_email}")

        entity_mapping = FIELD_MAPPING["user"]
        return self._convert_sg_entity_to_dna_entity(
            sg_user, entity_mapping, "user", resolve_links=False
        )

    def get_projects_for_user(self, user_email: str) -> list[Project]:
        """Get projects accessible by a user.

        Args:
            user_email: The email address of the user

        Returns:
            List of Project entities the user has access to
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        # First, find the user by their email
        user = self._sg.find_one(
            "HumanUser",
            filters=[["email", "is", user_email]],
            fields=["id", "email", "name"],
        )

        if not user:
            raise ValueError(f"User not found: {user_email}")

        filters = [["users", "is", user]]

        allowed_types = [
            t.strip()
            for t in os.getenv("PROJECT_ALLOWED_TYPES", "").split(",")
            if t.strip()
        ]

        if allowed_types:
            filters.append(["sg_type", "in", allowed_types])

        # Find projects where this user is in the users list
        sg_projects = self._sg.find(
            "Project",
            filters=filters,
            fields=["id", "name"],
        )

        entity_mapping = FIELD_MAPPING["project"]
        return [
            self._convert_sg_entity_to_dna_entity(
                sg_project,
                entity_mapping,
                "project",
                resolve_links=False,
            )
            for sg_project in sg_projects
        ]

    def get_playlists_for_project(self, project_id: str) -> list[Playlist]:
        """Get playlists for a project.

        Args:
            project_id: The ID of the project

        Returns:
            List of Playlist entities for the project
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        sg_playlists = self._sg.find(
            "Playlist",
            filters=[
                ["project", "is", {"type": "Project", "id": _to_sg_id(project_id)}],
            ],
            fields=["id", "code", "description", "project", "created_at", "updated_at"],
        )

        entity_mapping = FIELD_MAPPING["playlist"]
        return [
            self._convert_sg_entity_to_dna_entity(
                sg_playlist, entity_mapping, "playlist", resolve_links=False
            )
            for sg_playlist in sg_playlists
        ]

    def create_playlist(self, project_id: str, name: str) -> Playlist:
        """Create a new playlist in ShotGrid.

        Args:
            project_id: The ID of the project the playlist belongs to
            name: The playlist name/code

        Returns:
            The created Playlist entity
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        sg_playlist = self._sg.create(
            "Playlist",
            {
                "code": name,
                "project": {"type": "Project", "id": _to_sg_id(project_id)},
            },
        )

        entity_mapping = FIELD_MAPPING["playlist"]
        return self._convert_sg_entity_to_dna_entity(
            sg_playlist, entity_mapping, "playlist", resolve_links=False
        )

    def get_versions_for_playlist(self, playlist_id: str) -> list[Version]:
        """Get versions for a playlist.

        Args:
            playlist_id: The ID of the playlist

        Returns:
            List of Version entities in the playlist
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        sg_playlist = self._sg.find_one(
            "Playlist",
            filters=[["id", "is", _to_sg_id(playlist_id)]],
            fields=["versions"],
        )

        if not sg_playlist or not sg_playlist.get("versions"):
            return []

        version_ids = [v["id"] for v in sg_playlist["versions"]]

        entity_mapping = FIELD_MAPPING["version"]
        version_fields = list(entity_mapping["fields"].keys()) + list(
            entity_mapping["linked_fields"].keys()
        )
        sg_versions = self._sg.find(
            "Version",
            filters=[["id", "in", version_ids]],
            fields=version_fields,
        )

        # Collect unique task IDs from versions
        task_ids = list(
            {
                v["sg_task"]["id"]
                for v in sg_versions
                if v.get("sg_task") and v["sg_task"].get("id")
            }
        )

        # Batch-fetch tasks with their step (pipeline_step) field
        tasks_by_id: dict[int, dict] = {}
        if task_ids:
            task_mapping = FIELD_MAPPING["task"]
            task_fields = list(task_mapping["fields"].keys())
            sg_tasks = self._sg.find(
                "Task",
                filters=[["id", "in", task_ids]],
                fields=task_fields,
            )
            for sg_task in sg_tasks:
                tasks_by_id[sg_task["id"]] = sg_task

        # Fetch notes linked to this playlist or its versions
        # We fetch notes linked to the playlist entity directly, OR linked to any of the versions.
        # Note: SG API "in" filter for multi-entity links might be tricky for mixed types in one go if not careful.
        # But we can query notes linked to the playlist, and notes linked to the versions.
        # Let's try to get all relevant notes in one or two queries.

        # 1. Notes linked to Playlist
        notes_by_version_id: dict[str, list[EntityBase]] = {}

        # Strategy: Fetch notes linked to the Playlist. Then check their version links.
        # We assume the user email is available via deep linking in the 'created_by' field.
        sg_notes = self._sg.find(
            "Note",
            filters=[
                [
                    "note_links",
                    "is",
                    {"type": "Playlist", "id": _to_sg_id(playlist_id)},
                ]
            ],
            fields=[
                "id",
                "subject",
                "content",
                "note_links",
                "created_by",
                "created_by.HumanUser.email",  # Fetch email directly
                "created_at",
            ],
        )

        # Process notes and assign to versions
        note_mapping = FIELD_MAPPING["note"]
        notes_by_version_id: dict[str, list[EntityBase]] = {}

        for sg_note in sg_notes:
            # Convert to DNA Note
            dna_note = self._convert_sg_entity_to_dna_entity(
                sg_note, note_mapping, "note", resolve_links=False
            )

            # Manually populate author email if present in the deep-linked field
            if (
                sg_note.get("created_by")
                and sg_note["created_by"].get("type") == "HumanUser"
            ):
                email = sg_note.get("created_by.HumanUser.email")
                if email and dna_note.author:
                    dna_note.author.email = email

            # Find linked versions
            linked_vids = []
            # We need to look at the original SG note for links
            links = sg_note.get("note_links", [])
            # Handle shallow links as dicts or list of dicts
            if isinstance(links, list):
                linked_vids = [
                    link["id"] for link in links if link["type"] == "Version"
                ]
            elif isinstance(links, dict) and links["type"] == "Version":
                linked_vids = [links["id"]]

            for vid in linked_vids:
                if vid in version_ids:
                    vid_key = str(vid)
                    if vid_key not in notes_by_version_id:
                        notes_by_version_id[vid_key] = []
                    notes_by_version_id[vid_key].append(dna_note)

        # Convert versions and enrich with full task data AND notes
        versions = []
        for sg_version in sg_versions:
            version = self._convert_sg_entity_to_dna_entity(
                sg_version, entity_mapping, "version", resolve_links=False
            )
            # Replace shallow task with enriched task data
            if sg_version.get("sg_task") and sg_version["sg_task"].get("id"):
                task_id = sg_version["sg_task"]["id"]
                if task_id in tasks_by_id:
                    sg_task = tasks_by_id[task_id]
                    task_mapping = FIELD_MAPPING["task"]
                    version.task = self._convert_sg_entity_to_dna_entity(
                        sg_task, task_mapping, "task", resolve_links=False
                    )

            # Attach notes
            if version.id in notes_by_version_id:
                version.notes = notes_by_version_id[version.id]

            base = (self.url or "").rstrip("/")
            if base:
                version.prodtrack_detail_url = f"{base}/detail/Version/{version.id}"
                if version.entity:
                    version.prodtrack_entity_detail_url = (
                        f"{base}/detail/{version.entity.type}/{version.entity.id}"
                    )

            versions.append(version)

        return versions

    def add_version_to_playlist(self, playlist_id: str, version_id: str) -> bool:
        """Add an existing version to a ShotGrid playlist.

        Args:
            playlist_id: The ID of the playlist
            version_id: The ID of the version to add

        Returns:
            True on success (including when the version was already present)
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        sg_id = _to_sg_id(playlist_id)
        version_sg_id = _to_sg_id(version_id)
        sg_playlist = self._sg.find_one(
            "Playlist",
            filters=[["id", "is", sg_id]],
            fields=["versions"],
        )
        if not sg_playlist:
            raise ValueError(f"Playlist {playlist_id} not found")

        versions = sg_playlist.get("versions") or []
        if any(v.get("id") == version_sg_id for v in versions):
            return True

        versions.append({"type": "Version", "id": version_sg_id})
        self._sg.update("Playlist", sg_id, {"versions": versions})
        return True

    def get_version_statuses(
        self, project_id: str | None = None
    ) -> list[dict[str, str]]:
        """Get valid status values for Versions.

        Args:
            project_id: Optional project ID to scope status values

        Returns:
            List of status dicts with 'code' and 'name' keys
        """
        if not self.sg:
            raise ValueError("Not connected to ShotGrid")

        # Get schema for Version.sg_status_list field
        project_entity = (
            {"type": "Project", "id": _to_sg_id(project_id)} if project_id else None
        )
        schema = self.sg.schema_field_read("Version", "sg_status_list", project_entity)

        if not schema or "sg_status_list" not in schema:
            return []

        field_info = schema["sg_status_list"]
        properties = field_info.get("properties", {})
        valid_values = properties.get("valid_values", {}).get("value", [])

        # Build list of status dicts
        display_values = properties.get("display_values", {}).get("value", {})
        statuses = []
        for code in valid_values:
            statuses.append(
                {
                    "code": code,
                    "name": display_values.get(code, code),
                }
            )

        return statuses

    def update_version_status(self, version_id: str, status: str) -> bool:
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")
        try:
            self._sg.update(
                "Version", _to_sg_id(version_id), {"sg_status_list": status}
            )
            return True
        except Exception:
            return False

    def update_note(
        self,
        note_id: str,
        content: str,
        subject: Optional[str] = None,
        version_id: Optional[str] = None,
        version_status: Optional[str] = None,
        links: Optional[list[EntityBase]] = None,
    ) -> bool:
        """Update an existing note in ShotGrid.

        Args:
            note_id: The ID of the note to update.
            content: New content for the note.
            subject: Optional new subject for the note.
            version_id: Optional version ID to update status on.
            version_status: Optional status code to set on the version.
            links: Optional entities to link. Merged into the note's existing
                ``note_links`` (never removed), so links added by hand in
                ShotGrid survive a republish.

        Returns:
            True if successful, False otherwise.
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        data = {"content": content}
        if subject:
            data["subject"] = subject

        try:
            if links is not None:
                data["note_links"] = self._merge_note_links(note_id, version_id, links)
            self._sg.update("Note", _to_sg_id(note_id), data)
            if version_id:
                self._link_note_to_transcript(note_id, version_id)
            if version_status and version_id:
                self._sg.update(
                    "Version", _to_sg_id(version_id), {"sg_status_list": version_status}
                )
            return True
        except Exception as e:
            print(f"Error updating note {note_id}: {e}")
            return False

    def _link_note_to_transcript(self, note_id: str, version_id: str) -> None:
        """Point the note's transcript field at the version's transcript row.

        The row is looked up in ShotGrid (newest first, for a version
        transcribed in several meetings) rather than in DNA's own bookkeeping,
        so what's in ShotGrid is the only source of truth. Best effort: a site
        without transcripts, or without the Note field, logs a warning and the
        note still publishes.
        """
        try:
            transcript = self._sg.find_one(
                _transcript_entity_type(),
                [
                    [
                        "sg_version_in_review",
                        "is",
                        {"type": "Version", "id": _to_sg_id(version_id)},
                    ]
                ],
                ["id"],
                order=[{"field_name": "updated_at", "direction": "desc"}],
            )
            if not transcript:
                return
            self._sg.update(
                "Note",
                _to_sg_id(note_id),
                {
                    NOTE_TRANSCRIPT_FIELD: {
                        "type": transcript["type"],
                        "id": transcript["id"],
                    }
                },
            )
        except Exception:
            logger.warning(
                "Could not link note %s to the transcript of version %s "
                "(see backend/docs/SHOTGRID_SETUP.md)",
                note_id,
                version_id,
                exc_info=True,
            )

    def _merge_note_links(
        self,
        note_id: str,
        version_id: Optional[str],
        links: list[EntityBase],
    ) -> list[dict[str, Any]]:
        """Union of the note's current ``note_links`` and the requested links."""
        existing = self._sg.find_one(
            "Note", [["id", "is", _to_sg_id(note_id)]], ["note_links"]
        )
        merged: list[dict[str, Any]] = []
        seen: set[tuple[str, int]] = set()

        def add(link: dict[str, Any]) -> None:
            key = (link["type"], link["id"])
            if key not in seen:
                seen.add(key)
                merged.append({"type": link["type"], "id": link["id"]})

        for link in (existing or {}).get("note_links") or []:
            add(link)
        if version_id:
            add({"type": "Version", "id": _to_sg_id(version_id)})
        for link in self._convert_entities_to_sg_links(links) or []:
            add(link)
        return merged

    def publish_note(
        self,
        version_id: str,
        content: str,
        subject: str,
        to_users: list[str],
        cc_users: list[str],
        links: list[EntityBase],
        author_email: Optional[str] = None,
        version_status: Optional[str] = None,
    ) -> str:
        """Publish a note to ShotGrid.

        Args:
            version_id: The ID of the version to link to.
            content: Note content.
            subject: Note subject.
            to_users: List of user IDs to address.
            cc_users: List of user IDs to CC.
            links: List of additional entities to link.
            author_email: Optional email of the author.
            version_status: Optional status code to set on the version.

        Returns:
            The ID of the created (or existing) note.
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        # 1. Fetch version to get Project and ensure version exists
        version_data = self._sg.find_one(
            "Version",
            filters=[["id", "is", _to_sg_id(version_id)]],
            fields=["project"],
        )
        if not version_data:
            raise ValueError(f"Version {version_id} not found")

        project = version_data.get("project")
        if not project:
            raise ValueError(f"Version {version_id} has no project assigned")

        # 2. Check for duplicates
        # We consider a note a duplicate if it links to this version and has same subject/content
        # Note: We don't check author because duplicate content from different author is still weird multiple post?
        # Actually usually duplicate check includes author? Let's stick to subject+content+version link for now as per reference
        duplicate_filters = [
            ["project", "is", project],
            ["note_links", "is", {"type": "Version", "id": _to_sg_id(version_id)}],
            ["subject", "is", subject],
            ["content", "is", content],
        ]

        # Use find_one for efficiency, we just need to know if ANY exists
        existing_note = self._sg.find_one(
            "Note", filters=duplicate_filters, fields=["id"]
        )
        if existing_note:
            if version_status:
                self._sg.update(
                    "Version", _to_sg_id(version_id), {"sg_status_list": version_status}
                )
            self._link_note_to_transcript(str(existing_note["id"]), version_id)
            return str(existing_note["id"])

        # 3. Prepare Note Data
        note_links = [{"type": "Version", "id": _to_sg_id(version_id)}]
        if links:
            extra_links = self._convert_entities_to_sg_links(links)
            if extra_links:
                if isinstance(extra_links, dict):
                    note_links.append(extra_links)
                elif isinstance(extra_links, list):
                    note_links.extend(extra_links)

        recipient_links = [
            {"type": "HumanUser", "id": _to_sg_id(uid)} for uid in to_users
        ]
        cc_links = [{"type": "HumanUser", "id": _to_sg_id(uid)} for uid in cc_users]

        note_data = {
            "project": project,
            "subject": subject,
            "content": content,
            "note_links": note_links,
            "addressings_to": recipient_links,
            "addressings_cc": cc_links,
        }

        # 4. Handle Author / Sudo
        author_login = None
        if author_email:
            try:
                author_user = self.get_user_by_email(author_email)
                if author_user and author_user.login:
                    author_login = author_user.login
            except ValueError as e:
                # Wrap the ValueError in a specific UserNotFoundError
                raise UserNotFoundError(
                    f"Author not found in ShotGrid: {author_email}"
                ) from e

        if author_login:
            with self.sudo(author_login):
                result = self._sg.create("Note", note_data)
        else:
            result = self._sg.create("Note", note_data)

        # Written after the create, outside the author's sudo, so it runs with
        # the script user's permissions: authors' permission groups needn't be
        # allowed to edit the transcript field.
        self._link_note_to_transcript(str(result["id"]), version_id)

        if version_status:
            self._sg.update(
                "Version", _to_sg_id(version_id), {"sg_status_list": version_status}
            )

        return str(result["id"])

    def publish_playlist_note(
        self,
        playlist_id: str,
        content: str,
        subject: str,
        to_users: list[str],
        cc_users: list[str],
        links: list[EntityBase],
        author_email: Optional[str] = None,
    ) -> str:
        """Publish a note linked to a playlist (no version) in ShotGrid.

        Args:
            playlist_id: The ID of the playlist to link to.
            content: Note content.
            subject: Note subject.
            to_users: List of user IDs to address.
            cc_users: List of user IDs to CC.
            links: List of additional entities to link.
            author_email: Optional email of the author.

        Returns:
            The ID of the created (or existing) note.
        """
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        # 1. Fetch playlist to get Project and ensure playlist exists
        playlist_sg_id = _to_sg_id(playlist_id)
        playlist_data = self._sg.find_one(
            "Playlist",
            filters=[["id", "is", playlist_sg_id]],
            fields=["project"],
        )
        if not playlist_data:
            raise ValueError(f"Playlist {playlist_id} not found")

        project = playlist_data.get("project")
        if not project:
            raise ValueError(f"Playlist {playlist_id} has no project assigned")

        # 2. Check for duplicates: same playlist link, subject, and content
        duplicate_filters = [
            ["project", "is", project],
            ["note_links", "is", {"type": "Playlist", "id": playlist_sg_id}],
            ["subject", "is", subject],
            ["content", "is", content],
        ]
        existing_note = self._sg.find_one(
            "Note", filters=duplicate_filters, fields=["id"]
        )
        if existing_note:
            return str(existing_note["id"])

        # 3. Prepare Note Data
        note_links = [{"type": "Playlist", "id": playlist_sg_id}]
        if links:
            extra_links = self._convert_entities_to_sg_links(links)
            if extra_links:
                if isinstance(extra_links, dict):
                    note_links.append(extra_links)
                elif isinstance(extra_links, list):
                    note_links.extend(extra_links)

        recipient_links = [
            {"type": "HumanUser", "id": _to_sg_id(uid)} for uid in to_users
        ]
        cc_links = [{"type": "HumanUser", "id": _to_sg_id(uid)} for uid in cc_users]

        note_data = {
            "project": project,
            "subject": subject,
            "content": content,
            "note_links": note_links,
            "addressings_to": recipient_links,
            "addressings_cc": cc_links,
        }

        # 4. Handle Author / Sudo
        author_login = None
        if author_email:
            try:
                author_user = self.get_user_by_email(author_email)
                if author_user and author_user.login:
                    author_login = author_user.login
            except ValueError as e:
                raise UserNotFoundError(
                    f"Author not found in ShotGrid: {author_email}"
                ) from e

        if author_login:
            with self.sudo(author_login):
                result = self._sg.create("Note", note_data)
        else:
            result = self._sg.create("Note", note_data)

        return str(result["id"])

    def attach_file_to_note(
        self, note_id: str, file_path: str, display_name: str
    ) -> bool:
        """Upload a local file as an attachment on an existing ShotGrid note."""
        if not self._sg:
            return False
        try:
            self._sg.upload(
                "Note",
                _to_sg_id(note_id),
                file_path,
                field_name="attachments",
                display_name=display_name,
            )
            return True
        except Exception:
            return False

    def publish_transcript(
        self,
        *,
        project_id: str,
        playlist_id: str,
        version_id: str,
        meeting_id: str,
        meeting_date: date,
        platform: Optional[str],
        body: str,
    ) -> str:
        """Create a transcript row in the configured SG custom entity."""
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        entity_type = _transcript_entity_type()
        payload: dict[str, Any] = {
            # Human-readable code so the row is identifiable on the SG entity page.
            "code": transcript_entity_name(version_id, meeting_date),
            "project": {"type": "Project", "id": _to_sg_id(project_id)},
            "sg_playlist": {"type": "Playlist", "id": _to_sg_id(playlist_id)},
            "sg_version_in_review": {"type": "Version", "id": _to_sg_id(version_id)},
            "sg_meeting_id": meeting_id,
            "sg_meeting_date": meeting_date.isoformat(),
            "sg_transcript_body": body,
        }
        # sg_platform is a list field: ShotGrid rejects a value it does not
        # know, so a review with no meeting platform leaves it unset.
        if platform:
            payload["sg_platform"] = platform
        result = self._sg.create(entity_type, payload)
        return str(result["id"])

    def update_transcript(
        self,
        *,
        entity_type: str,
        entity_id: str,
        body: str,
        meeting_date: date,
    ) -> bool:
        """Patch body + date on an existing transcript; other fields untouched."""
        if not self._sg:
            return False
        try:
            self._sg.update(
                entity_type,
                _to_sg_id(entity_id),
                {
                    "sg_transcript_body": body,
                    "sg_meeting_date": meeting_date.isoformat(),
                },
            )
            return True
        except Exception:
            return False

    def publish_recording_clip(
        self,
        *,
        project_id: str,
        name: str,
        path: str,
        author_email: Optional[str] = None,
    ) -> str:
        """Create a Version for a recording clip and upload the clip to it."""
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        payload: dict[str, Any] = {
            "code": name,
            "project": {"type": "Project", "id": _to_sg_id(project_id)},
            "description": "Review recording published by DNA.",
        }
        if author_email:
            author = self._sg.find_one(
                "HumanUser", [["email", "is", author_email]], ["id"]
            )
            if author:
                payload["user"] = {"type": "HumanUser", "id": author["id"]}

        version = self._sg.create("Version", payload)
        try:
            self._sg.upload(
                "Version", version["id"], path, field_name="sg_uploaded_movie"
            )
        except Exception:
            # A Version with no movie is worse than none: a retry would
            # otherwise leave it behind as a duplicate.
            try:
                self._sg.delete("Version", version["id"])
            except Exception:
                logger.warning(
                    "Could not remove Version %s after its clip failed to upload",
                    version["id"],
                )
            raise
        return str(version["id"])

    def link_recording_clip(
        self,
        *,
        entity_type: str,
        entity_id: str,
        clip_version_id: str,
    ) -> None:
        """Add a clip's Version to the row's recordings field, keeping the rest."""
        if not self._sg:
            raise ValueError("Not connected to ShotGrid")

        self._sg.update(
            entity_type,
            _to_sg_id(entity_id),
            {
                RECORDING_CLIPS_FIELD: [
                    {"type": "Version", "id": _to_sg_id(clip_version_id)}
                ]
            },
            multi_entity_update_modes={RECORDING_CLIPS_FIELD: "add"},
        )


def _to_sg_id(entity_id: str) -> int:
    """Translate an opaque DNA entity ID into a ShotGrid integer ID."""
    try:
        return int(entity_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid ShotGrid entity ID: {entity_id!r}") from exc


def _to_dna_link(value):
    """Stringify the `id` of a ShotGrid reference dict (project, step, user)."""
    if isinstance(value, dict) and "id" in value:
        return {**value, "id": str(value["id"])}
    return value


def _stringify_schema_value(value: Any) -> Any:
    """Stringify entity ids inside a schema field value."""
    if isinstance(value, dict):
        return _to_dna_link(value)
    if isinstance(value, list):
        return [_stringify_schema_value(item) for item in value]
    return value


def _to_sg_datetime(value: Any) -> Any:
    """Convert an ISO 8601 string to a timezone-aware UTC datetime.

    ShotGrid's client serialises ``datetime`` objects to the format the server
    accepts, while raw ISO strings (for example with milliseconds) are rejected.
    """
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"Invalid date_time value: {value!r}") from exc
    if not isinstance(value, datetime):
        raise ValueError(f"Invalid date_time value: {value!r}")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _to_sg_additional_value(value: Any) -> Any:
    """Translate entity-link ids in an extra field back to ShotGrid integers."""
    if isinstance(value, dict) and "type" in value and "id" in value:
        return {**value, "id": _to_sg_id(str(value["id"]))}
    if (
        isinstance(value, list)
        and value
        and all(
            isinstance(item, dict) and "type" in item and "id" in item for item in value
        )
    ):
        return [_to_sg_additional_value(item) for item in value]
    return value


def _to_schema_field(
    code: str, info: dict, source: Literal["dna", "provider"] = "provider"
) -> SchemaField:
    """Convert one ShotGrid schema_field_read entry into a SchemaField."""
    data_type = (info.get("data_type") or {}).get("value") or ""
    display_name = (info.get("name") or {}).get("value") or code
    editable = bool((info.get("editable") or {}).get("value", False))
    properties = info.get("properties") or {}
    acceptable: Optional[list[SchemaFieldOption]] = None
    if data_type in ("list", "status_list"):
        valid = (properties.get("valid_values") or {}).get("value") or []
        display = (properties.get("display_values") or {}).get("value") or {}
        acceptable = [
            SchemaFieldOption(value=str(item), label=str(display.get(item, item)))
            for item in valid
        ]
    elif data_type in ("entity", "multi_entity"):
        valid_types = (properties.get("valid_types") or {}).get("value") or []
        acceptable = [
            SchemaFieldOption(value=str(item), label=str(item)) for item in valid_types
        ]
    return SchemaField(
        code=code,
        display_name=str(display_name),
        data_type=str(data_type),
        editable=editable,
        acceptable_values=acceptable,
        source=source,
    )


def _to_sg_filter_value(dna_field: str, value):
    """Translate DNA filter values into ShotGrid integer IDs."""
    if isinstance(value, dict) and "id" in value:
        return {**value, "id": _to_sg_id(value["id"])}
    if isinstance(value, list):
        return [_to_sg_filter_value(dna_field, item) for item in value]
    if dna_field == "id":
        return _to_sg_id(value)
    return value


def _get_dna_entity_type(sg_entity_type: str) -> str:
    """Get the DNA entity type from the ShotGrid entity type."""
    for entity_type, entity_data in FIELD_MAPPING.items():
        if entity_data["entity_id"] == sg_entity_type:
            return entity_type
    raise ValueError(f"Unknown entity type: {sg_entity_type}")


def _transcript_entity_type() -> str:
    """Site-specific custom-entity slot, switchable per deployment via env."""
    return os.getenv("SHOTGRID_TRANSCRIPT_ENTITY", "CustomEntity01")
