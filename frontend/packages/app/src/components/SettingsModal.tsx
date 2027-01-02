import { useState, useEffect, useCallback, type ReactNode } from 'react';
import styled from 'styled-components';
import {
  Dialog,
  AlertDialog,
  Button,
  Checkbox,
  Select,
  TextArea,
  Flex,
  Switch,
  Tooltip,
} from '@radix-ui/themes';
import * as Tabs from '@radix-ui/react-tabs';
import * as RadioGroup from '@radix-ui/react-radio-group';
import { Loader2, Info, Check } from 'lucide-react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useRecordHotkeys } from 'react-hotkeys-hook';
import type {
  AvailableModelsResponse,
  MeetingMode,
  ProjectGlossary,
  TranscriptionLanguagesResponse,
  UserSettings,
  UserSettingsUpdate,
} from '@dna/core';
import {
  AUTO_DETECT_LANGUAGE,
  DEFAULT_TRANSCRIPTION_LANGUAGE,
  MEETING_MODE_LABELS,
  resolveMeetingMode,
} from '@dna/core';
import type { HotkeyAction } from '../hotkeys/hotkeysConfig';
import { apiHandler } from '../api';
import { NoteQCTab } from './NoteQCTab';
import { useRecordingConfig, useTranscriptionCapabilities } from '../hooks';
import { RecordingSettingsTab } from './RecordingSettingsTab';
import { useHotkeyConfig } from '../hotkeys';
import { useThemeMode, useFeatureFlags } from '../contexts';
import { ACCENTS, ACCENT_NAMES } from '../styles';
import { useNomenclature } from '../nomenclature';

// Radix Select can't represent '' as an item value, so auto-detect gets a
// sentinel in the UI and is mapped back to '' for storage.
const AUTO_DETECT_OPTION = '__auto__';

/** The global glossary is a shared repo file — contributors edit it via PR. */
const GLOBAL_GLOSSARY_GITHUB_URL =
  'https://github.com/AcademySoftwareFoundation/dna/blob/main/backend/src/dna/config/glossary_global.yaml';

interface SettingsModalProps {
  userEmail: string;
  /** Current ShotGrid project id — scopes the editable project glossary. */
  projectId: string | null;
  trigger?: ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}

const ModalContent = styled.div`
  display: flex;
  flex-direction: column;
  gap: 24px;
`;

const Section = styled.div`
  display: flex;
  flex-direction: column;
  gap: 12px;
`;

const SectionTitle = styled.h3`
  font-size: 14px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
  margin: 0;
`;

const SectionDescription = styled.p`
  font-size: 13px;
  color: ${({ theme }) => theme.colors.text.muted};
  margin: 0 0 8px 0;
`;

const TextAreaWrapper = styled.div`
  position: relative;
`;

const StyledTextArea = styled(TextArea)`
  min-height: 120px;
  resize: vertical;
  font-family: ${({ theme }) => theme.fonts.sans};
`;

const GlossaryTextArea = styled(TextArea)`
  min-height: 320px;
  resize: vertical;
  font-family: ${({ theme }) => theme.fonts.mono};
`;

const GlossaryRow = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 8px 0;
`;

const GlossaryRowText = styled.div`
  display: flex;
  flex-direction: column;
  gap: 2px;
`;

const CheckboxRow = styled.label`
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 0;
  cursor: pointer;
`;

const CheckboxContent = styled.div`
  display: flex;
  flex-direction: column;
  gap: 2px;
`;

const CheckboxLabel = styled.span`
  font-size: 14px;
  font-weight: 500;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const CheckboxDescription = styled.span`
  font-size: 12px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const TooltipIcon = styled.span`
  display: inline-flex;
  align-items: center;
  color: ${({ theme }) => theme.colors.text.muted};
  cursor: help;
  margin-left: 4px;
`;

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

const Footer = styled.div`
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  padding-top: 16px;
  margin-top: 8px;
  border-top: 1px solid ${({ theme }) => theme.colors.border.subtle};
  flex-shrink: 0;
`;

const TabsContentWrapper = styled.div`
  overflow-y: auto;
  overflow-x: hidden;
  min-height: 0;
  flex: 1;
  padding-right: 4px;
`;

const StyledTabsList = styled(Tabs.List)`
  display: flex;
  align-items: center;
  gap: 0;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};
  margin-bottom: 16px;
`;

const StyledTabsTrigger = styled(Tabs.Trigger)`
  padding: 10px 16px;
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

const RadioGroupRoot = styled(RadioGroup.Root)`
  display: flex;
  flex-direction: column;
  gap: 8px;
`;

const RadioItem = styled.label`
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
`;

const RadioIndicator = styled(RadioGroup.Item)`
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: 2px solid ${({ theme }) => theme.colors.border.default};
  background: transparent;
  flex-shrink: 0;
  cursor: pointer;
  transition: border-color ${({ theme }) => theme.transitions.fast};

  &[data-state='checked'] {
    border-color: ${({ theme }) => theme.colors.accent.main};
  }

  &:focus-visible {
    outline: 2px solid ${({ theme }) => theme.colors.accent.main};
    outline-offset: 2px;
  }
`;

const RadioDot = styled(RadioGroup.Indicator)`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 100%;

  &::after {
    content: '';
    display: block;
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: ${({ theme }) => theme.colors.accent.main};
  }
`;

const SwatchRow = styled.div`
  display: flex;
  align-items: center;
  gap: 8px;
`;

const Swatch = styled.button<{ $color: string; $selected: boolean }>`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 30px;
  padding: 0;
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 2px solid ${({ $color }) => $color};
  border-radius: ${({ theme }) => theme.radii.md};
  color: ${({ $color }) => $color};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  box-shadow: ${({ $color, $selected }) =>
    $selected ? `0 0 0 3px ${$color}33` : 'none'};

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
  }

  &:focus-visible {
    outline: 2px solid ${({ $color }) => $color};
    outline-offset: 2px;
  }
`;

