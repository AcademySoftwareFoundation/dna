// Sample playlist for the UI demo. Thumbnails live in static/img/demo; the
// notes are made up to match the stills (from Blender Studio's Charge).

export interface DemoVersion {
  shot: string;
  version: string;
  /** File name under static/img/demo. */
  thumb: string;
  /** Who submitted it. */
  artist: string;
  notes: string[];
}

export const ARTIST = 'Lorne';
/** Who the note is addressed to. */
export const NOTE_TO = 'Dennis';
export const DATE_SUBMITTED = 'Jan 25, 2026';

export const VERSIONS: DemoVersion[] = [
  {
    shot: 'TST_010_0020',
    version: 'anim_v060',
    thumb: 'TST_010_0020.png',
    artist: ARTIST,
    notes: [
      'Candlelit surroundings are good. Want to read the candles and shelves, but not see the back wall.',
      'Rifle handling is looking stiff. Need movement. Have him shift his weight as he lifts it.',
      'Lose the spec on the jacket, should read as worn leather, not wet.',
    ],
  },
  {
    shot: 'TST_010_0030',
    version: 'comp_v020',
    thumb: 'TST_010_0030.png',
    artist: 'John',
    notes: [
      'Structure is getting lost in the haze. Pull it forward a touch.',
      'Want to read the window lights on the structure.',
      'Background mountains are fine.',
      'Remove the post in foreground SL, it draws the eye.',
    ],
  },
  {
    shot: 'TST_010_0040',
    version: 'comp_v005',
    thumb: 'TST_010_0040.png',
    artist: 'Dennis',
    notes: [
      'Hangar lighting is looking good.',
      'Floor is too clean. Add grime and scuffs along the walkway.',
      'Want a slow push in down the walkway, ending on the rack.',
      'Overhead lights are clipping, bring them down half a stop.',
    ],
  },
  {
    shot: 'TST_020_0010',
    version: 'anim_v024',
    thumb: 'TST_020_0010.png',
    artist: 'Ken',
    notes: ['Final pending tech check.'],
  },
  {
    shot: 'TST_020_0020',
    version: 'comp_v003',
    thumb: 'TST_020_0020.png',
    artist: 'Phil',
    notes: [
      'Smoke is too dense, losing the robot silhouette. Thin it out around the head.',
      'Muzzle flash is great, hold it one more frame.',
      'Dial back the teal, it should feel cold, not toxic.',
    ],
  },
  {
    shot: 'TST_010_0010',
    version: 'comp_v001',
    thumb: 'TST_010_0010.png',
    artist: ARTIST,
    notes: [
      'Shot is too dark.',
      'Lift the robot face, want to read the eyes.',
      'Chest light glow is blooming too much, tighten it up.',
      'Chair and room set dressing are looking good.',
      'Need a bit of practical warmth on SR to motivate the light on his face.',
    ],
  },
];

/** A version's submitter, by its shot: "TST_010_0030_comp_v019" -> "John". */
export const artistFor = (versionName: string): string =>
  VERSIONS.find((v) => versionName.startsWith(`${v.shot}_`))?.artist ?? ARTIST;

/** Required by the stills' CC-BY 4.0 license. */
export const IMAGE_CREDIT = 'Stills from Charge © Blender Foundation | studio.blender.org, CC-BY 4.0';

/** The same credit for the screen recordings, which play the film's shots. */
export const FOOTAGE_CREDIT = 'Footage from Charge © Blender Foundation | studio.blender.org, CC-BY 4.0';
