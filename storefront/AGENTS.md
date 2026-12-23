# storefront/ — Next.js App Router, TypeScript, Tailwind, shadcn/ui, TanStack Query

- TypeScript strict, no `any`. Server Components by default; "use client" only when needed.
- API types come from src/lib/api (`make gen-client`); never hand-write them.
- Design tokens (CSS variables) only: no raw hex colors, no arbitrary pixel values.
- Reuse components from /design; add any new component there.
- Every data view has loading (skeleton), empty and error states.
- Keyboard accessible, visible focus, labeled inputs, alt text on images.
- Vitest for logic, Playwright with axe for flows.
- UI steps: read docs/ui/design-brief.md first; check with `make ui-shots` at 375, 768
  and 1280 px in light and dark themes.
