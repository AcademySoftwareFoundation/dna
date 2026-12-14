import {useCallback, useEffect, useMemo, useRef, useState, type CSSProperties} from 'react';
import clsx from 'clsx';
import {ThemeProvider} from 'styled-components';
import {Theme} from '@radix-ui/themes';
import '@radix-ui/themes/styles.css';
import {useColorMode} from '@docusaurus/theme-common';
import {useAccent} from '@site/src/accent';
import {ACCENTS, getTheme} from '@dna-app/styles/theme';
import {AssistantNote} from '@dna-app/components/AssistantNote';
import {
  NoteEditor,
  type LocalDraftNote,
  type NoteEditorHandle,
} from '@dna-app/components/NoteEditor';
import {
  DEMO_CC,
  DEMO_PROJECT_ID,
  DEMO_SUBMITTER,
  DEMO_VERSION,
} from '../LiveLoginDemo/appMocks/entities';
import {TRANSCRIPTS} from '../LiveInReviewDemo/transcripts';
import {themeVars} from '../LiveUiDemo/themeVars';
// The Transcript panel, from the in-review demo; the tab strip from the UI demo.
import feedStyles from '../LiveInReviewDemo/styles.module.css';
import uiStyles from '../LiveUiDemo/styles.module.css';
import {
  Cancelled,
  createTimeline,
  keystrokes,
  textEdge,
  useAutoplayPointer,
  type TypedText,
} from './autoplay';
import styles from './styles.module.css';

/**
 * The body of the TST_010_0010 review (edited from evals/20260620/dataset/transcripts):
 * from the first real note to the last, without the hellos and goodbyes.
 */
const SHOT = 'TST_010_0010';
const FIRST_LINE = 'Okay, well to start';
const LAST_LINE = 'Yep, yep, okay';
const LINES = (() => {
  const all = (TRANSCRIPTS.find((t) => t.shot === SHOT) ?? TRANSCRIPTS[0]).lines;
  const from = Math.max(
    0,
    all.findIndex((l) => l.text.startsWith(FIRST_LINE)),
  );
  const to = all.findIndex((l) => l.text.startsWith(LAST_LINE));
  return all.slice(from, to === -1 ? undefined : to + 1);
})();

/**
 * What the reviewer types while the review is going on, each started when
 * the transcript line beginning with `after` has been said. They miss two
 * things on purpose: tightening the chest light, and the warm practical.
 */
interface TypedLine extends TypedText {
  after: string;
}
const TYPED: TypedLine[] = [
  {
    after: 'Okay, well to start',
    text: 'Shot is too dark. Lift it a stop, bring in more detail in the shadows.',
    typo: {word: 'shadows', wrong: 'shadwos'},
  },
  {after: 'Yep, all good there', text: 'Chair and set dressing are good.'},
];

/**
 * The AI's suggestion. The draft already has the two notes above, so it
 * only adds what they left out, as the app does when a draft has content.
 */
const AI_NOTE = `- Tighten up the chest light glow. It's drawing the eye away from the robot's face.
- Add warm, flickering practical light from screen right, to show there's a fire in the room.
- Robot face detail is looking really good.`;

/**
 * How the reviewer tidies the inserted note, in order. Each edit clicks just
 * after `after` in the notes box, backspaces `remove` characters, then types
 * `type`.
 */
const REFINEMENTS: {after: string; remove: number; type: string}[] = [
  // "Tighten up the chest light glow." -> "Tighten the chest light glow."
  {after: 'Tighten up ', remove: 'up '.length, type: ''},
  // "...is looking really good." -> "...is looking great."
  {after: 'looking really good', remove: 'really good'.length, type: 'great'},
];

/** The divider the app puts between the existing note and an inserted one. */
const DIVIDER = '\n\n---\n\n';

/** A caret in the note while it is being typed or edited. */
const CARET = '▏';

// Timings, in milliseconds at speed 1.
const START_MS = 900;
const WORD_MS = 85;
const SENTENCE_MS = 320;
const LINE_MS = 380;
/** A pause before the reviewer starts typing what they just heard. */
const THINK_MS = 500;
const GENERATE_MS = 1900;
const READ_MS = 1800;
const HOLD_MS = 3200;
const FADE_MS = 450;

