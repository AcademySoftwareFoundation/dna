import {Suspense, useEffect, type ReactNode} from 'react';
import BrowserOnly from '@docusaurus/BrowserOnly';
import Head from '@docusaurus/Head';
import LayoutProvider from '@theme/Layout/Provider';
import {useColorMode} from '@docusaurus/theme-common';

/** Shows the page in one colour mode without changing the visitor's saved choice. */
function ForceColorMode({mode}: {mode: 'light' | 'dark'}): null {
  const {setColorMode} = useColorMode();
  useEffect(() => {
    // `persist` is supported by the theme but missing from its types.
    (setColorMode as (mode: 'light' | 'dark', options: {persist: boolean}) => void)(mode, {
      persist: false,
    });
  }, [mode, setColorMode]);
  return null;
}

export interface RecordingOptions {
  speed: number;
  loop: boolean;
}

/**
 * A bare page (no navbar or footer) around a self-playing demo: for sending
 * to someone as a link, showing on screen, or recording. Not linked from the
 * site's navigation; see contributing/demo-pages.mdx.
 *
 * Query parameters: `speed` (default 1; 2 plays twice as fast), `loop=0` to
 * play once and stop at the end, and `theme=light` or `theme=dark` to record
 * in that mode whatever the site is set to.
 */
export default function RecordingPage({
  title,
  children,
}: {
  title: string;
  children: (options: RecordingOptions) => ReactNode;
}): ReactNode {
  return (
    <LayoutProvider>
      <Head>
        <title>{title}</title>
        <meta name="robots" content="noindex" />
      </Head>
      <main
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: '100vh',
          padding: 24,
        }}>
        <BrowserOnly>
          {() => {
            const params = new URLSearchParams(window.location.search);
            const theme = params.get('theme');
            return (
              <Suspense fallback={null}>
                {(theme === 'light' || theme === 'dark') && <ForceColorMode mode={theme} />}
                {children({
                  speed: Number(params.get('speed')) || 1,
                  loop: params.get('loop') !== '0',
                })}
              </Suspense>
            );
          }}
        </BrowserOnly>
      </main>
    </LayoutProvider>
  );
}