const AppearanceRow = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 0;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};

  &:last-child {
    border-bottom: none;
  }
`;

const KeybindingRow = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 0;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};

  &:last-child {
    border-bottom: none;
  }
`;

const KeybindingLabel = styled.div`
  display: flex;
  flex-direction: column;
  gap: 2px;
`;

const KeybindingName = styled.span`
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.primary};
  font-weight: 500;
`;

const KeybindingDesc = styled.span`
  font-size: 12px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const KeybindingInput = styled.button<{ $recording: boolean }>`
  min-width: 140px;
  padding: 6px 12px;
  font-size: 13px;
  font-family: ${({ theme }) => theme.fonts.mono};
  color: ${({ theme, $recording }) =>
    $recording ? theme.colors.accent.main : theme.colors.text.primary};
  background: ${({ theme, $recording }) =>
    $recording ? theme.colors.accent.main + '15' : theme.colors.bg.surface};
  border: 1px solid
    ${({ theme, $recording }) =>
      $recording ? theme.colors.accent.main : theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.md};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  text-align: center;

  &:hover {
    background: ${({ theme, $recording }) =>
      $recording
        ? theme.colors.accent.main + '25'
        : theme.colors.bg.surfaceHover};
    border-color: ${({ theme, $recording }) =>
      $recording ? theme.colors.accent.main : theme.colors.border.strong};
  }

  &:focus {
    outline: none;
    border-color: ${({ theme }) => theme.colors.accent.main};
  }
`;

const FeatureEnableRow = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0 16px;
  margin-bottom: 4px;
  border-bottom: 1px solid ${({ theme }) => theme.colors.border.subtle};
`;

const FeatureEnableLabel = styled.div`
  display: flex;
  flex-direction: column;
  gap: 2px;
`;

const FeatureEnableName = styled.span`
  font-size: 14px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const FeatureEnableDesc = styled.span`
  font-size: 12px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

// A wrapper so a disabled Switch is visibly grayed out AND still surfaces its
// tooltip on hover — Radix disables pointer events on a disabled Switch, so the
// Tooltip trigger has to live on the wrapping span instead of the Switch.
const LockWrapper = styled.span<{ $locked: boolean }>`
  display: inline-flex;
  align-items: center;
  opacity: ${({ $locked }) => ($locked ? 0.5 : 1)};
  cursor: ${({ $locked }) => ($locked ? 'not-allowed' : 'default')};
`;

function LockableSwitch({
  checked,
  onCheckedChange,
  locked,
  tooltip,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  locked: boolean;
  tooltip?: string;
}) {
  const control = (
    <Switch
      checked={checked}
      onCheckedChange={onCheckedChange}
      disabled={locked}
    />
  );

  if (!locked) return control;

  return (
    <Tooltip content={tooltip ?? ''} hidden={!tooltip}>
      <LockWrapper $locked={locked}>{control}</LockWrapper>
    </Tooltip>
  );
}

// --- General Tab ---

interface GeneralTabProps {
  isLoading: boolean;
  syncProdtrackTabOnVersionChange: boolean;
  prodtrackPageType: 'version' | 'entity';
  isPending: boolean;
  onSyncProdtrackTabOnVersionChange: (checked: boolean) => void;
  onProdtrackPageTypeChange: (value: 'version' | 'entity') => void;
  onSettingsReset: () => void;
  /** Saved meeting type; '' follows the deployment default. */
  meetingMode: MeetingMode | '';
  onMeetingModeChange: (value: MeetingMode | '') => void;
}

