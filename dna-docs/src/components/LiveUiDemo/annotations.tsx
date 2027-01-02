import type {ReactNode} from 'react';

/**
 * What a reviewer draws over the demos' in-review still (TST_010_0020) in
 * RV, as SVG shapes in a 100 x 56 box over the picture: a ring round the
 * rifle with an arrow to it, then a line along the jacket with a tick. Each
 * shape has a path length of 1, so it can be drawn in with a dash offset.
 * Shown on the publish demo's clip thumbnails and, live, in the recording
 * demo's RV window.
 */
export const ANNOTATIONS: ReactNode[] = [
  <>
    <ellipse cx="46" cy="33" rx="17" ry="7" transform="rotate(-8 46 33)" pathLength={1} />
    <path d="M78 14 L64 26 M64 26 l1.5 -6 M64 26 l6 -0.5" pathLength={1} />
  </>,
  <>
    <path d="M52 22 q8 6 5 16 q-2 6 -9 8" pathLength={1} />
    <path d="M70 30 l4 5 l8 -11" pathLength={1} />
  </>,
];

/** The box the shapes above are drawn in. */
export const ANNOTATION_BOX = {width: 100, height: 56};
