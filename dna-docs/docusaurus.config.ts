import {themes as prismThemes} from 'prism-react-renderer';
import type {Config} from '@docusaurus/types';
import type * as Preset from '@docusaurus/preset-classic';
import type * as OpenApiPlugin from 'docusaurus-plugin-openapi-docs';
import type {PluginOptions as SearchOptions} from '@easyops-cn/docusaurus-search-local';
import dnaAppEmbed from './plugins/dna-app-embed';
import defaultNotePrompt from './plugins/default-note-prompt';
import searchHighlight from './plugins/search-highlight';

// This runs in Node.js - Don't use client-side code here (browser APIs, JSX...)

// CI sets these from the repository Pages settings. Local `npm start` leaves
// them unset so the dev server stays at `/`.
const docsUrl = process.env.DOCS_URL;
const docsBaseUrl = process.env.DOCS_BASE_URL;

function withBaseSlash(baseUrl: string): string {
  if (baseUrl === '' || baseUrl === '/') {
    return '/';
  }
  const withLeading = baseUrl.startsWith('/') ? baseUrl : `/${baseUrl}`;
  return withLeading.endsWith('/') ? withLeading : `${withLeading}/`;
}

const baseUrl = docsBaseUrl ? withBaseSlash(docsBaseUrl) : '/';

type PrismTheme = typeof prismThemes.oneLight;

// Recolour the One themes' green (strings, attr values, ...) to the emerald
// used by the POST badge and 2xx tab in custom.css. Light mode takes a
// darker shade of that emerald so code text stays readable on the pale
// code background.
function withEmeraldStrings(
  theme: PrismTheme,
  green: string,
  emerald: string,
): PrismTheme {
  return {
    ...theme,
    styles: theme.styles.map((entry) =>
      entry.style.color === green
        ? {...entry, style: {...entry.style, color: emerald}}
        : entry,
    ),
  };
}

