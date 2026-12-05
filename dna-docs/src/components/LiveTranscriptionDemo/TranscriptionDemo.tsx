import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type RefObject,
} from 'react';
import clsx from 'clsx';
import {ThemeProvider} from 'styled-components';
import {Theme} from '@radix-ui/themes';
import '@radix-ui/themes/styles.css';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import useBaseUrl from '@docusaurus/useBaseUrl';
import {useColorMode} from '@docusaurus/theme-common';
import {useAccent} from '@site/src/accent';
import {ACCENTS, getTheme} from '@dna-app/styles/theme';
import {TranscriptionMenu} from '@dna-app/components/TranscriptionMenu';
import {VersionCard} from '@dna-app/components/VersionCard';
import {demoVersion} from '../LiveLoginDemo/appMocks/entities';
import {DEMO_PLAYLISTS, DEMO_PLAYLIST_ID, thumbnailFor} from '../LiveLoginDemo/appMocks/playlists';
import {
  DEMO_DEFAULT_MIC,
  DEMO_IN_ROOM_SESSION_ID,
  DEMO_SESSION_ID,
  TranscriptionDemoProvider,
  useTranscriptionDemo,
  type DemoMeetingMode,
} from '../LiveLoginDemo/appMocks/transcription';
import {TranscriptFeed, type RenameStage} from '../LiveInReviewDemo/TranscriptFeed';
import {ARTIST} from '../LiveUiDemo/data';
import {Guide, type GuideStep, type Side} from '../LiveUiDemo/Guide';
import * as I from '../LiveUiDemo/icons';
import {themeVars} from '../LiveUiDemo/themeVars';
// The success checkmark, shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
// The sidebar footer, from the UI demo.
import uiStyles from '../LiveUiDemo/styles.module.css';
import styles from './styles.module.css';

/** none -> (last step) success -> fading -> none, with the demo reset. */
type Overlay = 'none' | 'success' | 'fading';

/**
 * A beat to see "Stopped" before the checkmark. Shorter than the other
 * demos': once stopped, the app's menu is back to its starting state, which
 * reads as the demo resetting early if left up for long.
 */
const SETTLE_MS = 400;
/** In-room: longer, to see the new name on every line from that voice. */
const RENAMED_SETTLE_MS = 1800;
/** How long the checkmark shows before the demo resets underneath it. */
const SUCCESS_MS = 1600;
/** Fade from the checkmark back to a fresh demo; matches the login demo's styles.successOut. */
const FADE_MS = 400;

/**
 * What the URL field fills with when clicked: a Zoom "Copy Invite Link"
 * link, whose pwd the menu picks up, so it asks for no passcode.
 */
const MEETING_URL = 'https://zoom.us/j/81234567890?pwd=dnaDemoPasscode1';
/** The app's placeholder on the menu's URL field (TranscriptionMenu). */
const URL_PLACEHOLDER = 'Paste meeting URL...';
/**
 * In-room: how long the menu, or one of its pickers' lists, takes to finish
 * its opening animation. The guide waits this out, so its bubble appears
 * once, in the right place, rather than following the animation.
 */
const OPEN_SETTLE_MS = 280;
/** The people picker's starting value in the app's in-room panel. */
const PEOPLE_UNSET = 'Not sure';

/** The first few versions of the demos' current playlist; the first is in review. */
const VERSIONS = DEMO_PLAYLISTS[0].versions.slice(0, 3).map(demoVersion);
const IN_REVIEW = VERSIONS[0];

/** Fills a React-controlled input as if the user had pasted into it. */
function paste(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(input, value);
  input.dispatchEvent(new Event('input', {bubbles: true}));
}

/** A button in `root` by its text, ignoring icons. */
function findButton(root: ParentNode | null, label: string): HTMLButtonElement | null {
  if (!root) return null;
  return (
    [...root.querySelectorAll('button')].find((button) => button.textContent?.trim() === label) ??
    null
  );
}

