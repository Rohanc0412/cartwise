# Design brief

The look of the Cartwise storefront. The tokens are in `storefront/src/app/globals.css`, and every
component is on `/design` in every state. Change a decision here first, then in the tokens.

## Personality
- **Calm, fast, trustworthy.** People come to compare tools and supplies, not to be entertained.
- **Products carry the color.** Photos are the brightest thing on a page; the interface is gray, ink
  and one blue, so any product looks right next to it.
- **The reference is a trade catalog**: slab type, clear prices, thin rules, no decoration.

## Type
- **Hepta Slab for headings and prices.** An antique slab, like the type of old hardware catalogs
  and price tickets. Its tabular digits are sound in every weight. Fraunces has none, and those of
  Besley have a zero that stays thin in bold.
- **Geist for everything else.** Neutral and easy to read at 12–16 px, where the interface lives.
- **Font files are in the repo** (`storefront/src/app/fonts`, Open Font License), so a build needs
  no internet and screenshots always match. They hold only Latin letters.
- **Tabular digits for prices and counts**, so amounts line up in the cart and in lists.
- **Raised cents** in prices from 20 px up; the smallest size keeps "$10.59", because raised cents
  would be too small to read.
- **Sizes:** 12 small print, 14 interface, 16 body, 20 and 24 headings, 36–48 page titles. Inputs
  have 16 px on phones, because iOS zooms in on smaller ones.

## Color
All colors are OKLCH variables with `light-dark(light, dark)`, so both themes are in one place.
- **Warm neutral grays** (hue 75–85, very low chroma): softer than pure gray, but not cream.
- **One accent, blueprint blue** (`primary`), for the main action, links and focus. It is far from
  the hues of sale, success, warning and danger, so it never looks like a status.
- **Success, warning, danger** (`destructive`, the shadcn name) appear as text, icons and soft
  backgrounds. A filled danger button is only for actions that destroy something.
- **`sale` and `stock` are the only loud colors**, for sale prices, their badge and stock bars. If
  something else is as loud, tone it down.
- **Rating stars are ink, not yellow**, so they do not compete with the price.
- **Photos lie on a light mat in both themes** and are multiplied onto it. Catalog photos have white
  backgrounds, which would be hard white boxes in the dark theme.
- **Words of a search are marked in titles** with `highlight`, a pale tint of the accent: easy to find,
  but quieter than the price.
- **Contrast:** at least 4.5:1 for text, 3:1 for the edges of controls.
- **Theme:** the system decides until the shopper picks light or dark.

## Layout
- **4 px spacing scale**: Tailwind's steps; no other values.
- **1280 px maximum width** (`max-w-page`): four or five cards in a row stay easy to scan.
- **Fixed image shapes**, so nothing jumps while photos load: product 1:1, category 4:3, banner 21:9.
- **Lines and space instead of boxes.** Product cards have no frame; the photo mat is the edge.
- **Price directly under the photo**, so prices line up in a row however long the titles are.
- **Small corners** (4 px controls, 8 px dialogs): precise rather than playful.
- **Filters are plain rows with a count**, one active value per group, in a column on the left; below
  1024 px they are in a sheet and wait for "Apply".
- **Long texts start folded** after six lines, so what follows them stays in reach.
- **Shadows only on things that float**: menus, dialogs, sheets, toasts.
- **The add button of a card lies on its photo**, so prices and titles keep their lines.
- **Adding opens the cart next to the page**: the shopper sees what happened and loses no place.
- **Checkout is one question per step.** The time of the hold stays on the screen; below 1024 px the
  total comes before the form, and the items before the Pay button.

## Motion
- **150–250 ms, ease-out**: long enough to see where something came from, never something to wait for.
- **Skeletons, not spinners**, in the size of the content that comes. A loading button keeps its
  label and shows a thin moving bar.
- **Old results stay, dimmed, until the new ones arrive**; a skeleton is only for the first load.
- **Everything stops under `prefers-reduced-motion`**; loading stays visible without movement.

## Words
- Buttons name the action: "Empty cart", not "OK".
- Errors say what happened and what to do; empty states say what comes next.
- In the checkout, a problem also says if the shopper is charged and if the items are still on hold.
- Problems stay on the page as a notice, next to the button that solves them. A toast is only for the
  cart, where the page already shows the result.
