import {useEffect, useMemo, useRef, useState, type CSSProperties} from 'react';
import clsx from 'clsx';
import {ChevronDown, MoreVertical} from 'lucide-react';
import {Avatar, Badge, Button, Checkbox, Theme} from '@radix-ui/themes';
import '@radix-ui/themes/styles.css';
import useBaseUrl from '@docusaurus/useBaseUrl';
import {useColorMode} from '@docusaurus/theme-common';
import {useAccent} from '@site/src/accent';
import {ACCENTS} from '@dna-app/styles/theme';
import {thumbnailFor} from '../LiveLoginDemo/appMocks/playlists';
import {TRANSCRIPTS} from '../LiveInReviewDemo/transcripts';
import {ANNOTATIONS} from '../LiveUiDemo/annotations';
import {NOTE_TO, artistFor} from '../LiveUiDemo/data';
import {Guide, type GuideStep} from '../LiveUiDemo/Guide';
import * as I from '../LiveUiDemo/icons';
import {themeVars} from '../LiveUiDemo/themeVars';
// The success checkmark, shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
// The notes box (chips, editor, toolbar), from the UI demo.
import uiStyles from '../LiveUiDemo/styles.module.css';
import styles from './styles.module.css';

const VERSION_NAME = 'TST_010_0020_anim_v060';
/** The version's submitter, as in the other demos. */
const SUBMITTER = artistFor(VERSION_NAME);
/** Who wrote the note: the dialog titles it "<name>'s Note". */
const NOTE_OWNER = 'Dennis';

/** The review it's from: evals/20260620/dataset/transcripts. */
const TRANSCRIPT = TRANSCRIPTS.find((t) => t.shot === 'TST_010_0020') ?? TRANSCRIPTS[0];
const SPEAKERS = new Set(TRANSCRIPT.lines.map((l) => l.speaker)).size;

/** A shot the note mentions but doesn't link, for Note QC to catch; Fix links it. */
const MENTIONED_SHOT = 'TST_010_0010';

/** The note (edited from evals/20260620/dataset/notes/TST_010_0020_ref.txt), plus a mention of that shot. */
const NOTE_LINES = [
  'Candlelit surroundings are good. Want to read the candles and shelves, but not see the back wall.',
  'Rifle handling is looking stiff. Need movement. Have him shift his weight as he lifts it.',
  `Lose the spec on the jacket, should read as worn leather, not wet. Match the jacket in ${MENTIONED_SHOT}.`,
];

/** The version's recording clips: it came into review twice in the review. */
const CLIPS = [
  {name: `${VERSION_NAME}_recording_clip01`, length: '0:24', playhead: 0.3},
  {name: `${VERSION_NAME}_recording_clip02`, length: '0:19', playhead: 0.7},
];

const CLIPS_LENGTH = '0:43';

/** The project's version statuses, and the version's current one. */
const STATUSES = ['Approved', 'Viewed', 'Pending Review', 'Final'];
const CURRENT_STATUS = 'Approved';

/** After Publish, before the checkmark. */
const SETTLE_MS = 500;
/** How long the checkmark shows before the demo resets underneath it. */
const SUCCESS_MS = 1600;
/** Fade from the checkmark back to a fresh demo; matches the login demo's styles.successOut. */
const FADE_MS = 400;

/**
 * Which walkthrough the guide gives. 'publish': each checkbox off and back
 * on, then Publish, with Note QC already passing. 'qc': open the Note QC
 * warning, Fix, Apply, then Publish.
 */
export type PublishDemoMode = 'publish' | 'qc';

/** The checkboxes the publish walkthrough visits, in order: each off, then on. */
const BOXES = ['status', 'note', 'transcript', 'recording'] as const;
type Box = (typeof BOXES)[number];

