import {useEffect, useRef, useState, type ReactNode} from 'react';
import clsx from 'clsx';
import {
  Cancelled,
  createTimeline,
  keystrokes,
  textEdge,
  useAutoplayPointer,
} from '../LiveNoteFlowDemo/autoplay';
import {
  AI_NOTE,
  FADE_MS,
  GENERATE_MS,
  HOLD_MS,
  LINES,
  LINE_MS,
  READ_MS,
  REFINEMENTS,
  SENTENCE_MS,
  START_MS,
  THINK_MS,
  TYPED,
  WORD_MS,
  endsSentence,
  type TypedLine,
} from '../LiveNoteFlowDemo/script';
import styles from './styles.module.css';

/** The window's size in the app, title bar included, and the page's padding around it. */
const WINDOW_WIDTH = 1100;
const WINDOW_HEIGHT = 832;
const PAGE_PADDING = 24;
/** Past this the window looks oversized rather than sharp. */
const MAX_SCALE = 1.5;

const VERSIONS = [
  'TST_010_0010_comp_v014',
  'TST_010_0020_anim_v026',
  'TST_010_0030_lay_v015',
  'TST_010_0040_comp_v016',
  'TST_020_0010_comp_v005',
  'TST_020_0020_comp_v019',
  'TST_020_0030_comp_v019',
];

const MEETING_URL = 'https://meet.google.com/dna-demo-abc';

/** The start of the app's default prompt; the rest is below the box's scroll. */
const PROMPT = `You are a helpful assistant that reviews transcripts of artist review meetings and generates concise, readable summaries of the discussions.

The meetings are focused on reviewing creative work submissions ("shots") for a movie. Each meeting involves artists and reviewers`;

const AI_BULLETS = AI_NOTE.split('\n').map((line) => line.replace(/^- /, ''));

/** What the app's Add puts between the existing note and the AI's. */
const GAP = '\n\n';

type Tab = 'summary' | 'transcript';
type Button = 'regenerate' | 'add';

/** The scale that fits the window to the browser's, without scrolling. */
function useFitScale() {
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const fit = () =>
      setScale(
        Math.min(
          MAX_SCALE,
          (document.documentElement.clientWidth - PAGE_PADDING * 2) / WINDOW_WIDTH,
          (window.innerHeight - PAGE_PADDING * 2) / WINDOW_HEIGHT,
        ),
      );
    fit();
    window.addEventListener('resize', fit);
    return () => window.removeEventListener('resize', fit);
  }, []);
  return scale;
}

/**
 * The transcript as the app writes it: one "[time] speaker: text" line per
 * run of a speaker's segments, up to `word` words into line `index`.
 */
