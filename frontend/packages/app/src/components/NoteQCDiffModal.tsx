import React from 'react';
import { Button, Dialog, Flex, Text } from '@radix-ui/themes';
import type { NoteQCResult } from '@dna/core';
import type { LocalDraftNote } from '../hooks/useDraftNote';
import { buildLocalPatch, getQCPreviewRows } from '../qc/noteQcPatch';
import { useNomenclature } from '../nomenclature';

export interface NoteQCDiffModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  draft: LocalDraftNote;
  qcResult: NoteQCResult | null;
  onApply: (patch: Partial<LocalDraftNote>) => Promise<void>;
}

export const NoteQCDiffModal: React.FC<NoteQCDiffModalProps> = ({
  open,
  onOpenChange,
  draft,
  qcResult,
  onApply,
}) => {
  const t = useNomenclature();
  const [pending, setPending] = React.useState(false);

  React.useEffect(() => {
    setPending(false);
  }, [qcResult?.check_id]);

  const dialogOpen = Boolean(open && qcResult);

  const previewRows = React.useMemo(
    () => (qcResult ? getQCPreviewRows(draft, qcResult, t) : []),
    [draft, qcResult, t]
  );

  const handleApply = async (qc: NoteQCResult) => {
    setPending(true);
    try {
      const patch = buildLocalPatch(draft, qc);
      if (Object.keys(patch).filter((k) => k !== 'edited').length === 0) {
        onOpenChange(false);
        return;
      }
      await onApply(patch);
      onOpenChange(false);
    } finally {
      setPending(false);
    }
  };

  return (
    <Dialog.Root
      open={dialogOpen}
      onOpenChange={(next) => {
        if (!next) {
          onOpenChange(false);
        }
      }}
    >
      {qcResult ? (
        <Dialog.Content maxWidth="720px">
          <Dialog.Title>Apply QC suggestion</Dialog.Title>
          <Dialog.Description size="2" color="gray" mb="2">
            Review the suggested changes before updating your draft.
          </Dialog.Description>
          {previewRows.length === 0 ? (
            <Text size="2" color="gray" mb="3">
              No field changes apply to your current draft for this suggestion.
            </Text>
          ) : (
            <Flex direction="column" gap="3" style={{ width: '100%' }}>
              {previewRows.map((row) => (
                <Flex
                  key={row.field}
                  direction="column"
                  gap="1"
                  style={{ minWidth: 0 }}
                >
                  <Text size="1" weight="bold">
                    {row.label}
                  </Text>
                  <Flex gap="2" align="start" style={{ width: '100%' }}>
                    <Flex
                      direction="column"
                      gap="1"
                      style={{ flex: 1, minWidth: 0 }}
                    >
                      <Text size="1" color="gray">
                        Current
                      </Text>
                      <div
                        style={{
                          maxHeight: 'min(160px, 32vh)',
                          overflowY: 'auto',
                          lineHeight: 1.45,
                        }}
                      >
                        <Text
                          as="span"
                          size="2"
                          style={{ whiteSpace: 'pre-wrap' }}
                        >
                          {row.current}
                        </Text>
                      </div>
                    </Flex>
                    <Flex
                      direction="column"
                      gap="1"
                      style={{ flex: 1, minWidth: 0 }}
                    >
                      <Text size="1" color="gray">
                        Suggested
                      </Text>
                      <div
                        style={{
                          maxHeight: 'min(160px, 32vh)',
                          overflowY: 'auto',
                          lineHeight: 1.45,
                        }}
                      >
                        <Text
                          as="span"
                          size="2"
                          style={{ whiteSpace: 'pre-wrap' }}
                        >
                          {row.suggested}
                        </Text>
                      </div>
                    </Flex>
                  </Flex>
                </Flex>
              ))}
            </Flex>
          )}
          <Text size="1" color="gray" mt="2">
            Only fields listed above are updated when you apply.
          </Text>
          <Flex justify="end" gap="2" mt="3">
            <Dialog.Close>
              <Button
                variant="soft"
                color="gray"
                type="button"
                disabled={pending}
              >
                Cancel
              </Button>
            </Dialog.Close>
            <Button
              type="button"
              onClick={() => void handleApply(qcResult)}
              disabled={pending || previewRows.length === 0}
            >
              {pending ? 'Applying…' : 'Apply to draft'}
            </Button>
          </Flex>
        </Dialog.Content>
      ) : null}
    </Dialog.Root>
  );
};
