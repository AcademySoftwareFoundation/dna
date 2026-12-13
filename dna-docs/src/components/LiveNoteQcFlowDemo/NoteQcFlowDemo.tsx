import {useCallback, useEffect, useMemo, useRef, useState, type CSSProperties} from 'react';
import clsx from 'clsx';
import {ThemeProvider} from 'styled-components';
import {Button, Callout, Checkbox, Text, Theme} from '@radix-ui/themes';
import '@radix-ui/themes/styles.css';
import {ChevronDown, Info, Loader2} from 'lucide-react';
import {useColorMode} from '@docusaurus/theme-common';
import {useAccent} from '@site/src/accent';
import {ACCENTS, getTheme} from '@dna-app/styles/theme';
import {NoteEditor, type LocalDraftNote} from '@dna-app/components/NoteEditor';
import {NoteQCDiffModal} from '@dna-app/components/NoteQCDiffModal';
import {NoteQCResultPill, type NoteQCResult} from '@dna-app/components/NoteQCResultPill';
import {
  DEMO_CC,
  DEMO_PROJECT_ID,
  DEMO_SUBMITTER,
  DEMO_VERSION,
} from '../LiveLoginDemo/appMocks/entities';
import {themeVars} from '../LiveUiDemo/themeVars';
import {Cancelled, createTimeline, useAutoplayPointer} from '../LiveNoteFlowDemo/autoplay';
import styles from './styles.module.css';

/** The version the note is for, and the shots the note goes on to mention. */
const SHOT = 'TST_010_0040';
const VERSION = {...DEMO_VERSION, id: 'v-1040-008', name: `${SHOT}_comp_v008`};
const MENTIONED = ['TST_010_0010', 'TST_010_0030'];

/** The note as the reviewer wrote it: the other shots named in plain text. */
const NOTE = [
  'Rack focus to the Ornithopter as it crosses in front of the harvester.',
  `Match the sand dust level to ${MENTIONED[0]}.`,
  `Check the fire bloom against ${MENTIONED[1]}.`,
]
  .map((line) => `- ${line}`)
  .join('\n');

/** A shot as the notes box stores an @mention of it. */
const mention = (code: string) => `@[${code}](shot:s-${code})`;

const CHECK_ID = 'link-mentioned-shots';

/**
 * What the "Link mentioned shots" check answers for a note: a warning with a
 * fix (each plain-text shot name becomes an @mention, and the shots are added
 * to Links) while any shot is named in plain text, a pass once none is.
 */
function runCheck(content: string): NoteQCResult {
  // What is left once the @mentions are taken out is the plain text.
  const plain = content.replace(/@\[[^\]]+\]\([^)]+\)/g, '');
  const unlinked = MENTIONED.filter((code) => plain.includes(code));
  const base = {
    check_id: CHECK_ID,
    check_name: 'Link mentioned shots',
    severity: 'warning' as const,
  };
  if (unlinked.length === 0) return {...base, passed: true};
  return {
    ...base,
    passed: false,
    issue:
      unlinked.length === 1
        ? `${unlinked[0]} isn't linked`
        : `${unlinked.length} mentioned shots aren't linked`,
    evidence: `The note names ${unlinked.join(' and ')} in plain text. Neither is an @mention or in Links, so the note won't show up on those shots.`,
    // The demo's note has no mentions yet when this runs, so every
    // occurrence is plain text.
    note_suggestion: unlinked.reduce((text, code) => text.split(code).join(mention(code)), content),
    attribute_suggestion: {
      links: MENTIONED.map((code) => ({
        entity_type: 'Shot',
        entity_id: `s-${code}`,
        entity_name: code,
      })),
    },
  };
}

