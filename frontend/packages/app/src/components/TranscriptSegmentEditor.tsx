import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import styled, { css } from 'styled-components';
import type { StoredSegment } from '@dna/core';
import { DropdownMenu } from '@radix-ui/themes';
import { Pencil, Check, ChevronDown, Undo2, Users } from 'lucide-react';

/**
 * Shared transcript-editing pieces, used wherever a transcript is shown
 * (the Transcript tab and the publish dialog).
 */

const Item = styled.div<{ $flush: boolean }>`
  padding: ${({ $flush }) => ($flush ? '6px 0 2px' : '10px 16px 2px')};
`;

const Header = styled.div`
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-bottom: 2px;
`;

const Time = styled.span`
  font-size: 11px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

// Matches the publish dialog's Show/Hide button so the two sit as a pair.
const ToggleButton = styled.button<{ $active: boolean }>`
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 20px;
  padding: 0 6px;
  margin-left: 2px;
  flex-shrink: 0;
  font-size: 11px;
  font-family: inherit;
  border-radius: ${({ theme }) => theme.radii.sm};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  border: 1px solid
    ${({ $active, theme }) =>
      $active ? theme.colors.accent.main : theme.colors.border.default};
  background: ${({ $active, theme }) =>
    $active ? theme.colors.accent.subtle : 'transparent'};
  color: ${({ $active, theme }) =>
    $active ? theme.colors.accent.main : theme.colors.text.muted};

  &:hover {
    background: ${({ $active, theme }) =>
      $active ? theme.colors.accent.subtle : theme.colors.bg.surfaceHover};
    color: ${({ $active, theme }) =>
      $active ? theme.colors.accent.main : theme.colors.text.primary};
    border-color: ${({ $active, theme }) =>
      $active ? theme.colors.accent.main : theme.colors.border.strong};
  }
`;

export const SaveError = styled.span`
  margin-left: auto;
  color: ${({ theme }) => theme.colors.status.error};
`;

const EditedText = styled.span`
  margin-left: 6px;
  font-size: 11px;
  font-style: italic;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const editFieldStyle = css`
  font-family: inherit;
  border-radius: 4px;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  background: ${({ theme }) => theme.colors.bg.base};

  &:focus {
    outline: none;
    border-color: ${({ theme }) => theme.colors.accent.main};
  }
`;

const SpeakerInput = styled.input`
  ${editFieldStyle}
  flex: 1;
  min-width: 0;
  max-width: 220px;
  padding: 2px 6px;
  font-size: 12px;
  font-weight: 600;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const TextInput = styled.textarea`
  ${editFieldStyle}
  display: block;
  width: 100%;
  box-sizing: border-box;
  margin: 0;
  padding: 4px 6px;
  resize: none;
  overflow: hidden;
  font-size: 14px;
  line-height: 1.5;
  color: ${({ theme }) => theme.colors.text.secondary};
`;

const HeaderRight = styled.span`
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
`;

const ActionButton = styled.button`
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 6px;
  font-size: 11px;
  font-family: inherit;
  border-radius: 4px;
  cursor: pointer;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  background: transparent;
  color: ${({ theme }) => theme.colors.text.secondary};

  &:hover {
    border-color: ${({ theme }) => theme.colors.accent.main};
    color: ${({ theme }) => theme.colors.accent.main};
  }
`;

const SpeakerField = styled.span`
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 1;
  min-width: 0;
`;

const SpeakerMenuButton = styled.button`
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 22px;
  padding: 0;
  flex-shrink: 0;
  border-radius: 4px;
  cursor: pointer;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  background: transparent;
  color: ${({ theme }) => theme.colors.text.muted};

  &:hover {
    border-color: ${({ theme }) => theme.colors.accent.main};
    color: ${({ theme }) => theme.colors.accent.main};
  }
