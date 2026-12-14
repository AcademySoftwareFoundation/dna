import {useEffect, useRef, useState} from 'react';
import clsx from 'clsx';
import {Check, Pencil, Users} from 'lucide-react';
import * as I from '../LiveUiDemo/icons';
import uiStyles from '../LiveUiDemo/styles.module.css';
import {TRANSCRIPTS} from './transcripts';
import styles from './styles.module.css';

/** Pause after a word, and the longer one after a sentence ends. */
const WORD_MS = 140;
const SENTENCE_MS = 550;

/** Renaming a speaker: one key press of the name typing itself out. */
const TYPE_MS = 90;

/**
 * Where the in-room demo's speaker rename has got to: Edit clicked, the
 * name typing itself into the first speaker's field, typed, applied to
 * every line from that voice, and Done.
 */
export type RenameStage = 'idle' | 'editing' | 'typing' | 'typed' | 'applied' | 'done';

const endsSentence = (word: string) => /[.!?…]["')]?$/.test(word);

interface Cursor {
  /** Index into TRANSCRIPTS. */
  transcript: number;
  line: number;
  word: number;
}

/** A transcript line as it arrives: the app's segment, with its timestamp. */
interface Segment {
  speaker: string;
  text: string;
  time: string;
  /** Still being spoken: the app shows these italic until they complete. */
  pending: boolean;
}

const timeNow = () => new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});

/**
 * The app's Transcript tab, live. Streams one of the eval transcripts word
 * by word to whichever version is in review: that version's own shot's
 * review, or the next in the cycle if it has none. When in-review moves, the
 * current sentence finishes first, then the list clears and the new
 * version's transcript streams; a transcript that runs
 * out just stops until the next switch. Idle while nothing is in review, or
 * while `active` is off (demo off screen, or showing its checkmark).
 *
 * The stream belongs to the in-review version, so it's only shown while
 * that version is the one on screen; on any other version the tab shows no
 * segments, and the stream carries on behind it.
 *
 * With `loop` on, a transcript that runs out starts the next one instead of
 * stopping, so the feed streams for as long as it's active (the homepage).
 */
