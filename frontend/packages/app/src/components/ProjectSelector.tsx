import { useState, useEffect, useRef } from 'react';
import styled from 'styled-components';
import { Button, Flex, Select, Spinner } from '@radix-ui/themes';
import { Playlist, Project } from '@dna/core';
import { useGetProjectsForUser, useGetPlaylistsForProject } from '../api';
import { AuthCard, AuthFormSection as FormSection, AuthLabel as Label } from './AuthCard';
import { SignInForm } from './SignInForm';
import {
  StyledSelectTrigger,
  StyledSelectContent,
} from './FormInputs';
import { useAuth } from '../contexts';
import { useNomenclature } from '../nomenclature';

export const STORAGE_KEYS = {
  USER_EMAIL: 'dna_user_email',
  PROJECT: 'dna_selected_project',
  PLAYLIST: 'dna_selected_playlist',
};

/**
 * The selection is kept in two places. sessionStorage holds this tab's own
 * choice, which survives a reload but is not shared, so two tabs on different
 * playlists each reload to their own. localStorage holds the latest choice
 * from any tab, which a new tab starts from.
 */
function selectionStores(): Storage[] {
  try {
    return [sessionStorage, localStorage];
  } catch {
    return [];
  }
}

function readSelection<T>(
  key: string,
  accept: (value: T) => boolean = () => true
): T | null {
  for (const store of selectionStores()) {
    try {
      const raw = store.getItem(key);
      const value = raw ? (JSON.parse(raw) as T) : null;
      if (value && accept(value)) return value;
    } catch {
      // Ignore storage errors and unreadable entries
    }
  }
  return null;
}

function writeSelection(key: string, value: unknown): void {
  for (const store of selectionStores()) {
    try {
      store.setItem(key, JSON.stringify(value));
    } catch {
      // Ignore storage errors
    }
  }
}

function removeSelection(key: string): void {
  for (const store of selectionStores()) {
    try {
      store.removeItem(key);
    } catch {
      // Ignore storage errors
    }
  }
}

interface StoredPlaylist {
  userEmail: string;
  projectId: string;
  playlistId: string;
}

/** Remember the chosen playlist for this user and project. */
export function saveSelectedPlaylist(
  userEmail: string,
  projectId: string,
  playlistId: string
): void {
  const value: StoredPlaylist = {
    userEmail,
    projectId: String(projectId),
    playlistId: String(playlistId),
  };
  writeSelection(STORAGE_KEYS.PLAYLIST, value);
}

function getStoredPlaylistId(
  userEmail: string,
  projectId: string
): string | null {
  const stored = readSelection<StoredPlaylist>(
    STORAGE_KEYS.PLAYLIST,
    (value) =>
      value.userEmail === userEmail && value.projectId === String(projectId)
  );
  return stored?.playlistId ?? null;
}

function clearStoredPlaylist(): void {
  removeSelection(STORAGE_KEYS.PLAYLIST);
}

interface ProjectSelectorProps {
  onSelectionComplete: (
    project: Project,
    playlist: Playlist,
    userEmail: string
  ) => void;
}

const SelectionDisplay = styled.div`
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  background: ${({ theme }) => theme.colors.bg.surface};
  border: 1px solid ${({ theme }) => theme.colors.border.subtle};
  border-radius: ${({ theme }) => theme.radii.md};
`;

const SelectionText = styled.span`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.primary};
`;

const ChangeButton = styled.button`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 13px;
  font-weight: 500;
  color: ${({ theme }) => theme.colors.accent.main};
  background: none;
  border: none;
  cursor: pointer;
  padding: 4px 8px;
  border-radius: ${({ theme }) => theme.radii.sm};
  transition: all ${({ theme }) => theme.transitions.fast};

  &:hover {
    background: ${({ theme }) => theme.colors.accent.subtle};
  }
`;

const LoadingWrapper = styled.div`
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 24px;
`;

const LoadingText = styled.span`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.muted};
`;

const ErrorText = styled.p`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 14px;
  color: ${({ theme }) => theme.colors.status.error};
  text-align: center;
  margin: 0;
  padding: 12px;
  background: rgba(239, 68, 68, 0.1);
  border-radius: ${({ theme }) => theme.radii.md};
`;

const EmptyText = styled.p`
  font-family: ${({ theme }) => theme.fonts.sans};
  font-size: 14px;
  color: ${({ theme }) => theme.colors.text.muted};
  text-align: center;
  margin: 0;
  padding: 24px;
`;