// Timings, in milliseconds at speed 1.
const START_MS = 700;
/** The dialog fading in, before its checks start. */
const OPEN_MS = 600;
/** How long the checks take to run. */
const QC_MS = 1700;
/** Time to read the pill, the popover, and the suggested changes. */
const READ_PILL_MS = 1200;
const READ_POPOVER_MS = 1500;
const READ_DETAILS_MS = 2200;
const READ_DIFF_MS = 2800;
/** After the checks pass, before going for Publish. */
const READ_PASS_MS = 1300;
const PUBLISH_MS = 1500;
const HOLD_MS = 3200;
const FADE_MS = 450;

const freshDraft = (): LocalDraftNote => ({
  content: NOTE,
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
 * Publishing a note with Note QC, playing by itself for a screen recording.
 * The Publish Notes dialog opens on a note that names two other shots in
 * plain text; the "Link mentioned shots" check flags it, Fix turns the names
 * into proper links, and the note is published. The notes box, the QC pill
 * with its popover, and the Apply QC suggestion dialog are the app's real
 * components; the dialog around them is drawn to match, and the check's
 * answer is canned.
 *
 * Browser-only: loaded by src/pages/demo/note-qc.tsx inside <BrowserOnly>.
 */
export default function NoteQcFlowDemo({
  speed = 1,
  loop = true,
}: {
  speed?: number;
  loop?: boolean;
}) {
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
  const draftRef = useRef(draft);
  draftRef.current = draft;

  const [results, setResults] = useState<NoteQCResult[]>([]);
  const [checking, setChecking] = useState(false);
  const [ignored, setIgnored] = useState<Set<string>>(() => new Set());
  const [fixResult, setFixResult] = useState<NoteQCResult | null>(null);
  const [fixOpen, setFixOpen] = useState(false);
  const [publish, setPublish] = useState<'ready' | 'publishing' | 'done'>('ready');
  // The Publish Notes dialog, opened by the app's Publish button.
  const [opened, setOpened] = useState(false);
  const pointer = useAutoplayPointer(speed);
  const [fading, setFading] = useState(false);
  // Bumped on each loop to remount the app's components fresh.
  const [run, setRun] = useState(0);

  const rootRef = useRef<HTMLDivElement>(null);
  const draftKey = VERSION.id;

  useEffect(() => {
    const {sleep, cancel} = createTimeline(speed);

    const click = pointer.clicker(sleep, () => {
      const box = rootRef.current?.getBoundingClientRect();
      return box ? {x: box.left + box.width * 0.5, y: box.top + 190} : {x: 0, y: 0};
    });
    // The popover and dialog open in portals, outside the demo's root.
    const button = (label: string) => () =>
      [...document.querySelectorAll('button')].find((b) => b.textContent?.trim() === label);

    const check = async () => {
      setChecking(true);
      await sleep(QC_MS);
      setResults([runCheck(draftRef.current.content)]);
      setChecking(false);
    };

    const play = async () => {
      await sleep(START_MS);

      // The app's Publish button opens the dialog, which is what starts the
      // checks.
      const openButton = () => rootRef.current?.querySelector('[data-demo="open"]');
      await click(openButton, () => setOpened(true));
      await sleep(OPEN_MS);

      // The checks run when the dialog opens.
      await check();
      await sleep(READ_PILL_MS);

      const pill = () => rootRef.current?.querySelector('button[aria-label$="QC status"]');
      await click(pill, () => (pill() as HTMLButtonElement | null)?.click());
      await sleep(READ_POPOVER_MS);

      const details = () => document.querySelector('.rt-PopoverContent summary');
      await click(details, () => (details() as HTMLElement | null)?.click());
      await sleep(READ_DETAILS_MS);

      await click(button('Fix'), () => button('Fix')()?.click());
      await sleep(READ_DIFF_MS);

      await click(button('Apply to draft'), () => button('Apply to draft')()?.click());
      await sleep(500);
      // The note changed, so the checks run again, and pass.
      await check();
      await sleep(READ_PASS_MS);

      const publishButton = () => rootRef.current?.querySelector('[data-demo="publish"]');
      await click(publishButton, () => setPublish('publishing'));
      await sleep(PUBLISH_MS);
      setPublish('done');
      await sleep(500);
      pointer.hide();
      await sleep(HOLD_MS);

      if (!loop) return;
      setFading(true);
      await sleep(FADE_MS);
      setDraft(freshDraft());
      setResults([]);
      setIgnored(new Set());
      setFixResult(null);
      setFixOpen(false);
      setPublish('ready');
      setOpened(false);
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
          {/* The app's header, with its Publish button. */}
          <div className={styles.appBar}>
            <span className={styles.playlist}>Dailies review</span>
            <div className={styles.publishSplit}>
              <Button size="2" variant="solid" data-demo="open">
                Publish
              </Button>
              <Button size="2" variant="solid" aria-label="More publish options">
                <ChevronDown size={14} />
              </Button>
            </div>
          </div>

          <div className={clsx(styles.app, opened && styles.appOpen)}>
            <h2 className={styles.title}>Publish Notes</h2>

            {publish === 'done' ? (
              // The dialog's results screen.
              <div className={styles.results}>
                <Callout.Root color="green">
                  <Callout.Icon>
                    <Info size={16} />
                  </Callout.Icon>
                  <Callout.Text>Publishing Complete!</Callout.Text>
                </Callout.Root>
                <div className={styles.summary}>
                  <Text weight="bold" size="2">
                    Results:
                  </Text>
                  <ul>
                    <li>Notes Published: 1</li>
                  </ul>
                </div>
                <div className={styles.footerButtons}>
                  <Button>Close</Button>
                </div>
              </div>
            ) : (
              <>
                <div className={styles.body}>
                  {/* One version's card, with the reviewer's note in it. */}
                  <div className={styles.card}>
                    <div className={styles.cardHeader}>{VERSION.name}</div>
                    <div className={styles.note}>
                      <div className={styles.noteHeader}>
                        <Checkbox checked aria-label="Select note" />
                        <Text size="2" weight="medium" style={{flex: 1}}>
                          Note
                        </Text>
                        <NoteQCResultPill
                          key={run}
                          draftKey={draftKey}
                          results={results}
                          loading={checking}
                          ignored={ignored}
                          onToggleIgnore={(checkId) =>
                            setIgnored((prev) => {
                              const next = new Set(prev);
                              const key = `${draftKey}:${checkId}`;
                              if (next.has(key)) next.delete(key);
                              else next.add(key);
                              return next;
                            })
                          }
                          onFix={(result) => {
                            setFixResult(result);
                            setFixOpen(true);
                          }}
                          localDraft={draft}
                          onFixAll={updateDraftNote}
                        />
                      </div>
                      <NoteEditor
                        key={run}
                        projectId={DEMO_PROJECT_ID}
                        currentVersion={VERSION}
                        draftNote={draft}
                        updateDraftNote={updateDraftNote}
                        saveAttachmentIds={saveAttachmentIds}
                        variant="embedded"
                        defaultHeight={150}
                      />
                    </div>
                  </div>
                </div>

                <div className={styles.footer}>
                  <div className={styles.footerButtons}>
                    <Button variant="soft" color="gray" disabled={publish === 'publishing'}>
                      Close
                    </Button>
                    <Button data-demo="publish" disabled={publish === 'publishing'}>
                      {publish === 'publishing' && <Loader2 size={14} className={styles.spin} />}
                      {publish === 'publishing' ? 'Publishing...' : 'Publish selected (1)'}
                    </Button>
                  </div>
                </div>
              </>
            )}
          </div>

          <NoteQCDiffModal
            open={fixOpen}
            onOpenChange={setFixOpen}
            draft={draft}
            qcResult={fixResult}
            onApply={async (patch) => updateDraftNote(patch)}
          />
        </Theme>
      </ThemeProvider>

      {pointer.node}
    </div>
  );
}
