import type {ReactNode} from 'react';
import clsx from 'clsx';
import logoSvg from './logoSvg';
import styles from './styles.module.css';

// The full DNA logo, themed for light and dark. Its build-up animation is
// switched off in the stylesheet, so despite the name it is drawn static.
export default function AnimatedLogo({className}: {className?: string}): ReactNode {
  return (
    <span
      className={clsx(styles.logo, className)}
      dangerouslySetInnerHTML={{__html: logoSvg}}
    />
  );
}
