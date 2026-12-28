import type {ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import useBaseUrl from '@docusaurus/useBaseUrl';
import Heading from '@theme/Heading';
import {Plug} from 'lucide-react';
import Carousel from '@site/src/components/Carousel';
import SectionLabel from '@site/src/components/SectionLabel';
// The fading picture-and-copy layout, shared with HomepageShowcase, mirrored.
import showcase from '@site/src/components/HomepageShowcase/styles.module.css';
// The logo row, shared with the production tracking section.
import integrations from '@site/src/components/HomepageIntegrations/styles.module.css';
// Shows the picture that matches the light/dark theme.
import themed from '@site/src/components/VideoFigure/styles.module.css';
import styles from './styles.module.css';

/**
 * Pictures of the app with a drafted note, under static/: one per theme.
 * Captured from the UI demo in docs/guides/3-ui.mdx.
 */
const SCREENSHOT = 'img/features/ai-notes-dark.png';
const SCREENSHOT_LIGHT = 'img/features/ai-notes-light.png';

type Provider = {
  name: string;
  href: string;
  /** Icon under static/img/llm. */
  logo?: string;
  /** A white single-colour mark (the brand's own is black or white): flipped in light mode. */
  mono?: boolean;
};

/**
 * The values `LLM_PROVIDER` accepts, in the backend's llm_providers. Ollama
 * is reached through the `custom` provider, whose default URL is Ollama's.
 */
const Providers: Provider[] = [
  {
    // Anthropic's models, under Claude's mark.
    name: 'Claude',
    href: 'https://www.anthropic.com/claude',
    logo: 'img/llm/claude.svg',
  },
  {
    name: 'OpenAI',
    href: 'https://openai.com/',
    logo: 'img/llm/openai.svg',
    mono: true,
  },
  {
    name: 'Gemini',
    href: 'https://ai.google.dev/',
    logo: 'img/llm/gemini.svg',
  },
  {
    name: 'Ollama',
    href: 'https://ollama.com/',
    logo: 'img/llm/ollama.svg',
    mono: true,
  },
  {
    // Any other server that speaks the OpenAI API (vLLM, ...): no logo of
    // its own, so a plug.
    name: 'OpenAI-compatible',
    href: 'https://github.com/AcademySoftwareFoundation/dna/blob/main/backend/src/dna/llm_providers/custom_provider.py',
  },
];

function ProviderLogo({name, href, logo, mono = false}: Provider) {
  const src = useBaseUrl(logo ?? '');
  return (
    <div className={integrations.platformItem}>
      <Link href={href} className={clsx(integrations.platform, styles.iconLink)} title={name}>
        {logo ? (
          <img src={src} alt={name} className={clsx(styles.logo, mono && integrations.logoInvert)} />
        ) : (
          <Plug className={styles.icon} role="img" aria-label={name} />
        )}
      </Link>
      {/* The provider's name, since the logos are icons without one. */}
      <span className={integrations.tag} aria-hidden="true">
        {name}
      </span>
    </div>
  );
}

/**
 * Note generation and note QC: a screenshot of the app with the AI Assistant's draft
 * under the notes box, pinned to the right and fading leftward into the
 * copy, then the LLM providers the backend supports. Mirrored like
 * HomepageTranscription, so the homepage's pictures alternate sides.
 */
export default function HomepageLlm(): ReactNode {
  const screenshot = useBaseUrl(SCREENSHOT);
  const screenshotLight = useBaseUrl(SCREENSHOT_LIGHT);
  return (
    <section className={showcase.showcase}>
      <div className="container">
        <SectionLabel>AI Integration</SectionLabel>
        <div className={clsx(showcase.row, showcase.rowReverse)}>
          <div className={showcase.stage} aria-hidden="true">
            <div className={styles.picture}>
              {/* Both are rendered; the stylesheet shows the theme's one. */}
              <img
                className={clsx(styles.screenshot, themed.darkOnly)}
                src={screenshot}
                alt=""
                loading="lazy"
              />
              <img
                className={clsx(styles.screenshot, themed.lightOnly)}
                src={screenshotLight}
                alt=""
                loading="lazy"
              />
              <div className={styles.fadeLeft} />
              <div className={styles.fadeTop} />
            </div>
            <div className={styles.fadeBottom} />
          </div>
          <div className={showcase.copy}>
            <Heading as="h2" className={showcase.heading}>
              Get help from an LLM
            </Heading>
            <p>
              DNA can draft a note for the version in review from its transcript, its production
              context and anything you have already written. Insert the draft, copy it, or ask
              for another take; the prompt and glossaries are yours to edit.{' '}
              <Link to="/docs/7-ai">Read the AI guide</Link>.
            </p>
            <p>
              The same model can check notes before they go out. Write checks in plain language
              and DNA flags the notes that fail, suggests a fix, and blocks publishing on
              errors. <Link to="/docs/10-note-qc">Read the Note QC guide</Link>.
            </p>
            <p>
              The model is your choice: set <code>LLM_PROVIDER</code> to a hosted provider, or
              point DNA at any OpenAI-compatible server you run yourself, so transcripts can stay
              inside your own infrastructure.
            </p>
          </div>
        </div>

        <div className={styles.platforms}>
          <SectionLabel>Supported LLM Providers</SectionLabel>
          <Carousel label="Supported LLM providers">
            {Providers.map((provider) => (
              <ProviderLogo key={provider.name} {...provider} />
            ))}
          </Carousel>
        </div>
      </div>
    </section>
  );
}