function GeneralTab({
  meetingMode,
  onMeetingModeChange,
  isLoading,
  syncProdtrackTabOnVersionChange,
  prodtrackPageType,
  isPending,
  onSyncProdtrackTabOnVersionChange,
  onProdtrackPageTypeChange,
  onSettingsReset,
}: GeneralTabProps) {
  const t = useNomenclature();
  const { mode, setMode, accent, setAccent } = useThemeMode();
  const {
    inReviewEnabled,
    setInReviewEnabled,
    inReviewLocked,
    inReviewLockReason,
  } = useFeatureFlags();
  const {
    sessionsEnabled,
    setSessionsEnabled,
    sessionsLocked,
    sessionsLockReason,
  } = useFeatureFlags();
  // The choice only appears on deployments that offer In-Room; everywhere
  // else there is nothing to choose. Until the user picks one, the
  // deployment default is shown selected.
  const { data: capabilities } = useTranscriptionCapabilities();
  const resolvedMode = resolveMeetingMode(meetingMode, capabilities);

  if (isLoading) {
    return (
      <Flex align="center" justify="center" py="6">
        <SpinnerIcon size={24} />
      </Flex>
    );
  }

  return (
    <ModalContent>
      <Section>
        <SectionTitle>Appearance</SectionTitle>
        <AppearanceRow>
          <KeybindingLabel>
            <KeybindingName>Light Mode</KeybindingName>
            <KeybindingDesc>Switch between dark and light theme</KeybindingDesc>
          </KeybindingLabel>
          <Switch
            checked={mode === 'light'}
            onCheckedChange={(checked) => setMode(checked ? 'light' : 'dark')}
          />
        </AppearanceRow>
        <AppearanceRow>
          <KeybindingLabel>
            <KeybindingName>Accent Color</KeybindingName>
            <KeybindingDesc>
              Recolors highlights and the background glow
            </KeybindingDesc>
          </KeybindingLabel>
          <SwatchRow>
            {ACCENT_NAMES.map((name) => (
              <Swatch
                key={name}
                type="button"
                $color={ACCENTS[name].colors.main}
                $selected={accent === name}
                aria-pressed={accent === name}
                aria-label={`${ACCENTS[name].label} accent`}
                title={ACCENTS[name].label}
                onClick={() => setAccent(name)}
              >
                {accent === name && <Check size={16} strokeWidth={3} />}
              </Swatch>
            ))}
          </SwatchRow>
        </AppearanceRow>
      </Section>

      {resolvedMode.inRoomAvailable && (
        <Section>
          <SectionTitle>Meeting Type</SectionTitle>
          <AppearanceRow style={{ gap: 24 }}>
            <KeybindingLabel>
              <KeybindingName>Meeting Type</KeybindingName>
              <KeybindingDesc>
                Video Conference sends a bot to your call to transcribe it.
                In-Room is for everyone in the same room: it transcribes a
                microphone, and is the meeting type that can be recorded.
              </KeybindingDesc>
            </KeybindingLabel>
            <Select.Root
              value={resolvedMode.mode}
              onValueChange={(v) => onMeetingModeChange(v as MeetingMode)}
              disabled={isPending}
            >
              {/* Fixed width so the description doesn't reflow as the
                  selected label changes length. */}
              <Select.Trigger
                aria-label="Meeting Type"
                style={{ width: 170, flexShrink: 0 }}
              />
              <Select.Content>
                <Select.Item value="video_conference">
                  {MEETING_MODE_LABELS.video_conference}
                </Select.Item>
                <Select.Item value="in_room">
                  {MEETING_MODE_LABELS.in_room}
                </Select.Item>
              </Select.Content>
            </Select.Root>
          </AppearanceRow>
        </Section>
      )}

      <Section>
        <SectionTitle>In Review</SectionTitle>
        <AppearanceRow>
          <KeybindingLabel>
            <KeybindingName>Enable In Review</KeybindingName>
            <KeybindingDesc>
              Show In Review / Set In Review controls and the {t.version.lower}{' '}
              indicator
            </KeybindingDesc>
          </KeybindingLabel>
          <LockableSwitch
            checked={inReviewEnabled}
            onCheckedChange={setInReviewEnabled}
            locked={inReviewLocked}
            tooltip={
              inReviewLockReason === 'transcription'
                ? 'Required by Transcription — disable Transcription to change this'
                : inReviewLocked
                  ? `${inReviewEnabled ? 'Enabled' : 'Disabled'} by pipeline configuration`
                  : undefined
            }
          />
        </AppearanceRow>
      </Section>

      <Section>
        <SectionTitle>{t.session.plural}</SectionTitle>
        <AppearanceRow>
          <KeybindingLabel>
            <KeybindingName>Enable {t.session.plural}</KeybindingName>
            <KeybindingDesc>
              Group {t.playlist.lowerPlural} in a {t.session.lower} and show
              them as tabs
            </KeybindingDesc>
          </KeybindingLabel>
          <LockableSwitch
            checked={sessionsEnabled}
            onCheckedChange={setSessionsEnabled}
            locked={sessionsLocked}
            tooltip={
              sessionsLockReason === 'pipeline'
                ? `${sessionsEnabled ? 'Enabled' : 'Disabled'} by pipeline configuration`
                : undefined
            }
          />
        </AppearanceRow>
      </Section>

      <Section>
        <SectionTitle>{t.productionTracking.singular} (browser)</SectionTitle>
        <SectionDescription>
          Requires the DNA tab sync Chrome extension.
        </SectionDescription>
        <CheckboxRow>
          <Checkbox
            checked={syncProdtrackTabOnVersionChange}
            onCheckedChange={onSyncProdtrackTabOnVersionChange}
            disabled={isPending}
          />
          <CheckboxContent>
            <CheckboxLabel>
              Sync {t.productionTracking.short} tab when {t.version.lower}{' '}
              changes
            </CheckboxLabel>
            <CheckboxDescription>
              When enabled (default), the extension updates your{' '}
              {t.productionTracking.lower} tab whenever you select a different{' '}
              {t.version.lower}. Turn off to update the{' '}
              {t.productionTracking.short} tab only with the &quot;
              {t.productionTracking.short} tab&quot; button in the{' '}
              {t.version.lower} header.
            </CheckboxDescription>
          </CheckboxContent>
        </CheckboxRow>

        <CheckboxContent style={{ paddingTop: '8px' }}>
          <CheckboxLabel>Page to sync</CheckboxLabel>
          <CheckboxDescription>
            Which {t.productionTracking.lower} page opens when a{' '}
            {t.version.lower} is selected.
          </CheckboxDescription>
        </CheckboxContent>
        <RadioGroupRoot
          value={prodtrackPageType}
          onValueChange={(v) =>
            onProdtrackPageTypeChange(v as 'version' | 'entity')
          }
        >
          <RadioItem>
            <RadioIndicator value="version" id="pt-version">
              <RadioDot />
            </RadioIndicator>
            <CheckboxContent>
              <CheckboxLabel>{t.version.singular} Detail</CheckboxLabel>
              <CheckboxDescription>
                Open the {t.version.lower}&apos;s detail page
              </CheckboxDescription>
            </CheckboxContent>
          </RadioItem>
          <RadioItem>
            <RadioIndicator value="entity" id="pt-entity">
              <RadioDot />
            </RadioIndicator>
            <CheckboxContent>
              <CheckboxLabel>
                {t.shot.singular} / {t.asset.singular} Detail
              </CheckboxLabel>
              <CheckboxDescription>
                Open the linked {t.shot.lower} or {t.asset.lower} detail page
              </CheckboxDescription>
            </CheckboxContent>
          </RadioItem>
        </RadioGroupRoot>
      </Section>

      <Section>
        <SectionTitle>Reset Settings</SectionTitle>
        <SectionDescription>
          Resets user settings. Glossaries, keybindings, and QC checks are not
          affected.
        </SectionDescription>
        <Flex justify="center">
          <AlertDialog.Root>
            <AlertDialog.Trigger>
              <Button variant="soft" color="red">
                Reset Settings
              </Button>
            </AlertDialog.Trigger>
            <AlertDialog.Content maxWidth="400px">
              <AlertDialog.Title>Reset settings?</AlertDialog.Title>
              <AlertDialog.Description size="2">
                This will reset all settings to their default values.
                Keybindings, glossaries and QC checks are not affected.
                <br />
                <br />
                To reset keybindings, use the button at the bottom of the
                keybindings settings window.
              </AlertDialog.Description>
              <Flex gap="3" mt="4" justify="end">
                <AlertDialog.Cancel>
                  <Button variant="soft" color="gray">
                    Cancel
                  </Button>
                </AlertDialog.Cancel>
                <AlertDialog.Action onClick={onSettingsReset}>
                  <Button variant="solid" color="red">
                    Reset
                  </Button>
                </AlertDialog.Action>
              </Flex>
            </AlertDialog.Content>
          </AlertDialog.Root>
        </Flex>
      </Section>
    </ModalContent>
  );
}

