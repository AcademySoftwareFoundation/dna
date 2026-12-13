import {useCallback, useMemo, useRef, useState, type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import clsx from 'clsx';
import styles from './autoplay.module.css';

// What the self-playing demos share: a cancellable timeline, typing that
// reads like a person's, and a pointer that moves and clicks.

export class Cancelled extends Error {}

/**
 * `sleep` for a timeline that can be abandoned: after `cancel`, every
 * pending and later sleep rejects with `Cancelled`. Times are in
 * milliseconds at speed 1.
 */
export function createTimeline(speed: number) {
  let cancelled = false;
  const timers = new Set<ReturnType<typeof setTimeout>>();
  const sleep = (ms: number) =>
    new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        timers.delete(timer);
        if (cancelled) reject(new Cancelled());
        else resolve();
      }, ms / speed);
      timers.add(timer);
    });
  const cancel = () => {
    cancelled = true;
    timers.forEach(clearTimeout);
  };
  return {sleep, cancel};
}

export type Sleep = (ms: number) => Promise<void>;

/** A typical gap between keys; each key varies around it (see keystrokes). */
export const CHAR_MS = 55;

export interface TypedText {
  text: string;
  /** A slip of the fingers: `wrong` is typed for `word`, noticed, and fixed. */
  typo?: {word: string; wrong: string};
}

/** One step of typing: the text so far, and how long before the next step. */
export interface Keystroke {
  text: string;
  wait: number;
}

/**
 * Text as a person types it: uneven key timing, a breath after punctuation,
 * the odd hesitation between words, and the typo typed, noticed a beat
 * later, backspaced and retyped. The timing is seeded, so every recording
 * plays the same.
 */
export function keystrokes(line: TypedText, seed: number): Keystroke[] {
  let state = seed;
  const random = () => {
    state = (state * 1664525 + 1013904223) % 4294967296;
    return state / 4294967296;
  };
  const delayAfter = (char: string) => {
    if (/[.!?]/.test(char)) return 320 + random() * 260;
    if (char === ',') return 180 + random() * 140;
    // Now and then, a pause to think or listen between words.
    if (char === ' ') return random() < 0.18 ? 260 + random() * 320 : 50 + random() * 70;
    return CHAR_MS * (0.45 + random() * 1.1);
  };

  const steps: Keystroke[] = [];
  const type = (from: string, added: string) => {
    for (let i = 1; i <= added.length; i += 1) {
      steps.push({text: from + added.slice(0, i), wait: delayAfter(added[i - 1])});
    }
    return from + added;
  };

  const at = line.typo ? line.text.indexOf(line.typo.word) : -1;
  if (!line.typo || at === -1) {
    type('', line.text);
    return steps;
  }
  const {word, wrong} = line.typo;
  let shared = 0;
  while (shared < word.length && word[shared] === wrong[shared]) shared += 1;

  let typed = type('', line.text.slice(0, at));
  typed = type(typed, wrong);
  // Noticing it.
  steps[steps.length - 1].wait = 420;
  while (typed.length > at + shared) {
    typed = typed.slice(0, -1);
    steps.push({text: typed, wait: 70 + random() * 40});
  }
  steps[steps.length - 1].wait = 180;
  typed = type(typed, word.slice(shared));
  type(typed, line.text.slice(at + word.length));
  return steps;
}

/**
 * Where some text sits inside `root`: a zero-width box at the start or end
 * of the first place `text` appears in one text node.
 */
export function textEdge(
  root: Element | null | undefined,
  text: string,
  edge: 'start' | 'end',
): DOMRect | null {
  if (!root) return null;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const index = (node.nodeValue ?? '').indexOf(text);
    if (index === -1) continue;
    // Measure a character, not a collapsed range: those can measure empty.
    const offset = edge === 'start' ? index : index + text.length - 1;
    const range = document.createRange();
    range.setStart(node, offset);
    range.setEnd(node, offset + 1);
    const box = range.getBoundingClientRect();
    return new DOMRect(edge === 'start' ? box.left : box.right, box.top, 0, box.height);
  }
  return null;
}

