# Completing the FINRAG application shell

Written against: `53bb47a32f4bae89d13e369624e7f268e621f31e`

## Evidence chain

- Surface: `/dashboard` and the shared `AppShell` rendered by dashboard, chat/research, documents, history, reports, MCP integrations, and settings routes.
- Problem: The desktop sidebar is fixed-width with no collapse control. At widths below 760px the configuration navigation and workspace selector are hidden, with no replacement menu. The top navigation contains workspace, section, identity, and sign-out only; live model health is fetched by the dashboard component instead. The shell has no skip link before its main content.
- Design evidence: The current task requires a collapsible sidebar, all navigation options on mobile, an accessible mobile toggle, live backend-confirmed NVIDIA status in the top navigation, and a skip-to-main-content link. Existing shell owners and styles are `apps/web/src/components/app-shell.tsx` and `apps/web/src/styles/globals.css`; the existing provider contract is `api.providers.nvidiaHealth()` in `apps/web/src/lib/api.ts`.
- Owner: `AppShell` owns shared navigation, workspace context, and topbar composition. `WorkspaceDashboard` currently owns its own provider-health request and must consume shared state after the change.
- Scope and affected surfaces: The shared shell and its dashboard, chat/research, documents, research history, reports, MCP integrations, and settings consumers.
- Validation outcome: The running Next.js app was inspected in the integrated browser. Mobile navigation exposed Settings and the workspace selector at 390×844, Escape closed it, and the collapsed desktop sidebar measured 80px at 1280×900. A screenshot was captured. The API was unavailable, so the shell displayed its real unavailable/error states; authenticated workspace behavior remains unverified.

## Design decision

Keep the existing restrained navy, teal, neutral-surface palette and shared shell. Make `AppShell` the single owner for navigation presentation and provider-health state. On desktop, provide a keyboard-operable control that toggles the existing sidebar between expanded and compact navigation without changing the selected workspace or active route. On mobile, replace the horizontal primary-only strip with a clearly labelled disclosure drawer that includes the workspace selector and every primary and configuration destination. Add an honest, compact topbar provider indicator driven only by the existing health endpoint, with distinct loading, available, unavailable, and request-error states. Add a skip link before the shell and a stable, focusable main-content target.

## Reuse

- Reuse `api.providers.nvidiaHealth()` and the existing `ProviderHealth` contract; do not add another endpoint or poll independently from the dashboard.
- Reuse `Button`, `StatusBadge`, `visually-hidden`, current semantic CSS variables, and Lucide icons already present in the web package.
- Exemplar: `apps/web/src/components/app-shell.tsx` for shared route, workspace, and identity ownership.
- Exemplar: `apps/web/src/components/dashboard/workspace-dashboard.tsx` for current backend-confirmed provider status and failure handling.

## Changes

1. `apps/web/src/components/app-shell.tsx`
   - Change: Add an accessible desktop collapse control and a mobile navigation toggle. The mobile disclosure must expose all existing primary and configuration links plus workspace selection; preserve `aria-current`, selected workspace, and route state when toggling or navigating. Add a focusable main target with a stable ID and a skip link before the application frame. Fetch provider health once in the shell and expose its typed loading, result, and error state to consumers.
   - Preserve: Existing route URLs, role-gated backend behavior, workspace authorization, session handling, and sign-out behavior. Do not infer a healthy model from missing data or request failures.
   - Verify: Keyboard toggling, Escape/selection dismissal for the mobile disclosure, focus return, active route indication, workspace selection, and truthful provider-state labels.

2. `apps/web/src/components/dashboard/workspace-dashboard.tsx`
   - Change: Consume the shell's shared provider-health state instead of issuing a second NVIDIA health request. Keep the existing dashboard provider panel consistent with the topbar status.
   - Preserve: Document loading/error/empty states and the existing provider-health endpoint response semantics.
   - Verify: One provider-health request per shell load; available, unconfigured/unhealthy, loading, and request-error states match the backend result.

3. `apps/web/src/styles/globals.css`
   - Change: Add desktop compact-sidebar, mobile disclosure, topbar status, and focus-visible skip-link styles using existing semantic variables. Ensure the mobile layout does not create document-level horizontal overflow and that collapsed navigation remains understandable to assistive technology.
   - Preserve: Existing palette, typography, focus treatment, reduced-motion behavior, and document/dashboard responsive layouts.
   - Verify: At 1440×900, 1280×800, 768×1024, and 390×844, all shell controls remain visible, usable, and within the viewport.

## Scope

- Inherit: All pages using `AppShell`; shared provider state must be the same on dashboard and other shell routes.
- Verify: Dashboard provider panel, document page, chat/research unavailable state, MCP integrations, settings, and route-active styling.
- Exclude: Backend, database, MCP, RAG, report/chat functionality, dependency changes, redesign of dashboard sections, and fabricated data or successful service states.

## Validation

- Product: Confirm workspace selection remains selected while collapsing/opening navigation and after route changes; confirm all existing routes remain reachable from mobile navigation.
- Interface: Exercise desktop collapse, mobile disclosure open/close, keyboard-only navigation, skip-link focus, provider loading/success/unavailable/error states, and viewports 1440×900, 1280×800, 768×1024, and 390×844. Check document `scrollWidth` does not exceed the viewport.
- System: Confirm `AppShell` is the only provider-health poller and consumers reuse its state; no secret or credential reaches client-rendered content.
- Repository: `pnpm lint` → pass; `pnpm typecheck` → pass; `pnpm format:check` → pass. `pnpm build` → failed during Windows Next.js standalone tracing because symlink creation returned `EPERM`; compilation and static page generation completed, but standalone output finalization did not.
- Browser: Integrated browser interaction check passed for mobile disclosure visibility, Escape dismissal, and desktop collapse width. Full viewport/overflow checks and authenticated workspace switching remain unverified because the API was unavailable.

## Stop conditions

- Stop if the API provider-health response cannot distinguish an unhealthy/unconfigured service from a request failure without changing the existing contract.
- Stop if the mobile navigation cannot preserve every existing route without altering backend authorization or adding a new dependency.
- Stop if the standalone production build remains blocked; record the exact environment failure and do not claim a successful build.

## Design documentation

- Root `DESIGN.md` was not changed; this focused shell update introduced no new design tokens or broader design-system decisions.
