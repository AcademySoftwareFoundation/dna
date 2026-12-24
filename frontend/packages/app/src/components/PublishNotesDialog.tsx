import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import styled from 'styled-components';
import {
  Dialog,
  Button,
  Checkbox,
  Flex,
  Text,
  Callout,
  IconButton,
  DropdownMenu,
} from '@radix-ui/themes';
import { Loader2, Info, MoreVertical, ChevronDown } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { usePublishNotes } from '../hooks/usePublishNotes';
import { usePublishTranscript } from '../hooks/usePublishTranscript';
import {
  usePlaylistRecordingClips,
  usePublishRecording,
} from '../hooks/useRecordings';
import { VersionRecordingRow } from './RecordingPublishRow';
import { unpublishedClips } from './recordingText';
import {
  EditableSegment,
  EditedMark,
  SaveError,
  TranscriptEditToggle,
} from './TranscriptSegmentEditor';
import { speakerNames } from '../transcription/speakerNames';
import {
  useSegments,
  usePlaylistDraftNotes,
  useVersionStatuses,
} from '../hooks';
import { apiHandler } from '../api';
import {
  useDraftNote,
  backendToLocal,
  type LocalDraftNote,
} from '../hooks/useDraftNote';
import { useNoteQCChecks } from '../hooks/useNoteQCChecks';
import {
  DraftNote,
  Version,
  SearchResult,
  NoteQCResult,
  RecordingClip,
  SCRATCH_VERSION_ID,
} from '@dna/core';
import { NoteEditor, NoteDraftStatusBadges } from './NoteEditor';
import { UserAvatar } from './UserAvatar';
import { NoteQCResultPill } from './NoteQCResultPill';
import { NoteQCDiffModal } from './NoteQCDiffModal';
import { useFeatureFlags } from '../contexts';
import { useNomenclature } from '../nomenclature';

interface PublishNotesDialogProps {
  open: boolean;
  onClose: () => void;
  playlistId: string;
  userEmail: string;
  notes: DraftNote[];
  versions?: Version[];
}

export interface PublishNotesTabContentProps {
  open: boolean;
  onClose: () => void;
  playlistId: string;
  userEmail: string;
  notes: DraftNote[];
  versions?: Version[];
  onPendingChange?: (isPending: boolean) => void;
  showTitle?: boolean;
}

const SpinnerIcon = styled(Loader2)`
  animation: spin 1s linear infinite;
  @keyframes spin {
    from {
      transform: rotate(0deg);
    }
    to {
      transform: rotate(360deg);
    }
  }
`;

const ResultList = styled.ul`
  margin: 0;
  padding-left: 20px;
  font-size: 14px;
`;

const SummaryBox = styled.div`
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  background: ${({ theme }) => theme.colors.bg.surfaceHover};
  border-radius: ${({ theme }) => theme.radii.md};
  margin-top: 12px;
`;

const ScrollBody = styled.div`
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px;
`;

const FooterBar = styled.div`
  flex-shrink: 0;
  padding: 16px 20px;
  border-top: 1px solid ${({ theme }) => theme.colors.border.subtle};
`;

const VersionCard = styled.div`
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 1px solid ${({ theme }) => theme.colors.border.subtle};
  border-radius: ${({ theme }) => theme.radii.lg};
  margin-bottom: 16px;
  overflow: hidden;
`;

const VersionCardHeader = styled.div`
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
  background: ${({ theme }) => theme.colors.bg.surfaceHover};
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};
`;

const Thumb = styled.div`
  width: 48px;
  height: 48px;
  border-radius: ${({ theme }) => theme.radii.md};
  overflow: hidden;
  flex-shrink: 0;
  background: ${({ theme }) => theme.colors.bg.base};
  border: 1px solid ${({ theme }) => theme.colors.border.default};

  img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }
`;

const NoteRowBlock = styled.div`
  padding-bottom: 8px;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};

  &:last-child {
    border-bottom: none;
    padding-bottom: 0;
  }
`;

const TranscriptRow = styled.div`
  display: flex;
  align-items: center;
  padding: 10px 0 4px;
`;

const StatusRow = styled.div`
  display: flex;
  align-items: center;
  padding: 2px 0;
`;

const StatusSelectWrapper = styled.div`
  position: relative;
`;

const StatusSelect = styled.select`
  appearance: none;
  padding: 4px 28px 4px 10px;
  height: 26px;
  box-sizing: border-box;
  font-size: 12px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.primary};
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.sm};
  outline: none;
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:focus {
    border-color: ${({ theme }) => theme.colors.accent.main};
    box-shadow: 0 0 0 2px ${({ theme }) => theme.colors.accent.subtle};
  }

  &:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
`;

const StatusSelectIcon = styled.div`
  position: absolute;
  right: 8px;
  top: 50%;
  transform: translateY(-50%);
  pointer-events: none;
  color: ${({ theme }) => theme.colors.text.muted};
  display: flex;
  align-items: center;
  justify-content: center;
`;

const TranscriptExpanded = styled.div`
  max-height: 220px;
  overflow-y: auto;
  padding: 8px 0 4px;
  display: flex;
  flex-direction: column;
  gap: 8px;
`;

const SegmentBlock = styled.div<{ $showHeader: boolean }>`
  padding: ${({ $showHeader }) => ($showHeader ? '6px 0 2px' : '0 0 2px')};
`;

const SegmentSpeakerRow = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 2px;
`;

const SegmentSpeaker = styled.span`
  font-size: 11px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const SegmentTimestamp = styled.span`
  font-size: 10px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const ToggleTranscriptButton = styled.button`
  display: flex;
  align-items: center;
  justify-content: center;
  height: 20px;
  padding: 0 6px;
  font-size: 11px;
  background: transparent;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.sm};
  color: ${({ theme }) => theme.colors.text.muted};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  flex-shrink: 0;
  margin-left: 2px;

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
    color: ${({ theme }) => theme.colors.text.primary};
    border-color: ${({ theme }) => theme.colors.border.strong};
  }

  &:disabled {
    opacity: 0.4;
    cursor: default;
    pointer-events: none;
  }
