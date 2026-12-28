import {lazy, Suspense, type ReactNode} from 'react';
import BrowserOnly from '@docusaurus/BrowserOnly';
import clsx from 'clsx';
// Figure, badge and caption styling shared with the other demos.
import loginStyles from '../LiveLoginDemo/styles.module.css';
import uiStyles from '../LiveUiDemo/styles.module.css';
import styles from './styles.module.css';

// Split out: Radix only downloads when the demo actually renders.
const PublishDemo = lazy(() => import('./PublishDemo'));

type LivePublishDemoProps = {
  caption?: ReactNode;
  /** 'publish' (default): the checkboxes, then Publish. 'qc': fixing a Note QC warning only. */
  mode?: 'publish' | 'qc';
};

/**
 * The Publish Notes dialog, live. In docs/guides/9-publishing.mdx it walks
 * through leaving the version's status, note, transcript and recording out or in, then
 * publishing. With mode="qc", in docs/guides/10-note-qc.mdx, it walks through
 * fixing a Note QC warning instead.
 */
export default function LivePublishDemo({caption, mode}: LivePublishDemoProps): ReactNode {
  const placeholder = <div className={styles.placeholder} />;
  return (
    <figure className={loginStyles.figure}>
      <span className={clsx(loginStyles.badge, uiStyles.badge)}>Demo</span>
      <div className={styles.frame}>
        <BrowserOnly fallback={placeholder}>
          {() => (
            <Suspense fallback={placeholder}>
              <PublishDemo mode={mode} />
            </Suspense>
          )}
        </BrowserOnly>
      </div>
      {caption && <figcaption className={loginStyles.caption}>{caption}</figcaption>}
    </figure>
  );
}
