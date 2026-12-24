import { useQuery } from '@tanstack/react-query';
import {
  resolveMeetingMode,
  type ResolvedMeetingMode,
  type TranscriptionCapabilities,
  type UserSettings,
} from '@dna/core';
import { apiHandler } from '../api';
import { useAuth } from '../contexts/AuthContext';

/** What this deployment can transcribe. Fixed for the life of the backend. */
export function useTranscriptionCapabilities() {
  return useQuery<TranscriptionCapabilities>({
    queryKey: ['transcriptionCapabilities'],
    queryFn: () => apiHandler.getTranscriptionCapabilities(),
    staleTime: Infinity,
  });
}

/**
 * The meeting mode in effect for the signed-in user: their saved choice from
 * Settings → Transcription, or the deployment default when they have none.
 * Resolves to video conference while loading or if either request fails, so
 * the existing bot flow is what shows unless in-room is positively selected.
 */
export function useMeetingMode(): ResolvedMeetingMode {
  const { user } = useAuth();
  const userEmail = user?.email ?? null;
  const { data: capabilities } = useTranscriptionCapabilities();
  const { data: userSettings } = useQuery<UserSettings>({
    queryKey: ['userSettings', userEmail],
    queryFn: () => apiHandler.getUserSettings({ userEmail: userEmail! }),
    enabled: userEmail != null,
    staleTime: 60000,
  });
  return resolveMeetingMode(userSettings?.meeting_mode, capabilities);
}
