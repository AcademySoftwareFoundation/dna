# DNA Frontend

This is a monorepo containing the DNA frontend packages.

## Structure

- `packages/core` - TypeScript package without React dependencies. Contains shared utilities, types, and business logic. Can be used stand alone to interact with the DNA backend.
- `packages/app` - React application using Vite, TanStack Query, and Radix Themes.

## Getting Started

### Install Dependencies

```bash
npm install
```

### Development

Run the React app in development mode:

```bash
npm run dev
```

This will start the Vite dev server for the app.

For local development, use the noop auth provider so you can sign in with any email: copy `packages/app/.env.example` to `packages/app/.env` and keep `VITE_AUTH_PROVIDER=none`. The backend should also use `AUTH_PROVIDER=none` (see backend README).

### Development With Docker

From `frontend/`, run:

```bash
docker compose up -d
docker compose logs -f frontend
```

Open http://localhost:5173 after dependency installation finishes. This uses
`node:latest` directly, not the deployment Dockerfile, and runs `npm ci` followed
by the app workspace's `npm run dev`. No host Node.js installation is needed.
The frontend directory is bind-mounted for live editing, while dependencies
stay in Docker volumes. File polling supports network-mounted checkouts.

To run `npm i` inside the running frontend container:

```bash
docker compose exec frontend npm i
```

Configure the app using `packages/app/.env` as above. API and WebSocket URLs
must be reachable from your browser, not just from the container. Start the
backend separately; the default URLs use `localhost:8000`.

After changing dependencies, run `docker compose restart frontend` to reinstall
them. To fetch a newer Node image, run `docker compose pull` followed by
`docker compose up -d`. Stop the dev environment with `docker compose down`;
add `--volumes` to also remove its installed dependencies.

### Build

Build all packages:

```bash
npm run build
```

Build individual packages:

```bash
npm run build:core
npm run build:app
```

### Testing

Run all tests:

```bash
npm run test
```

Run tests once (no watch mode):

```bash
npm run test:run
```

Run tests with coverage:

```bash
npm run test:coverage
```

Run tests for individual packages:

```bash
npm run test --workspace=@dna/core
npm run test --workspace=@dna/app
```

## Packages

### @dna/core

A TypeScript package that provides shared utilities and types. It has no React dependencies and can be used in any TypeScript project.

**Usage:**

```typescript
import { formatDate, isValidUrl, type Version } from '@dna/core';
```

### @dna/app

A React application built with:

- **Vite** - Fast build tool and dev server
- **TanStack Query** - Powerful data synchronization for React
- **Radix Themes** - Beautiful, accessible component library

The app imports and uses the `@dna/core` package.

## Code Formatting, Linting, and Type Checking

The frontend uses [Prettier](https://prettier.io/) for code formatting, [ESLint](https://eslint.org/) for static analysis, and TypeScript for type checking. These tools are automatically checked in CI on pull requests. ESLint covers `@dna/app` and `@dna/core` (`eslint.config.js` in each package). `@dna/app` also enables the React hooks and React refresh plugins.

### Formatting Your Code

To format your code locally, use the npm command:

```bash
npm run format
```

This will format all TypeScript, JSON, CSS, and Markdown files in the frontend monorepo.

### Checking Code Formatting

To check if your code is properly formatted without making changes:

```bash
npm run format:check
```

This command will fail if any files need formatting, which is useful for CI checks.

### Linting

From the `frontend/` directory:

```bash
npm run lint       # report findings in every workspace
npm run lint:fix   # apply ESLint's automatic fixes
```

`npm run lint:fix` rewrites files in place. It does not fix every finding. Run `npm run lint` afterward. It must exit 0 before a change is ready. Warnings do not fail the command. Fix any remaining errors by hand. Do not disable a rule to get a clean run unless the report is a false positive, and then leave a short reason on the disable comment.

Lint one package:

```bash
npm run lint --workspace=@dna/app
npm run lint --workspace=@dna/core
npm run lint:fix --workspace=@dna/app
npm run lint:fix --workspace=@dna/core
```

### Type Checking

To check TypeScript types across all packages:

```bash
npm run typecheck
```

This runs TypeScript's type checker (`tsc --noEmit`) on all packages without emitting any files.

### Formatting and Type Checking Individual Packages

You can also run these commands for individual packages:

```bash
# Format a specific package
npm run format --workspace=@dna/app
npm run format --workspace=@dna/core

# Check formatting for a specific package
npm run format:check --workspace=@dna/app
npm run format:check --workspace=@dna/core

# Type check a specific package
npm run typecheck --workspace=@dna/app
npm run typecheck --workspace=@dna/core
```

## Testing

Both packages use [Vitest](https://vitest.dev/) for testing:

- **@dna/core** - Uses Vitest with Node.js environment for testing utilities and types
- **@dna/app** - Uses Vitest with jsdom environment and React Testing Library for component testing

Test files should be named `*.test.ts` or `*.test.tsx` and placed alongside the source files or in a `__tests__` directory.
