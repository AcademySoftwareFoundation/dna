import {lazy, Suspense, type ReactNode} from 'react';
import BrowserOnly from '@docusaurus/BrowserOnly';
import clsx from 'clsx';
// Figure, badge and caption styling shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
import uiStyles from '../LiveUiDemo/styles.module.css';
import {IMAGE_CREDIT} from '../LiveUiDemo/data';
// The frame and the demo's height before it loads.
import transcriptionStyles from '../LiveTranscriptionDemo/styles.module.css';

// Split out: Radix, React Query and the app's components only download when
// the demo actually renders.
const RecordingDemo = lazy(() => import('./RecordingDemo'));

/**
 * Recording a review, live, side by side: on the left the app's real
 * Recording menu in DNA's sidebar footer, on the right a pretend RV window
 * with its DNA menu. Walks through letting DNA run the recording in RV, then
 * starting, pausing, resuming and stopping it from DNA. Used in
 * docs/guides/6-recording.mdx.
 */
export default function LiveRecordingDemo({caption}: {caption?: ReactNode}): ReactNode {
  const placeholder = <div className={transcriptionStyles.placeholder} />;
  return (
    <figure className={loginStyles.figure}>
      <span className={clsx(loginStyles.badge, uiStyles.badge)}>Demo</span>
      <div className={transcriptionStyles.frame}>
        <BrowserOnly fallback={placeholder}>
          {() => (
            <Suspense fallback={placeholder}>
              <RecordingDemo />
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