`;

const SegmentBody = styled.p`
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  color: ${({ theme }) => theme.colors.text.secondary};
`;

function draftRowKey(d: DraftNote): string {
  return d._id;
}

/** Stable fallback for the draft-notes query so effects don't re-fire on it. */
const NO_DRAFT_NOTES: DraftNote[] = [];
const NO_CLIPS: RecordingClip[] = [];

function describePublishError(reason: unknown): string {
  const detail = (reason as { response?: { data?: { detail?: unknown } } })
    ?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  return reason instanceof Error ? reason.message : 'Unknown error';
}

/** Same keys with the same values, so a setState can keep `prev` and bail. */
function sameSelection(
  prev: Record<string, boolean>,
  next: Record<string, boolean>
): boolean {
  const prevKeys = Object.keys(prev);
  return (
    prevKeys.length === Object.keys(next).length &&
    prevKeys.every((k) => k in next && prev[k] === next[k])
  );
}

function displayNameFromEmail(email: string): string {
  const local = email.split('@')[0] || email;
  return local.replace(/[._-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function fallbackVersion(versionId: string, versionLabel: string): Version {
  return {
    type: 'Version',
    id: versionId,
    name:
      versionId === SCRATCH_VERSION_ID
        ? 'SCRATCH PAD'
        : `${versionLabel} ${versionId}`,
    notes: [],
  };
}

const RegisterFlushContext = createContext<
  (fn: () => Promise<void>) => () => void
>(() => () => {});

interface PublishNoteRowProps {
  playlistId: string;
  version: Version;
  draftOwnerEmail: string;
  rowDraft: DraftNote;
  selected: boolean;
  onSelectedChange: (checked: boolean) => void;
  qcLoading: boolean;
  qcRowRefreshing: boolean;
  qcResults: NoteQCResult[];
  qcIgnored: Set<string>;
  onQcToggleIgnore: (checkId: string) => void;
  onQcRefreshDraft: () => Promise<void>;
}

function PublishNoteRow({
  playlistId,
  version,
  draftOwnerEmail,
  rowDraft,
  selected,
  onSelectedChange,
  qcLoading,
  qcRowRefreshing,
  qcResults,
  qcIgnored,
  onQcToggleIgnore,
  onQcRefreshDraft,
}: PublishNoteRowProps) {
  const t = useNomenclature();
  const { aiEnabled } = useFeatureFlags();
  const registerFlush = useContext(RegisterFlushContext);
  const [fixOpen, setFixOpen] = useState(false);
  const [fixResult, setFixResult] = useState<NoteQCResult | null>(null);
  const draftKey = draftRowKey(rowDraft);

  const isScratch = version.id === SCRATCH_VERSION_ID;

  const currentVersionAsSearchResult: SearchResult | undefined = useMemo(
    () =>
      // Scratch notes link to the playlist (added on publish), never to the
      // scratch pseudo-version.
      isScratch
        ? undefined
        : {
            type: 'Version',
            id: version.id,
            name: version.name || `${t.version.singular} ${version.id}`,
          },
    [isScratch, version.id, version.name, t.version.singular]
  );

  const versionSubmitter: SearchResult | undefined = useMemo(() => {
    if (!version.user) return undefined;
    return {
      type: 'User',
      id: version.user.id,
      name: version.user.name || '',
    };
  }, [version.user]);

  const { draftNote, updateDraftNote, saveAttachmentIds, flushDebouncedSave } =
    useDraftNote({
      playlistId,
      versionId: version.id,
      userEmail: draftOwnerEmail,
      currentVersion: currentVersionAsSearchResult,
      submitter: versionSubmitter,
    });

  useEffect(() => {
    return registerFlush(flushDebouncedSave);
  }, [registerFlush, flushDebouncedSave]);

  const title = `${displayNameFromEmail(draftOwnerEmail)}'s ${t.note.singular}`;

  const draftForModal = draftNote ?? backendToLocal(rowDraft);

  const handleQcApply = async (patch: Partial<LocalDraftNote>) => {
    updateDraftNote(patch);
    void (async () => {
      try {
        await flushDebouncedSave();
        await onQcRefreshDraft();
      } catch {
        /* best-effort; refreshingDraftKey clears in hook finally */
      }
    })();
  };

  const handleNoteContentBlur = useCallback(() => {
    void (async () => {
      try {
        await flushDebouncedSave();
        await onQcRefreshDraft();
      } catch {
        /* best-effort */
      }
    })();
  }, [flushDebouncedSave, onQcRefreshDraft]);

  return (
    <NoteRowBlock>
      {aiEnabled && (
        <NoteQCDiffModal
          open={fixOpen}
          onOpenChange={(o) => {
            setFixOpen(o);
            if (!o) setFixResult(null);
          }}
          draft={draftForModal}
          qcResult={fixResult}
          onApply={handleQcApply}
        />
      )}
      <Flex align="center" gap="2" mb="2" wrap="wrap" style={{ width: '100%' }}>
        <Checkbox
          aria-label={`Select ${title}`}
          checked={selected}
          onCheckedChange={(c) => onSelectedChange(c === true)}
        />
        <Flex
          align="center"
          gap="2"
          wrap="wrap"
          style={{ flex: 1, minWidth: 0 }}
        >
          <Text size="2" weight="medium" style={{ minWidth: 0 }}>
            {title}
          </Text>
          <NoteDraftStatusBadges
            draft={
              draftNote
                ? {
                    published: draftNote.published,
                    publishedNoteId: draftNote.publishedNoteId,
                    content: draftNote.content,
                    subject: draftNote.subject,
                  }
                : null
            }
            layout="inline"
          />
          {aiEnabled && (
            <NoteQCResultPill
              draftKey={draftKey}
              results={qcResults}
              loading={qcLoading || qcRowRefreshing}
              ignored={qcIgnored}
              onToggleIgnore={(checkId) => onQcToggleIgnore(checkId)}
              onFix={(r) => {
                setFixResult(r);
                setFixOpen(true);
              }}
              localDraft={draftForModal}
              onFixAll={handleQcApply}
            />
          )}
        </Flex>
      </Flex>
      <NoteEditor
        projectId={version.project?.id ?? null}
        currentVersion={isScratch ? null : version}
        draftNote={draftNote}
        updateDraftNote={updateDraftNote}
        saveAttachmentIds={saveAttachmentIds}
        variant="embedded"
        onNoteContentBlur={handleNoteContentBlur}
      />
    </NoteRowBlock>
  );
}

function formatSegmentTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

function VersionTranscriptRow({
  playlistId,
  versionId,
  checked,
  onCheckedChange,
}: {
  playlistId: string;
  versionId: string;
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const { transcriptionEnabled } = useFeatureFlags();
  const { segments, isLoading, editSegment, revertSegment, renameSpeaker } =
    useSegments({
      playlistId,
      versionId,
    });
  const [expanded, setExpanded] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const save = (action: Promise<void>) => {
    setSaveError(null);
    action.catch(() => setSaveError('Could not save the change'));
  };
  const segmentsCount = segments.length;
  const speakerCount = useMemo(
    () => new Set(segments.map((s) => s.speaker).filter(Boolean)).size,
    [segments]
  );

  if (!transcriptionEnabled) return null;

  return (
    <>
      <TranscriptRow>
        <Flex align="center" gap="2">
          <Checkbox
            aria-label="Include transcript"
            checked={segmentsCount > 0 && checked}
            disabled={isLoading || segmentsCount === 0}
            onCheckedChange={(c) => onCheckedChange(c === true)}
          />
          <Text
            size="2"
            weight="medium"
            color={isLoading || segmentsCount === 0 ? 'gray' : undefined}
          >
            Transcript
          </Text>
          <Text size="1" color="gray">
            {isLoading
              ? '…'
              : segmentsCount === 0
                ? 'None recorded'
                : `${speakerCount} speaker${speakerCount !== 1 ? 's' : ''}`}
          </Text>
          {(isLoading || segmentsCount > 0) && (
            <ToggleTranscriptButton
              disabled={isLoading}
              onClick={() => setExpanded((v) => !v)}
            >
              {expanded ? 'Hide' : 'Show'}
            </ToggleTranscriptButton>
          )}
          {segmentsCount > 0 && (
            <TranscriptEditToggle
              active={isEditing}
              onToggle={() => {
                // Editing needs the transcript visible, so Edit also opens it.
                if (!isEditing) setExpanded(true);
                setIsEditing((v) => !v);
                setSaveError(null);
              }}
            />
          )}
          {saveError && <SaveError role="alert">{saveError}</SaveError>}
        </Flex>
      </TranscriptRow>
      {expanded && segmentsCount > 0 && (
        <TranscriptExpanded>
          {segments.map((seg, idx) => {
            const prev = idx > 0 ? segments[idx - 1] : null;
            const showHeader = !prev || prev.speaker !== seg.speaker;
            if (isEditing && seg.completed !== false) {
              return (
                <EditableSegment
                  key={seg.segment_id}
                  segment={seg}
                  speakerOptions={speakerNames(segments)}
                  timestamp={formatSegmentTime(seg.absolute_start_time)}
                  flush
                  onEdit={(changes) =>
                    save(editSegment(seg.segment_id, changes))
                  }
                  onRevert={() => save(revertSegment(seg.segment_id))}
                  onRenameAll={(original, name) =>
                    save(renameSpeaker(original, name))
                  }
                />
              );
            }
            return (
              <SegmentBlock key={seg.segment_id} $showHeader={showHeader}>
                {showHeader && (
                  <SegmentSpeakerRow>
                    <SegmentSpeaker>{seg.speaker || 'Unknown'}</SegmentSpeaker>
                    <SegmentTimestamp>
                      {formatSegmentTime(seg.absolute_start_time)}
                    </SegmentTimestamp>
                  </SegmentSpeakerRow>
                )}
                <SegmentBody>
                  {seg.text}
                  <EditedMark segment={seg} />
                </SegmentBody>
              </SegmentBlock>
            );
          })}
        </TranscriptExpanded>
      )}
    </>
  );
}

function VersionStatusRow({
  projectId,
  currentStatus,
  value,
  checked,
  onValueChange,
  onCheckedChange,
}: {
  projectId?: string;
  currentStatus?: string;
  value: string;
  checked: boolean;
  onValueChange: (value: string) => void;
  onCheckedChange: (checked: boolean) => void;
}) {
  const t = useNomenclature();
  const { statuses, isLoading } = useVersionStatuses({ projectId });
  const hasChange = Boolean(value) && value !== (currentStatus ?? '');
  const currentStatusName =
    statuses.find((s) => s.code === currentStatus)?.name ?? currentStatus;

  return (
    <StatusRow>
      <Flex align="center" gap="2">
        <Checkbox
          aria-label={`Apply ${t.version.lower} ${t.status.lower}`}
          checked={hasChange && checked}
          disabled={!hasChange}
          onCheckedChange={(c) => onCheckedChange(c === true)}
        />
        <Text size="2" weight="medium" color={hasChange ? undefined : 'gray'}>
          {t.version.singular} {t.status.singular}
        </Text>
        <StatusSelectWrapper>
          <StatusSelect
            value={value}
            disabled={isLoading}
            onChange={(e) => onValueChange(e.target.value)}
          >
            {isLoading && <option value="">Loading...</option>}
            {!isLoading && !value && (
              <option value="">Select {t.status.lower}</option>
            )}
            {statuses.map((status) => (
              <option key={status.code} value={status.code}>
                {status.name}
              </option>
            ))}
          </StatusSelect>
          <StatusSelectIcon>
            <ChevronDown size={12} />
          </StatusSelectIcon>
        </StatusSelectWrapper>
        <Text size="1" color="gray">
          {hasChange
            ? currentStatusName
              ? `was ${currentStatusName}`
              : 'will be updated'
            : 'No change'}
        </Text>
      </Flex>
    </StatusRow>
  );
}

interface VersionPublishCardProps {
  playlistId: string;
  version: Version;
  drafts: DraftNote[];
  currentUserEmail: string;
  selected: Record<string, boolean>;
  onToggle: (key: string, checked: boolean) => void;
  transcriptChecked: boolean;
  onTranscriptToggle: (checked: boolean) => void;
  recordingClips: RecordingClip[];
  recordingChecked: boolean;
  onRecordingToggle: (checked: boolean) => void;
  statusValue: string;
  statusChecked: boolean;
  onStatusValueChange: (value: string) => void;
  onStatusToggle: (checked: boolean) => void;
  qcLoading: boolean;
  qcRefreshingDraftKey: string | null;
  qcResults: Record<string, NoteQCResult[]>;
  qcIgnored: Set<string>;
  onQcToggleIgnore: (draftKey: string, checkId: string) => void;
  onQcRefreshDraft: (d: DraftNote) => Promise<void>;
}

function VersionPublishCard({
  playlistId,
  version,
  drafts,
  currentUserEmail,
  selected,
  onToggle,
  transcriptChecked,
  onTranscriptToggle,
  recordingClips,
  recordingChecked,
  onRecordingToggle,
  statusValue,
  statusChecked,
  onStatusValueChange,
  onStatusToggle,
  qcLoading,
  qcRefreshingDraftKey,
  qcResults,
  qcIgnored,
  onQcToggleIgnore,
  onQcRefreshDraft,
}: VersionPublishCardProps) {
  const t = useNomenclature();
  const sortedDrafts = useMemo(
    () =>
      [...drafts].sort((a, b) => {
        const aMine = a.user_email === currentUserEmail;
        const bMine = b.user_email === currentUserEmail;
        if (aMine !== bMine) return aMine ? -1 : 1;
        return a.user_email.localeCompare(b.user_email);
      }),
    [drafts, currentUserEmail]
  );

  const currentVersionAsSearchResult: SearchResult = useMemo(
    () => ({
      type: 'Version',
      id: version.id,
      name: version.name || `${t.version.singular} ${version.id}`,
    }),
    [version.id, version.name, t.version.singular]
  );

  const versionSubmitter: SearchResult | undefined = useMemo(() => {
    if (!version.user) return undefined;
    return { type: 'User', id: version.user.id, name: version.user.name || '' };
  }, [version.user]);

  // Status lives on the current user's draft note, the same place the main UI
  // writes it, so a pick here shows up there immediately — like note edits do.
  const { saveVersionStatus } = useDraftNote({
    playlistId,
    versionId: version.id,
    userEmail: currentUserEmail,
    currentVersion: currentVersionAsSearchResult,
    submitter: versionSubmitter,
  });

  const handleStatusValueChange = useCallback(
    (value: string) => {
      onStatusValueChange(value);
      void saveVersionStatus(value);
    },
    [onStatusValueChange, saveVersionStatus]
  );

  // The scratch card publishes a note on the playlist entity: no submitter,
  // version status, or transcript.
  const isScratch = version.id === SCRATCH_VERSION_ID;

  return (
    <VersionCard>
      <VersionCardHeader>
        <Thumb>
          {version.thumbnail ? <img src={version.thumbnail} alt="" /> : null}
        </Thumb>
        <Flex direction="column" gap="1" style={{ flex: 1, minWidth: 0 }}>
          <Text
            weight="bold"
            size="2"
            style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}
          >
            {version.name || `${t.version.singular} ${version.id}`}
          </Text>
          {!isScratch && (
            <Flex align="center" gap="2">
              {version.user ? (
                <>
                  <UserAvatar name={version.user.name} size="1" />
                  <Text size="1" color="gray">
                    {version.user.name}
                  </Text>
                </>
              ) : (
                <Text size="1" color="gray">
                  Unknown submitter
                </Text>
              )}
            </Flex>
          )}
        </Flex>
      </VersionCardHeader>
      <Flex direction="column" gap="3" p="3">
        {!isScratch && (
          <VersionStatusRow
            projectId={version.project?.id}
            currentStatus={version.status}
            value={statusValue}
            checked={statusChecked}
            onValueChange={handleStatusValueChange}
            onCheckedChange={onStatusToggle}
          />
        )}
        {sortedDrafts.map((d) => (
          <PublishNoteRow
            key={draftRowKey(d)}
            playlistId={playlistId}
            version={version}
            draftOwnerEmail={d.user_email}
            rowDraft={d}
            selected={selected[draftRowKey(d)] ?? false}
            onSelectedChange={(c) => onToggle(draftRowKey(d), c)}
            qcLoading={qcLoading}
            qcRowRefreshing={qcRefreshingDraftKey === draftRowKey(d)}
            qcResults={qcResults[draftRowKey(d)] ?? []}
            qcIgnored={qcIgnored}
            onQcToggleIgnore={(checkId) =>
              onQcToggleIgnore(draftRowKey(d), checkId)
            }
            onQcRefreshDraft={() => onQcRefreshDraft(d)}
          />
        ))}
        {!isScratch && (
          <VersionTranscriptRow
            playlistId={playlistId}
            versionId={version.id}
            checked={transcriptChecked}
            onCheckedChange={onTranscriptToggle}
          />
        )}
        {!isScratch && (
          <VersionRecordingRow
            clips={recordingClips}
            checked={recordingChecked}
            onCheckedChange={onRecordingToggle}
          />
        )}
      </Flex>
    </VersionCard>
  );
}

