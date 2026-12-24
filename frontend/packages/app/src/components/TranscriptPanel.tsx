import { useEffect, useMemo, useRef, useState } from 'react';
import styled, { css } from 'styled-components';
import { Loader2, MessageSquare, AlertCircle } from 'lucide-react';
import {
  EditableSegment,
  EditedMark,
  SaveError,
  TranscriptEditToggle,
} from './TranscriptSegmentEditor';
import { speakerNames } from '../transcription/speakerNames';
import { useSegments } from '../hooks';
import { useConnectionStatus } from '../hooks/useDNAEvents';
import { useNomenclature } from '../nomenclature';

interface TranscriptPanelProps {
  playlistId: string | null;
  versionId: string | null;
}

const PanelContainer = styled.div`
  display: flex;
  flex-direction: column;
  height: 300px;
  overflow: hidden;
`;

const SegmentList = styled.div`
  flex: 1;
  overflow-y: auto;
  padding: 8px 0;
`;

// Speaker-runs are visually grouped: top padding on the first segment of a run
// (showSpeakerHeader=true) is a bit larger; continuation segments have almost
// no vertical padding so they read as one block.
const SegmentItem = styled.div<{ $showSpeakerHeader: boolean }>`
  padding: ${({ $showSpeakerHeader }) =>
    $showSpeakerHeader ? '10px 16px 2px' : '0 16px 2px'};
`;

const SegmentHeader = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 2px;
`;

const SpeakerName = styled.span`
  font-size: 12px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const Timestamp = styled.span`
  font-size: 11px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const pendingStyle = css`
  color: ${({ theme }) => theme.colors.text.muted};
  font-style: italic;
  opacity: 0.75;
`;

const SegmentText = styled.p<{ $pending: boolean }>`
  margin: 0;
  font-size: 14px;
  line-height: 1.5;
  color: ${({ theme }) => theme.colors.text.secondary};
  ${({ $pending }) => $pending && pendingStyle}
`;

const StateContainer = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  padding: 24px;
  text-align: center;
  gap: 12px;
`;

const StateText = styled.p`
  margin: 0;
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const StatusBar = styled.div<{ $isConnected: boolean }>`
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 16px;
  font-size: 11px;
  color: ${({ theme }) => theme.colors.text.muted};
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};
  background: ${({ theme }) => theme.colors.bg.surface};
`;

const StatusDot = styled.div<{ $isConnected: boolean }>`
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: ${({ $isConnected, theme }) =>
    $isConnected ? theme.colors.status.success : theme.colors.status.warning};
`;

function formatTime(isoString: string): string {
  try {
    const date = new Date(isoString);
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  } catch {
    return '';
  }
}

export function TranscriptPanel({
  playlistId,
  versionId,
}: TranscriptPanelProps) {
  const t = useNomenclature();
  const scrollRef = useRef<HTMLDivElement>(null);
  const { isConnected } = useConnectionStatus();
  const {
    segments,
    isLoading,
    isError,
    error,
    editSegment,
    revertSegment,
    renameSpeaker,
  } = useSegments({
    playlistId,
    versionId,
  });
  const speakerOptions = useMemo(() => speakerNames(segments), [segments]);
  const [isEditing, setIsEditing] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Follow the live transcript, but hold still while the user is editing.
  useEffect(() => {
    if (isEditing) return;
    if (scrollRef.current && segments.length > 0) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [segments.length, isEditing]);

  useEffect(() => {
    setIsEditing(false);
    setSaveError(null);
  }, [playlistId, versionId]);

  const save = (action: Promise<void>) => {
    setSaveError(null);
    action.catch(() => setSaveError('Could not save the change'));
  };

  if (!playlistId || !versionId) {
    return (
      <StateContainer>
        <MessageSquare size={32} opacity={0.3} />
        <StateText>Select a {t.version.lower} to view transcript</StateText>
      </StateContainer>
    );
  }

  if (isLoading) {
    return (
      <StateContainer>
        <Loader2 size={24} className="animate-spin" />
        <StateText>Loading transcript...</StateText>
      </StateContainer>
    );
  }

  if (isError) {
    return (
      <StateContainer>
        <AlertCircle size={24} />
        <StateText>{error?.message || 'Failed to load transcript'}</StateText>
      </StateContainer>
    );
  }

  if (segments.length === 0) {
    return (
      <PanelContainer>
        <StatusBar $isConnected={isConnected}>
          <StatusDot $isConnected={isConnected} />
          {isConnected ? 'Connected - waiting for transcript' : 'Connecting...'}
        </StatusBar>
        <StateContainer>
          <MessageSquare size={32} opacity={0.3} />
          <StateText>No transcript segments yet</StateText>
        </StateContainer>
      </PanelContainer>
    );
  }

  return (
    <PanelContainer>
      <StatusBar $isConnected={isConnected}>
        <StatusDot $isConnected={isConnected} />
        {isConnected ? 'Live' : 'Reconnecting...'} • {segments.length} segments
        <TranscriptEditToggle
          active={isEditing}
          onToggle={() => {
            setIsEditing((v) => !v);
            setSaveError(null);
          }}
        />
        {saveError && <SaveError role="alert">{saveError}</SaveError>}
      </StatusBar>
      <SegmentList ref={scrollRef}>
        {segments.map((segment, idx) => {
          // Deduplicate speaker labels: only show the speaker header on the
          // first segment of a contiguous same-speaker run. Matches Vexa
          // dashboard's `showSpeakerHeader` behaviour.
          const prev = idx > 0 ? segments[idx - 1] : null;
          const showSpeakerHeader = !prev || prev.speaker !== segment.speaker;
          const isPending = segment.completed === false;
          // Pending text is not stored yet, so only confirmed segments can
          // be edited. Each one shows its own speaker field in edit mode.
          if (isEditing && !isPending) {
            return (
              <EditableSegment
                key={segment.segment_id}
                segment={segment}
                speakerOptions={speakerOptions}
                timestamp={formatTime(segment.absolute_start_time)}
                onEdit={(changes) =>
                  save(editSegment(segment.segment_id, changes))
                }
                onRevert={() => save(revertSegment(segment.segment_id))}
                onRenameAll={(original, name) =>
                  save(renameSpeaker(original, name))
                }
              />
            );
          }
          return (
            <SegmentItem
              key={segment.segment_id}
              $showSpeakerHeader={showSpeakerHeader}
            >
              {showSpeakerHeader && (
                <SegmentHeader>
                  <SpeakerName>{segment.speaker || 'Unknown'}</SpeakerName>
                  <Timestamp>
                    {formatTime(segment.absolute_start_time)}
                  </Timestamp>
                </SegmentHeader>
              )}
              <SegmentText $pending={isPending}>
                {segment.text}
                <EditedMark segment={segment} />
              </SegmentText>
            </SegmentItem>
          );
        })}
      </SegmentList>
    </PanelContainer>
  );
}
