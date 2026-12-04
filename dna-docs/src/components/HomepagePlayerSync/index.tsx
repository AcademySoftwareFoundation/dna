import type {ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import useBaseUrl from '@docusaurus/useBaseUrl';
import Heading from '@theme/Heading';
import Carousel from '@site/src/components/Carousel';
import SectionLabel from '@site/src/components/SectionLabel';
// The fading picture-and-copy layout, shared with HomepageShowcase.
import showcase from '@site/src/components/HomepageShowcase/styles.module.css';
// The logo row, shared with the production tracking section.
import integrations from '@site/src/components/HomepageIntegrations/styles.module.css';
// Shows the recording that matches the light/dark theme.
import themed from '@site/src/components/VideoFigure/styles.module.css';
import styles from './styles.module.css';

/** Screen recordings of RV driving DNA, under static/: one per theme. */
const SYNC_VIDEO = 'video/rv-sync.mp4';
const SYNC_VIDEO_LIGHT = 'video/rv-sync-light-mode.mp4';

type Player = {
  name: string;
  href: string;
  /** Full-colour icon under static/img; the same on both themes. */
  logo: string;
  /** On the roadmap rather than shipped: dimmed, with "Planned" by its name. */
  planned?: boolean;
};

const Players: Player[] = [
  {
    // RV ships with Flow Production Tracking, so it goes by Flow PTR's icon.
    name: 'RV',
    href: 'https://www.autodesk.com/products/flow-production-tracking/rv',
    logo: 'img/players/flow-ptr.png',
  },
  {
    name: 'OpenRV',
    href: 'https://github.com/AcademySoftwareFoundation/OpenRV',
    logo: 'img/players/openrv.svg',
  },
  {
    // Hiero's app icon; the plugin covers Nuke Studio too.
    name: 'Hiero',
    href: 'https://www.foundry.com/products/hiero',
    logo: 'img/players/hiero.png',
  },
  {
    name: 'xSTUDIO',
    href: 'https://github.com/AcademySoftwareFoundation/xstudio',
    logo: 'img/players/xstudio.svg',
    planned: true,
  },
  {
    // cineSync Play's app icon, trimmed of the macOS icon padding.
    name: 'cineSync',
    href: 'https://www.cinesync.online/',
    logo: 'img/players/cinesync.png',
    planned: true,
  },
];

function PlayerLogo({name, href, logo, planned = false}: Player) {
  const src = useBaseUrl(logo);
  const label = planned ? `${name} (planned)` : name;
  return (
    <div className={clsx(integrations.platformItem, planned && integrations.planned)}>
      <Link href={href} className={clsx(integrations.platform, styles.iconLink)} title={label}>
        <img src={src} alt={label} className={styles.logo} />
      </Link>
      {/* The player's name, since the logos are icons without one. */}
      <span className={integrations.tag} aria-hidden="true">
        {planned ? `${name} · Planned` : name}
      </span>
    </div>
  );
}

/**
 * A review player driving DNA's in-review version over HTTP, shown with a
 * screen recording of RV over DNA: stepping through RV's sources moves the
 * version in review in DNA's sidebar. Laid out like the animation it
 * replaced and like HomepageShowcase: the recording is scaled to the row's
 * full width and fades into the page to the right and at the bottom, under
 * the copy. There is a take for each of the docs' light and dark modes.
 */
export default function HomepagePlayerSync(): ReactNode {
  const videoSrc = useBaseUrl(SYNC_VIDEO);
  const videoSrcLight = useBaseUrl(SYNC_VIDEO_LIGHT);
  return (
    <section className={showcase.showcase}>
      <div className="container">
        <SectionLabel>Review player integration</SectionLabel>
        <div className={showcase.row}>
          <div className={showcase.stage} aria-hidden="true">
            {/* Both takes are rendered; the stylesheet shows the theme's one. */}
            <video
              className={clsx(styles.video, themed.darkOnly)}
              src={videoSrc}
              autoPlay
              loop
              muted
              playsInline
            />
            <video
              className={clsx(styles.video, themed.lightOnly)}
              src={videoSrcLight}
              autoPlay
              loop
              muted
              playsInline
            />
            <div className={styles.fadeRight} />
            <div className={showcase.fadeBottom} />
          </div>
          <div className={showcase.copy}>
            <Heading as="h2" className={showcase.heading}>
              Use HTTP events to drive what&apos;s in review
            </Heading>
            <p>
              Review players can tell DNA what&apos;s on screen. When the viewed version changes,
              players can send an HTTP request, DNA sets that version in review, and every open
              session gets the change as a live event. Anyone following along jumps to it, so notes
              and transcript segments land on the shot being looked at.
            </p>
            <p>
              Any player that can make an HTTP call can do this, whether it&apos;s RV, a
              studio&apos;s in-house viewer or a web player. Desktop players sign in through DNA&apos;s
              own sign-in page, which hands the sign-in and show straight to the app.{' '}
              <Link to="/docs/7-rv-integration">An RV package</Link> and{' '}
              <Link to="/docs/hiero-integration">a Hiero plugin</Link> have been built to link DNA
              with RV and Hiero.
            </p>
            <p>
              The request is a <code>PUT</code> to the review session&apos;s in-review with the
              playlist and version IDs. If a coordinator has pinned the version in review, DNA
              refuses the change until they unpin it, so skipping ahead in the player doesn&apos;t
              move what's in review.
            </p>
          </div>
        </div>

        <div className={styles.platforms}>
          <SectionLabel>Supported &amp; Planned Players</SectionLabel>
          <Carousel label="Supported and planned review players">
            {Players.map((player) => (
              <PlayerLogo key={player.name} {...player} />
            ))}
          </Carousel>
        </div>
      </div>
    </section>
  );
}