export const PublishNotesTabContent: React.FC<PublishNotesTabContentProps> = ({
  open,
  onClose,
  playlistId,
  userEmail,
  notes,
  versions = [],
  onPendingChange,
  showTitle = true,
}) => {
  const t = useNomenclature();
  const { aiEnabled } = useFeatureFlags();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [transcriptSelected, setTranscriptSelected] = useState<
    Record<string, boolean>
  >({});
  // Explicit user overrides for the per-version status rows; effective values
  // fall back to the pending status from draft notes, then the version itself.
  const [statusSelected, setStatusSelected] = useState<Record<string, boolean>>(
    {}
  );
  const [statusValues, setStatusValues] = useState<Record<string, string>>({});
  const [successSummary, setSuccessSummary] = useState<{
    publishedCount: number;
    republishedCount: number;
    failedCount: number;
    imageCount: number;
    statusCount: number;
    statusFailedCount: number;
    transcriptPublishedCount: number;
    transcriptSkippedCount: number;
    recordingClipCount: number;
    recordingErrors: string[];
  } | null>(null);
  const {
    mutateAsync: publishNotes,
    isPending: notesPending,
    isError,
    error,
    reset,
  } = usePublishNotes();
  const { mutateAsync: publishTranscriptAsync } = usePublishTranscript();
  const { mutateAsync: publishRecordingAsync } = usePublishRecording();
  // Explicit user choices for the per-version recording rows; a version with
  // unpublished clips is included unless it has been unticked.
  const [recordingSelected, setRecordingSelected] = useState<
    Record<string, boolean>
  >({});
  // Publishing recordings can outlast the notes request, and can run with no
  // notes at all, so it has its own pending state.
  const [recordingsPending, setRecordingsPending] = useState(false);
  // Empty when recording is off, so nothing below changes in that case.
  const { data: recordingClips } = usePlaylistRecordingClips(
    open ? playlistId : null
  );
  const clipsByVersion = useMemo(
    () => new Map(recordingClips.map((v) => [v.version_id, v.clips])),
    [recordingClips]
  );

  const {
    results: qcResults,
    loading: qcLoading,
    ignored: qcIgnored,
    toggleIgnore: qcToggleIgnore,
    refreshDraft: qcRefreshDraft,
    hasBlockingErrors: qcHasBlockingErrors,
    refreshingDraftKey: qcRefreshingDraftKey,
  } = useNoteQCChecks({ open: open && aiEnabled, playlistId, drafts: notes });

  const flushFnsRef = useRef(new Set<() => Promise<void>>());
  const registerFlush = useCallback((fn: () => Promise<void>) => {
    flushFnsRef.current.add(fn);
    return () => {
      flushFnsRef.current.delete(fn);
    };
  }, []);

  const flushAllDrafts = useCallback(async () => {
    await Promise.all([...flushFnsRef.current].map((f) => f()));
  }, []);

  const isPending = notesPending || recordingsPending;

  useEffect(() => {
    onPendingChange?.(isPending);
  }, [isPending, onPendingChange]);

  useEffect(() => {
    if (open) {
      reset();
      setSuccessSummary(null);
      setStatusSelected({});
      setStatusValues({});
    }
  }, [open, reset]);

  // All draft notes for the playlist (not just the publishable ones passed in),
  // so pending status changes made in the main UI surface here even when the
  // draft has no note body. The fallback must be a stable reference: a fresh
  // `[]` per render would recompute versionCards every render and keep the
  // selection effects below re-firing while the query has no data.
  const { data: allDraftNotes = NO_DRAFT_NOTES } = usePlaylistDraftNotes(
    open ? playlistId : null
  );

  const pendingStatusByVersion = useMemo(() => {
    const map = new Map<string, string>();
    const drafts = [...allDraftNotes].sort((a, b) => {
      const aMine = a.user_email === userEmail;
      const bMine = b.user_email === userEmail;
      if (aMine !== bMine) return aMine ? -1 : 1;
      return (b.updated_at ?? '').localeCompare(a.updated_at ?? '');
    });
    for (const d of drafts) {
      if (!d.version_status || map.has(d.version_id)) continue;
      const version = versions.find((v) => v.id === d.version_id);
      if (version && d.version_status === version.status) continue;
      map.set(d.version_id, d.version_status);
    }
    return map;
  }, [allDraftNotes, versions, userEmail]);

  const effectiveStatusValue = useCallback(
    (version: Version) =>
      statusValues[version.id] ??
      pendingStatusByVersion.get(version.id) ??
      version.status ??
      '',
    [statusValues, pendingStatusByVersion]
  );

  const isStatusChecked = useCallback(
    (version: Version) => {
      const value = effectiveStatusValue(version);
      const hasChange = Boolean(value) && value !== (version.status ?? '');
      return hasChange && (statusSelected[version.id] ?? true);
    },
    [effectiveStatusValue, statusSelected]
  );

  const notesFingerprint = useMemo(
    () => notes.map(draftRowKey).sort().join('\0'),
    [notes]
  );

  useEffect(() => {
    if (!open) return;
    setSelected((prev) => {
      const next: Record<string, boolean> = {};
      for (const d of notes) {
        const k = draftRowKey(d);
        next[k] = prev[k] ?? true;
      }
      return sameSelection(prev, next) ? prev : next;
    });
  }, [open, notesFingerprint, notes]);

  const versionCards = useMemo(() => {
    const byVid = new Map<string, DraftNote[]>();
    for (const d of notes) {
      const arr = byVid.get(d.version_id) ?? [];
      arr.push(d);
      byVid.set(d.version_id, arr);
    }

    const ordered: { version: Version; drafts: DraftNote[] }[] = [];
    const seen = new Set<string>();

    for (const v of versions) {
      const drafts = byVid.get(v.id);
      if (drafts?.length) {
        ordered.push({ version: v, drafts });
        seen.add(v.id);
      } else if (
        pendingStatusByVersion.has(v.id) ||
        unpublishedClips(clipsByVersion.get(v.id) ?? []).length > 0
      ) {
        // Status-only change or unpublished recording: show a card with just
        // the status/transcript/recording rows
        ordered.push({ version: v, drafts: [] });
        seen.add(v.id);
      }
    }

    for (const [vid, drafts] of byVid) {
      if (!seen.has(vid)) {
        ordered.push({
          version: fallbackVersion(vid, t.version.singular),
          drafts,
        });
      }
    }

    // The scratch card leads, mirroring its position in the sidebar
    const scratchIndex = ordered.findIndex(
      (o) => o.version.id === SCRATCH_VERSION_ID
    );
    if (scratchIndex > 0) {
      ordered.unshift(...ordered.splice(scratchIndex, 1));
    }

    return ordered;
  }, [
    notes,
    versions,
    pendingStatusByVersion,
    clipsByVersion,
    t.version.singular,
  ]);

  useEffect(() => {
    if (!open) return;
    setTranscriptSelected((prev) => {
      const next: Record<string, boolean> = {};
      for (const { version } of versionCards) {
        next[version.id] = prev[version.id] ?? true;
      }
      return sameSelection(prev, next) ? prev : next;
    });
  }, [open, versionCards]);

  const selectedCount = useMemo(
    () => notes.filter((d) => selected[draftRowKey(d)]).length,
    [notes, selected]
  );

  const allNotesSelected = useMemo(
    () => notes.length > 0 && notes.every((d) => selected[draftRowKey(d)]),
    [notes, selected]
  );

  const allTranscriptsSelected = useMemo(
    () =>
      versionCards.every(
        ({ version }) => transcriptSelected[version.id] ?? true
      ),
    [versionCards, transcriptSelected]
  );

  const publishBlockedByQc = useMemo(
    () =>
      notes.some(
        (d) => selected[draftRowKey(d)] && qcHasBlockingErrors(draftRowKey(d))
      ),
    [notes, selected, qcHasBlockingErrors]
  );

  const countImages = (notes: DraftNote[]) =>
    notes.reduce((sum, n) => sum + (n.attachment_ids?.length ?? 0), 0);

  const isRecordingChecked = useCallback(
    (versionId: string) =>
      unpublishedClips(clipsByVersion.get(versionId) ?? []).length > 0 &&
      (recordingSelected[versionId] ?? true),
    [clipsByVersion, recordingSelected]
  );

  const selectedRecordingVersionIds = useMemo(
    () =>
      versionCards
        .filter(
          ({ version }) =>
            version.id !== SCRATCH_VERSION_ID && isRecordingChecked(version.id)
        )
        .map(({ version }) => version.id),
    [versionCards, isRecordingChecked]
  );

  const anyRecordingsToPublish = useMemo(
    () =>
      versionCards.some(
        ({ version }) =>
          unpublishedClips(clipsByVersion.get(version.id) ?? []).length > 0
      ),
    [versionCards, clipsByVersion]
  );

  const allRecordingsSelected =
    anyRecordingsToPublish &&
    versionCards.every(
      ({ version }) =>
        unpublishedClips(clipsByVersion.get(version.id) ?? []).length === 0 ||
        isRecordingChecked(version.id)
    );

  const selectedStatusCount = useMemo(
    () => versionCards.filter(({ version }) => isStatusChecked(version)).length,
    [versionCards, isStatusChecked]
  );

  const handleBatchSelect = useCallback(
    (mode: 'all' | 'none' | 'mine' | 'others') => {
      setSelected(() => {
        const next: Record<string, boolean> = {};
        for (const d of notes) {
          const k = draftRowKey(d);
          if (mode === 'all') next[k] = true;
          else if (mode === 'none') next[k] = false;
          else if (mode === 'mine') next[k] = d.user_email === userEmail;
          else next[k] = d.user_email !== userEmail;
        }
        return next;
      });
    },
    [notes, userEmail]
  );

  const handleToggle = useCallback((key: string, checked: boolean) => {
    setSelected((prev) => ({ ...prev, [key]: checked }));
  }, []);

  const handleTranscriptToggle = useCallback(
    (versionId: string, checked: boolean) => {
      setTranscriptSelected((prev) => ({ ...prev, [versionId]: checked }));
    },
    []
  );

  const handleStatusValueChange = useCallback(
    (versionId: string, value: string) => {
      setStatusValues((prev) => ({ ...prev, [versionId]: value }));
      setStatusSelected((prev) => ({ ...prev, [versionId]: true }));
    },
    []
  );

  const handleStatusToggle = useCallback(
    (versionId: string, checked: boolean) => {
      setStatusSelected((prev) => ({ ...prev, [versionId]: checked }));
    },
    []
  );

  const handleRecordingToggle = useCallback(
    (versionId: string, checked: boolean) => {
      setRecordingSelected((prev) => ({ ...prev, [versionId]: checked }));
    },
    []
  );

  const handleBatchRecordingSelect = useCallback(() => {
    const next: Record<string, boolean> = {};
    for (const { version } of versionCards) {
      next[version.id] = !allRecordingsSelected;
    }
    setRecordingSelected(next);
  }, [versionCards, allRecordingsSelected]);

  const handleBatchTranscriptSelect = useCallback(() => {
    const next: Record<string, boolean> = {};
    for (const { version } of versionCards) {
      next[version.id] = !allTranscriptsSelected;
    }
    setTranscriptSelected(next);
  }, [versionCards, allTranscriptsSelected]);

  const handlePublishSelected = async () => {
    const toPublish = notes.filter((d) => selected[draftRowKey(d)]);
    const statusUpdates = versionCards
      .filter(({ version }) => isStatusChecked(version))
      .map(({ version }) => ({
        versionId: version.id,
        status: effectiveStatusValue(version),
        // Server clears fulfilled draft status intents for this playlist
        // without touching note publish state
        playlistId,
      }));
    const recordingVersionIds = selectedRecordingVersionIds;
    if (
      toPublish.length === 0 &&
      statusUpdates.length === 0 &&
      recordingVersionIds.length === 0
    )
      return;

    await flushAllDrafts();

    const targets = toPublish.map((d) => ({
      user_email: d.user_email,
      version_id: d.version_id,
    }));

    const selectedTranscriptVersionIds = versionCards
      .filter(
        ({ version }) =>
          version.id !== SCRATCH_VERSION_ID &&
          (transcriptSelected[version.id] ?? true)
      )
      .map(({ version }) => version.id);

    // Status updates don't depend on anything else, so they start right away.
    const statusPromise = Promise.allSettled(
      statusUpdates.map((u) => apiHandler.updateVersionStatus(u))
    );
    // Transcripts go before notes so each note finds its version's transcript
    // row in ShotGrid and is created already linked (sg_linked_transcript).
    const transcriptResults = await Promise.allSettled(
      selectedTranscriptVersionIds.map((versionId) =>
        publishTranscriptAsync({
          playlistId,
          request: { version_id: versionId },
        })
      )
    );
    // Recordings go after transcripts so the clips attach to the row the
    // transcript was just published to. One version at a time: each request
    // uploads video, and a studio's tracking site should not get them all at
    // once.
    const recordingsPromise = (async () => {
      const results: PromiseSettledResult<
        Awaited<ReturnType<typeof publishRecordingAsync>>
      >[] = [];
      if (recordingVersionIds.length === 0) return results;
      setRecordingsPending(true);
      try {
        for (const versionId of recordingVersionIds) {
          results.push(
            ...(await Promise.allSettled([
              publishRecordingAsync({
                playlistId,
                request: { version_id: versionId },
              }),
            ]))
          );
        }
      } finally {
        setRecordingsPending(false);
      }
      return results;
    })();
    const [notesResult, statusResults, recordingResults] = await Promise.all([
      toPublish.length > 0
        ? publishNotes({
            playlistId,
            request: {
              user_email: userEmail,
              targets,
              // Status changes are published explicitly above, gated by the
              // per-version checkboxes — suppress the implicit note-side path.
              status_version_ids: [],
            },
          })
        : Promise.resolve(null),
      statusPromise,
      recordingsPromise,
    ]);

    const recordingClipCount = recordingResults.reduce(
      (sum, r) =>
        sum + (r.status === 'fulfilled' ? r.value.published_count : 0),
      0
    );
    const recordingErrors = recordingResults.flatMap((r) =>
      r.status === 'rejected' ? [describePublishError(r.reason)] : []
    );

    const transcriptPublishedCount = transcriptResults.filter(
      (r) =>
        r.status === 'fulfilled' &&
        (r.value.outcome === 'created' || r.value.outcome === 'updated')
    ).length;
    const transcriptSkippedCount = transcriptResults.filter(
      (r) => r.status === 'fulfilled' && r.value.outcome === 'skipped'
    ).length;
    const statusCount = statusResults.filter(
      (r) => r.status === 'fulfilled'
    ).length;

    if (statusCount > 0) {
      // Refresh version and draft data so the new statuses show up in the app
      void queryClient.invalidateQueries({ queryKey: ['versions'] });
      void queryClient.invalidateQueries({
        queryKey: ['draftNotes', playlistId],
      });
      void queryClient.invalidateQueries({ queryKey: ['draftNote'] });
    }

    setSuccessSummary({
      publishedCount: notesResult?.published_count ?? 0,
      republishedCount: notesResult?.republished_count ?? 0,
      failedCount: notesResult?.failed_count ?? 0,
      imageCount: countImages(toPublish),
      statusCount,
      statusFailedCount: statusUpdates.length - statusCount,
      transcriptPublishedCount,
      transcriptSkippedCount,
      recordingClipCount,
      recordingErrors,
    });
  };

  const handleClose = () => {
    onClose();
  };

  return (
    <RegisterFlushContext.Provider value={registerFlush}>
      {successSummary ? (
        <Flex direction="column" gap="4" p="4">
          {showTitle && (
            <Dialog.Title style={{ margin: 0 }}>
              {t.publish.verb} {t.note.plural}
            </Dialog.Title>
          )}
          <Callout.Root color="green">
            <Callout.Icon>
              <Info size={16} />
            </Callout.Icon>
            <Callout.Text>{t.publish.progressive} Complete!</Callout.Text>
          </Callout.Root>

          <SummaryBox>
            <Text weight="bold" size="2">
              Results:
            </Text>
            <ResultList>
              {successSummary.publishedCount > 0 && (
                <li>
                  {t.note.plural} {t.publish.past}:{' '}
                  {successSummary.publishedCount}
                </li>
              )}
              {successSummary.republishedCount > 0 && (
                <li>
                  {t.note.plural} Re{t.publish.lowerPast}:{' '}
                  {successSummary.republishedCount}
                </li>
              )}
              {successSummary.imageCount > 0 && (
                <li>Images Attached: {successSummary.imageCount}</li>
              )}
              {successSummary.statusCount > 0 && (
                <li>
                  {t.status.plural} Updated: {successSummary.statusCount}
                </li>
              )}
              {successSummary.statusFailedCount > 0 && (
                <li>
                  {t.status.plural} Failed: {successSummary.statusFailedCount}
                </li>
              )}
              {successSummary.transcriptPublishedCount > 0 && (
                <li>
                  Transcripts {t.publish.past}:{' '}
                  {successSummary.transcriptPublishedCount}
                </li>
              )}
              {successSummary.transcriptSkippedCount > 0 && (
                <li>
                  Transcripts Up to Date:{' '}
                  {successSummary.transcriptSkippedCount}
                </li>
              )}
              {successSummary.recordingClipCount > 0 && (
                <li>
                  Recording Clips {t.publish.past}:{' '}
                  {successSummary.recordingClipCount}
                </li>
              )}
              {successSummary.recordingErrors.map((message, i) => (
                <li key={`recording-error-${i}`}>
                  Recording Failed: {message}
                </li>
              ))}
              {successSummary.failedCount > 0 && (
                <li>
                  {t.note.plural} Failed: {successSummary.failedCount}
                </li>
              )}
            </ResultList>
          </SummaryBox>

          <Flex justify="end" mt="4">
            <Dialog.Close>
              <Button onClick={handleClose}>Close</Button>
            </Dialog.Close>
          </Flex>
        </Flex>
      ) : (
        <>
          <Flex
            align="center"
            justify={showTitle ? 'between' : 'end'}
            gap="3"
            p="4"
            style={{
              borderBottom: '1px solid var(--gray-a6)',
              flexShrink: 0,
            }}
          >
            {showTitle && (
              <Dialog.Title style={{ margin: 0 }}>
                {t.publish.verb} {t.note.plural}
              </Dialog.Title>
            )}
            <DropdownMenu.Root>
              <DropdownMenu.Trigger>
                <IconButton
                  variant="ghost"
                  color="gray"
                  aria-label={`Batch ${t.note.lower} selection`}
                  disabled={notes.length === 0}
                >
                  <MoreVertical size={18} />
                </IconButton>
              </DropdownMenu.Trigger>
              <DropdownMenu.Content align="end">
                <DropdownMenu.Item
                  onSelect={() =>
                    handleBatchSelect(allNotesSelected ? 'none' : 'all')
                  }
                >
                  {allNotesSelected
                    ? `Deselect all ${t.note.lowerPlural}`
                    : `Select all ${t.note.lowerPlural}`}
                </DropdownMenu.Item>
                <DropdownMenu.Item onSelect={() => handleBatchSelect('mine')}>
                  Select only my {t.note.lowerPlural}
                </DropdownMenu.Item>
                <DropdownMenu.Item onSelect={() => handleBatchSelect('others')}>
                  Select only {t.note.lowerPlural} from others
                </DropdownMenu.Item>
                <DropdownMenu.Separator />
                <DropdownMenu.Item onSelect={handleBatchTranscriptSelect}>
                  {allTranscriptsSelected
                    ? 'Deselect all transcripts'
                    : 'Select all transcripts'}
                </DropdownMenu.Item>
                {anyRecordingsToPublish && (
                  <DropdownMenu.Item onSelect={handleBatchRecordingSelect}>
                    {allRecordingsSelected
                      ? 'Deselect all recordings'
                      : 'Select all recordings'}
                  </DropdownMenu.Item>
                )}
              </DropdownMenu.Content>
            </DropdownMenu.Root>
          </Flex>

          <ScrollBody>
            {versionCards.length === 0 ? (
              <Text size="2" color="gray">
                No {t.note.lowerPlural} to {t.publish.lower}.
              </Text>
            ) : (
              versionCards.map(({ version, drafts }) => (
                <VersionPublishCard
                  key={version.id}
                  playlistId={playlistId}
                  version={version}
                  drafts={drafts}
                  currentUserEmail={userEmail}
                  selected={selected}
                  onToggle={handleToggle}
                  transcriptChecked={transcriptSelected[version.id] ?? true}
                  onTranscriptToggle={(checked) =>
                    handleTranscriptToggle(version.id, checked)
                  }
                  recordingClips={clipsByVersion.get(version.id) ?? NO_CLIPS}
                  recordingChecked={isRecordingChecked(version.id)}
                  onRecordingToggle={(checked) =>
                    handleRecordingToggle(version.id, checked)
                  }
                  statusValue={effectiveStatusValue(version)}
                  statusChecked={isStatusChecked(version)}
                  onStatusValueChange={(value) =>
                    handleStatusValueChange(version.id, value)
                  }
                  onStatusToggle={(checked) =>
                    handleStatusToggle(version.id, checked)
                  }
                  qcLoading={qcLoading}
                  qcRefreshingDraftKey={qcRefreshingDraftKey}
                  qcResults={qcResults}
                  qcIgnored={qcIgnored}
                  onQcToggleIgnore={qcToggleIgnore}
                  onQcRefreshDraft={qcRefreshDraft}
                />
              ))
            )}
          </ScrollBody>

          {isError && (
            <Flex px="4" pb="2">
              <Callout.Root color="red" style={{ width: '100%' }}>
                <Callout.Icon>
                  <Info size={16} />
                </Callout.Icon>
                <Callout.Text>
                  {error?.message ||
                    `Failed to ${t.publish.lower} ${t.note.lowerPlural}`}
                </Callout.Text>
              </Callout.Root>
            </Flex>
          )}

          <FooterBar>
            <Flex justify="end" gap="3">
              <Dialog.Close>
                <Button variant="soft" color="gray" disabled={isPending}>
                  Close
                </Button>
              </Dialog.Close>
              <Button
                disabled={
                  isPending ||
                  (selectedCount === 0 &&
                    selectedStatusCount === 0 &&
                    selectedRecordingVersionIds.length === 0) ||
                  publishBlockedByQc
                }
                onClick={() => void handlePublishSelected()}
              >
                {isPending && <SpinnerIcon size={14} />}
                {isPending
                  ? `${t.publish.progressive}...`
                  : `${t.publish.verb} selected${
                      selectedCount +
                        selectedStatusCount +
                        selectedRecordingVersionIds.length >
                      0
                        ? ` (${
                            selectedCount +
                            selectedStatusCount +
                            selectedRecordingVersionIds.length
                          })`
                        : ''
                    }`}
              </Button>
            </Flex>
          </FooterBar>
        </>
      )}
    </RegisterFlushContext.Provider>
  );
};

