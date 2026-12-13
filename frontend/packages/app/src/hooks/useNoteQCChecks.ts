import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { DraftNote, NoteQCResult } from '@dna/core';
import { apiHandler } from '../api';

function draftKey(d: DraftNote): string {
  return d._id;
}

function ignoreKey(draftKey: string, checkId: string): string {
  return `${draftKey}:${checkId}`;
}

/** Stable identity per draft so content edits do not re-run QC for every note. */
function draftsIdentityFingerprint(drafts: DraftNote[]): string {
  return [...drafts]
    .map(
      (d) =>
        `${String(d._id)}\0${String(d.user_email).toLowerCase()}\0${String(d.version_id)}`
    )
    .sort((a, b) => a.localeCompare(b))
    .join('|');
}

export interface UseNoteQCChecksOptions {
  open: boolean;
  playlistId: string;
  drafts: DraftNote[];
}

export function useNoteQCChecks({
  open,
  playlistId,
  drafts,
}: UseNoteQCChecksOptions) {
  const [results, setResults] = useState<Record<string, NoteQCResult[]>>({});
  const [loading, setLoading] = useState(false);
  const [ignored, setIgnored] = useState<Set<string>>(() => new Set());
  const [refreshingDraftKey, setRefreshingDraftKey] = useState<string | null>(
    null
  );

  const fingerprint = useMemo(
    () => draftsIdentityFingerprint(drafts),
    [drafts]
  );

  const lastCompletedBulkKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!open) {
      setIgnored(new Set());
      lastCompletedBulkKeyRef.current = null;
      return;
    }
    if (drafts.length === 0) {
      setResults({});
      lastCompletedBulkKeyRef.current = null;
      return;
    }

    const bulkKey = `${playlistId}\0${fingerprint}`;
    if (bulkKey === lastCompletedBulkKeyRef.current) {
      return;
    }

    let cancelled = false;
    void (async () => {
      setLoading(true);
      try {
        const tasks = drafts.map(async (d) => {
          const key = draftKey(d);
          const list = await apiHandler.runQCChecks({
            playlistId,
            versionId: d.version_id,
            userEmail: d.user_email,
          });
          if (cancelled) return;
          setResults((prev) => ({ ...prev, [key]: list }));
        });
        await Promise.allSettled(tasks);
        if (cancelled) return;
        lastCompletedBulkKeyRef.current = bulkKey;
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
    // fingerprint is the draft identity. Depending on drafts would re-run QC
    // on every content edit.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- see comment above
  }, [open, playlistId, fingerprint]);

  const toggleIgnore = useCallback((dk: string, checkId: string) => {
    const key = ignoreKey(dk, checkId);
    setIgnored((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }, []);

  const refreshDraft = useCallback(
    async (d: DraftNote) => {
      const key = draftKey(d);
      setRefreshingDraftKey(key);
      try {
        const list = await apiHandler.runQCChecks({
          playlistId,
          versionId: d.version_id,
          userEmail: d.user_email,
        });
        setResults((prev) => ({ ...prev, [key]: list }));
      } finally {
        setRefreshingDraftKey(null);
      }
    },
    [playlistId]
  );

  const hasBlockingErrors = useCallback(
    (dk: string) => {
      const list = results[dk] ?? [];
      for (const r of list) {
        if (r.passed) continue;
        if (r.severity !== 'error') continue;
        if (ignored.has(ignoreKey(dk, r.check_id))) continue;
        return true;
      }
      return false;
    },
    [results, ignored]
  );

  return {
    results,
    loading,
    ignored,
    toggleIgnore,
    refreshDraft,
    hasBlockingErrors,
    refreshingDraftKey,
  };
}