const endsSentence = (word: string) => /[.!?…]["')]?$/.test(word);

type Tab = 'assistant' | 'transcript';

interface Segment {
  speaker: string;
  text: string;
  time: string;
  pending: boolean;
}

/** The version under review, named for the shot the transcript is about. */
const VERSION = {...DEMO_VERSION, id: 'v-1010-012', name: `${SHOT}_comp_v012`};

const freshDraft = (): LocalDraftNote => ({
  content: '',
  subject: '',
  to: [DEMO_SUBMITTER],
  cc: [DEMO_CC],
  links: [],
  versionStatus: '',
  published: false,
  edited: false,
  publishedNoteId: null,
  attachmentIds: [],
});

/**
 * The whole note-taking flow, playing by itself (to share or record):
 * the transcript streams in, a reviewer types notes as they listen, then
 * opens the AI Assistant, which suggests what they missed, and inserts it.
 * The notes box and AI card are the app's real components.
 *
 * Browser-only: loaded by src/pages/demo/note-flow.tsx inside <BrowserOnly>.
 */
export default function NoteFlowDemo({speed = 1, loop = true}: {speed?: number; loop?: boolean}) {
  const {colorMode} = useColorMode();
  const accent = useAccent();
  const theme = useMemo(() => getTheme(colorMode, accent), [colorMode, accent]);
  const vars = useMemo(() => themeVars(colorMode, accent), [colorMode, accent]);

  const [draft, setDraft] = useState<LocalDraftNote>(freshDraft);
  const updateDraftNote = useCallback(
    (updates: Partial<LocalDraftNote>) => setDraft((prev) => ({...prev, ...updates})),
    [],
  );
  const saveAttachmentIds = useCallback(async () => {}, []);
  const editorRef = useRef<NoteEditorHandle>(null);
  // The note as it stands, for the timeline to pick up after Insert.
  const draftRef = useRef(draft);
  draftRef.current = draft;

  const [segments, setSegments] = useState<Segment[]>([]);
  const [tab, setTab] = useState<Tab>('transcript');
  const [generating, setGenerating] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const pointer = useAutoplayPointer(speed);
  const [fading, setFading] = useState(false);
  // Bumped on each loop to remount the app's components fresh.
  const [run, setRun] = useState(0);

  const rootRef = useRef<HTMLDivElement>(null);
  const assistantTabRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  // Keep the newest transcript line in view, as the app does.
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [segments]);

  // The notes box grows with the note, so the inserted lines never sit
  // below a scroll; keep its own scroller at the end as well.
  useEffect(() => {
    const scroller = rootRef.current?.querySelector('.tiptap')?.parentElement;
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
  }, [draft.content]);

  useEffect(() => {
    const {sleep, cancel} = createTimeline(speed);

    // The reviewer's typing runs beside the transcript: lines queue up here
    // and are typed one after another.
    let content = '';
    let typing = Promise.resolve();
    const typeLine = async (line: TypedLine, seed: number) => {
      await sleep(THINK_MS);
      const before = content ? `${content}\n` : '';
      for (const step of keystrokes(line, seed)) {
        content = `${before}- ${step.text}`;
        setDraft((prev) => ({...prev, content: content + CARET}));
        await sleep(step.wait);
      }
      setDraft((prev) => ({...prev, content}));
    };

    const time = (index: number) =>
      new Date(2026, 0, 1, 10, 42 + Math.floor(index / 3)).toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit',
      });

    // The pointer comes in from where the hand was resting, over the notes
    // it was just typing.
    const click = pointer.clicker(sleep, () => {
      const box = rootRef.current?.getBoundingClientRect();
      return box ? {x: box.left + box.width * 0.62, y: box.top + 170} : {x: 0, y: 0};
    });

    const noteEdge = (text: string, edge: 'start' | 'end') =>
      textEdge(rootRef.current?.querySelector('.tiptap'), text, edge);

    const showNote = (caretAt?: number) =>
      setDraft((prev) => ({
        ...prev,
        content:
          caretAt === undefined
            ? content
            : content.slice(0, caretAt) + CARET + content.slice(caretAt),
      }));

    // After Insert: lose the divider so it reads as one list, then reword
    // a couple of the AI's lines.
    const refine = async () => {
      content = draftRef.current.content;
      const divider = content.indexOf(DIVIDER);
      if (divider !== -1) {
        const firstWords = content.slice(divider + DIVIDER.length).replace(/^- /, '').slice(0, 8);
        let caret = divider + DIVIDER.length + 2;
        await click(
          () => noteEdge(firstWords, 'start'),
          () => showNote(caret),
        );
        await sleep(450);
        // One backspace takes the rule out, the next closes the gap.
        content = content.slice(0, divider) + '\n\n' + content.slice(divider + DIVIDER.length);
        caret = divider + 4;
        showNote(caret);
        await sleep(260);
        content = content.slice(0, divider) + '\n' + content.slice(divider + 2);
        caret = divider + 3;
        showNote(caret);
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
          () => noteEdge(edit.after, 'end'),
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
        for (const step of keystrokes({text: edit.type}, seed)) {
          setDraft((prev) => ({
            ...prev,
            content: content.slice(0, caret) + step.text + CARET + content.slice(caret),
          }));
          await sleep(step.wait);
        }
        content = content.slice(0, caret) + edit.type + content.slice(caret);
        caret += edit.type.length;
        showNote(caret);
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
          const text = words.slice(0, w).join(' ');
          setSegments((prev) => [
            ...prev.slice(0, index),
            {speaker: line.speaker, text, time: time(index), pending: w < words.length},
          ]);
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

      // Over to the AI Assistant, which generates on first visit.
      await click(
        () => assistantTabRef.current,
        () => {
          setTab('assistant');
          setGenerating(true);
        },
      );
      await sleep(GENERATE_MS);
      setGenerating(false);
      setNote(AI_NOTE);
      await sleep(READ_MS);

      // Insert: the app's own button, so its own handler adds the note.
      const insertButton = () =>
        [...(rootRef.current?.querySelectorAll('button') ?? [])].find(
          (b) => b.textContent?.trim() === 'Insert',
        );
      await click(insertButton, () => insertButton()?.click());
      await sleep(1100);
      await refine();
      await sleep(300);
      pointer.hide();
      await sleep(HOLD_MS);

      if (!loop) return;
      setFading(true);
      await sleep(FADE_MS);
      setDraft(freshDraft());
      setSegments([]);
      setTab('transcript');
      setNote(null);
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
      ref={rootRef}
      className={clsx(styles.root, fading && styles.fading)}
      style={vars as CSSProperties}>
      <ThemeProvider theme={theme}>
        <Theme appearance={colorMode} accentColor={ACCENTS[accent].radix} hasBackground={false}>
          <div className={styles.app}>
            <NoteEditor
              key={run}
              ref={editorRef}
              projectId={DEMO_PROJECT_ID}
              currentVersion={VERSION}
              draftNote={draft}
              updateDraftNote={updateDraftNote}
              saveAttachmentIds={saveAttachmentIds}
              defaultHeight={250}
            />

            <div className={styles.assistantPanel}>
              <div className={uiStyles.tabs} role="tablist">
                <button
                  ref={assistantTabRef}
                  type="button"
                  role="tab"
                  aria-selected={tab === 'assistant'}
                  className={clsx(uiStyles.tab, tab === 'assistant' && uiStyles.tabActive)}
                  onClick={() => setTab('assistant')}>
                  AI Assistant
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab === 'transcript'}
                  className={clsx(uiStyles.tab, tab === 'transcript' && uiStyles.tabActive)}
                  onClick={() => setTab('transcript')}>
                  Transcript
                </button>
              </div>

              <div className={styles.body}>
                {tab === 'assistant' ? (
                  <AssistantNote
                    key={run}
                    suggestion={note}
                    isLoading={generating}
                    onRegenerate={() => {}}
                    onInsertNote={(content) => editorRef.current?.appendContent(content)}
                  />
                ) : (
                  <div className={feedStyles.panel}>
                    <div className={feedStyles.statusBar}>
                      <span className={feedStyles.statusDot} />
                      {`Live • ${segments.length} segments`}
                    </div>
                    <div ref={listRef} className={feedStyles.segmentList}>
                      {segments.map((segment, i) => {
                        // The app shows the speaker once per run of their segments.
                        const showSpeaker = i === 0 || segments[i - 1].speaker !== segment.speaker;
                        return (
                          <div
                            key={i}
                            className={clsx(
                              feedStyles.segment,
                              showSpeaker && feedStyles.segmentFirst,
                            )}>
                            {showSpeaker && (
                              <div className={feedStyles.segmentHeader}>
                                <span className={feedStyles.speaker}>{segment.speaker}</span>
                                <span className={feedStyles.timestamp}>{segment.time}</span>
                              </div>
                            )}
                            <p
                              className={clsx(
                                feedStyles.segmentText,
                                segment.pending && feedStyles.segmentPending,
                              )}>
                              {segment.text}
                            </p>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </Theme>
      </ThemeProvider>

      {pointer.node}
    </div>
  );
}
