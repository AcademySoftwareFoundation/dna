import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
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
import {RecordingStatus} from '@dna-app/components/RecordingStatus';
import {VersionCard} from '@dna-app/components/VersionCard';
import {demoVersion, DEMO_SUBMITTER} from '../LiveLoginDemo/appMocks/entities';
import {DEMO_PLAYLISTS, thumbnailFor} from '../LiveLoginDemo/appMocks/playlists';
import {
  DEMO_RECORDING_SESSION_ID,
  RecordingDemoProvider,
  useRecordingDemo,
} from '../LiveLoginDemo/appMocks/recording';
import {ANNOTATIONS, ANNOTATION_BOX} from '../LiveUiDemo/annotations';
import {artistFor} from '../LiveUiDemo/data';
import {Guide, type GuideStep} from '../LiveUiDemo/Guide';
import * as I from '../LiveUiDemo/icons';
import {themeVars} from '../LiveUiDemo/themeVars';
// The success checkmark, shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
// The sidebar footer, from the UI demo.
import uiStyles from '../LiveUiDemo/styles.module.css';
// The frame, sidebar and Settings button, from the transcription demo.
import shared from '../LiveTranscriptionDemo/styles.module.css';
import styles from './styles.module.css';

/** none -> (last step) success -> fading -> none, with the demo reset. */
type Overlay = 'none' | 'success' | 'fading';

/** A beat to read "2 clips ready" before the checkmark. */
const SETTLE_MS = 1600;
/** How long the checkmark shows before the demo resets underneath it. */
const SUCCESS_MS = 1600;
/** Fade from the checkmark back to a fresh demo; matches the login demo's styles.successOut. */
const FADE_MS = 400;
/** How long DNA's menu takes to finish its opening animation. */
const OPEN_SETTLE_MS = 280;

/**
 * The still's own shape (static/img/demo/TST_010_0020.png is 816 x 416), as
 * the box the annotations are fitted to: they then sit over the picture
 * however the viewer letterboxes it.
 */
const STILL_BOX = {width: 100, height: (100 * 416) / 816};

/** The first few versions of the demos' current playlist; the first is in review. */
const VERSIONS = DEMO_PLAYLISTS[0].versions.slice(0, 2).map(demoVersion);
const IN_REVIEW = VERSIONS[0];

/** A button in `root` by its text, ignoring icons. */
function findButton(root: ParentNode | null, label: string): HTMLButtonElement | null {
  if (!root) return null;
  return (
    [...root.querySelectorAll('button')].find((button) => button.textContent?.trim() === label) ??
    null
  );
}

/** The parts of DNA's menu the guide points at; it renders in a portal outside the demo. */
interface Targets {
  /** The Recording button, or once recording the split button's main half. */
  trigger: HTMLButtonElement | null;
  /** The split button's pause / resume half, once recording. */
  pause: HTMLButtonElement | null;
  menuOpen: boolean;
  popover: Element | null;
  start: HTMLButtonElement | null;
  stop: HTMLButtonElement | null;
  /** The list of one of the menu's microphone pickers, while it is open. */
  selectList: Element | null;
}

const NO_TARGETS: Targets = {
  trigger: null,
  pause: null,
  menuOpen: false,
  popover: null,
  start: null,
  stop: null,
  selectList: null,
};

const sameTargets = (a: Targets, b: Targets) =>
  (Object.keys(a) as (keyof Targets)[]).every((key) => a[key] === b[key]);