/** The parts of the menu the guide points at; it renders in a portal outside the demo. */
interface Targets {
  /** The Transcription button, or once live the split button's main half. */
  trigger: HTMLButtonElement | null;
  /** The split button's pause / resume half, once live. */
  pause: HTMLButtonElement | null;
  menuOpen: boolean;
  /** The open menu itself. */
  popover: Element | null;
  urlInput: HTMLInputElement | null;
  start: HTMLButtonElement | null;
  stop: HTMLButtonElement | null;
  /** In-room: the microphone and people pickers, and whichever list is open. */
  micSelect: HTMLElement | null;
  peopleSelect: HTMLElement | null;
  selectList: Element | null;
  /** In-room: a number of people has been picked. */
  peopleChosen: boolean;
  /** In-room: the transcript's Edit / Done toggle, first speaker field and Apply to all. */
  editToggle: Element | null;
  speakerField: Element | null;
  applyAll: Element | null;
}

const NO_TARGETS: Targets = {
  trigger: null,
  pause: null,
  menuOpen: false,
  popover: null,
  urlInput: null,
  start: null,
  stop: null,
  micSelect: null,
  peopleSelect: null,
  selectList: null,
  peopleChosen: false,
  editToggle: null,
  speakerField: null,
  applyAll: null,
};

const sameTargets = (a: Targets, b: Targets) =>
  (Object.keys(a) as (keyof Targets)[]).every((key) => a[key] === b[key]);

// The sidebar's foot with the app's real Transcription menu, beside the
// Transcript panel. Browser-only: loaded by ./index.tsx inside <BrowserOnly>.
export default function TranscriptionDemo({mode = 'video_conference'}: {mode?: DemoMeetingMode}) {
  const sessionId = mode === 'in_room' ? DEMO_IN_ROOM_SESSION_ID : DEMO_SESSION_ID;
  const {colorMode} = useColorMode();
  const accent = useAccent();
  const theme = useMemo(() => getTheme(colorMode, accent), [colorMode, accent]);
  const vars = useMemo(() => themeVars(colorMode, accent), [colorMode, accent]);
  // The menu reads the user's settings through React Query; the fake API
  // answers, but the client must exist.
  const [queryClient] = useState(() => new QueryClient());

  const [overlay, setOverlay] = useState<Overlay>('none');
  // Bumped to remount everything on reset: the menu, its pretend session
  // and the transcript.
  const [run, setRun] = useState(0);
  const [finished, setFinished] = useState(false);

  // All steps done: a beat to see the result, then the checkmark; reset the
  // demo behind it, then fade it away.
  useEffect(() => {
    if (!finished || overlay !== 'none') return;
    const timer = setTimeout(
      () => setOverlay('success'),
      mode === 'in_room' ? RENAMED_SETTLE_MS : SETTLE_MS,
    );
    return () => clearTimeout(timer);
  }, [finished, overlay, mode]);
  useEffect(() => {
    if (overlay === 'none') return;
    const timer =
      overlay === 'success'
        ? setTimeout(() => {
            setFinished(false);
            setRun((n) => n + 1);
            setOverlay('fading');
          }, SUCCESS_MS)
        : setTimeout(() => setOverlay('none'), FADE_MS);
    return () => clearTimeout(timer);
  }, [overlay]);

  const rootRef = useRef<HTMLDivElement>(null);
  const onFinished = useCallback(() => setFinished(true), []);
  // Worked out inside the session, drawn out here: inside Radix's Theme the
  // bubble would sit in its stacking context, under the menu's portal.
  const [step, setStep] = useState<GuideStep | null>(null);

  return (
    <div ref={rootRef} className={styles.root} style={vars as CSSProperties}>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider theme={theme}>
          <Theme appearance={colorMode} accentColor={ACCENTS[accent].radix} hasBackground={false}>
            <TranscriptionDemoProvider key={run} mode={mode} sessionId={sessionId}>
              <Session
                sessionId={sessionId}
                rootRef={rootRef}
                active={overlay === 'none'}
                onStep={setStep}
                onFinished={onFinished}
              />
            </TranscriptionDemoProvider>
          </Theme>
        </ThemeProvider>
      </QueryClientProvider>

      {overlay === 'none' && <Guide step={step} rootRef={rootRef} />}

      {overlay !== 'none' && (
        <div
          role="status"
          className={clsx(loginStyles.success, overlay === 'fading' && loginStyles.successOut)}>
          <svg className={loginStyles.check} viewBox="0 0 52 52" aria-hidden="true">
            <circle className={loginStyles.checkCircle} cx="26" cy="26" r="24" />
            <path className={loginStyles.checkMark} d="M15 27l7 7 15-16" />
          </svg>
          <span className={loginStyles.srOnly}>All done. The demo starts over.</span>
        </div>
      )}
    </div>
  );
}