export function TranscriptFeed({
  targetName,
  shown,
  active,
  resetKey,
  loop = false,
  allTabs = false,
  statusDot = true,
  anonymous = false,
  ended = false,
  onRenameStage,
}: {
  /** The in-review version's name, or null for none. */
  targetName: string | null;
  /** The version on screen is the one in review. */
  shown: boolean;
  active: boolean;
  /** Bumped when the demo resets, to start over. */
  resetKey: number;
  /** Roll on to the next transcript when one runs out. */
  loop?: boolean;
  /** Show the app's full tab strip (AI Assistant beside Transcript). */
  allTabs?: boolean;
  /** Show the connection dot beside the status text. */
  statusDot?: boolean;
  /**
   * Label voices as in-room transcription does: "Speaker 1", "Speaker 2" in
   * order of first appearance, and plain "Speaker" while a line is spoken.
   */
  anonymous?: boolean;
  /** The recording has stopped: the line being spoken is kept as it stands. */
  ended?: boolean;
  /**
   * With `anonymous`: offer the app's Edit mode, where clicking the first
   * speaker's name types out who it is and Apply to all renames that voice
   * everywhere. Reports each stage, for a guide to follow.
   */
  onRenameStage?: (stage: RenameStage) => void;
}) {
  // What the feed is currently streaming to, and where it is in the text.
  const [streamingTo, setStreamingTo] = useState<string | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const cursorRef = useRef<Cursor | null>(null);
  const lastWordRef = useRef('');
  // Which transcript the next switch starts; cycles through them all.
  const nextTranscriptRef = useRef(0);
  const [finished, setFinished] = useState(false);

  const [stage, setStage] = useState<RenameStage>('idle');
  /** How much of the first speaker's name has typed itself in. */
  const [typed, setTyped] = useState(0);
  /** Apply to all has been clicked: the name sticks, in and out of Edit mode. */
  const [renamed, setRenamed] = useState(false);
  useEffect(() => onRenameStage?.(stage), [stage, onRenameStage]);

  useEffect(() => {
    setStage('idle');
    setTyped(0);
    setRenamed(false);
    setStreamingTo(null);
    setSegments([]);
    cursorRef.current = null;
    lastWordRef.current = '';
    nextTranscriptRef.current = 0;
    setFinished(false);
  }, [resetKey]);

  useEffect(() => {
    if (!active) return;
    let timer: ReturnType<typeof setTimeout>;

    const start = (name: string, rollOn = false) => {
      // The version's own shot's review if there is one (unless rolling on
      // after it ran out), else the next in the cycle.
      const own = rollOn ? -1 : TRANSCRIPTS.findIndex((t) => name.startsWith(`${t.shot}_`));
      const transcript = own === -1 ? nextTranscriptRef.current : own;
      nextTranscriptRef.current = (transcript + 1) % TRANSCRIPTS.length;
      cursorRef.current = {transcript, line: 0, word: 0};
      lastWordRef.current = '';
      setStreamingTo(name);
      setSegments([]);
      setFinished(false);
    };

    const tick = () => {
      const cursor = cursorRef.current;
      // Only switch (or stop) between sentences, so none is left hanging.
      const atBoundary = !cursor || cursor.word === 0 || endsSentence(lastWordRef.current);
      if (targetName !== streamingTo && atBoundary) {
        if (targetName === null) {
          cursorRef.current = null;
          setStreamingTo(null);
          setSegments([]);
        } else {
          start(targetName);
        }
        timer = setTimeout(tick, WORD_MS);
        return;
      }
      if (!cursor) return;

      const transcript = TRANSCRIPTS[cursor.transcript];
      const line = transcript.lines[cursor.line];
      if (!line) {
        if (loop && streamingTo !== null) {
          // A beat at the end, then the next transcript to the same version.
          timer = setTimeout(() => {
            start(streamingTo, true);
            timer = setTimeout(tick, WORD_MS);
          }, SENTENCE_MS * 2);
          return;
        }
        setFinished(true);
        return;
      }
      const words = line.text.split(' ');
      const word = words[cursor.word];
      const lineDone = cursor.word + 1 >= words.length;
      lastWordRef.current = word;
      setSegments((prev) => {
        const next = prev.slice();
        if (cursor.word === 0) {
          next.push({speaker: line.speaker, text: word, time: timeNow(), pending: !lineDone});
        } else {
          const last = next[next.length - 1];
          next[next.length - 1] = {...last, text: `${last.text} ${word}`, pending: !lineDone};
        }
        return next;
      });
      cursorRef.current = lineDone
        ? {...cursor, line: cursor.line + 1, word: 0}
        : {...cursor, word: cursor.word + 1};
      timer = setTimeout(tick, endsSentence(word) ? SENTENCE_MS : WORD_MS);
    };

    timer = setTimeout(tick, WORD_MS);
    return () => clearTimeout(timer);
  }, [active, targetName, streamingTo, loop]);

  // Keep the newest words in view.
  const listRef = useRef<HTMLDivElement>(null);
  const editing = stage !== 'idle' && stage !== 'done';
  const editingRef = useRef(editing);
  editingRef.current = editing;
  // Follow new words, but like the app hold still while editing.
  useEffect(() => {
    const list = listRef.current;
    if (list && !editingRef.current) list.scrollTop = list.scrollHeight;
  }, [segments]);
  // Editing starts at the top, where the name to change is, and Done leaves
  // the view there, so the renamed lines stay in sight.
  useEffect(() => {
    const list = listRef.current;
    if (list && editing) list.scrollTop = 0;
  }, [editing]);

  const live = shown && streamingTo !== null && !finished;
  const shownSegments = (shown ? segments : []).map((segment) =>
    ended && segment.pending ? {...segment, pending: false} : segment,
  );
  // The voice being named is the first one heard; its real name is the
  // sample transcript's.
  const firstName = shownSegments[0]?.speaker ?? '';
  const canRename = anonymous && !!onRenameStage && shownSegments.some((segment) => !segment.pending);
  useEffect(() => {
    if (stage !== 'typing') return;
    if (typed >= firstName.length) {
      setStage('typed');
      return;
    }
    const timer = setTimeout(() => setTyped((n) => n + 1), TYPE_MS);
    return () => clearTimeout(timer);
  }, [stage, typed, firstName]);

  const speakerLabels = (() => {
    if (!anonymous) return shownSegments.map((segment) => segment.speaker);
    const numbers = new Map<string, number>();
    return shownSegments.map((segment, i) => {
      if (!numbers.has(segment.speaker)) numbers.set(segment.speaker, numbers.size + 1);
      if (segment.pending) return 'Speaker';
      if (renamed && segment.speaker === firstName) return firstName;
      if (i === 0 && stage === 'typing') return firstName.slice(0, typed);
      if (i === 0 && stage === 'typed') return firstName;
      return `Speaker ${numbers.get(segment.speaker)}`;
    });
  })();

  return (
    <div className={styles.transcript}>
      {/* The app's tab strip above the panel: just the Transcript tab, or
          both with Transcript active. */}
      <div className={uiStyles.tabs}>
        {allTabs && (
          <button type="button" className={uiStyles.tab}>
            AI Assistant
          </button>
        )}
        <button type="button" className={clsx(uiStyles.tab, uiStyles.tabActive)}>
          Transcript
        </button>
      </div>

      <div className={styles.panel} aria-live="off">
        <div className={styles.statusBar}>
          {statusDot && <span className={styles.statusDot} />}
          {live
            ? `Live • ${shownSegments.length} segment${shownSegments.length === 1 ? '' : 's'}`
            : 'Connected - waiting for transcript'}
          {canRename && (
            <button
              type="button"
              data-demo-rename="toggle"
              className={clsx(styles.editToggle, editing && styles.editToggleActive)}
              onClick={() => setStage(editing ? 'done' : renamed ? 'applied' : 'editing')}>
              {editing ? <Check size={11} /> : <Pencil size={11} />}
              {editing ? 'Done' : 'Edit'}
            </button>
          )}
        </div>

        {shownSegments.length === 0 ? (
          <div className={styles.emptyState}>
            <I.MessageSquare size={28} />
            <p>No transcript segments yet</p>
          </div>
        ) : (
          <div ref={listRef} className={styles.segmentList}>
            {shownSegments.map((segment, i) => {
              // The app shows the speaker once per run of their segments.
              const speaker = speakerLabels[i];
              const showSpeaker = i === 0 || speakerLabels[i - 1] !== speaker;
              // Edit mode, as in the app: every finished line gets its own
              // speaker and text fields.
              if (editing && !segment.pending) {
                const first = i === 0;
                return (
                  <div key={i} className={clsx(styles.segment, styles.segmentFirst)}>
                    <div className={styles.segmentHeader}>
                      <input
                        readOnly
                        aria-label="Speaker"
                        inputMode="none"
                        data-demo-rename={first ? 'speaker' : undefined}
                        className={styles.speakerInput}
                        value={speaker}
                        onClick={first && stage === 'editing' ? () => setStage('typing') : undefined}
                      />
                      <span className={styles.headerRight}>
                        {first && stage === 'typed' && (
                          <button
                            type="button"
                            data-demo-rename="apply"
                            className={styles.actionButton}
                            onClick={() => {
                              setRenamed(true);
                              setStage('applied');
                            }}>
                            <Users size={11} />
                            Apply to all
                          </button>
                        )}
                        <span className={styles.timestamp}>{segment.time}</span>
                      </span>
                    </div>
                    <p className={clsx(styles.segmentText, styles.textField)}>{segment.text}</p>
                  </div>
                );
              }
              return (
                <div key={i} className={clsx(styles.segment, showSpeaker && styles.segmentFirst)}>
                  {showSpeaker && (
                    <div className={styles.segmentHeader}>
                      <span className={styles.speaker}>{speaker}</span>
                      <span className={styles.timestamp}>{segment.time}</span>
                    </div>
                  )}
                  <p className={clsx(styles.segmentText, segment.pending && styles.segmentPending)}>
                    {segment.text}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