// --- Keybindings Tab ---

interface KeybindingsTabProps {
  actions: HotkeyAction[];
  getKeysForAction: (actionId: string) => string;
  onRecord: (actionId: string, keys: string) => void;
  onResetToDefaults: () => void;
}

function KeybindingsTab({
  actions,
  getKeysForAction,
  onRecord,
  onResetToDefaults,
}: KeybindingsTabProps) {
  return (
    <ModalContent>
      <Section>
        <SectionDescription>
          Click a shortcut to record a new key combination. Press Escape to
          cancel.
        </SectionDescription>
        {actions.map((action) => (
          <KeybindingRow key={action.id}>
            <KeybindingLabel>
              <KeybindingName>{action.label}</KeybindingName>
              <KeybindingDesc>{action.description}</KeybindingDesc>
            </KeybindingLabel>
            <KeybindingRecorder
              actionId={action.id}
              currentKeys={getKeysForAction(action.id)}
              onRecord={onRecord}
            />
          </KeybindingRow>
        ))}
        <Flex mt="2" justify="center">
          <AlertDialog.Root>
            <AlertDialog.Trigger>
              <Button variant="soft" color="red">
                Reset to Defaults
              </Button>
            </AlertDialog.Trigger>
            <AlertDialog.Content maxWidth="400px">
              <AlertDialog.Title>Reset keybindings?</AlertDialog.Title>
              <AlertDialog.Description size="2">
                This will reset all keyboard shortcuts to their default values.
                Any custom bindings you've set will be lost.
              </AlertDialog.Description>
              <Flex gap="3" mt="4" justify="end">
                <AlertDialog.Cancel>
                  <Button variant="soft" color="gray">
                    Cancel
                  </Button>
                </AlertDialog.Cancel>
                <AlertDialog.Action onClick={onResetToDefaults}>
                  <Button variant="solid" color="red">
                    Reset
                  </Button>
                </AlertDialog.Action>
              </Flex>
            </AlertDialog.Content>
          </AlertDialog.Root>
        </Flex>
      </Section>
    </ModalContent>
  );
}

// --- Transcription Tab ---

interface TranscriptionTabProps {
  isLoading: boolean;
  language: string;
  isPending: boolean;
  onLanguageChange: (value: string) => void;
}

function TranscriptionTab({
  isLoading,
  language,
  isPending,
  onLanguageChange,
}: TranscriptionTabProps) {
  const {
    transcriptionEnabled,
    setTranscriptionEnabled,
    transcriptionLocked,
    transcriptionLockReason,
  } = useFeatureFlags();

  // The offered languages come from the transcription provider via DNA, so a
  // deployment whose provider reports its own model's support (or a different
  // provider entirely) is reflected here without a frontend change.
  const { data: languageOptions, isLoading: isLoadingLanguages } =
    useQuery<TranscriptionLanguagesResponse>({
      queryKey: ['transcriptionLanguages'],
      queryFn: () => apiHandler.getTranscriptionLanguages(),
      staleTime: Infinity,
    });
  const languages = languageOptions?.languages ?? [];

  if (isLoading) {
    return (
      <Flex align="center" justify="center" py="6">
        <SpinnerIcon size={24} />
      </Flex>
    );
  }

  return (
    <ModalContent>
      <FeatureEnableRow>
        <FeatureEnableLabel>
          <FeatureEnableName>Enable Feature</FeatureEnableName>
          <FeatureEnableDesc>
            Show transcription controls and the Transcript tab
          </FeatureEnableDesc>
        </FeatureEnableLabel>
        <LockableSwitch
          checked={transcriptionEnabled}
          onCheckedChange={setTranscriptionEnabled}
          locked={transcriptionLocked}
          tooltip={
            transcriptionLockReason === 'ai'
              ? 'Required by AI — disable AI to change this'
              : transcriptionLocked
                ? `${transcriptionEnabled ? 'Enabled' : 'Disabled'} by pipeline configuration`
                : undefined
          }
        />
      </FeatureEnableRow>

      {/* Handed to the transcriber when a session starts, so a change applies
          to the next Start, not a live session. */}
      <AppearanceRow>
        <KeybindingLabel>
          <KeybindingName>Language</KeybindingName>
          <KeybindingDesc>
            Spoken language of your reviews. Use Auto-detect for mixed
            languages.
          </KeybindingDesc>
        </KeybindingLabel>
        <Select.Root
          value={
            language === AUTO_DETECT_LANGUAGE ? AUTO_DETECT_OPTION : language
          }
          onValueChange={(v) =>
            onLanguageChange(
              v === AUTO_DETECT_OPTION ? AUTO_DETECT_LANGUAGE : v
            )
          }
          disabled={isPending || isLoadingLanguages || !transcriptionEnabled}
        >
          <Select.Trigger
            placeholder={isLoadingLanguages ? 'Loading…' : undefined}
          />
          <Select.Content>
            {languages.map(({ code, label }) => (
              <Select.Item
                key={code || AUTO_DETECT_OPTION}
                value={code || AUTO_DETECT_OPTION}
              >
                {label}
              </Select.Item>
            ))}
          </Select.Content>
        </Select.Root>
      </AppearanceRow>
    </ModalContent>
  );
}

// --- Glossary editors ---