/**
 * One run of the demo, inside the pretend session: the layout, the guide's
 * current step (handed up to be drawn), and the transcript following the
 * session's status.
 */
function Session({
  sessionId,
  rootRef,
  active,
  onStep,
  onFinished,
}: {
  sessionId: string;
  rootRef: RefObject<HTMLDivElement | null>;
  /** Off while the checkmark shows. */
  active: boolean;
  onStep: (step: GuideStep | null) => void;
  onFinished: () => void;
}) {
  const siteBase = useBaseUrl('/');
  const {status, paused, isDispatching, isStopping, mode, inRoomStatus, micId} =
    useTranscriptionDemo();
  const inRoom = mode === 'in_room';
  const live = inRoom ? inRoomStatus === 'recording' : status === 'transcribing';

  // In-room: recorded, stopped, and the first speaker named: done.
  const [recordedOnce, setRecordedOnce] = useState(false);
  useEffect(() => {
    if (inRoom && live) setRecordedOnce(true);
  }, [inRoom, live]);
  const inRoomDone = inRoom && recordedOnce && inRoomStatus === 'idle';
  // In-room: the speaker rename in the transcript panel, before or after Stop.
  const [renameStage, setRenameStage] = useState<RenameStage>('idle');

  // Pause, then resume, before stopping: the guide asks for both.
  const [pausedOnce, setPausedOnce] = useState(false);
  useEffect(() => {
    if (live && paused) setPausedOnce(true);
  }, [live, paused]);

  // Stopped after trying pause: done.
  useEffect(() => {
    if (status === 'stopped' && pausedOnce) onFinished();
  }, [status, pausedOnce, onFinished]);

  // The transcript only streams while the demo is on screen.
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting), {
      threshold: 0.2,
    });
    observer.observe(root);
    return () => observer.disconnect();
  }, [rootRef]);

  // Find the menu's parts as they come and go. The menu's popover renders
  // in a portal, so watch the whole page, not just the demo.
  const menuRef = useRef<HTMLDivElement>(null);
  const [targets, setTargets] = useState<Targets>(NO_TARGETS);
  useEffect(() => {
    const find = () => {
      const triggerWrap = menuRef.current?.firstElementChild ?? null;
      const buttons = triggerWrap ? [...triggerWrap.querySelectorAll('button')] : [];
      const menuOpen = triggerWrap?.getAttribute('data-state') === 'open';
      const popover = menuOpen ? document.querySelector('.rt-PopoverContent') : null;
      const next: Targets = {
        trigger: buttons[0] ?? null,
        pause: buttons.length > 1 ? buttons[buttons.length - 1] : null,
        menuOpen,
        popover,
        urlInput:
          popover?.querySelector<HTMLInputElement>(`input[placeholder="${URL_PLACEHOLDER}"]`) ??
          null,
        start: findButton(popover, 'Start Transcription'),
        stop: findButton(popover, 'Stop Transcription'),
        micSelect: null,
        peopleSelect: null,
        selectList: document.querySelector('.rt-SelectContent'),
        peopleChosen: false,
        editToggle: rootRef.current?.querySelector('[data-demo-rename="toggle"]') ?? null,
        speakerField: rootRef.current?.querySelector('[data-demo-rename="speaker"]') ?? null,
        applyAll: rootRef.current?.querySelector('[data-demo-rename="apply"]') ?? null,
      };
      next.micSelect =
        popover?.querySelector<HTMLElement>('[aria-labelledby="in-room-mic-label"]') ?? null;
      next.peopleSelect =
        popover?.querySelector<HTMLElement>('[aria-labelledby="in-room-speakers-label"]') ?? null;
      const people = next.peopleSelect?.textContent?.trim();
      next.peopleChosen = !!people && people !== PEOPLE_UNSET;
      setTargets((prev) => (sameTargets(prev, next) ? prev : next));
    };
    const observer = new MutationObserver(find);
    observer.observe(document.body, {
      subtree: true,
      childList: true,
      attributes: true,
      characterData: true,
      attributeFilter: ['data-state', 'disabled'],
    });
    find();
    return () => observer.disconnect();
  }, []);

  // Clicking (or typing in) the empty URL field pastes the sample link.
  // Not on focus: the menu focuses the field itself when it opens.
  const [urlFilled, setUrlFilled] = useState(false);
  useEffect(() => {
    const input = targets.urlInput;
    setUrlFilled(!!input?.value);
    if (!input) return;
    // The link is pasted for you, so keep phones' on-screen keyboard down:
    // it would resize the page and throw the demo's layout around. The
    // field still focuses, and a hardware keyboard still works.
    input.inputMode = 'none';
    const fill = (event: Event) => {
      if (input.value) return;
      event.preventDefault();
      paste(input, MEETING_URL);
      setUrlFilled(true);
    };
    input.addEventListener('click', fill);
    input.addEventListener('keydown', fill);
    return () => {
      input.removeEventListener('click', fill);
      input.removeEventListener('keydown', fill);
    };
  }, [targets.urlInput]);

  // In-room: finished once stopped and renamed. Stopped before anything
  // was said, there is nothing to rename, so that finishes too.
  const nothingToRename = inRoomDone && !targets.editToggle;
  useEffect(() => {
    if (!inRoomDone) return;
    if (renameStage === 'done') {
      onFinished();
      return;
    }
    if (!nothingToRename) return;
    const timer = setTimeout(onFinished, 800);
    return () => clearTimeout(timer);
  }, [inRoomDone, renameStage, nothingToRename, onFinished]);

  // In-room: the menu and its pickers' lists scale and slide as they open,
  // so anything measured inside them is off until they come to rest.
  const [menuAtRest, setMenuAtRest] = useState(false);
  useEffect(() => {
    setMenuAtRest(false);
    if (!targets.popover) return;
    const timer = setTimeout(() => setMenuAtRest(true), OPEN_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [targets.popover]);
  const [listAtRest, setListAtRest] = useState(false);
  useEffect(() => {
    setListAtRest(false);
    if (!targets.selectList) return;
    const timer = setTimeout(() => setListAtRest(true), OPEN_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [targets.selectList]);

  // The popover settles into place over a few frames after it opens or
  // changes, later still on a slow phone; re-place the bubble a few times.
  const [settle, setSettle] = useState(0);
  useEffect(() => {
    const timers = [60, 220, 500].map((ms) => setTimeout(() => setSettle((n) => n + 1), ms));
    return () => timers.forEach(clearTimeout);
  }, [targets, status, inRoomStatus, renameStage]);

  const step = useMemo((): GuideStep | null => {
    const press = window.matchMedia('(pointer: coarse)').matches ? 'Tap' : 'Click';
    const t = targets;
    // Nothing to do while the bot joins or leaves.
    if (settle < 0 || isDispatching || isStopping || status === 'joining') return null;
    if (inRoom) {
      if (inRoomStatus === 'starting') return null;
      if (live && t.menuOpen && t.stop) {
        return {target: t.stop, title: `${press} Stop Transcription`, sides: ['below', 'above', 'right']};
      }
      // Name the first speaker, while live or once stopped. Nothing to
      // point at until a line has finished, or while the name types itself.
      if ((live || inRoomDone) && renameStage !== 'done' && t.editToggle) {
        const beside: Side[] = ['left', 'below', 'above'];
        if (renameStage === 'idle') {
          return {target: t.editToggle, title: `${press} Edit to name the speakers`, sides: beside};
        }
        if (renameStage === 'editing') {
          return t.speakerField
            ? {target: t.speakerField, title: `${press} Speaker 1 to type their name`, sides: ['below', 'left', 'above']}
            : null;
        }
        if (renameStage === 'typed') {
          return t.applyAll ? {target: t.applyAll, title: `${press} Apply to all`, sides: beside} : null;
        }
        if (renameStage === 'applied') {
          return {target: t.editToggle, title: `${press} Done`, sides: beside};
        }
        return null;
      }
      if (inRoomDone) return null;
      if (live) {
        return t.trigger
          ? {target: t.trigger, title: `${press} Live to open the menu`, sides: ['right', 'above']}
          : null;
      }
      if (!t.menuOpen) {
        return t.trigger
          ? {target: t.trigger, title: `${press} Transcription`, sides: ['right', 'above']}
          : null;
      }
      if (!menuAtRest) return null;
      const micChosen = micId !== DEMO_DEFAULT_MIC;
      // A picker's list is open: point at the list itself.
      if (t.selectList) {
        if (!listAtRest) return null;
        return {
          target: t.selectList,
          title: micChosen ? 'Pick how many people will talk' : 'Pick the table microphone',
          sides: ['right', 'left', 'above', 'below'],
        };
      }
      if (!micChosen && t.micSelect) {
        return {target: t.micSelect, title: `${press} to choose a microphone`, sides: ['right', 'above', 'below']};
      }
      if (!t.peopleChosen && t.peopleSelect) {
        return {
          target: t.peopleSelect,
          title: `${press} to say how many people are speaking`,
          sides: ['right', 'above', 'below'],
        };
      }
      return t.start
        ? {target: t.start, title: `${press} Start Transcription`, sides: ['right', 'below', 'above']}
        : null;
    }
    // Something in the open menu. Beside it where there's room; on narrow
    // columns, right above or below the control itself (`narrow` says
    // which, so the bubble covers the part of the menu that matters least).
    const inMenu = (target: Element, title: string, narrow: Side[]): GuideStep =>
      window.matchMedia('(max-width: 720px)').matches
        ? {target, title, sides: narrow}
        : {target, title, sides: ['right', 'above', 'below']};

    if (live) {
      if (paused && t.pause) {
        return {
          target: t.pause,
          title: `${press} play to resume`,
          sides: ['right', 'above'],
        };
      }
      if (!pausedOnce && t.pause) {
        return {
          target: t.pause,
          title: `${press} pause, e.g. for a break`,
          sides: ['right', 'above'],
        };
      }
      if (t.menuOpen && t.stop) return inMenu(t.stop, `${press} Stop Transcription`, ['below', 'above']);
      return t.trigger
        ? {
            target: t.trigger,
            title: `${press} Live to open the menu`,
            sides: ['right', 'above'],
          }
        : null;
    }

    if (status === 'stopped' && pausedOnce) return null;
    if (!t.menuOpen) {
      return t.trigger
        ? {
            target: t.trigger,
            title: `${press} Transcription`,
            sides: ['right', 'above'],
          }
        : null;
    }
    if (t.urlInput && !urlFilled) return inMenu(t.urlInput, `${press} to paste a Zoom invite link`, ['above', 'below']);
    return t.start ? inMenu(t.start, `${press} Start Transcription`, ['below', 'above']) : null;
  }, [
    targets,
    settle,
    status,
    live,
    paused,
    pausedOnce,
    isDispatching,
    isStopping,
    urlFilled,
    inRoom,
    inRoomStatus,
    inRoomDone,
    renameStage,
    micId,
    menuAtRest,
    listAtRest,
  ]);
  useEffect(() => onStep(step), [step, onStep]);

  return (
    <div className={styles.app}>
      {/* ---------- Sidebar: a few cards, then the footer ---------- */}
      <aside className={styles.sidebar}>
        <div className={styles.list}>
          {VERSIONS.map((v, i) => (
            <VersionCard
              key={v.id}
              version={v}
              artistName={ARTIST}
              thumbnailUrl={thumbnailFor(v.name) && `${siteBase}${thumbnailFor(v.name)}`}
              selected={i === 0}
              inReview={i === 0}
            />
          ))}
        </div>
        <div className={uiStyles.footer}>
          <div ref={menuRef}>
            <TranscriptionMenu sessionId={sessionId} playlistId={DEMO_PLAYLIST_ID} />
          </div>
          <button type="button" className={styles.settings} tabIndex={-1}>
            <I.Settings size={16} />
            Settings
          </button>
        </div>
      </aside>

      {/* ---------- The Transcript panel ---------- */}
      <div className={styles.content}>
        <TranscriptFeed
          targetName={live || status === 'stopped' || inRoomDone ? IN_REVIEW.name : null}
          shown
          active={visible && active && live && !paused}
          resetKey={0}
          anonymous={inRoom}
          ended={inRoomDone}
          onRenameStage={inRoom ? setRenameStage : undefined}
        />
      </div>
    </div>
  );
}