function transcriptUpTo(index: number, word: number): string {
  const groups: {speaker: string; text: string; time: string}[] = [];
  for (let i = 0; i <= index; i += 1) {
    const {speaker, text} = LINES[i];
    const said = i < index ? text : text.split(' ').slice(0, word).join(' ');
    const last = groups[groups.length - 1];
    if (last?.speaker === speaker) {
      last.text += ` ${said}`;
    } else {
      const seconds = 7 + i * 11;
      const time = `10:${42 + Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
      groups.push({speaker, text: said, time});
    }
  }
  return groups.map((g) => `[${g.time}] ${g.speaker}: ${g.text}`).join('\n');
}

/**
 * The note flow (LiveNoteFlowDemo) in the v3 desktop prototype's window: the
 * same transcript, typing, AI note and edits. The prototype is Qt, so this
 * is its ui/main.qml (experimental/cameron/frontend_v3) redrawn in HTML at
 * the same sizes and colours, not the app itself. It is dark only, as the
 * prototype is.
 *
 * Browser-only: loaded by src/pages/demo/note-flow-v3.tsx inside <BrowserOnly>.
 */
export default function NoteFlowV3Demo({
  speed = 1,
  loop = true,
}: {
  speed?: number;
  loop?: boolean;
}) {
  const scale = useFitScale();
  const [transcript, setTranscript] = useState('');
  const [tab, setTab] = useState<Tab>('transcript');
  const [suggested, setSuggested] = useState(false);
  const [pressed, setPressed] = useState<Button | null>(null);
  /** The note, and where the caret is in it, or null when it isn't focused. */
  const [note, setNote] = useState<{text: string; caret: number | null}>({text: '', caret: null});
  const [fading, setFading] = useState(false);
  // Bumped on each loop to play again.
  const [run, setRun] = useState(0);
  const pointer = useAutoplayPointer(speed);

  const summaryTabRef = useRef<HTMLDivElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);
  const regenerateRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLDivElement>(null);
  const noteRef = useRef<HTMLDivElement>(null);

  // Keep the newest words in view.
  useEffect(() => {
    const box = transcriptRef.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [transcript]);

  useEffect(() => {
    const {sleep, cancel} = createTimeline(speed);

    let content = '';
    const showNote = (caret: number | null = null) => setNote({text: content, caret});

    // The reviewer's typing runs beside the transcript: lines queue up here
    // and are typed one after another.
    let typing = Promise.resolve();
    const typeLine = async (line: TypedLine, seed: number) => {
      await sleep(THINK_MS);
      const before = content ? `${content}\n` : '';
      for (const step of keystrokes(line, seed)) {
        content = `${before}- ${step.text}`;
        showNote(content.length);
        await sleep(step.wait);
      }
      showNote();
    };

    // The pointer comes in from where the hand was resting, over the notes.
    const click = pointer.clicker(sleep, () => {
      const box = noteRef.current?.getBoundingClientRect();
      return box
        ? {x: box.left + box.width * 0.62, y: box.top + box.height * 0.6}
        : {x: 0, y: 0};
    });
    /** Clicks one of the buttons over the AI notes, showing its pressed colour. */
    const press = async (button: Button, act: () => void) => {
      await click(
        () => (button === 'add' ? addRef : regenerateRef).current,
        () => {
          setPressed(button);
          act();
        },
      );
      await sleep(160);
      setPressed(null);
    };

    // After Add: close the gap so it reads as one list, then reword a couple
    // of the AI's lines.
    const refine = async () => {
      const gap = content.indexOf(GAP);
      if (gap !== -1) {
        const firstWords = content.slice(gap + GAP.length, gap + GAP.length + 10);
        await click(
          () => textEdge(noteRef.current, firstWords, 'start'),
          () => showNote(gap + GAP.length),
        );
        await sleep(450);
        content = `${content.slice(0, gap)}\n${content.slice(gap + GAP.length)}`;
        showNote(gap + 1);
        await sleep(700);
        showNote();
        await sleep(60);
      }

      let seed = 23;
      for (const edit of REFINEMENTS) {
        const found = content.indexOf(edit.after);
        if (found === -1) continue;
        let caret = found + edit.after.length;
        await click(
          () => textEdge(noteRef.current, edit.after, 'end'),
          () => showNote(caret),
        );
        await sleep(380);
        for (let i = 0; i < edit.remove; i += 1) {
          content = content.slice(0, caret - 1) + content.slice(caret);
          caret -= 1;
          showNote(caret);
          await sleep(75 + ((i * 37) % 40));
        }
        await sleep(edit.type ? 260 : 0);
        const before = content.slice(0, caret);
        const after = content.slice(caret);
        for (const step of keystrokes({text: edit.type}, seed)) {
          content = before + step.text + after;
          showNote(caret + step.text.length);
          await sleep(step.wait);
        }
        await sleep(650);
        // Caret out before the next click measures the text.
        showNote();
        await sleep(60);
        seed += 1;
      }
    };

    const play = async () => {
      await sleep(START_MS);

      for (let index = 0; index < LINES.length; index += 1) {
        const line = LINES[index];
        const words = line.text.split(' ');
        for (let w = 1; w <= words.length; w += 1) {
          setTranscript(transcriptUpTo(index, w));
          await sleep(endsSentence(words[w - 1]) ? SENTENCE_MS : WORD_MS);
        }
        const typed = TYPED.find((t) => line.text.startsWith(t.after));
        if (typed) {
          typing = typing.then(() => typeLine(typed, 7 + TYPED.indexOf(typed)));
          // Awaited below; this only keeps a cancelled run quiet until then.
          typing.catch(() => {});
        }
        await sleep(LINE_MS);
      }
      await typing;
      await sleep(1000);

      // Over to Summary. Unlike the current app, this one only generates
      // when asked, and shows nothing until the note is back.
      await click(
        () => summaryTabRef.current,
        () => setTab('summary'),
      );
      await sleep(500);
      await press('regenerate', () => {});
      await sleep(GENERATE_MS);
      setSuggested(true);
      await sleep(READ_MS);

      await press('add', () => {
        content = `${content}${GAP}${AI_NOTE}`;
        showNote();
      });
      await sleep(1100);
      await refine();
      await sleep(300);
      pointer.hide();
      await sleep(HOLD_MS);

      if (!loop) return;
      setFading(true);
      await sleep(FADE_MS);
      setTranscript('');
      setTab('transcript');
      setSuggested(false);
      setNote({text: '', caret: null});
      setFading(false);
      // Last: restarting the timeline cancels this one.
      setRun((n) => n + 1);
    };

    play().catch((error) => {
      if (!(error instanceof Cancelled)) throw error;
    });
    return cancel;
    // `run` restarts the timeline after each loop's reset; the pointer's
    // functions are stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, speed, loop]);

  return (
    <div
      className={clsx(styles.fit, fading && styles.fading)}
      style={{width: WINDOW_WIDTH * scale, height: WINDOW_HEIGHT * scale}}>
      <div
        className={styles.window}
        style={{width: WINDOW_WIDTH, height: WINDOW_HEIGHT, transform: `scale(${scale})`}}>
        <div className={styles.titleBar}>
          <i />
          <i />
          <i />
          <span>Dailies Notes Assistant</span>
        </div>

        {/* ---------- The three cards along the top ---------- */}
        <div className={styles.top}>
          <section className={clsx(styles.card, styles.topCard, styles.meeting)}>
            <h2>Meeting</h2>
            <div className={styles.field}>{MEETING_URL}</div>
            <div className={styles.status}>
              <span>● Connected</span>
              <div className={styles.pause}>|| Pause Transcript</div>
            </div>
            <div className={styles.leave}>Leave Meeting</div>
          </section>

          <section className={clsx(styles.card, styles.topCard)}>
            <h2>LLM Assistant</h2>
            <Tabs labels={['OpenAI', 'Claude', 'Gemini']} active={0} />
            <div className={styles.prompt}>{PROMPT}</div>
          </section>

          <section className={clsx(styles.card, styles.topCard)}>
            <h2>Playlists</h2>
            <Tabs labels={['Flow PTR Playlist', 'CSV Playlist']} active={1} />
            <div className={styles.csv}>
              <p>
                Upload a CSV file with version names in the first column (header row will be
                skipped)
              </p>
              <div className={clsx(styles.button, styles.outline)}>Add Version</div>
              <div className={styles.button}>Import CSV</div>
              <div className={styles.button}>Export CSV</div>
            </div>
          </section>
        </div>

        {/* ---------- Versions, and the selected one's notes ---------- */}
        <div className={styles.main}>
          <section className={clsx(styles.card, styles.versions)}>
            <h2>Versions</h2>
            {VERSIONS.map((name, i) => (
              <div key={name} className={clsx(styles.version, i === 0 && styles.selected)}>
                {name}
              </div>
            ))}
          </section>

          <section className={clsx(styles.card, styles.details)}>
            <header>
              <h2>{VERSIONS[0]}</h2>
              <p>Version ID: Not available</p>
            </header>

            <div className={clsx(styles.tabs, styles.detailTabs)}>
              <div ref={summaryTabRef} className={clsx(tab === 'summary' && styles.tabActive)}>
                Summary
              </div>
              <div className={clsx(tab === 'transcript' && styles.tabActive)}>Transcript</div>
            </div>

            <div className={styles.split}>
              {tab === 'transcript' ? (
                <div ref={transcriptRef} className={clsx(styles.box, styles.transcript)}>
                  {transcript || (
                    <span className={styles.placeholder}>
                      Transcript will appear here as it&apos;s received...
                    </span>
                  )}
                </div>
              ) : (
                <div className={clsx(styles.box, styles.summary)}>
                  {suggested ? (
                    <ul>
                      {AI_BULLETS.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  ) : (
                    <span className={styles.placeholder}>
                      AI generated notes will appear here...
                    </span>
                  )}
                  <div className={styles.aiButtons}>
                    <div
                      ref={regenerateRef}
                      className={clsx(pressed === 'regenerate' && styles.pressed)}>
                      ↻
                    </div>
                    <div ref={addRef} className={clsx(pressed === 'add' && styles.pressed)}>
                      Add
                    </div>
                  </div>
                </div>
              )}

              <div ref={noteRef} className={clsx(styles.box, styles.note)}>
                <NoteText {...note} />
                <div className={styles.markdown}>M</div>
              </div>
            </div>
          </section>
        </div>
      </div>

      {pointer.node}
    </div>
  );
}

/** One of the app's tab bars, where only the look matters. */
function Tabs({labels, active}: {labels: string[]; active: number}): ReactNode {
  return (
    <div className={styles.tabs}>
      {labels.map((label, i) => (
        <div key={label} className={clsx(i === active && styles.tabActive)}>
          {label}
        </div>
      ))}
    </div>
  );
}

/** The notes box's text, with the caret drawn in while it's being edited. */
function NoteText({text, caret}: {text: string; caret: number | null}): ReactNode {
  if (!text && caret === null) {
    return <span className={styles.placeholder}>Type your notes here...</span>;
  }
  if (caret === null) return text;
  return (
    <>
      {text.slice(0, caret)}
      <span className={styles.caret} />
      {text.slice(caret)}
    </>
  );
}
