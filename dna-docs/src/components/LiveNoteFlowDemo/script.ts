import {TRANSCRIPTS} from '../LiveInReviewDemo/transcripts';
import type {TypedText} from './autoplay';

// The note flow's script: what is said, typed and suggested, and how fast.
// Shared by NoteFlowDemo and LiveNoteFlowV3Demo, so both tell the same story.

/**
 * The body of the TST_010_0010 review (edited from evals/20260620/dataset/transcripts):
 * from the first real note to the last, without the hellos and goodbyes.
 */
export const SHOT = 'TST_010_0010';
const FIRST_LINE = 'Okay, well to start';
const LAST_LINE = 'Yep, yep, okay';
export const LINES = (() => {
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
export interface TypedLine extends TypedText {
  after: string;
}
export const TYPED: TypedLine[] = [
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
export const AI_NOTE = `- Tighten up the chest light glow. It's drawing the eye away from the robot's face.
- Add warm, flickering practical light from screen right, to show there's a fire in the room.
- Robot face detail is looking really good.`;

/**
 * How the reviewer tidies the inserted note, in order. Each edit clicks just
 * after `after` in the notes box, backspaces `remove` characters, then types
 * `type`.
 */
export const REFINEMENTS: {after: string; remove: number; type: string}[] = [
  // "Tighten up the chest light glow." -> "Tighten the chest light glow."
  {after: 'Tighten up ', remove: 'up '.length, type: ''},
  // "...is looking really good." -> "...is looking great."
  {after: 'looking really good', remove: 'really good'.length, type: 'great'},
];

// Timings, in milliseconds at speed 1.
export const START_MS = 900;
export const WORD_MS = 85;
export const SENTENCE_MS = 320;
export const LINE_MS = 380;
/** A pause before the reviewer starts typing what they just heard. */
export const THINK_MS = 500;
export const GENERATE_MS = 1900;
export const READ_MS = 1800;
export const HOLD_MS = 3200;
export const FADE_MS = 450;

export const endsSentence = (word: string) => /[.!?…]["')]?$/.test(word);