export const PublishNotesDialog: React.FC<PublishNotesDialogProps> = ({
  open,
  onClose,
  playlistId,
  userEmail,
  notes,
  versions = [],
}) => {
  const t = useNomenclature();
  const [isPending, setIsPending] = useState(false);

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(isOpen) => !isOpen && !isPending && onClose()}
    >
      <Dialog.Content
        maxWidth="900px"
        // Escape in a transcript edit field discards that change; it should
        // not also close the dialog.
        onEscapeKeyDown={(e) => {
          const el = e.target as HTMLElement | null;
          if (el?.closest?.('[data-transcript-edit-field]')) e.preventDefault();
        }}
        style={{
          maxHeight: '90vh',
          display: 'flex',
          flexDirection: 'column',
          padding: 0,
        }}
      >
        <Dialog.Description style={{ display: 'none' }}>
          Review and {t.publish.lower} draft {t.note.lowerPlural} to{' '}
          {t.productionTracking.lower}.
        </Dialog.Description>
        <PublishNotesTabContent
          open={open}
          onClose={onClose}
          playlistId={playlistId}
          userEmail={userEmail}
          notes={notes}
          versions={versions}
          onPendingChange={setIsPending}
          showTitle
        />
      </Dialog.Content>
    </Dialog.Root>
  );
};
