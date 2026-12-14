import {lazy, Suspense, type ReactNode} from 'react';
import BrowserOnly from '@docusaurus/BrowserOnly';
import clsx from 'clsx';
// Figure, badge and caption styling shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
import uiStyles from '../LiveUiDemo/styles.module.css';
import {IMAGE_CREDIT} from '../LiveUiDemo/data';
import styles from './styles.module.css';

// Split out: Radix, React Query and the app's components only download when
// a demo actually renders.
const TranscriptionDemo = lazy(() => import('./TranscriptionDemo'));

/**
 * The Transcription menu, live: the app's real menu in the sidebar footer
 * beside the Transcript panel, with a pretend meeting bot behind it. Walks
 * through joining a call, pausing and resuming, and stopping. With
 * `mode="in_room"` the menu shows its microphone panel instead, with a
 * pretend recorder: pick a microphone, start, and stop. Used in docs/guides/5-transcription.mdx.
 */
export default function LiveTranscriptionDemo({
  caption,
  mode = 'video_conference',
}: {
  caption?: ReactNode;
  mode?: 'video_conference' | 'in_room';
}): ReactNode {
  const placeholder = <div className={styles.placeholder} />;
  return (
    <figure className={loginStyles.figure}>
      <span className={clsx(loginStyles.badge, uiStyles.badge)}>Demo</span>
      <div className={styles.frame}>
        <BrowserOnly fallback={placeholder}>
          {() => (
            <Suspense fallback={placeholder}>
              <TranscriptionDemo mode={mode} />
            </Suspense>
          )}
        </BrowserOnly>
      </div>
      <figcaption className={loginStyles.caption}>
        {caption}
        <span className={uiStyles.credit}>{IMAGE_CREDIT}</span>
      </figcaption>
    </figure>
  );
}
