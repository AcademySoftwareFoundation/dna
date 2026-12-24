# ShotGrid Configuration Guide

How to prepare a ShotGrid site so DNA can publish meeting transcripts and link
each published note to its transcript. A ShotGrid **site admin** does the
ShotGrid steps; whoever deploys DNA does the [DNA settings](#4-dna-settings).

You need this only for transcript publishing. Notes, statuses and attachments
publish without it.

| Step | Where | What |
|------|-------|------|
| 1 | ShotGrid | Enable a custom entity to hold transcripts |
| 2 | ShotGrid | Add the transcript fields to it |
| 3 | ShotGrid | Add the `sg_linked_transcript` field to **Note** |
| 4 | DNA | Point DNA at the custom entity and turn publishing on |
| 5 | ShotGrid | Give the DNA script user the permissions it needs |
| 6 | Both | Check it works |

---

## 1. Enable a custom entity for transcripts

1. Go to **Admin menu → Site Preferences → Entities**.
2. Pick an unused **Custom Entity** slot (for example `CustomEntity01`), turn
   it on, and give it a display name such as **Transcript**.
3. Note the slot's **API name** (`CustomEntity01`, `CustomEntity05`, …). DNA
   addresses the entity by this name, not the display name.
4. If a project hides the entity in its **Tracking Settings**, DNA can still
   create rows there, but users won't see the Transcript page. Show it for
   every project that uses DNA.

## 2. Add the transcript fields

On the custom entity, create these fields. **The field codes must match
exactly**; display names are up to you.

| Field code | Type | Points to | Written by DNA |
|------------|------|-----------|----------------|
| `code` | Text (built in, the entity's name) | | `transcript-<version id>-<YYYY-MM-DD>` |
| `project` | Entity (built in) | Project | The version's project |
| `sg_playlist` | Entity | Playlist | Playlist the review ran on |
| `sg_version_in_review` | Entity | Version | Version the transcript belongs to |
| `sg_meeting_id` | Text | | Meeting ID from the call, or `dna-session-<session id>` for an in-room review |
| `sg_meeting_date` | Date | | Date of the first transcript segment (UTC) |
| `sg_platform` | List | | `google_meet`, `teams` or `zoom`; left empty for an in-room review |
| `sg_transcript_body` | Text | | Full transcript, one `Speaker: text` line per turn |

- **`sg_platform` list values:** add `google_meet`, `teams` and `zoom` exactly
  as written. ShotGrid rejects a value that isn't in the list, and the publish
  fails.
- **In-room reviews** have no call behind them, so there is no meeting ID or
  platform to write. DNA files the transcript under the DNA session
  (`dna-session-<session id>`) and leaves `sg_platform` empty. A version
  reviewed in the same session on different days shares one row.
- **Optional `sg_summary` (Text):** DNA never writes it, so staff can add a
  summary by hand without a republish overwriting it.
- **Republishing** a changed transcript updates `sg_transcript_body` and
  `sg_meeting_date` on the existing row. It never renames the row or changes
  its links.

## 3. Add `sg_linked_transcript` to Note

This links each note DNA publishes to the transcript of the version it's on, so
reviewers can jump from a note to what was said.

On the **Note** entity, create:

| Field code | Type | Points to |
|------------|------|-----------|
| `sg_linked_transcript` | Entity (single) | Your transcript custom entity (e.g. `CustomEntity01`) |

- Allow **only** the transcript custom entity as the valid type.
- ShotGrid offers to create a **reverse field** on the custom entity. Accept it
  to see a transcript's notes from the Transcript page.
- DNA fills the field when it publishes a note on a version whose transcript
  has been published. When no transcript was recorded or published, it stays
  blank.
- DNA finds the transcript in ShotGrid (the version's newest transcript row),
  not in its own database, so ShotGrid is the only source of truth for the link.
- Republishing a note sets the field again, so a note published before its
  transcript picks up the link the next time it's republished.
- DNA writes the link as the **script user**, after the note is created as its
  author, so authors' permission groups don't need edit rights on this field.
- If the field doesn't exist, DNA logs a warning and publishes the note without
  the link; nothing fails.
- The review CSV export (**Publish → Export CSV**) shows the same transcript
  name in its **Linked Transcript** column.

## 4. DNA settings

Set these in the backend environment and restart the API:

```bash
DNA_ENABLE_TRANSCRIPT_PUBLISH=true
SHOTGRID_TRANSCRIPT_ENTITY=CustomEntity01   # the slot from step 1
```

| Variable | Default | Meaning |
|----------|---------|---------|
| `DNA_ENABLE_TRANSCRIPT_PUBLISH` | `false` | Turns on `POST /playlists/{id}/publish-transcript`. Off, that endpoint returns 404: notes still publish, transcripts don't. |
| `SHOTGRID_TRANSCRIPT_ENTITY` | `CustomEntity01` | API name of the transcript custom entity. |

These are on top of the usual ShotGrid connection settings (`SHOTGRID_URL`,
`SHOTGRID_SCRIPT_NAME`, `SHOTGRID_API_KEY`; see
[QUICKSTART.md](../../QUICKSTART.md)).

**Changing the slot later:** rows DNA already published keep updating in the
slot they were created in, because DNA records the entity type for each one.
Only new transcripts go to the new slot.

## 5. Script user permissions

DNA talks to ShotGrid as the API script in `SHOTGRID_SCRIPT_NAME`. Its
permission role needs:

| Entity | Access | Why |
|--------|--------|-----|
| Transcript custom entity | Read, create, update | Publish and republish transcripts |
| Note | Read, create, update | Publish notes and set `sg_linked_transcript` |
| Version | Read, update | Read versions and apply status changes |
| Playlist, Project, Shot, Asset | Read | Links and project lookups |
| HumanUser | Read | Match note authors by email |
| Attachment | Create | Upload images attached to notes |

DNA creates each note **as its author** (ShotGrid `sudo_as_login`), so the
script must also be allowed to act on behalf of other users.

## 6. Check it works

1. In DNA, open a playlist with a recorded transcript, add a note to the
   version in review, and publish with that version's transcript selected.
2. In ShotGrid, open the Transcript page: there's a row named
   `transcript-<version id>-<date>` with the body, playlist and version filled in.
3. Open the published note: **Linked Transcript** points to that row.
4. Publish a note on a version with no transcript: **Linked Transcript** stays
   blank.

If the transcript publish fails, the backend log has ShotGrid's error. The
usual causes are a misspelled field code, a missing `sg_platform` list value,
or a missing permission.

---

## Recordings (optional)

DNA can also publish audio/video recordings of a review: one clip for each
time a version was in review. This is off unless the backend has
`DNA_ENABLE_AV_RECORDING=true`. With it off, nothing in this section applies
and DNA never reads or writes the field below.

Recordings use the **same custom entity as transcripts**. Each row then holds
both what was said about a version and the clips of it being reviewed, so
studios that record often rename the entity's display name from "Transcript"
to "Recording". The API name, and `SHOTGRID_TRANSCRIPT_ENTITY`, stay the same.

### Add the recordings field

On the transcript custom entity, create:

| Field code | Type | Points to | Written by DNA |
|------------|------|-----------|----------------|
| `sg_versions` | Multi-entity | Version | The clip Versions of the row's version |

The field code must be `sg_versions`; the display name (for example
"Recording") is up to you.

### What DNA writes

When a user publishes a version's recording:

- **Each clip becomes a Version** named
  `<reviewed version code>_recording_<YYYY-MM-DD>_<HHMMSS>_clip01`, with the
  clip uploaded as its movie. The date and time are when the recording started,
  in UTC. A version reviewed twice in one recording gets `clip01` and `clip02`.
- **The clip Version has a project and an author and nothing else.** It is not
  linked to the Shot or to the reviewed Version. The row's
  `sg_version_in_review` carries that link.
- **The clip Version is added to the row's `sg_versions`.** Clips already there
  are kept.
- **If the version has no transcript row yet, DNA creates one** with an empty
  `sg_transcript_body`, so the clips have somewhere to live. Publishing the
  transcript later fills in the body on the same row.
- **A review with no video-conference meeting** (a recording made from a
  review tool) has no meeting ID or platform. DNA writes `sg_meeting_id` as
  `dna-session-<id>` and leaves `sg_platform` unset.
- **Publishing again sends only clips that are not there yet.**

The clip files stay on the DNA server after publishing.

### Extra permissions

On top of the table in step 5, the script user needs:

| Entity | Access | Why |
|--------|--------|-----|
| Version | Create | Create a Version for each clip and upload its movie |
| Transcript custom entity | Update `sg_versions` | Link clips to the row |

### If a recording publish fails

- **"could not be added to the `sg_versions` field":** the field is missing,
  has a different code, or does not accept Versions. The clip was uploaded;
  fix the field and publish again, and DNA links it without uploading twice.
- **"no longer on disk":** the clip file was deleted from the DNA server
  before it was published.
