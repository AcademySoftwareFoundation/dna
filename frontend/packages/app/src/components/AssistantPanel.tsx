import { useCallback } from 'react';
import styled from 'styled-components';
import * as Tabs from '@radix-ui/react-tabs';
import { AssistantNote } from './AssistantNote';
import { OtherNotesPanel } from './OtherNotesPanel';
import { TranscriptPanel } from './TranscriptPanel';
import { RecordingsPanel } from './RecordingsPanel';
import { PromptDebugPanel } from './PromptDebugPanel';
import { useAISuggestion } from '../hooks';
import { useRecordingActive, useRecordingConfig } from '../hooks/useRecordings';
import { useHotkeyAction } from '../hotkeys';
import { useFeatureFlags } from '../contexts';
import { useNomenclature } from '../nomenclature';

const isDevMode = import.meta.env.VITE_DEV_MODE === 'true';
// To re-enable the Other Pending Notes tab, set this to true
const SHOW_OTHER_NOTES_TAB = false;

interface AssistantPanelProps {
  activeTab?: string;
  playlistId?: string | null;
  versionId?: string | null;
  userEmail?: string | null;
  onInsertNote?: (content: string) => void;
}

const PanelWrapper = styled.div`
  display: flex;
  flex-direction: column;
`;

const StyledTabsRoot = styled(Tabs.Root)`
  display: flex;
  flex-direction: column;
`;

const StyledTabsList = styled(Tabs.List)`
  display: flex;
  align-items: center;
  gap: 0;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};
`;

const StyledTabsTrigger = styled(Tabs.Trigger)`
  padding: 12px 16px;
  font-size: 14px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.muted};
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    color: ${({ theme }) => theme.colors.text.secondary};
  }

  &[data-state='active'] {
    color: ${({ theme }) => theme.colors.text.primary};
    border-bottom-color: ${({ theme }) => theme.colors.text.primary};
  }
`;

const StyledTabsContent = styled(Tabs.Content)`
  padding: 16px 0;
`;

export function AssistantPanel({
  playlistId,
  versionId,
  userEmail,
  onInsertNote,
}: AssistantPanelProps) {
  const t = useNomenclature();
  const { transcriptionEnabled, aiEnabled } = useFeatureFlags();
  const recordingEnabled = useRecordingActive();
  // Null when the deployment has recording off.
  const { data: recordingConfig } = useRecordingConfig();
  const showRecordings = recordingEnabled && recordingConfig != null;

  const {
    suggestion,
    prompt,
    context,
    isLoading,
    error,
    regenerate,
    historyCount,
    activeOrdinal,
    canGoPrevious,
    canGoNext,
    goPreviousVersion,
    goNextVersion,
  } = useAISuggestion({
    playlistId: playlistId ?? null,
    versionId: versionId ?? null,
    userEmail: userEmail ?? null,
    enabled: aiEnabled,
  });

  const handleAiInsert = useCallback(() => {
    if (suggestion) {
      onInsertNote?.(suggestion);
    }
  }, [suggestion, onInsertNote]);

  const handleAiRegenerate = useCallback(() => {
    regenerate();
  }, [regenerate]);

  useHotkeyAction('aiInsert', handleAiInsert, { enabled: !!suggestion });
  useHotkeyAction('aiRegenerate', handleAiRegenerate, {
    enabled: !isLoading,
  });

  if (!transcriptionEnabled && !aiEnabled && !showRecordings) {
    return null;
  }

  const defaultTab = aiEnabled
    ? 'assistant'
    : transcriptionEnabled
      ? 'transcript'
      : 'recordings';

  return (
    <PanelWrapper>
      <StyledTabsRoot defaultValue={defaultTab}>
        <StyledTabsList>
          {aiEnabled && (
            <StyledTabsTrigger value="assistant">
              AI Assistant
            </StyledTabsTrigger>
          )}
          {transcriptionEnabled && (
            <StyledTabsTrigger value="transcript">Transcript</StyledTabsTrigger>
          )}
          {showRecordings && (
            <StyledTabsTrigger value="recordings">Recordings</StyledTabsTrigger>
          )}
          {SHOW_OTHER_NOTES_TAB && (
            <StyledTabsTrigger value="other">
              Other Pending {t.note.plural}
            </StyledTabsTrigger>
          )}
          {isDevMode && (
            <StyledTabsTrigger value="debug">Prompt Debug</StyledTabsTrigger>
          )}
        </StyledTabsList>

        {aiEnabled && (
          <StyledTabsContent value="assistant">
            <AssistantNote
              suggestion={suggestion}
              isLoading={isLoading}
              error={error}
              onRegenerate={regenerate}
              onInsertNote={onInsertNote}
              historyCount={historyCount}
              activeOrdinal={activeOrdinal}
              canGoPrevious={canGoPrevious}
              canGoNext={canGoNext}
              onPreviousVersion={goPreviousVersion}
              onNextVersion={goNextVersion}
            />
          </StyledTabsContent>
        )}

        {transcriptionEnabled && (
          <StyledTabsContent value="transcript">
            <TranscriptPanel
              playlistId={playlistId ?? null}
              versionId={versionId ?? null}
            />
          </StyledTabsContent>
        )}

        {showRecordings && (
          <StyledTabsContent value="recordings">
            <RecordingsPanel
              playlistId={playlistId ?? null}
              versionId={versionId ?? null}
            />
          </StyledTabsContent>
        )}

        {SHOW_OTHER_NOTES_TAB && (
          <StyledTabsContent value="other">
            <OtherNotesPanel
              playlistId={playlistId}
              versionId={versionId}
              userEmail={userEmail}
              onInsertNote={onInsertNote}
            />
          </StyledTabsContent>
        )}

        {isDevMode && (
          <StyledTabsContent value="debug">
            <PromptDebugPanel prompt={prompt} context={context} />
          </StyledTabsContent>
        )}
      </StyledTabsRoot>
    </PanelWrapper>
  );
}
