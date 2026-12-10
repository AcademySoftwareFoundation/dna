import { useState } from 'react';
import styled from 'styled-components';
import { Pencil, X } from 'lucide-react';
import { SearchResult } from '@dna/core';
import { EntitySearchInput } from './EntitySearchInput';
import { EntityPill, type EntityType } from './EntityPill/EntityPill';
import { useNomenclature } from '../nomenclature';

interface NoteOptionsInlineProps {
  /** Selected users for To field */
  toValue?: SearchResult[];
  /** Selected users for CC field */
  ccValue?: SearchResult[];
  /** Subject line (text) */
  subjectValue?: string;
  /** Selected entities for Links field */
  linksValue?: SearchResult[];
  /** Project ID for scoping entity search */
  projectId?: string;
  /** Current version to auto-add to links (non-removable) */
  currentVersion?: SearchResult;
  /** Version submitter shown as locked (non-removable) To recipient */
  lockedTo?: SearchResult[];
  onToChange?: (value: SearchResult[]) => void;
  onCcChange?: (value: SearchResult[]) => void;
  onSubjectChange?: (value: string) => void;
  onLinksChange?: (value: SearchResult[]) => void;
}

const Wrapper = styled.div`
  display: flex;
  flex-direction: column;
  gap: 12px;
`;

const DisplayRow = styled.div`
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
`;

const OptionChip = styled.div`
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  min-height: 28px;
  font-size: 12px;
  font-family: ${({ theme }) => theme.fonts.sans};
  background: ${({ theme }) => theme.colors.bg.base};
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.sm};
`;

const ChipLabel = styled.span`
  color: ${({ theme }) => theme.colors.text.muted};
`;

const ChipValue = styled.span`
  color: ${({ theme }) => theme.colors.text.primary};
  font-weight: 500;
`;

const EmptyValue = styled.span`
  color: ${({ theme }) => theme.colors.text.muted};
`;

const EditButton = styled.button`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  background: transparent;
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.sm};
  color: ${({ theme }) => theme.colors.text.muted};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};
  flex-shrink: 0;

  &:hover {
    background: ${({ theme }) => theme.colors.bg.surfaceHover};
    color: ${({ theme }) => theme.colors.text.primary};
    border-color: ${({ theme }) => theme.colors.border.strong};
  }
`;

const EditForm = styled.div`
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px;
  background: ${({ theme }) => theme.colors.bg.base};
  border: 1px solid ${({ theme }) => theme.colors.border.default};
  border-radius: ${({ theme }) => theme.radii.md};
`;

const EditHeader = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
`;

const EditTitle = styled.span`
  font-size: 13px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.secondary};
`;

const CloseButton = styled.button`
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  background: transparent;
  border: none;
  color: ${({ theme }) => theme.colors.text.muted};
  cursor: pointer;
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    color: ${({ theme }) => theme.colors.text.primary};
  }
`;

const FieldRow = styled.div`
  display: flex;
  gap: 12px;
`;

const FieldGroup = styled.div<{ $flex?: number }>`
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: ${({ $flex }) => $flex ?? 1};
`;

const FieldLabel = styled.label<{ $required?: boolean; $hasError?: boolean }>`
  font-size: 11px;
  font-weight: 500;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ $hasError, theme }) =>
    $hasError ? theme.colors.status.error : theme.colors.text.muted};
  text-transform: uppercase;
  letter-spacing: 0.5px;

  ${({ $required }) =>
    $required &&
    `
    &::after {
      content: ' *';
      color: inherit;
    }
  `}
`;

const RequiredIndicator = styled.span`
  font-size: 10px;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.status.error};
  margin-left: 4px;
  font-weight: 500;
`;

const TextInput = styled.input`
  padding: 8px 10px;
  font-size: 13px;
  font-family: ${({ theme }) => theme.fonts.sans};
  color: ${({ theme }) => theme.colors.text.primary};
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 1px solid ${({ theme }) => theme.colors.border.subtle};
  border-radius: ${({ theme }) => theme.radii.sm};
  outline: none;
  transition: all ${({ theme }) => theme.transitions.fast};

  &::placeholder {
    color: ${({ theme }) => theme.colors.text.muted};
  }

  &:focus {
    border-color: ${({ theme }) => theme.colors.accent.main};
    box-shadow: 0 0 0 2px ${({ theme }) => theme.colors.accent.subtle};
  }
