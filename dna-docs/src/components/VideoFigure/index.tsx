import type {ReactNode} from 'react';
import clsx from 'clsx';
import useBaseUrl from '@docusaurus/useBaseUrl';
// The same margins, border and caption as a screenshot.
import figure from '@site/src/components/Figure/styles.module.css';
import styles from './styles.module.css';

type VideoFigureProps = {
  /** Path relative to the site root, e.g. "video/hiero-sync.mp4". */
  src: string;
  /** A light-mode take of the same recording; `src` is then the dark one. */
  srcLight?: string;
  /** Describes the recording for screen readers. */
  label: string;
  caption?: ReactNode;
};

/**
 * A silent screen recording, framed and captioned like Figure. It loops on
 * its own and keeps the browser's controls so a reader can pause or scrub.
 */
export default function VideoFigure({src, srcLight, label, caption}: VideoFigureProps): ReactNode {
  const dark = useBaseUrl(src);
  const light = useBaseUrl(srcLight ?? src);
  const video = (url: string, themed?: string) => (
    <video
      src={url}
      className={clsx(figure.image, figure.bordered, themed)}
      style={{borderRadius: 8}}
      aria-label={label}
      autoPlay
      loop
      muted
      playsInline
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
      {caption && <figcaption className={figure.caption}>{caption}</figcaption>}
    </figure>
  );
}
