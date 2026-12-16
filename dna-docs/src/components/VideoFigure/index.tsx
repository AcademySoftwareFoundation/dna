import type {ReactNode} from 'react';
import clsx from 'clsx';
import useBaseUrl from '@docusaurus/useBaseUrl';
// The same margins, border and caption as a screenshot.
import figure from '@site/src/components/Figure/styles.module.css';
// The small license line under a demo's caption.
import credits from '@site/src/components/LiveUiDemo/styles.module.css';
import AutoplayVideo from './AutoplayVideo';
import styles from './styles.module.css';

type VideoFigureProps = {
  /** Path relative to the site root, e.g. "video/hiero-sync.mp4". */
  src: string;
  /** A light-mode take of the same recording; `src` is then the dark one. */
  srcLight?: string;
  /** Describes the recording for screen readers. */
  label: string;
  caption?: ReactNode;
  /** A license credit for footage in the recording, in small text under the caption. */
  credit?: string;
};

/**
 * A silent screen recording, framed and captioned like Figure. It loops on
 * its own and keeps the browser's controls so a reader can pause or scrub.
 */
export default function VideoFigure({src, srcLight, label, caption, credit}: VideoFigureProps): ReactNode {
  const dark = useBaseUrl(src);
  const light = useBaseUrl(srcLight ?? src);
  const video = (url: string, themed?: string) => (
    <AutoplayVideo
      src={url}
      className={clsx(figure.image, figure.bordered, themed)}
      style={{borderRadius: 8}}
      aria-label={label}
      controls
    />
  );
  return (
    <figure className={figure.figure}>
      {srcLight ? (
        <>
          {video(dark, styles.darkOnly)}
          {video(light, styles.lightOnly)}
        </>
      ) : (
        video(dark)
      )}
      {(caption || credit) && (
        <figcaption className={figure.caption}>
          {caption}
          {credit && <span className={credits.credit}>{credit}</span>}
        </figcaption>
      )}
    </figure>
  );
}
