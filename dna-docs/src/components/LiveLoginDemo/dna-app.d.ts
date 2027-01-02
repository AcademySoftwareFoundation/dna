// Types for the DNA app modules that docs demos import through the
// `@dna-app` alias (plugins/dna-app-embed.ts). Declared here rather than
// type-checked from the app's source, which needs the app's own Vite and
// dependency setup. Keep in step with frontend/packages/app/src.

declare module '@dna-app/components/ProjectSelector' {
  import type {ReactNode} from 'react';

  export const STORAGE_KEYS: {USER_EMAIL: string; PROJECT: string};

  export function ProjectSelector(props: {
    onSelectionComplete: (
      project: {id: string; name?: string},
      playlist: {id: string; code?: string},
      userEmail: string,
    ) => void;
  }): ReactNode;
}

declare module '@dna-app/components/NoteEditor' {
  import type {ReactNode, Ref} from 'react';

  export interface SearchResult {
    type: string;
    id: string;
    name: string;
    email?: string;
  }

  /** The app's LocalDraftNote (hooks/useDraftNote.ts). */
  export interface LocalDraftNote {
    content: string;
    subject: string;
    to: SearchResult[];
    cc: SearchResult[];
    links: SearchResult[];
    versionStatus: string;
    published: boolean;
    edited: boolean;
    publishedNoteId: string | null;
    attachmentIds: string[];
  }

  export interface NoteEditorHandle {
    appendContent: (content: string) => void;
  }

  export function NoteEditor(props: {
    projectId?: string | null;
    currentVersion?: {
      type: 'Version';
      id: string;
      name?: string;
      user?: {type: 'User'; id: string; name?: string};
    } | null;
    draftNote: LocalDraftNote | null;
    updateDraftNote: (updates: Partial<LocalDraftNote>) => void;
    saveAttachmentIds: (ids: string[]) => Promise<void>;
    variant?: 'default' | 'embedded';
    onNoteContentBlur?: () => void;
    defaultHeight?: number;
    ref?: Ref<NoteEditorHandle>;
  }): ReactNode;
}

declare module '@dna-app/components/SplitButton' {
  import type {ReactNode} from 'react';

  export function SplitButton(props: {
    children?: ReactNode;
    onClick?: () => void;
    menuItems?: {label: string; onSelect?: () => void}[];
    disabled?: boolean;
  }): ReactNode;
}

declare module '@dna-app/components/AddVersionInput' {
  import type {ReactNode} from 'react';

  export function AddVersionInput(props: {
    playlistId: string;
    projectId?: string;
    existingVersionIds?: string[];
    onClose: () => void;
    onVersionAdded?: (version: {type: 'Version'; id: string; name?: string}) => void;
  }): ReactNode;
}

declare module '@dna-app/components/ChangePlaylistInput' {
  import type {ReactNode} from 'react';

  export function ChangePlaylistInput(props: {
    projectId: string;
    currentPlaylistId?: string;
    onSelect: (playlist: {type: 'Playlist'; id: string; code?: string}) => void;
    onClose: () => void;
  }): ReactNode;
}

declare module '@dna-app/components/VersionCard' {
  import type {ReactNode} from 'react';

  export function VersionCard(props: {
    version: {type: 'Version'; id: string; name?: string};
    artistName?: string;
    /** Shown under the artist, e.g. "Comp". */
    department?: string;
    thumbnailUrl?: string;
    selected?: boolean;
    inReview?: boolean;
    inReviewPinned?: boolean;
    onClick?: () => void;
    /** The hover-revealed eye on versions not in review. */
    onSetInReview?: () => void;
    /** The pin beside the eye on the version in review. */
    onTogglePin?: () => void;
  }): ReactNode;
}

declare module '@dna-app/components/SessionTabs' {
  import type {ReactNode} from 'react';

  interface TabPlaylist {
    type: 'Playlist';
    id: string;
    code?: string;
  }

  /** The header's playlist tabs for a session, with + Add playlist. */
  export function SessionTabs(props: {
    sessionId: string;
    projectId: string;
    activePlaylist: TabPlaylist;
    onPlaylistChange: (playlist: TabPlaylist) => void;
  }): ReactNode;
}

declare module '@dna-app/components/TranscriptionMenu' {
  import type {ReactNode} from 'react';