// The project glossary is stored per ShotGrid project (not in user settings),
// so it loads/saves itself against the current projectId and is independent of
// the surrounding settings save-on-close flow.
function ProjectGlossaryEditor({ projectId }: { projectId: string | null }) {
  const t = useNomenclature();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState('');

  const { data, isLoading } = useQuery<ProjectGlossary>({
    queryKey: ['projectGlossary', projectId],
    queryFn: () => apiHandler.getProjectGlossary({ projectId: projectId! }),
    enabled: projectId != null,
  });

  const mutation = useMutation({
    mutationFn: (content: string) =>
      apiHandler.upsertProjectGlossary({ projectId: projectId!, content }),
    onSuccess: (saved) => {
      queryClient.setQueryData(['projectGlossary', projectId], saved);
      setOpen(false);
    },
  });

  const handleOpenChange = useCallback(
    (isOpen: boolean) => {
      if (isOpen) setDraft(data?.content ?? '');
      setOpen(isOpen);
    },
    [data?.content]
  );

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      <GlossaryRow>
        <GlossaryRowText>
          <CheckboxLabel>{t.project.singular} glossary</CheckboxLabel>
          <CheckboxDescription>
            Terms specific to the current production. Saved to this{' '}
            {t.productionTracking.lower} {t.project.lower}.
          </CheckboxDescription>
        </GlossaryRowText>
        <Dialog.Trigger>
          <Button
            variant="soft"
            size="2"
            disabled={projectId == null || isLoading}
          >
            Edit
          </Button>
        </Dialog.Trigger>
      </GlossaryRow>
      <Dialog.Content maxWidth="560px">
        <Dialog.Title>{t.project.singular} glossary</Dialog.Title>
        <Dialog.Description size="2" color="gray" mb="3">
          Terms unique to this production. One term per line, in{' '}
          <code>term: definition</code> format.
        </Dialog.Description>
        <TextAreaWrapper>
          <GlossaryTextArea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={mutation.isPending}
            placeholder="Carryall: Large transport aircraft used to airlift Harvesters."
          />
        </TextAreaWrapper>
        <Footer>
          <Dialog.Close>
            <Button variant="soft" color="gray">
              Cancel
            </Button>
          </Dialog.Close>
          <Button
            onClick={() => mutation.mutate(draft)}
            disabled={mutation.isPending}
          >
            {mutation.isPending ? 'Saving...' : 'Save'}
          </Button>
        </Footer>
      </Dialog.Content>
    </Dialog.Root>
  );
}

// --- AI Tab ---

interface AITabProps {
  isLoading: boolean;
  notePrompt: string;
  projectId: string | null;
  preferredModel: string;
  availableModels: AvailableModelsResponse | null;
  regenerateOnVersionChange: boolean;
  regenerateOnTranscriptUpdate: boolean;
  isPending: boolean;
  userEmail: string;
  onNotePromptChange: (e: React.ChangeEvent<HTMLTextAreaElement>) => void;
  onPreferredModelChange: (value: string) => void;
  onRegenerateOnVersionChange: (checked: boolean) => void;
  onRegenerateOnTranscriptUpdate: (checked: boolean) => void;
}

function AITab({
  isLoading,
  notePrompt,
  projectId,
  preferredModel,
  availableModels,
  regenerateOnVersionChange,
  regenerateOnTranscriptUpdate,
  isPending,
  userEmail,
  onNotePromptChange,
  onPreferredModelChange,
  onRegenerateOnVersionChange,
  onRegenerateOnTranscriptUpdate,
}: AITabProps) {
  const t = useNomenclature();
  const { aiEnabled, setAiEnabled, aiLocked } = useFeatureFlags();

  if (isLoading) {
    return (
      <Flex align="center" justify="center" py="6">
        <SpinnerIcon size={24} />
      </Flex>
    );
  }

  return (
    <ModalContent>
      <FeatureEnableRow>
        <FeatureEnableLabel>
          <FeatureEnableName>Enable Feature</FeatureEnableName>
          <FeatureEnableDesc>
            Show AI {t.note.lower} suggestions and {t.note.singular} QC checks
          </FeatureEnableDesc>
        </FeatureEnableLabel>
        <LockableSwitch
          checked={aiEnabled}
          onCheckedChange={setAiEnabled}
          locked={aiLocked}
          tooltip={
            aiLocked
              ? `${aiEnabled ? 'Enabled' : 'Disabled'} by pipeline configuration`
              : undefined
          }
        />
      </FeatureEnableRow>

      {availableModels && (
        <Section>
          <SectionTitle>AI Model</SectionTitle>
          <SectionDescription>
            Select which model to use for {t.note.lower} generation.
          </SectionDescription>
          <Select.Root
            value={
              preferredModel && availableModels.models.includes(preferredModel)
                ? preferredModel
                : '__default__'
            }
            onValueChange={(value) =>
              onPreferredModelChange(value === '__default__' ? '' : value)
            }
            disabled={isPending || !aiEnabled}
          >
            <Select.Trigger />
            <Select.Content>
              <Select.Item value="__default__">
                {availableModels.default} (default)
              </Select.Item>
              {availableModels.models
                .filter((m) => m !== availableModels.default)
                .map((model) => (
                  <Select.Item key={model} value={model}>
                    {model}
                  </Select.Item>
                ))}
            </Select.Content>
          </Select.Root>
        </Section>
      )}

      <Section>
        <SectionTitle>
          {t.note.singular} Generation
          <Tooltip
            content={
              <>
                Customize the prompt used when generating {t.note.lowerPlural}{' '}
                from transcript and {t.version.lower} information. You can
                include the following tags in the prompt:
                <br />
                <br />
                {'{{ transcript }}'} - What was said on this {t.version.lower}
                <br />
                {'{{ context }}'} - Includes context for the {t.version.lower}
                <br />
                {'{{ notes }}'} - Any {t.note.lowerPlural} you took on this{' '}
                {t.version.lower} already
                <br />
                {'{{ glossary_global }}'} - The global VFX glossary
                <br />
                {'{{ glossary_project }}'} - The project glossary
              </>
            }
          >
            <TooltipIcon>
              <Info size={14} />
            </TooltipIcon>
          </Tooltip>
        </SectionTitle>
        <SectionDescription>
          This prompt is used when generating {t.note.lowerPlural} via the
          transcript and {t.version.lower} information.
        </SectionDescription>
        <TextAreaWrapper>
          <StyledTextArea
            placeholder={`Enter your custom prompt for generating ${t.note.lowerPlural}...`}
            value={notePrompt}
            onChange={onNotePromptChange}
            disabled={isPending}
          />
        </TextAreaWrapper>

        <CheckboxRow>
          <Checkbox
            checked={regenerateOnVersionChange}
            onCheckedChange={onRegenerateOnVersionChange}
            disabled={isPending}
          />
          <CheckboxContent>
            <CheckboxLabel>
              Regenerate {t.note.lowerPlural} on {t.version.lower} change
            </CheckboxLabel>
            <CheckboxDescription>
              When you switch to a {t.version.lower} that has no AI{' '}
              {t.note.lower} yet, generate one automatically. {t.version.plural}{' '}
              that already have a {t.note.lower} are left as they are.
            </CheckboxDescription>
          </CheckboxContent>
        </CheckboxRow>

        <CheckboxRow>
          <Checkbox
            checked={regenerateOnTranscriptUpdate}
            onCheckedChange={onRegenerateOnTranscriptUpdate}
            disabled={isPending}
          />
          <CheckboxContent>
            <CheckboxLabel>Regenerate on transcript update</CheckboxLabel>
            <CheckboxDescription>
              Automatically regenerate the AI {t.note.lower} when a new
              transcript segment comes in or an existing segment is updated.
            </CheckboxDescription>
          </CheckboxContent>
        </CheckboxRow>
      </Section>

      <Section>
        <SectionTitle>
          Glossaries
          <Tooltip
            content={
              <>
                Glossaries are supplied to the AI as context whenever a
                {t.note.lower} is generated, helping it expand VFX shorthand and
                production-specific terms correctly.
              </>
            }
          >
            <TooltipIcon>
              <Info size={14} />
            </TooltipIcon>
          </Tooltip>
        </SectionTitle>
        <SectionDescription>
          Terms supplied to the AI as context when generating{' '}
          {t.note.lowerPlural}.
        </SectionDescription>
        <GlossaryRow>
          <GlossaryRowText>
            <CheckboxLabel>Global glossary</CheckboxLabel>
            <CheckboxDescription>
              Industry-wide VFX terms, shared across all productions. Maintained
              in the open-source repo — open a PR to contribute.
            </CheckboxDescription>
          </GlossaryRowText>
          <Button asChild variant="soft" size="2">
            <a
              href={GLOBAL_GLOSSARY_GITHUB_URL}
              target="_blank"
              rel="noopener noreferrer"
            >
              Contribute
            </a>
          </Button>
        </GlossaryRow>
        <ProjectGlossaryEditor projectId={projectId} />
      </Section>

      <Section>
        <SectionTitle>{t.note.singular} QC</SectionTitle>
        <NoteQCTab userEmail={userEmail} />
      </Section>
    </ModalContent>
  );
}