const config: Config = {
  title: 'Dailies Notes Assistant',
  tagline: 'An open-source note-taking tool from the Academy Software Foundation that helps VFX teams capture review feedback.',
  favicon: 'img/favicon.svg',
  // Safari (incl. iOS) doesn't take SVG favicons; it picks these PNGs, cut
  // from the SVG, while Chrome and Firefox keep the vector. Unlike `favicon`,
  // headTags aren't base-URL aware.
  headTags: [
    ...[32, 256].map((size) => ({
      tagName: 'link',
      attributes: {
        rel: 'icon',
        type: 'image/png',
        sizes: `${size}x${size}`,
        href: `${baseUrl}img/favicon-${size}.png`,
      },
    })),
    // The accent easter egg (src/accent.ts): restore a reader's chosen accent
    // before first paint, so the page doesn't flash indigo on reload.
    {
      tagName: 'script',
      attributes: {},
      innerHTML:
        "try{var a=localStorage.getItem('dna-docs-accent');" +
        "if(a)document.documentElement.dataset.accent=a}catch(e){}",
    },
  ],

  // Future flags, see https://docusaurus.io/docs/api/docusaurus-config#future
  future: {
    v4: true, // Improve compatibility with the upcoming Docusaurus v4
  },

  // Local builds keep the dev origin and a root base path. The GitHub Pages
  // workflow overrides both from the repository Pages settings.
  url: docsUrl && docsUrl.length > 0 ? docsUrl : 'http://localhost:3000',
  baseUrl,

  // Used by `npm run deploy` to push the build to GitHub Pages.
  organizationName: 'AcademySoftwareFoundation',
  projectName: 'dna',
  deploymentBranch: 'gh-pages',

  onBrokenLinks: 'throw',

  // Same DM Sans the app loads (frontend/packages/app/src/index.css), plus a
  // monospace face for code.
  stylesheets: [
    {
      href: 'https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,100..1000;1,9..40,100..1000&family=JetBrains+Mono:wght@400;500&display=swap',
      type: 'text/css',
    },
  ],

  // Even if you don't use internationalization, you can use this field to set
  // useful metadata like html lang. For example, if your site is Chinese, you
  // may want to replace "en" with "zh-Hans".
  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
  },

  presets: [
    [
      'classic',
      {
        // User guides: the default docs instance, plain MDX at /docs.
        // Deliberately left on the stock doc item component - only the API
        // instance below opts into @theme/ApiItem.
        docs: {
          sidebarPath: './sidebars.ts',
        },
        // No blog on this site - it's a documentation site.
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  plugins: [
    // Lets guides embed real DNA app components as live demos.
    dnaAppEmbed,
    // The backend's default note prompt, for the AI guide's prompt demo.
    defaultNotePrompt,
    // On-page search highlights for in-body results only.
    searchHighlight,
    // Backend docs: a second content-docs instance at /api, rendered with the
    // OpenAPI theme's doc item so generated pages get the API demo panel.
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'api',
        path: 'api',
        routeBasePath: 'api',
        sidebarPath: './sidebarsApi.ts',
        docItemComponent: '@theme/ApiItem',
      },
    ],
    // Deployment docs: a third content-docs instance at /deployment, plain
    // MDX like the user guides.
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'deployment',
        path: 'deployment',
        routeBasePath: 'deployment',
        sidebarPath: './sidebarsDeployment.ts',
      },
    ],
    // Integrations docs: connecting review players and other tools to DNA,
    // at /integrations.
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'integrations',
        path: 'integrations',
        routeBasePath: 'integrations',
        sidebarPath: './sidebarsIntegrations.ts',
      },
    ],
    // Frontend developer docs: how the web app is built, at /frontend.
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'frontend',
        path: 'frontend',
        routeBasePath: 'frontend',
        sidebarPath: './sidebarsFrontend.ts',
      },
    ],
    // Contributing docs: the contribution process and how this site works,
    // at /contributing.
    [
      '@docusaurus/plugin-content-docs',
      {
        id: 'contributing',
        path: 'contributing',
        routeBasePath: 'contributing',
        sidebarPath: './sidebarsContributing.ts',
      },
    ],
    [
      'docusaurus-plugin-openapi-docs',
      {
        id: 'openapi',
        // Generate into the 'api' docs instance declared above.
        docsPluginId: 'api',
        config: {
          backend: {
            // Copied from the backend's committed spec (backend/docs/openapi.json)
            // by scripts/fetch-openapi.sh, which also injects `servers`.
            specPath: 'openapi/backend.json',
            // Generated into a subfolder so the hand-written api/index.mdx
            // landing page survives clean-api-docs.
            outputDir: 'api/reference',
            sidebarOptions: {
              // The spec's x-tagGroups split tags into "Production Tracking"
              // (proxied to the provider) and "DNA" (DNA's own storage).
              groupPathsBy: 'tagGroup',
              categoryLinkSource: 'tag',
            },
          } satisfies OpenApiPlugin.Options,
        },
      },
    ],
    // Required by docusaurus-theme-openapi-docs, which ships .scss.
    'docusaurus-plugin-sass',
  ],

  themes: [
    'docusaurus-theme-openapi-docs',
    // Offline search: the index is built with the site, so it works on
    // GitHub Pages with no external service. Only in production builds -
    // `npm start` shows the search bar but has no index to search.
    [
      '@easyops-cn/docusaurus-search-local',
      {
        // All docs instances: user guides, frontend, the backend API,
        // integrations, deployment and contributing.
        docsRouteBasePath: ['docs', 'frontend', 'api', 'integrations', 'deployment', 'contributing'],
        docsDir: ['docs', 'frontend', 'api', 'integrations', 'deployment', 'contributing'],
        indexBlog: false,
        hashed: true,
        explicitSearchResultPath: true,
        highlightSearchTermsOnTargetPage: true,
        // Icon-only search that opens on click (custom.css); no hotkey.
        searchBarShortcut: false,
        searchBarShortcutHint: false,
      } satisfies SearchOptions,
    ],
  ],

  themeConfig: {
    // og:image / twitter:image for every page (link previews in Slack,
    // GitHub, social). Resolved against `url` + `baseUrl` above.
    image: 'img/dna-social-card.png',
    // Dark-first like the DNA app; the navbar toggle still switches to light.
    colorMode: {
      // Follow the visitor's system setting; light only if it gives none.
      defaultMode: 'light',
      respectPrefersColorScheme: true,
    },
    navbar: {
      logo: {
        alt: 'Dailies Notes Assistant',
        src: 'img/logo-full-light.svg',   // light mode
        srcDark: 'img/logo-full-dark.svg', // dark mode
      },

      items: [
        {to: '/about', label: 'About', position: 'right'},
        // Lands on the Introduction rather than the generated Guides
        // category index; stays highlighted anywhere in the user guides.
        {
          type: 'doc',
          docId: 'guides/introduction',
          position: 'right',
          label: 'User Guides',
        },
        // For people hosting or building on DNA. The label opens the
        // /developers landing page; hovering shows the two sections.
        // activeBasePath on the items lets the dropdown stay highlighted
        // anywhere in either section (docSidebar items have no `to` for it to
        // match on).
        {
          type: 'dropdown',
          label: 'Developer Docs',
          to: '/developers',
          position: 'right',
          items: [
            {
              type: 'docSidebar',
              docsPluginId: 'frontend',
              sidebarId: 'frontendSidebar',
              label: 'Frontend',
              activeBasePath: 'frontend',
            },
            {
              type: 'docSidebar',
              docsPluginId: 'api',
              sidebarId: 'openApiSidebar',
              label: 'Backend API',
              activeBasePath: 'api',
            },
            {
              type: 'docSidebar',
              docsPluginId: 'integrations',
              sidebarId: 'integrationsSidebar',
              label: 'Integrations',
              activeBasePath: 'integrations',
            },
            {
              type: 'docSidebar',
              docsPluginId: 'deployment',
              sidebarId: 'deploymentSidebar',
              label: 'Deployment',
              activeBasePath: 'deployment',
            },
            {
              type: 'docSidebar',
              docsPluginId: 'contributing',
              sidebarId: 'contributingSidebar',
              label: 'Contributing',
              activeBasePath: 'contributing',
            },
          ],
        },
        {
          href: 'https://github.com/AcademySoftwareFoundation/dna',
          label: 'GitHub',
          position: 'right',
        },
        // Last right-hand item: sits just left of the light/dark toggle, and
        // stays in the bar (top right) on mobile.
        {type: 'search', position: 'right'},
      ],
    },
    footer: {
      // 'light' lets custom.css colour the footer to match the page in both
      // modes; 'dark' hardcodes Infima's grey.
      style: 'light',
      links: [
        {
          title: 'User Guides',
          items: [
            {
              label: 'Introduction',
              to: '/docs',
            },
            {
              label: 'Logging In',
              to: '/docs/2-login',
            },
            {
              label: 'User Interface',
              to: '/docs/3-ui',
            },
            {
              label: 'In-Review Workflow',
              to: '/docs/4-in-reivew',
            },
            {
              label: 'Transcription',
              to: '/docs/5-transcription',
            },
            {
              label: 'Recording',
              to: '/docs/6-recording',
            },
            {
              label: 'AI Integration',
              to: '/docs/7-ai',
            },
            {
              label: 'RV Integration',
              to: '/docs/8-rv-integration',
            },
            {
              label: 'Hiero Integration',
              to: '/docs/hiero-integration',
            },
            {
              label: 'Publishing',
              to: '/docs/9-publishing',
            },
            {
              label: 'Note Quality Control',
              to: '/docs/10-note-qc',
            },
            {
              label: 'Settings',
              to: '/docs/11-settings',
            },
          ],
        },
        {
          title: 'Developer Docs',
          items: [
            {
              label: 'Overview',
              to: '/developers',
            },
            {
              label: 'Frontend',
              to: '/frontend',
            },
            {
              label: 'Backend API',
              to: '/api',
            },
            {
              label: 'Integrations',
              to: '/integrations',
            },
            {
              label: 'Deployment',
              to: '/deployment',
            },
            {
              label: 'Contributing',
              to: '/contributing',
            },
          ],
        },
        {
          title: 'Project',
          items: [
            {
              label: 'DNA on GitHub',
              href: 'https://github.com/AcademySoftwareFoundation/dna',
            },
            {
              label: 'Academy Software Foundation',
              href: 'https://www.aswf.io/',
            },
          ],
        },
        {
          title: 'This Site',
          items: [
            {
              label: 'About',
              to: '/about',
            },
            {
              label: 'Source',
              href: 'https://github.com/AcademySoftwareFoundation/dna/tree/main/dna-docs',
            },
          ],
        },
      ],
      copyright: `Copyright © ${new Date().getFullYear()} Dailies Notes Assistant: A Project of The Academy Software Foundation`,
    },
    prism: {
      theme: withEmeraldStrings(
        prismThemes.oneLight,
        'hsl(119, 34%, 47%)',
        '#059669',
      ),
      darkTheme: withEmeraldStrings(
        prismThemes.oneDark,
        'hsl(95, 38%, 62%)',
        '#34d399',
      ),
      // bash isn't in prism-react-renderer's default bundle; needed for the
      // cURL tab below and the shell blocks in the guides.
      additionalLanguages: ['bash'],
    },
    // Code-sample tabs shown in the API demo panel. Unset, the OpenAPI theme
    // offers all 18 generator targets; keep it to the commonly used ones.
    // Tabs render in this order.
    languageTabs: [
      // The theme has no 'bash' logo; 'curl' gets the tab its curl styling,
      // and custom.css swaps in the official curl symbol.
      {language: 'curl', highlight: 'bash', logoClass: 'curl'},
      // Default to requests; http.client stays available as a variant sub-tab.
      {language: 'python', highlight: 'python', logoClass: 'python', variant: 'requests'},
      // Browser fetch - what the frontend and Chrome extension actually use.
      {language: 'javascript', highlight: 'javascript', logoClass: 'javascript', variant: 'fetch'},
      {language: 'c', highlight: 'c', logoClass: 'c'},
      {language: 'rust', highlight: 'rust', logoClass: 'rust'},
      {language: 'go', highlight: 'go', logoClass: 'go'},
    ],
  } satisfies Preset.ThemeConfig,
};

export default config;