`;

const PillsDisplay = styled.div`
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
`;

export function NoteOptionsInline({
  toValue = [],
  ccValue = [],
  subjectValue = '',
  linksValue = [],
  projectId,
  currentVersion,
  lockedTo = [],
  onToChange,
  onCcChange,
  onSubjectChange,
  onLinksChange,
}: NoteOptionsInlineProps) {
  const t = useNomenclature();
  const [isEditing, setIsEditing] = useState(false);

  if (isEditing) {
    return (
      <Wrapper>
        <EditForm>
          <EditHeader>
            <EditTitle>{t.note.singular} Options</EditTitle>
            <CloseButton onClick={() => setIsEditing(false)}>
              <X size={14} />
            </CloseButton>
          </EditHeader>

          <FieldRow>
            <FieldGroup>
              <FieldLabel
                $required
                $hasError={lockedTo.length === 0 && toValue.length === 0}
              >
                To
              </FieldLabel>
              <EntitySearchInput
                entityTypes={['user']}
                projectId={projectId}
                value={toValue}
                onChange={(entities) => onToChange?.(entities)}
                placeholder="Search users..."
                lockedEntities={lockedTo}
              />
            </FieldGroup>
          </FieldRow>

          <FieldRow>
            <FieldGroup>
              <FieldLabel>CC</FieldLabel>
              <EntitySearchInput
                entityTypes={['user']}
                projectId={projectId}
                value={ccValue}
                onChange={(entities) => onCcChange?.(entities)}
                placeholder="Search users..."
              />
            </FieldGroup>
          </FieldRow>

          <FieldRow>
            <FieldGroup>
              <FieldLabel>Subject</FieldLabel>
              <TextInput
                type="text"
                placeholder="Subject..."
                value={subjectValue}
                onChange={(e) => onSubjectChange?.(e.target.value)}
              />
            </FieldGroup>
          </FieldRow>

          <FieldRow>
            <FieldGroup>
              <FieldLabel>Links</FieldLabel>
              <EntitySearchInput
                entityTypes={['shot', 'asset', 'task', 'version']}
                projectId={projectId}
                value={linksValue}
                onChange={(entities) => onLinksChange?.(entities)}
                placeholder={`Search ${t.shot.lowerPlural}, ${t.asset.lowerPlural}, ${t.task.lowerPlural}...`}
                lockedEntities={currentVersion ? [currentVersion] : []}
              />
            </FieldGroup>
          </FieldRow>
        </EditForm>
      </Wrapper>
    );
  }

  // Combine locked + editable for display only
  const allTo = [...lockedTo, ...toValue];
  const allLinks = currentVersion
    ? [currentVersion, ...linksValue]
    : linksValue;

  return (
    <Wrapper>
      <DisplayRow>
        <OptionChip>
          <ChipLabel>To:</ChipLabel>
          {allTo.length > 0 ? (
            <PillsDisplay>
              {allTo.slice(0, 2).map((entity) => (
                <EntityPill
                  key={`${entity.type}-${entity.id}`}
                  entity={{
                    type: entity.type.toLowerCase() as EntityType,
                    id: entity.id,
                    name: entity.name,
                  }}
                  size="compact"
                />
              ))}
              {allTo.length > 2 && (
                <ChipValue>+{allTo.length - 2} more</ChipValue>
              )}
            </PillsDisplay>
          ) : (
            <>
              <EmptyValue>—</EmptyValue>
              <RequiredIndicator>(required)</RequiredIndicator>
            </>
          )}
        </OptionChip>
        <OptionChip>
          <ChipLabel>CC:</ChipLabel>
          {ccValue.length > 0 ? (
            <PillsDisplay>
              {ccValue.slice(0, 2).map((entity) => (
                <EntityPill
                  key={`${entity.type}-${entity.id}`}
                  entity={{
                    type: entity.type.toLowerCase() as EntityType,
                    id: entity.id,
                    name: entity.name,
                  }}
                  size="compact"
                />
              ))}
              {ccValue.length > 2 && (
                <ChipValue>+{ccValue.length - 2} more</ChipValue>
              )}
            </PillsDisplay>
          ) : (
            <EmptyValue>—</EmptyValue>
          )}
        </OptionChip>
        <OptionChip>
          <ChipLabel>Subject:</ChipLabel>
          {subjectValue ? (
            <ChipValue>{subjectValue}</ChipValue>
          ) : (
            <EmptyValue>—</EmptyValue>
          )}
        </OptionChip>
        <OptionChip>
          <ChipLabel>Links:</ChipLabel>
          {allLinks.length > 0 ? (
            <PillsDisplay>
              {allLinks.slice(0, 2).map((entity) => (
                <EntityPill
                  key={`${entity.type}-${entity.id}`}
                  entity={{
                    type: entity.type.toLowerCase() as EntityType,
                    id: entity.id,
                    name: entity.name,
                  }}
                  size="compact"
                />
              ))}
              {allLinks.length > 2 && (
                <ChipValue>+{allLinks.length - 2} more</ChipValue>
              )}
            </PillsDisplay>
          ) : (
            <EmptyValue>—</EmptyValue>
          )}
        </OptionChip>
        <EditButton
          onClick={() => setIsEditing(true)}
          title={`Edit ${t.note.lower} options`}
        >
          <Pencil size={14} />
        </EditButton>
      </DisplayRow>
    </Wrapper>
  );
}