type Step = 'loading' | 'signin' | 'project' | 'playlist';

function getStoredProject(): Project | null {
  return readSelection<Project>(STORAGE_KEYS.PROJECT);
}

function saveProject(project: Project): void {
  writeSelection(STORAGE_KEYS.PROJECT, project);
}

function clearStoredEmail(): void {
  try {
    localStorage.removeItem(STORAGE_KEYS.USER_EMAIL);
  } catch {
    // Ignore storage errors
  }
}

function clearStoredProject(): void {
  removeSelection(STORAGE_KEYS.PROJECT);
}

export function clearUserSession(): void {
  clearStoredEmail();
  clearStoredProject();
  clearStoredPlaylist();
}

/** Forget the remembered project and playlist. */
export function clearStoredSelection(): void {
  clearStoredProject();
  clearStoredPlaylist();
}

export function ProjectSelector({ onSelectionComplete }: ProjectSelectorProps) {
  const t = useNomenclature();
  const { isAuthenticated, isLoading: isAuthLoading, user, signOut } = useAuth();
  const [step, setStep] = useState<Step>('loading');
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [selectedPlaylistId, setSelectedPlaylistId] = useState<string>('');

  const userEmail = user?.email || null;

  // Set once the sign-in form has been shown. A user who signs in starts from
  // the project chooser; a session restored on reload keeps its place.
  const signInShown = useRef(false);

  useEffect(() => {
    if (!isAuthenticated || !userEmail) {
      // Keep the loader while a saved session restores; once the sign-in
      // form is shown, keep it during a login attempt so errors can show.
      if (!isAuthLoading) signInShown.current = true;
      setStep((current) =>
        isAuthLoading && current === 'loading' ? 'loading' : 'signin'
      );
      return;
    }

    if (isAuthLoading) {
      setStep('loading');
      return;
    }

    if (signInShown.current) {
      signInShown.current = false;
      clearStoredSelection();
      setSelectedProject(null);
      setSelectedPlaylistId('');
      setStep('project');
      return;
    }

    const storedProject = getStoredProject();

    if (storedProject) {
      setSelectedProject(storedProject);
      setStep('playlist');
    } else {
      setStep('project');
    }
  }, [isAuthenticated, isAuthLoading, userEmail]);

  const {
    data: projects,
    isLoading: isLoadingProjects,
    isError: isProjectsError,
    error: projectsError,
  } = useGetProjectsForUser(userEmail);

  const {
    data: playlists,
    isLoading: isLoadingPlaylists,
    isError: isPlaylistsError,
    error: playlistsError,
  } = useGetPlaylistsForProject(selectedProject?.id ?? null);

  // Reopen the remembered playlist once, if the user can still see it.
  const [restoreChecked, setRestoreChecked] = useState(false);
  useEffect(() => {
    if (restoreChecked || step !== 'playlist') return;
    if (!playlists || !selectedProject || !userEmail) return;
    setRestoreChecked(true);
    const storedId = getStoredPlaylistId(userEmail, selectedProject.id);
    if (!storedId) return;
    const playlist = playlists.find((p) => p.id.toString() === storedId);
    if (playlist) {
      onSelectionComplete(selectedProject, playlist, userEmail);
    } else {
      clearStoredPlaylist();
    }
  }, [
    restoreChecked,
    step,
    playlists,
    selectedProject,
    userEmail,
    onSelectionComplete,
  ]);

  const isReopeningPlaylist =
    step === 'playlist' &&
    !restoreChecked &&
    !isPlaylistsError &&
    !!selectedProject &&
    !!userEmail &&
    getStoredPlaylistId(userEmail, selectedProject.id) !== null;

  const handleProjectSelect = (projectId: string) => {
    const project = projects?.find((p) => p.id === projectId);
    if (project) {
      setSelectedProject(project);
      saveProject(project);
      setSelectedPlaylistId('');
      setStep('playlist');
    }
  };

  const handlePlaylistSelect = (playlistId: string) => {
    setSelectedPlaylistId(playlistId);
  };

  const handleContinue = () => {
    if (selectedPlaylistId && playlists && userEmail && selectedProject) {
      const playlist = playlists.find(
        (p) => p.id.toString() === selectedPlaylistId
      );
      if (playlist) {
        saveSelectedPlaylist(userEmail, selectedProject.id, playlist.id);
        onSelectionComplete(selectedProject, playlist, userEmail);
      }
    }
  };

  const handleSignOut = () => {
    clearStoredProject();
    clearStoredPlaylist();
    setSelectedProject(null);
    setSelectedPlaylistId('');
    signOut();
    setStep('signin');
  };

  const handleChangeProject = () => {
    clearStoredProject();
    clearStoredPlaylist();
    setSelectedProject(null);
    setSelectedPlaylistId('');
    setStep('project');
  };

  if (step === 'loading' || isReopeningPlaylist) {
    return (
      <AuthCard showHeading={false}>
        <LoadingWrapper>
          <Spinner size="3" />
          <LoadingText>Loading...</LoadingText>
        </LoadingWrapper>
      </AuthCard>
    );
  }

  return (
    <AuthCard>
      {step === 'signin' && <SignInForm />}

      {step === 'project' && (
        <FormSection>
          <SelectionDisplay>
            <SelectionText>{userEmail}</SelectionText>
            <ChangeButton onClick={handleSignOut}>Sign out</ChangeButton>
          </SelectionDisplay>

          {isLoadingProjects && (
            <LoadingWrapper>
              <Spinner size="3" />
              <LoadingText>Loading {t.project.lowerPlural}...</LoadingText>
            </LoadingWrapper>
          )}

          {isProjectsError && (
            <ErrorText>
              {projectsError?.message || `Failed to load ${t.project.lowerPlural}`}
            </ErrorText>
          )}

          {projects && projects.length === 0 && (
            <EmptyText>No {t.project.lowerPlural} found for this email.</EmptyText>
          )}

          {projects && projects.length > 0 && (
            <Flex direction="column" gap="2">
              <Label>Select a {t.project.lower}</Label>
              <Select.Root size="3" onValueChange={handleProjectSelect}>
                <StyledSelectTrigger placeholder={`Choose a ${t.project.lower}...`} />
                <StyledSelectContent>
                  {projects.map((project) => (
                    <Select.Item
                      key={project.id}
                      value={project.id.toString()}
                    >
                      {project.name || `${t.project.singular} ${project.id}`}
                    </Select.Item>
                  ))}
                </StyledSelectContent>
              </Select.Root>
            </Flex>
          )}
        </FormSection>
      )}

      {step === 'playlist' && (
        <FormSection>
          <SelectionDisplay>
            <SelectionText>{userEmail}</SelectionText>
            <ChangeButton onClick={handleSignOut}>Sign out</ChangeButton>
          </SelectionDisplay>

          <SelectionDisplay>
            <SelectionText>
              {selectedProject?.name || `${t.project.singular} ${selectedProject?.id}`}
            </SelectionText>
            <ChangeButton onClick={handleChangeProject}>Change</ChangeButton>
          </SelectionDisplay>

          {isLoadingPlaylists && (
            <LoadingWrapper>
              <Spinner size="3" />
              <LoadingText>Loading {t.playlist.lowerPlural}...</LoadingText>
            </LoadingWrapper>
          )}

          {isPlaylistsError && (
            <ErrorText>
              {playlistsError?.message || `Failed to load ${t.playlist.lowerPlural}`}
            </ErrorText>
          )}

          {playlists && playlists.length === 0 && (
            <EmptyText>No {t.playlist.lowerPlural} found for this {t.project.lower}.</EmptyText>
          )}

          {playlists && playlists.length > 0 && (
            <>
              <Flex direction="column" gap="2">
                <Label>Select a {t.playlist.lower}</Label>
                <Select.Root
                  size="3"
                  value={selectedPlaylistId}
                  onValueChange={handlePlaylistSelect}
                >
                  <StyledSelectTrigger placeholder={`Choose a ${t.playlist.lower}...`} />
                  <StyledSelectContent>
                    {playlists.map((playlist) => (
                      <Select.Item
                        key={playlist.id}
                        value={playlist.id.toString()}
                      >
                        {playlist.code || `${t.playlist.singular} ${playlist.id}`}
                      </Select.Item>
                    ))}
                  </StyledSelectContent>
                </Select.Root>
              </Flex>
              <Button
                size="3"
                onClick={handleContinue}
                disabled={!selectedPlaylistId}
                style={{ marginTop: '8px' }}
              >
                Continue
              </Button>
            </>
          )}
        </FormSection>
      )}
    </AuthCard>
  );
}