  /** The sidebar's Transcription button and its meeting-bot menu. */
  export function TranscriptionMenu(props: {
    /** The DNA session whose bot and paused flag the menu drives. */
    sessionId: string | null;
    playlistId: string | null;
    collapsed?: boolean;
  }): ReactNode;
}

declare module '@dna-app/components/RecordingStatus' {
  import type {ReactNode} from 'react';

  /** The sidebar's Recording button and its menu. */
  export function RecordingStatus(props: {
    /** The DNA session whose recorder (RV) the menu asks. */
    sessionId: string | null | undefined;
    collapsed?: boolean;
  }): ReactNode;
}

declare module '@dna-app/components/AssistantNote' {
  import type {ReactNode} from 'react';

  /** The AI Assistant tab's card: the suggested note, Regenerate, Copy and Insert. */
  export function AssistantNote(props: {
    suggestion?: string | null;
    isLoading?: boolean;
    error?: Error | null;
    onRegenerate?: (additionalInstructions?: string) => void;
    onInsertNote?: (content: string) => void;
  }): ReactNode;
}

declare module '@dna-app/styles/theme' {
  import type {ThemeProps} from '@radix-ui/themes';

  export type AccentName = 'purple' | 'blue' | 'green' | 'pink';

  export const ACCENTS: Record<
    AccentName,
    {label: string; radix: NonNullable<ThemeProps['accentColor']>; colors: {main: string}}
  >;

  export const ACCENT_NAMES: AccentName[];

  /** The parts of the app's theme the docs demos read directly. */
  export interface Theme {
    colors: {
      accent: {main: string; hover: string; subtle: string; glow: string; gradient: string};
      status: {success: string; warning: string; error: string; info: string};
      bg: {base: string; elevated: string; surface: string; surfaceHover: string; overlay: string};
      sidebar: {bg: string; border: string};
      text: {primary: string; secondary: string; muted: string; inverse: string};
      border: {subtle: string; default: string; strong: string};
    };
  }

  export function getTheme(mode: 'dark' | 'light', accent?: AccentName): Theme;
}

declare module '@dna-app/nomenclature/nomenclature' {
  /**
   * The app's default terminology, which appMocks/nomenclature hands to the
   * demoed components. Only passed through, so its shape isn't spelled out.
   */
  export const DEFAULT_RESOLVED_NOMENCLATURE: Readonly<Record<string, unknown>>;
}

declare module '@dna-app/hotkeys/hotkeysConfig' {
  export interface HotkeyAction {
    id: string;
    label: string;
    description: string;
    defaultKeys: string;
  }

  /** The app's shortcuts with their default keys, in the given terminology. */
  export function buildHotkeyActions(terms: unknown): HotkeyAction[];
}

declare module '@dna-app/components/NoteQCResultPill' {
  import type {ReactNode} from 'react';
  import type {LocalDraftNote} from '@dna-app/components/NoteEditor';

  /** The app's NoteQCResult (@dna/core interfaces). */
  export interface NoteQCResult {
    check_id: string;
    check_name: string;
    severity: 'warning' | 'error';
    passed: boolean;
    issue?: string | null;
    evidence?: string | null;
    note_suggestion?: string | null;
    attribute_suggestion?: {
      to?: string | null;
      cc?: string | null;
      subject?: string | null;
      version_status?: string | null;
      links?: {entity_type: string; entity_id: string; entity_name?: string}[] | null;
    } | null;
  }

  export function NoteQCResultPill(props: {
    /** Ignored checks are keyed `${draftKey}:${check_id}` in `ignored`. */
    draftKey: string;
    results: NoteQCResult[];
    loading: boolean;
    ignored: Set<string>;
    onToggleIgnore: (checkId: string) => void;
    onFix: (result: NoteQCResult) => void;
    localDraft: LocalDraftNote;
    onFixAll: (patch: Partial<LocalDraftNote>) => void;
  }): ReactNode;
}

declare module '@dna-app/components/NoteQCDiffModal' {
  import type {ReactNode} from 'react';
  import type {LocalDraftNote} from '@dna-app/components/NoteEditor';
  import type {NoteQCResult} from '@dna-app/components/NoteQCResultPill';

  export function NoteQCDiffModal(props: {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    draft: LocalDraftNote;
    qcResult: NoteQCResult | null;
    onApply: (patch: Partial<LocalDraftNote>) => Promise<void>;
  }): ReactNode;
}