// DNA's sidebar foot with the app's real Recording menu, beside a pretend RV
// window. Browser-only: loaded by ./index.tsx inside <BrowserOnly>.
export default function RecordingDemo() {
  const {colorMode} = useColorMode();
  const accent = useAccent();
  const theme = useMemo(() => getTheme(colorMode, accent), [colorMode, accent]);
  const vars = useMemo(() => themeVars(colorMode, accent), [colorMode, accent]);
  // The menu reads the user's settings through React Query; the fake API
  // answers, but the client must exist.
  const [queryClient] = useState(() => new QueryClient());

  const [overlay, setOverlay] = useState<Overlay>('none');
  // Bumped to remount everything on reset: the menu and the pretend RV.
  const [run, setRun] = useState(0);
  const [finished, setFinished] = useState(false);

  // All steps done: a beat to see the clips ready, then the checkmark; reset
  // the demo behind it, then fade it away.
  useEffect(() => {
    if (!finished || overlay !== 'none') return;
    const timer = setTimeout(() => setOverlay('success'), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [finished, overlay]);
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
    <div ref={rootRef} className={shared.root} style={vars as CSSProperties}>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider theme={theme}>
          <Theme appearance={colorMode} accentColor={ACCENTS[accent].radix} hasBackground={false}>
            <RecordingDemoProvider key={run}>
              <Session onStep={setStep} onFinished={onFinished} />
            </RecordingDemoProvider>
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
 * One run of the demo: DNA's sidebar on the left, the pretend RV on the
 * right, and the guide's current step (handed up to be drawn).
 */
function Session({
  onStep,
  onFinished,
}: {
  onStep: (step: GuideStep | null) => void;
  onFinished: () => void;
}) {
  const siteBase = useBaseUrl('/');
  const {rvAllowed, setRvAllowed, phase, paused, pending, recordings, finished, localMic, audio} =
    useRecordingDemo();
  const recording = phase === 'recording';

  useEffect(() => {
    if (finished) onFinished();
  }, [finished, onFinished]);

  // Pause, then resume, before stopping: the guide asks for both.
  const [pausedOnce, setPausedOnce] = useState(false);
  useEffect(() => {
    if (paused) setPausedOnce(true);
  }, [paused]);

  // RV's DNA menu, and the parts of it the guide points at.
  const [rvMenuOpen, setRvMenuOpen] = useState(false);
  const [rvTitle, setRvTitle] = useState<HTMLButtonElement | null>(null);
  const [rvAllow, setRvAllow] = useState<HTMLButtonElement | null>(null);
  const rvMenuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!rvMenuOpen) return;
    const close = (event: PointerEvent) => {
      if (!rvMenuRef.current?.contains(event.target as Node)) setRvMenuOpen(false);
    };
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, [rvMenuOpen]);

  // Find the parts of DNA's menu as they come and go. Its popover renders in
  // a portal, so watch the whole page, not just the demo.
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
        start: findButton(popover, 'Start Recording'),
        stop: findButton(popover, 'Stop Recording'),
        selectList: document.querySelector('.rt-SelectContent'),
      };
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

  // The menu scales and slides as it opens, so anything measured inside it
  // is off until it comes to rest.
  const [menuAtRest, setMenuAtRest] = useState(false);
  useEffect(() => {
    setMenuAtRest(false);
    if (!targets.popover) return;
    const timer = setTimeout(() => setMenuAtRest(true), OPEN_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [targets.popover]);

  // The popover settles into place over a few frames after it opens or
  // changes; re-place the bubble a few times.
  const [settle, setSettle] = useState(0);
  useEffect(() => {
    const timers = [60, 220, 500].map((ms) => setTimeout(() => setSettle((n) => n + 1), ms));
    return () => timers.forEach(clearTimeout);
  }, [targets, phase, paused, rvMenuOpen, rvAllowed]);

  const step = useMemo((): GuideStep | null => {
    const press = window.matchMedia('(pointer: coarse)').matches ? 'Tap' : 'Click';
    const t = targets;
    // Nothing to do while RV answers, sends the file, or DNA cuts it.
    if (settle < 0 || pending || finished || phase === 'uploading') return null;
    if (recordings.some((r) => r.state === 'segmenting')) return null;
    // Local: this computer's microphone is starting, before RV is asked.
    if (!recording && localMic !== 'idle') return null;
    // A microphone picker is open: its list covers the menu, and the guide
    // would sit on top of the list.
    if (t.selectList) return null;

    // First, in RV: let DNA run the recording.
    if (!rvAllowed) {
      if (!rvMenuOpen) {
        return rvTitle
          ? {target: rvTitle, title: `In RV, ${press.toLowerCase()} the DNA menu`, sides: ['below', 'left']}
          : null;
      }
      return rvAllow
        ? {
            target: rvAllow,
            title: `${press} Let DNA Start and Stop Recording`,
            sides: ['left', 'below', 'above'],
          }
        : null;
    }
    // RV's menu left open: nothing in it to do.
    if (rvMenuOpen) return null;

    if (recording) {
      if (!pausedOnce && t.pause) {
        return {target: t.pause, title: `${press} pause, e.g. for a break`, sides: ['right', 'above']};
      }
      if (t.menuOpen && t.stop) {
        if (!menuAtRest) return null;
        return {target: t.stop, title: `${press} Stop Recording`, sides: ['right', 'below', 'above']};
      }
      return t.trigger
        ? {target: t.trigger, title: `${press} Recording to open the menu`, sides: ['right', 'above']}
        : null;
    }
    if (paused) {
      return t.pause
        ? {target: t.pause, title: `${press} play to resume`, sides: ['right', 'above']}
        : null;
    }
    if (!t.menuOpen) {
      return t.trigger
        ? {target: t.trigger, title: `Now in DNA, ${press.toLowerCase()} Recording`, sides: ['right', 'above']}
        : null;
    }
    if (!menuAtRest) return null;
    return t.start
      ? {target: t.start, title: `${press} Start Recording`, sides: ['right', 'below', 'above']}
      : null;
  }, [
    targets,
    settle,
    pending,
    finished,
    phase,
    recordings,
    rvAllowed,
    rvMenuOpen,
    rvTitle,
    rvAllow,
    recording,
    paused,
    pausedOnce,
    menuAtRest,
    localMic,
  ]);
  useEffect(() => onStep(step), [step, onStep]);

  const still = thumbnailFor(IN_REVIEW.name);

  return (
    <div className={clsx(shared.app, styles.app)}>
      {/* ---------- DNA: a couple of cards, then the footer ---------- */}
      <aside className={clsx(shared.sidebar, styles.sidebar)}>
        <div className={styles.appName}>DNA</div>
        <div className={shared.list}>
          {VERSIONS.map((v, i) => (
            <VersionCard
              key={v.id}
              version={v}
              artistName={artistFor(v.name)}
              thumbnailUrl={thumbnailFor(v.name) && `${siteBase}${thumbnailFor(v.name)}`}
              selected={i === 0}
              inReview={i === 0}
            />
          ))}
        </div>
        <div className={uiStyles.footer}>
          <div ref={menuRef}>
            <RecordingStatus sessionId={DEMO_RECORDING_SESSION_ID} />
          </div>
          <button type="button" className={shared.settings} tabIndex={-1}>
            <I.Settings size={16} />
            Settings
          </button>
        </div>
      </aside>

      {/* ---------- RV: its menu bar, and the version on screen ---------- */}
      <div className={styles.rv}>
        <div className={styles.rvMenuBar}>
          <span className={styles.rvApp}>RV</span>
          {/* RV's own menus: whichever don't fit drop out whole, so the DNA
              menu after them is never pushed off the edge. */}
          <div className={styles.rvOtherMenus} aria-hidden="true">
            {['File', 'Edit', 'Control', 'Tools', 'Audio', 'Image', 'View'].map((name) => (
              <span key={name} className={styles.rvMenuName}>
                {name}
              </span>
            ))}
          </div>
          <div ref={rvMenuRef} className={styles.rvMenuWrap}>
            <button
              ref={setRvTitle}
              type="button"
              className={clsx(styles.rvMenuName, styles.rvMenuTitle, rvMenuOpen && styles.rvMenuTitleOpen)}
              aria-haspopup="menu"
              aria-expanded={rvMenuOpen}
              onClick={() => setRvMenuOpen((open) => !open)}>
              {recording ? (
                <>
                  DNA <span className={styles.rec}>● REC</span>
                </>
              ) : (
                'DNA'
              )}
            </button>
            {rvMenuOpen && (
              <div className={styles.rvMenu} role="menu" aria-label="DNA">
                <RvItem disabled>Signed in as {DEMO_SUBMITTER.email}</RvItem>
                <RvItem disabled>Playlist: {DEMO_PLAYLISTS[0].code}</RvItem>
                <RvItem inert>Sign Out</RvItem>
                <RvItem inert>Choose session...</RvItem>
                <RvItem inert>Switch show/playlist...</RvItem>
                <div className={styles.rvSeparator} role="separator" />
                {recording && (
                  <>
                    <RvItem disabled>Recording for DNA</RvItem>
                    <RvItem disabled>
                      Microphone: {audio === 'live' ? 'from DNA' : 'recording and transcribing'}
                    </RvItem>
                  </>
                )}
                <button
                  ref={setRvAllow}
                  type="button"
                  role="menuitemcheckbox"
                  aria-checked={rvAllowed}
                  className={styles.rvItem}
                  onClick={() => {
                    setRvAllowed(!rvAllowed);
                    setRvMenuOpen(false);
                  }}>
                  <span className={styles.rvTick}>{rvAllowed ? '✓' : ''}</span>
                  Let DNA Start and Stop Recording
                </button>
                {rvAllowed && <RvItem disabled>DNA control: connected</RvItem>}
                <div className={styles.rvSeparator} role="separator" />
                <RvItem inert>Set DNA URL...</RvItem>
                <RvItem inert>Debug mode</RvItem>
              </div>
            )}
          </div>
        </div>
        <div className={styles.rvViewer}>
          {still && <img className={styles.rvImage} src={`${siteBase}${still}`} alt="" />}
          {/* While recording, the review is live: someone draws on the
              picture, a different note after a pause. Remounted for each
              recording, so each is drawn in afresh. */}
          {still && recording && (
            <svg
              key={recordings.length}
              className={styles.rvAnnotation}
              viewBox={`0 0 ${STILL_BOX.width} ${STILL_BOX.height}`}
              aria-hidden="true">
              <g transform={`scale(1 ${STILL_BOX.height / ANNOTATION_BOX.height})`}>
                {ANNOTATIONS[(recordings.length - 1) % ANNOTATIONS.length]}
              </g>
            </svg>
          )}
          <span className={styles.rvSource}>{IN_REVIEW.name}</span>
        </div>
      </div>
    </div>
  );
}

/** A line of RV's DNA menu that the demo doesn't act on. */
function RvItem({
  children,
  disabled = false,
  inert = false,
}: {
  children: ReactNode;
  /** Greyed out in RV too: a status line. */
  disabled?: boolean;
  /** Works in RV, but not part of this demo. */
  inert?: boolean;
}) {
  return (
    <div
      role="menuitem"
      aria-disabled={disabled || inert}
      className={clsx(styles.rvItem, disabled && styles.rvItemDisabled, inert && styles.rvItemInert)}>
      <span className={styles.rvTick} />
      {children}
    </div>
  );
}