// --- Keybinding Recorder ---

function formatKeysForDisplay(keys: string): string {
  return keys
    .split('+')
    .map((part) => {
      const p = part.trim().toLowerCase();
      if (p === 'meta')
        return navigator.platform.includes('Mac') ? '⌘' : 'Ctrl';
      if (p === 'shift') return '⇧';
      if (p === 'alt') return navigator.platform.includes('Mac') ? '⌥' : 'Alt';
      if (p === 'ctrl') return 'Ctrl';
      if (p === 'down' || p === 'arrowdown') return '↓';
      if (p === 'up' || p === 'arrowup') return '↑';
      if (p === 'left' || p === 'arrowleft') return '←';
      if (p === 'right' || p === 'arrowright') return '→';
      if (p === 'space') return 'Space';
      if (p === 'escape') return 'Esc';
      return p.toUpperCase();
    })
    .join(' + ');
}

function KeybindingRecorder({
  actionId,
  currentKeys,
  onRecord,
}: {
  actionId: string;
  currentKeys: string;
  onRecord: (actionId: string, keys: string) => void;
}) {
  const [keys, { start, stop, isRecording, resetKeys }] = useRecordHotkeys();

  const handleClick = () => {
    if (isRecording) {
      if (keys.size > 0) {
        const keysString = Array.from(keys).join('+');
        onRecord(actionId, keysString);
      }
      stop();
      resetKeys();
    } else {
      resetKeys();
      start();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (isRecording && e.key === 'Escape') {
      e.stopPropagation();
      stop();
      resetKeys();
    }
  };

  const handleBlur = () => {
    if (isRecording) {
      if (keys.size > 0) {
        const keysString = Array.from(keys).join('+');
        onRecord(actionId, keysString);
      }
      stop();
      resetKeys();
    }
  };

  const displayText = isRecording
    ? keys.size > 0
      ? formatKeysForDisplay(Array.from(keys).join('+'))
      : 'Press keys...'
    : formatKeysForDisplay(currentKeys);

  return (
    <KeybindingInput
      $recording={isRecording}
      onClick={handleClick}
      onKeyDown={handleKeyDown}
      onBlur={handleBlur}
    >
      {displayText}
    </KeybindingInput>
  );
}

// --- Settings Modal ---

export function SettingsModal({
  userEmail,
  projectId,
  trigger,
  open: controlledOpen,
  onOpenChange: controlledOnOpenChange,
}: SettingsModalProps) {
  const t = useNomenclature();
  const [internalOpen, setInternalOpen] = useState(false);
  const open = controlledOpen ?? internalOpen;
  const setOpen = controlledOnOpenChange ?? setInternalOpen;
  const [notePrompt, setNotePrompt] = useState('');
  const [regenerateOnVersionChange, setRegenerateOnVersionChange] =
    useState(false);
  const [regenerateOnTranscriptUpdate, setRegenerateOnTranscriptUpdate] =
    useState(false);
  const [syncProdtrackTabOnVersionChange, setSyncProdtrackTabOnVersionChange] =
    useState(true);
  const [preferredModel, setPreferredModel] = useState('');
  const [prodtrackPageType, setProdtrackPageType] = useState<
    'version' | 'entity'
  >('version');
  const [transcriptionLanguage, setTranscriptionLanguage] = useState(
    DEFAULT_TRANSCRIPTION_LANGUAGE
  );
  const [meetingMode, setMeetingMode] = useState<MeetingMode | ''>('');
  const [isDirty, setIsDirty] = useState(false);
  // Null when recording is off, which hides the Recording tab.
  const { data: recordingConfig } = useRecordingConfig();
  const { data: capabilities } = useTranscriptionCapabilities();

  const { getAllActions, getKeysForAction, setKeysForAction, resetToDefaults } =
    useHotkeyConfig();
  const { setMode, setAccent } = useThemeMode();
  const { setInReviewEnabled, setTranscriptionEnabled, setAiEnabled } =
    useFeatureFlags();

  const queryClient = useQueryClient();

  const { data: settings, isLoading } = useQuery<UserSettings>({
    queryKey: ['userSettings', userEmail],
    queryFn: () => apiHandler.getUserSettings({ userEmail }),
    enabled: !!userEmail,
  });

  const { data: availableModels } = useQuery<AvailableModelsResponse>({
    queryKey: ['availableModels'],
    queryFn: () => apiHandler.getAvailableModels(),
    enabled: open,
    staleTime: 3600000,
  });

  const mutation = useMutation({
    mutationKey: ['upsertUserSettings', userEmail],
    mutationFn: (data: UserSettingsUpdate) =>
      apiHandler.upsertUserSettings({ userEmail, data }),
    onSuccess: (saved) => {
      queryClient.setQueryData(['userSettings', userEmail], saved);
      queryClient.invalidateQueries({ queryKey: ['userSettings', userEmail] });
      setIsDirty(false);
    },
  });

  useEffect(() => {
    if (settings) {
      const displayPrompt =
        settings.note_prompt.trim() !== ''
          ? settings.note_prompt
          : settings.default_note_prompt;
      setNotePrompt(displayPrompt);
      setPreferredModel(settings.preferred_model ?? '');
      setRegenerateOnVersionChange(settings.regenerate_on_version_change);
      setRegenerateOnTranscriptUpdate(settings.regenerate_on_transcript_update);
      setSyncProdtrackTabOnVersionChange(
        settings.sync_prodtrack_tab_on_version_change ?? true
      );
      setProdtrackPageType(settings.prodtrack_page_type ?? 'version');
      setTranscriptionLanguage(
        settings.transcription_language ?? DEFAULT_TRANSCRIPTION_LANGUAGE
      );
      setMeetingMode(settings.meeting_mode ?? '');
      setIsDirty(false);
    } else if (settings === null) {
      setNotePrompt('');
      setPreferredModel('');
      setRegenerateOnVersionChange(false);
      setRegenerateOnTranscriptUpdate(false);
      setSyncProdtrackTabOnVersionChange(true);
      setProdtrackPageType('version');
      setTranscriptionLanguage(DEFAULT_TRANSCRIPTION_LANGUAGE);
      setMeetingMode('');
      setIsDirty(false);
    }
  }, [settings]);

  const handleNotePromptChange = useCallback(
    (e: React.ChangeEvent<HTMLTextAreaElement>) => {
      setNotePrompt(e.target.value);
      setIsDirty(true);
    },
    []
  );

  const handlePreferredModelChange = useCallback((value: string) => {
    setPreferredModel(value);
    setIsDirty(true);
  }, []);

  const handleRegenerateOnVersionChange = useCallback((checked: boolean) => {
    setRegenerateOnVersionChange(checked);
    setIsDirty(true);
  }, []);

  const handleRegenerateOnTranscriptUpdate = useCallback((checked: boolean) => {
    setRegenerateOnTranscriptUpdate(checked);
    setIsDirty(true);
  }, []);

  const handleSyncProdtrackTabOnVersionChange = useCallback(
    (checked: boolean) => {
      setSyncProdtrackTabOnVersionChange(checked);
      setIsDirty(true);
    },
    []
  );

  const handleProdtrackPageTypeChange = useCallback(
    (value: 'version' | 'entity') => {
      setProdtrackPageType(value);
      setIsDirty(true);
    },
    []
  );

  const handleTranscriptionLanguageChange = useCallback((value: string) => {
    setTranscriptionLanguage(value);
    setIsDirty(true);
  }, []);

  const handleMeetingModeChange = useCallback((value: MeetingMode | '') => {
    setMeetingMode(value);
    setIsDirty(true);
  }, []);

  const handleSettingsReset = useCallback(() => {
    setNotePrompt(settings?.default_note_prompt ?? '');
    setPreferredModel('');
    setRegenerateOnVersionChange(false);
    setRegenerateOnTranscriptUpdate(false);
    setSyncProdtrackTabOnVersionChange(true);
    setProdtrackPageType('version');
    setTranscriptionLanguage(DEFAULT_TRANSCRIPTION_LANGUAGE);
    setMeetingMode('');
    // Appearance and feature toggles live in localStorage, not user settings,
    // so they apply immediately. Setters no-op for env-locked flags.
    setMode('dark');
    setAccent('blue');
    setInReviewEnabled(true);
    setTranscriptionEnabled(true);
    setAiEnabled(true);
    setIsDirty(true);
  }, [
    settings,
    setMode,
    setAccent,
    setInReviewEnabled,
    setTranscriptionEnabled,
    setAiEnabled,
  ]);

  const handleSave = useCallback(() => {
    const toPersisted = (current: string, fallback: string): string => {
      const trimmed = current.trim();
      return trimmed === '' || trimmed === fallback.trim() ? '' : current;
    };
    mutation.mutate({
      note_prompt: toPersisted(notePrompt, settings?.default_note_prompt ?? ''),
      preferred_model: preferredModel,
      regenerate_on_version_change: regenerateOnVersionChange,
      regenerate_on_transcript_update: regenerateOnTranscriptUpdate,
      sync_prodtrack_tab_on_version_change: syncProdtrackTabOnVersionChange,
      prodtrack_page_type: prodtrackPageType,
      transcription_language: transcriptionLanguage,
      meeting_mode: meetingMode,
    });
  }, [
    mutation,
    notePrompt,
    preferredModel,
    settings?.default_note_prompt,
    regenerateOnVersionChange,
    regenerateOnTranscriptUpdate,
    syncProdtrackTabOnVersionChange,
    prodtrackPageType,
    transcriptionLanguage,
    meetingMode,
  ]);

  const handleOpenChange = useCallback(
    (isOpen: boolean) => {
      if (!isOpen && isDirty) {
        handleSave();
      }
      setOpen(isOpen);
    },
    [isDirty, handleSave, setOpen]
  );

  const handleRecordKeybinding = useCallback(
    (actionId: string, keys: string) => {
      setKeysForAction(actionId, keys);
    },
    [setKeysForAction]
  );

  const actions = getAllActions();

  return (
    <Dialog.Root open={open} onOpenChange={handleOpenChange}>
      {trigger && <Dialog.Trigger>{trigger}</Dialog.Trigger>}
      <Dialog.Content
        maxWidth="600px"
        style={{ maxHeight: '70vh', display: 'flex', flexDirection: 'column' }}
      >
        <Dialog.Title>Settings</Dialog.Title>
        <Dialog.Description size="2" color="gray" mb="4">
          Configure your preferences for {t.note.lower} generation, AI
          assistance, and keyboard shortcuts.
        </Dialog.Description>

        <Tabs.Root
          defaultValue="general"
          style={{
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
            flex: 1,
          }}
        >
          <StyledTabsList>
            <StyledTabsTrigger value="general">General</StyledTabsTrigger>
            <StyledTabsTrigger value="keybindings">
              Keybindings
            </StyledTabsTrigger>
            <StyledTabsTrigger value="transcription">
              Transcription
            </StyledTabsTrigger>
            {recordingConfig && (
              <StyledTabsTrigger value="recording">Recording</StyledTabsTrigger>
            )}
            <StyledTabsTrigger value="ai">AI</StyledTabsTrigger>
          </StyledTabsList>

          <Tabs.Content
            value="general"
            style={{
              display: 'flex',
              flexDirection: 'column',
              flex: 1,
              minHeight: 0,
              overflow: 'hidden',
            }}
          >
            <TabsContentWrapper>
              <GeneralTab
                isLoading={isLoading}
                syncProdtrackTabOnVersionChange={
                  syncProdtrackTabOnVersionChange
                }
                prodtrackPageType={prodtrackPageType}
                isPending={mutation.isPending}
                onSyncProdtrackTabOnVersionChange={
                  handleSyncProdtrackTabOnVersionChange
                }
                onProdtrackPageTypeChange={handleProdtrackPageTypeChange}
                onSettingsReset={handleSettingsReset}
                meetingMode={meetingMode}
                onMeetingModeChange={handleMeetingModeChange}
              />
            </TabsContentWrapper>
          </Tabs.Content>

          <Tabs.Content
            value="keybindings"
            style={{
              display: 'flex',
              flexDirection: 'column',
              flex: 1,
              minHeight: 0,
              overflow: 'hidden',
            }}
          >
            <TabsContentWrapper>
              <KeybindingsTab
                actions={actions}
                getKeysForAction={getKeysForAction}
                onRecord={handleRecordKeybinding}
                onResetToDefaults={resetToDefaults}
              />
            </TabsContentWrapper>
          </Tabs.Content>

          <Tabs.Content
            value="transcription"
            style={{
              display: 'flex',
              flexDirection: 'column',
              flex: 1,
              minHeight: 0,
              overflow: 'hidden',
            }}
          >
            <TabsContentWrapper>
              <TranscriptionTab
                isLoading={isLoading}
                language={transcriptionLanguage}
                isPending={mutation.isPending}
                onLanguageChange={handleTranscriptionLanguageChange}
              />
            </TabsContentWrapper>
          </Tabs.Content>

          {recordingConfig && (
            <Tabs.Content
              value="recording"
              style={{
                display: 'flex',
                flexDirection: 'column',
                flex: 1,
                minHeight: 0,
                overflow: 'hidden',
              }}
            >
              <TabsContentWrapper>
                <RecordingSettingsTab
                  userEmail={userEmail}
                  config={recordingConfig}
                  inRoom={
                    resolveMeetingMode(meetingMode, capabilities).mode ===
                    'in_room'
                  }
                />
              </TabsContentWrapper>
            </Tabs.Content>
          )}

          <Tabs.Content
            value="ai"
            style={{
              display: 'flex',
              flexDirection: 'column',
              flex: 1,
              minHeight: 0,
              overflow: 'hidden',
            }}
          >
            <TabsContentWrapper>
              <AITab
                isLoading={isLoading}
                notePrompt={notePrompt}
                projectId={projectId}
                preferredModel={preferredModel}
                availableModels={availableModels ?? null}
                regenerateOnVersionChange={regenerateOnVersionChange}
                regenerateOnTranscriptUpdate={regenerateOnTranscriptUpdate}
                isPending={mutation.isPending}
                userEmail={userEmail}
                onNotePromptChange={handleNotePromptChange}
                onPreferredModelChange={handlePreferredModelChange}
                onRegenerateOnVersionChange={handleRegenerateOnVersionChange}
                onRegenerateOnTranscriptUpdate={
                  handleRegenerateOnTranscriptUpdate
                }
              />
            </TabsContentWrapper>
          </Tabs.Content>
        </Tabs.Root>

        <Footer>
          <Dialog.Close>
            <Button variant="soft" color="gray">
              Close
            </Button>
          </Dialog.Close>
        </Footer>
      </Dialog.Content>
    </Dialog.Root>
  );
}