type Phase = 'boxes' | 'openQc' | 'fix' | 'apply' | 'publish' | 'done';
const firstPhase = (mode: PublishDemoMode): Phase => (mode === 'qc' ? 'openQc' : 'boxes');
/** none -> (done) success -> fading -> none, with the demo reset. */
type Overlay = 'none' | 'success' | 'fading';

/**
 * The Publish Notes dialog (frontend PublishNotesDialog: VersionPublishCard,
 * the Note QC pill and its Apply QC suggestion dialog) for one version, in
 * the app's default terminology. Everything opens inside the demo rather
 * than over the page. Browser-only: loaded by ./index.tsx inside
 * <BrowserOnly>.
 */
export default function PublishDemo({mode = 'publish'}: {mode?: PublishDemoMode}) {
  const {colorMode} = useColorMode();
  const accent = useAccent();
  const vars = useMemo(() => themeVars(colorMode, accent), [colorMode, accent]);
  const siteBase = useBaseUrl('/');

  const [status, setStatus] = useState('Viewed');
  const [statusChecked, setStatusChecked] = useState(true);
  const [noteChecked, setNoteChecked] = useState(true);
  const [transcriptChecked, setTranscriptChecked] = useState(true);
  const [recordingChecked, setRecordingChecked] = useState(true);
  const [transcriptShown, setTranscriptShown] = useState(false);
  const [phase, setPhase] = useState<Phase>(firstPhase(mode));
  /** In 'boxes': two steps per checkbox, off (even) then on (odd). */
  const [boxStep, setBoxStep] = useState(0);
  const [overlay, setOverlay] = useState<Overlay>('none');

  const statusChanged = status !== CURRENT_STATUS;
  // The publish walkthrough starts with the note already passing Note QC.
  const fixed = mode === 'publish' || phase === 'publish' || phase === 'done';
  const qcOpen = phase === 'fix';
  const diffOpen = phase === 'apply';
  const selectedCount = (noteChecked ? 1 : 0) + (statusChanged && statusChecked ? 1 : 0);

  // A checkbox change moves the guide on when it is the one being asked for.
  const toggleBox = (box: Box, checked: boolean) => {
    (box === 'status'
      ? setStatusChecked
      : box === 'note'
        ? setNoteChecked
        : box === 'transcript'
          ? setTranscriptChecked
          : setRecordingChecked)(checked);
    if (phase !== 'boxes' || BOXES[boxStep >> 1] !== box || checked !== (boxStep % 2 === 1)) return;
    if (boxStep + 1 < BOXES.length * 2) setBoxStep(boxStep + 1);
    else setPhase('publish');
  };
  // With the status set back to its current value there is nothing to
  // check or uncheck, so the guide skips that box.
  useEffect(() => {
    if (phase === 'boxes' && boxStep < 2 && !statusChanged) setBoxStep(2);
  }, [phase, boxStep, statusChanged]);
  // The pill opens its check list in the Note QC walkthrough; once fixed, it
  // does nothing.
  const togglePill = () => {
    if (phase === 'openQc') setPhase('fix');
    else if (phase === 'fix') setPhase('openQc');
  };

  // Done: a beat, then the checkmark; reset the demo behind it, then fade
  // it away.
  useEffect(() => {
    if (phase !== 'done' || overlay !== 'none') return;
    const timer = setTimeout(() => setOverlay('success'), SETTLE_MS);
    return () => clearTimeout(timer);
  }, [phase, overlay]);
  useEffect(() => {
    if (overlay === 'none') return;
    const timer =
      overlay === 'success'
        ? setTimeout(() => {
            setStatus('Viewed');
            setStatusChecked(true);
            setNoteChecked(true);
            setTranscriptChecked(true);
            setRecordingChecked(true);
            setTranscriptShown(false);
            setPhase(firstPhase(mode));
            setBoxStep(0);
            setOverlay('fading');
          }, SUCCESS_MS)
        : setTimeout(() => setOverlay('none'), FADE_MS);
    return () => clearTimeout(timer);
  }, [overlay, mode]);

  const rootRef = useRef<HTMLDivElement>(null);
  const statusBoxRef = useRef<HTMLButtonElement>(null);
  const noteBoxRef = useRef<HTMLButtonElement>(null);
  const transcriptBoxRef = useRef<HTMLButtonElement>(null);
  const recordingBoxRef = useRef<HTMLButtonElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const pillRef = useRef<HTMLButtonElement>(null);
  const fixRef = useRef<HTMLButtonElement>(null);
  const applyRef = useRef<HTMLButtonElement>(null);
  const publishRef = useRef<HTMLButtonElement>(null);
  const [step, setStep] = useState<GuideStep | null>(null);
  useEffect(() => {
    const press = window.matchMedia('(pointer: coarse)').matches ? 'Tap' : 'Click';
    const at = (el: Element | null, title: string, sides: GuideStep['sides']) =>
      el ? {target: el, title, sides} : null;
    const box = BOXES[boxStep >> 1];
    const boxRef =
      box === 'status'
        ? statusBoxRef
        : box === 'note'
          ? noteBoxRef
          : box === 'transcript'
            ? transcriptBoxRef
            : recordingBoxRef;
    // The recording is the card's last row: bring it into the dialog's view
    // (not the page's) before the guide points at it.
    if (phase === 'boxes' && box === 'recording' && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }
    setStep(
      phase === 'boxes'
        ? // Above, not beside: to the right it would cover the row's label.
          at(
            boxRef.current,
            boxStep % 2 === 0
              ? `Uncheck to leave the ${box} out`
              : `${press} to include it again`,
            ['above', 'right'],
          )
        : phase === 'openQc'
          ? at(pillRef.current, `${press} the Note QC warning`, ['below', 'right'])
          : phase === 'fix'
            ? at(fixRef.current, `${press} Fix`, ['left', 'below'])
            : phase === 'apply'
              ? at(applyRef.current, `${press} Apply to draft`, ['above', 'left'])
              : phase === 'publish'
                ? at(publishRef.current, `${press} Publish to finish`, ['above', 'left'])
                : null,
    );
  }, [phase, boxStep]);

  return (
    <div ref={rootRef} className={styles.root} style={vars as CSSProperties}>
      <Theme appearance={colorMode} accentColor={ACCENTS[accent].radix} hasBackground={false}>
        <div className={styles.dialog}>
          {/* ---------- Header ---------- */}
          <div className={styles.header}>
            <h2 className={styles.title}>Publish Notes</h2>
            <span className={styles.iconButton} aria-hidden="true">
              <MoreVertical size={18} />
            </span>
          </div>

          {/* ---------- One version's card ---------- */}
          <div ref={bodyRef} className={styles.body}>
            <div className={styles.card}>
              <div className={styles.cardHeader}>
                <div className={styles.thumb}>
                  <img src={`${siteBase}${thumbnailFor(VERSION_NAME)}`} alt="" />
                </div>
                <div className={styles.cardHeading}>
                  <span className={styles.versionName}>{VERSION_NAME}</span>
                  <span className={styles.submitter}>
                    <Avatar fallback={SUBMITTER[0]} size="1" radius="full" variant="solid" color="indigo" />
                    {SUBMITTER}
                  </span>
                </div>
              </div>

              <div className={styles.rows}>
                {/* Version status */}
                <div className={styles.row}>
                  <Checkbox
                    ref={statusBoxRef}
                    aria-label="Apply version status"
                    checked={statusChanged && statusChecked}
                    disabled={!statusChanged}
                    onCheckedChange={(c) => toggleBox('status', c === true)}
                  />
                  <span className={clsx(styles.rowLabel, !statusChanged && styles.muted)}>
                    Version Status
                  </span>
                  <span className={styles.selectWrap}>
                    <select
                      className={styles.select}
                      value={status}
                      onChange={(e) => setStatus(e.target.value)}
                      aria-label="Version status">
                      {STATUSES.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                    <ChevronDown size={12} className={styles.selectIcon} />
                  </span>
                  <span className={styles.hint}>
                    {statusChanged ? `was ${CURRENT_STATUS}` : 'No change'}
                  </span>
                </div>

                {/* The note, with its Note QC pill */}
                <div className={styles.row}>
                  <Checkbox
                    ref={noteBoxRef}
                    aria-label={`Select ${NOTE_OWNER}'s Note`}
                    checked={noteChecked}
                    onCheckedChange={(c) => toggleBox('note', c === true)}
                  />
                  <span className={styles.rowLabel}>{NOTE_OWNER}'s Note</span>
                  <Badge color="blue" variant="soft" size="1">
                    Draft
                  </Badge>
                  <span className={styles.pillWrap}>
                    <button
                      ref={pillRef}
                      type="button"
                      className={clsx(styles.pill, fixed ? styles.pillOk : styles.pillWarn)}
                      aria-label="Note QC status"
                      aria-expanded={qcOpen}
                      onClick={togglePill}>
                      <span className={styles.pillText}>
                        {fixed ? 'Note QC: All checks pass' : `Note QC: ${MENTIONED_SHOT} isn't linked`}
                      </span>
                      <ChevronDown size={14} />
                    </button>
                    {qcOpen && (
                      <div className={styles.popover} role="dialog" aria-label="Note QC">
                        <span className={styles.popoverTitle}>Note QC</span>
                        <div className={styles.check}>
                          <span className={styles.checkName}>
                            Link mentioned shots <span className={styles.warning}>Warning</span>
                          </span>
                          <span className={styles.checkIssue}>
                            The note mentions {MENTIONED_SHOT} but doesn't link it. Suggested: add it
                            to Links.
                          </span>
                          <div className={styles.checkActions}>
                            <Button variant="ghost" size="1" onClick={() => setPhase('openQc')}>
                              Ignore
                            </Button>
                            <Button ref={fixRef} size="1" onClick={() => setPhase('apply')}>
                              Fix
                            </Button>
                          </div>
                        </div>
                      </div>
                    )}
                  </span>
                </div>

                <div className={clsx(styles.note, !noteChecked && styles.excluded)}>
                  <div className={clsx(uiStyles.chips, styles.chips)}>
                    <span className={uiStyles.chip}>
                      To:
                      <Badge color="blue" size="2">
                        <I.User size={12} />
                        {NOTE_TO}
                      </Badge>
                    </span>
                    <span className={clsx(uiStyles.chip, styles.linksChip)}>
                      Links:
                      <Badge color="orange" size="2">
                        <I.Layers size={12} />
                        <span className={uiStyles.badgeText}>{VERSION_NAME}</span>
                      </Badge>
                      {fixed && (
                        <Badge color="orange" size="2">
                          <I.Layers size={12} />
                          <span className={uiStyles.badgeText}>{MENTIONED_SHOT}</span>
                        </Badge>
                      )}
                    </span>
                  </div>
                  <div className={uiStyles.editorBox}>
                    <div className={clsx(uiStyles.editorArea, styles.editorArea)}>
                      <ul className={uiStyles.noteList}>
                        {NOTE_LINES.map((line) => (
                          <li key={line}>{line}</li>
                        ))}
                      </ul>
                    </div>
                  </div>
                </div>

                {/* Transcript */}
                <div className={clsx(styles.row, styles.transcriptRow)}>
                  <Checkbox
                    ref={transcriptBoxRef}
                    aria-label="Include transcript"
                    checked={transcriptChecked}
                    onCheckedChange={(c) => toggleBox('transcript', c === true)}
                  />
                  <span className={styles.rowLabel}>Transcript</span>
                  <span className={styles.hint}>{SPEAKERS} speakers</span>
                  <button
                    type="button"
                    className={styles.toggle}
                    onClick={() => setTranscriptShown((v) => !v)}>
                    {transcriptShown ? 'Hide' : 'Show'}
                  </button>
                </div>
                {transcriptShown && (
                  <div className={styles.transcript}>
                    {TRANSCRIPT.lines.map((line, i) => {
                      const showSpeaker =
                        i === 0 || TRANSCRIPT.lines[i - 1].speaker !== line.speaker;
                      return (
                        <div key={i} className={clsx(showSpeaker && styles.segmentFirst)}>
                          {showSpeaker && <span className={styles.speaker}>{line.speaker}</span>}
                          <p className={styles.segmentText}>{line.text}</p>
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Recording: the version's clips from the review */}
                <div className={styles.row}>
                  <Checkbox
                    ref={recordingBoxRef}
                    aria-label="Include recording"
                    checked={recordingChecked}
                    onCheckedChange={(c) => toggleBox('recording', c === true)}
                  />
                  <span className={styles.rowLabel}>Recording</span>
                  <span className={styles.hint}>
                    {CLIPS.length} clips, {CLIPS_LENGTH}
                  </span>
                </div>
                <ul
                  className={clsx(styles.clips, !recordingChecked && styles.excluded)}
                  aria-label="Recording clips">
                  {CLIPS.map((clip, index) => (
                    <li key={clip.name} className={styles.clip} title={clip.name}>
                      {/* A frame of the recording: RV's window, with what
                          was drawn on the picture. */}
                      <span className={styles.clipFrame}>
                        <span className={styles.clipMenuBar}>
                          <b>RV</b>
                          <i />
                          <i />
                          <i />
                          <i />
                          <em>DNA ● REC</em>
                        </span>
                        <span className={styles.clipViewer}>
                          <img src={`${siteBase}${thumbnailFor(VERSION_NAME)}`} alt="" />
                          <svg
                            className={styles.clipAnnotation}
                            viewBox="0 0 100 56"
                            preserveAspectRatio="none"
                            aria-hidden="true">
                            {ANNOTATIONS[index % ANNOTATIONS.length]}
                          </svg>
                        </span>
                        <span className={styles.clipTimeline}>
                          <span style={{width: `${clip.playhead * 100}%`}} />
                        </span>
                        <span className={styles.clipLength}>{clip.length}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>

          {/* ---------- Footer ---------- */}
          <div className={styles.footer}>
            <Button variant="soft" color="gray" tabIndex={-1}>
              Close
            </Button>
            <Button
              ref={publishRef}
              disabled={selectedCount === 0}
              onClick={() => phase === 'publish' && setPhase('done')}>
              Publish
            </Button>
          </div>

          {/* ---------- Apply QC suggestion, inside the demo ---------- */}
          {diffOpen && (
            <div className={styles.backdrop}>
              <div className={styles.diff} role="dialog" aria-labelledby="qc-diff-title">
                <h3 id="qc-diff-title" className={styles.diffTitle}>
                  Apply QC suggestion
                </h3>
                <p className={styles.diffDescription}>
                  Review the suggested changes before updating your draft.
                </p>
                <span className={styles.diffField}>Links</span>
                <div className={styles.diffColumns}>
                  <div>
                    <span className={styles.diffLabel}>Current</span>
                    <p className={styles.diffText}>{VERSION_NAME}</p>
                  </div>
                  <div>
                    <span className={styles.diffLabel}>Suggested</span>
                    <p className={styles.diffText}>
                      {VERSION_NAME}, <ins>{MENTIONED_SHOT}</ins>
                    </p>
                  </div>
                </div>
                <p className={styles.diffHint}>Only fields listed above are updated when you apply.</p>
                <div className={styles.diffActions}>
                  <Button variant="soft" color="gray" onClick={() => setPhase('openQc')}>
                    Cancel
                  </Button>
                  <Button ref={applyRef} onClick={() => setPhase('publish')}>
                    Apply to draft
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
      </Theme>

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