/** Pointer travel: a quick flick, a little longer over a longer distance. */
const CURSOR_MIN_MS = 260;
const CURSOR_MAX_MS = 520;
const CURSOR_MS_PER_PX = 0.55;
/** Settling on the target before pressing, and how long the press shows. */
const AIM_MS = 140;
const CLICK_MS = 130;

interface PointerState {
  x: number;
  y: number;
  shown: boolean;
  clicking: boolean;
  /** Travel time for the move to (x, y); 0 places it without moving. */
  ms: number;
}

export type Click = (
  find: () => Element | DOMRect | null | undefined,
  act: () => void,
) => Promise<void>;

/**
 * The pointer that "clicks" things in a self-playing demo: a macOS arrow,
 * drawn over the whole page (above any dialog the demo opens), in viewport
 * coordinates.
 *
 * `clicker(sleep, rest)` gives a timeline its `click(find, act)`: move to
 * what `find` returns, press, and run `act`. The first click brings the
 * pointer in at `rest()`, where the hand was before. `hide` fades it out.
 */
export function useAutoplayPointer(speed: number) {
  const [pointer, setPointer] = useState<PointerState>({
    x: 0,
    y: 0,
    shown: false,
    clicking: false,
    ms: 0,
  });
  const speedRef = useRef(speed);
  speedRef.current = speed;

  const hide = useCallback(() => setPointer((prev) => ({...prev, shown: false})), []);

  const clicker = useCallback((sleep: Sleep, rest: () => {x: number; y: number}): Click => {
    // Where the pointer is, once it has appeared.
    let at: {x: number; y: number} | null = null;
    return async (find, act) => {
      const target = find();
      if (!target) {
        act();
        return;
      }
      const box = target instanceof Element ? target.getBoundingClientRect() : target;
      // A person lands near the middle of a button, not dead on it.
      const x = box.left + box.width * 0.58;
      const y = box.top + box.height * 0.62;
      if (!at) {
        at = rest();
        setPointer({...at, shown: true, clicking: false, ms: 0});
        await sleep(220);
      }
      const ms = Math.min(
        CURSOR_MAX_MS,
        CURSOR_MIN_MS + Math.hypot(x - at.x, y - at.y) * CURSOR_MS_PER_PX,
      );
      at = {x, y};
      setPointer({x, y, shown: true, clicking: false, ms: ms / speedRef.current});
      await sleep(ms + AIM_MS);
      setPointer((prev) => ({...prev, clicking: true}));
      await sleep(CLICK_MS);
      act();
      setPointer((prev) => ({...prev, clicking: false}));
    };
  }, []);

  // Two nested movers, one per axis with different easing, so the pointer
  // travels in a slight arc the way a hand does, not along a ruler.
  const node: ReactNode = useMemo(
    () =>
      typeof document === 'undefined'
        ? null
        : createPortal(
            <div
              aria-hidden="true"
              className={clsx(styles.pointerX, pointer.shown && styles.pointerShown)}
              style={{
                transform: `translateX(${pointer.x}px)`,
                transitionDuration: `${pointer.ms}ms, 200ms`,
              }}>
              <div
                className={styles.pointerY}
                style={{
                  transform: `translateY(${pointer.y}px)`,
                  transitionDuration: `${pointer.ms}ms`,
                }}>
                <svg
                  viewBox="0 0 24 24"
                  className={clsx(styles.pointer, pointer.clicking && styles.pointerClicking)}>
                  <path
                    d="M5.5 2.8v17.4l4.3-4 2.9 6.6 2.9-1.3-2.9-6.5h5.9z"
                    fill="#000"
                    stroke="#fff"
                    strokeWidth="1.3"
                    strokeLinejoin="round"
                  />
                </svg>
              </div>
            </div>,
            document.body,
          ),
    [pointer],
  );

  return {node, clicker, hide};
}