`;

function isEdited(segment: StoredSegment): boolean {
  return segment.edited_at != null;
}

function originalSummary(segment: StoredSegment): string {
  const speaker = segment.original?.speaker || 'Unknown';
  return `Original — ${speaker}: ${segment.original?.text ?? ''}`;
}

interface EditableSegmentProps {
  segment: StoredSegment;
  /** Formatted start time shown beside the speaker. */
  timestamp: string;
  /** Drop the side padding when the host container already provides it. */
  flush?: boolean;
  onEdit: (changes: { text?: string; speaker?: string }) => void;
  onRevert: () => void;
  /**
   * Rename every segment the transcriber attributed to `original`, across the
   * session and for segments still to come. `name === original` undoes it.
   */
  onRenameAll: (original: string, name: string) => void;
  /**
   * Speakers already in this transcript, offered as one-click choices beside
   * the speaker field. Picking one and then "Apply to all" merges two
   * speakers the transcriber kept apart.
   */
  speakerOptions?: string[];
}

/**
 * One segment in edit mode. Fields save on blur (Enter blurs; Shift+Enter adds
 * a line in the text) and Escape discards the in-progress change.
 */
export function EditableSegment({
  segment,
  timestamp,
  flush = false,
  onEdit,
  onRevert,
  onRenameAll,
  speakerOptions = [],
}: EditableSegmentProps) {
  const savedSpeaker = segment.speaker ?? '';
  const [text, setText] = useState(segment.text);
  const [speaker, setSpeaker] = useState(savedSpeaker);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const speakerRef = useRef<HTMLInputElement>(null);

  // Pick up changes made elsewhere (another client, a revert) unless the user
  // is typing in that field right now.
  useEffect(() => {
    if (document.activeElement !== textRef.current) setText(segment.text);
  }, [segment.text]);
  useEffect(() => {
    if (document.activeElement !== speakerRef.current) setSpeaker(savedSpeaker);
  }, [savedSpeaker]);

  useLayoutEffect(() => {
    const el = textRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [text]);

  // "Apply to all" is offered once this segment's speaker has been changed by
  // hand; "Revert all" once a session rule is what named it.
  const original = segment.original?.speaker;
  const ruleNamed = segment.speaker_source === 'rule';
  const canApplyAll =
    isEdited(segment) &&
    !!original &&
    !!segment.speaker &&
    segment.speaker !== original &&
    !ruleNamed;
  const canRevertAll = ruleNamed && !!original;
  const otherSpeakers = speakerOptions.filter((name) => name !== savedSpeaker);

  const commitText = () => {
    const next = text.trim();
    if (!next) {
      setText(segment.text);
    } else if (next !== segment.text) {
      onEdit({ text: next });
    }
  };

  const commitSpeaker = () => {
    const next = speaker.trim();
    if (!next) {
      setSpeaker(savedSpeaker);
    } else if (next !== savedSpeaker) {
      onEdit({ speaker: next });
    }
  };

  return (
    <Item $flush={flush}>
      <Header>
        <SpeakerField>
          <SpeakerInput
            ref={speakerRef}
            aria-label="Speaker"
            data-transcript-edit-field
            placeholder="Speaker"
            value={speaker}
            onChange={(e) => setSpeaker(e.target.value)}
            onBlur={commitSpeaker}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.currentTarget.blur();
              } else if (e.key === 'Escape') {
                e.stopPropagation();
                setSpeaker(savedSpeaker);
              }
            }}
          />
          {otherSpeakers.length > 0 && (
            <DropdownMenu.Root>
              <DropdownMenu.Trigger>
                <SpeakerMenuButton
                  type="button"
                  aria-label="Choose another speaker"
                  title="Choose another speaker from this transcript"
                >
                  <ChevronDown size={12} />
                </SpeakerMenuButton>
              </DropdownMenu.Trigger>
              <DropdownMenu.Content size="1" align="start">
                {otherSpeakers.map((name) => (
                  <DropdownMenu.Item
                    key={name}
                    onSelect={() => onEdit({ speaker: name })}
                  >
                    {name}
                  </DropdownMenu.Item>
                ))}
              </DropdownMenu.Content>
            </DropdownMenu.Root>
          )}
        </SpeakerField>
        <HeaderRight>
          {canApplyAll && original && (
            <ActionButton
              type="button"
              title={`Rename every "${original}" segment in this session to "${segment.speaker}", including new ones as they come in`}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onRenameAll(original, segment.speaker ?? '')}
            >
              <Users size={11} />
              Apply to all
            </ActionButton>
          )}
          {canRevertAll && original && (
            <ActionButton
              type="button"
              title={`Restore "${original}" on every segment renamed to "${segment.speaker}", and stop renaming new ones`}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => onRenameAll(original, original)}
            >
              <Undo2 size={11} />
              Revert all
            </ActionButton>
          )}
          {isEdited(segment) && (
            <ActionButton
              type="button"
              title={originalSummary(segment)}
              // Keep focus where it is so a pending blur-save can't race the revert.
              onMouseDown={(e) => e.preventDefault()}
              onClick={onRevert}
            >
              <Undo2 size={11} />
              Revert
            </ActionButton>
          )}
          <Time>{timestamp}</Time>
        </HeaderRight>
      </Header>
      <TextInput
        ref={textRef}
        aria-label="Transcript text"
        data-transcript-edit-field
        rows={1}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={commitText}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            e.currentTarget.blur();
          } else if (e.key === 'Escape') {
            e.stopPropagation();
            setText(segment.text);
          }
        }}
      />
    </Item>
  );
}

/** The Edit / Done button that switches a transcript view into edit mode. */
export function TranscriptEditToggle({
  active,
  onToggle,
}: {
  active: boolean;
  onToggle: () => void;
}) {
  return (
    <ToggleButton
      type="button"
      $active={active}
      aria-pressed={active}
      title={active ? 'Finish editing' : 'Edit transcript text and speakers'}
      onClick={onToggle}
    >
      {active ? <Check size={11} /> : <Pencil size={11} />}
      {active ? 'Done' : 'Edit'}
    </ToggleButton>
  );
}

/** "(edited)" marker for a read-only segment; hover shows the original. */
export function EditedMark({ segment }: { segment: StoredSegment }) {
  if (!isEdited(segment)) return null;
  return <EditedText title={originalSummary(segment)}>(edited)</EditedText>;
}
