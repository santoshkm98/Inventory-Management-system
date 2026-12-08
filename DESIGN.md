---
name: Stores
description: Stock, orders, requests and batches for a manufacturing store. Calm, dense and honest, with colour reserved for stock state.
colors:
  forest-ink: "#14302B"
  on-forest: "#FFFFFF"
  ink: "#111A16"
  ink-secondary: "#3C4842"
  ink-muted: "#56635C"
  paper: "#ECEFEA"
  surface: "#FFFFFF"
  surface-quiet: "#F6F8F5"
  hover-wash: "#F2F5F1"
  track: "#E4E9E2"
  hairline: "#DCE1DA"
  hairline-strong: "#C0C8BE"
  selected-wash: "#E3EEE9"
  out-signal: "#A3162F"
  out-wash: "#FBE9E6"
  out-line: "#EBC9C3"
  low-signal: "#C98700"
  low-text: "#85500A"
  low-wash: "#FCF1D4"
  low-line: "#EBD7A8"
  ok-quiet: "#3F5248"
  ok-wash: "#E6EBE6"
  ok-mark: "#8C9A92"
  info-slate: "#3A4B62"
  info-wash: "#E4E9EF"
typography:
  page-title:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "22px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  item-title:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "30px"
    fontWeight: 700
    lineHeight: 1.12
    letterSpacing: "-0.025em"
  figure:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "40px"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.035em"
    fontFeature: "tnum"
  panel-title:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "15px"
    fontWeight: 700
    lineHeight: 1.3
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  small:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.4
  label:
    fontFamily: "Public Sans, system-ui, Segoe UI, sans-serif"
    fontSize: "11px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.06em"
  code:
    fontFamily: "Spline Sans Mono, ui-monospace, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.4
rounded:
  bar: "4px"
  chip: "6px"
  control: "10px"
  panel: "12px"
  round: "50%"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  xxl: "24px"
  page: "32px"
components:
  button-primary:
    backgroundColor: "{colors.forest-ink}"
    textColor: "{colors.on-forest}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "40px"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "40px"
  button-small:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 12px"
    height: "32px"
  chip-out:
    backgroundColor: "{colors.out-wash}"
    textColor: "{colors.out-signal}"
    typography: "{typography.small}"
    rounded: "{rounded.chip}"
    height: "24px"
  chip-low:
    backgroundColor: "{colors.low-wash}"
    textColor: "{colors.low-text}"
    typography: "{typography.small}"
    rounded: "{rounded.chip}"
    height: "24px"
  chip-ok:
    backgroundColor: "{colors.ok-wash}"
    textColor: "{colors.ok-quiet}"
    typography: "{typography.small}"
    rounded: "{rounded.chip}"
    height: "24px"
  panel:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.panel}"
    padding: "20px"
  kpi-tile-out:
    backgroundColor: "{colors.out-wash}"
    textColor: "{colors.out-signal}"
    typography: "{typography.figure}"
    rounded: "{rounded.panel}"
    padding: "16px 20px"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "0 12px"
    height: "40px"
  nav-item:
    backgroundColor: "{colors.forest-ink}"
    textColor: "{colors.on-forest}"
    rounded: "{rounded.control}"
    height: "42px"
  nav-item-active:
    backgroundColor: "{colors.on-forest}"
    textColor: "{colors.forest-ink}"
---

# Design System: Stores

## Overview

**Creative North Star: "The Stockroom Daybook"**

A stockroom daybook is a ledger a person trusts at a glance: ruled rows, tabular figures, one pen colour for what is wrong. Stores follows that. The screen is paper-grey and white panels, numbers sit in aligned columns, and the only loud colours are the two that mean stock trouble. A store manager at a desk, or at the counter between tasks, should see what is short, why it is needed and what to do, without reading a paragraph.

The density is working density: tables and lists carry real rows, not marketing cards. Restraint is the point. The forest green appears on the sidebar, the primary action and selection, and almost nowhere else. Red and amber are never decoration; they only appear when an item is Out, Low or short for an order.

The system rejects dashboards that decorate: no gradients, no glass, no coloured side stripes, no charts that need explaining. Every chart is labelled directly and draws at its real width.

**Key Characteristics:**
- Colour means state. Red is Out or short, amber is Low, neutral grey-green is fine, forest green is "you can act here".
- Every flagged item states its reason (the order or batch that needs it) beside its name.
- Tabular figures everywhere a number is compared. Status is always shape plus word, never colour alone.
- Layout responds to its container, so tables drop low-priority columns instead of overflowing.
- Light by default for a lit desk; a full dark theme is one click away and remembered.

## Colors

A cool paper ground, white working panels, one deep forest accent, and a two-signal status vocabulary. The palette is Restrained: neutrals tinted green-grey plus one accent.

### Primary
- **Forest Ink** (#14302B): the sidebar, primary buttons, selected tabs, the active chart line and focus ring. It marks where the user can act or where they are. In dark theme it flips to a pale mint (#D4EBDF) so primary buttons stay the highest-contrast element.

### Secondary
- **Slate Info** (#3A4B62) on **Info Wash** (#E4E9EF): neutral progress states (Ordered, In progress, On order) and the purpose pill on requests. Informational, never alarming.

### Tertiary (status signals)
- **Out Signal** (#A3162F) on **Out Wash** (#FBE9E6), line #EBC9C3: Out of stock, short items, overdue dates, the minimum line on stock charts.
- **Low Amber** (#C98700) mark with **Low Text** (#85500A) on **Low Wash** (#FCF1D4), line #EBD7A8: Low stock, Requested, items running out within two weeks.
- **Quiet Green-Grey** (#3F5248) text on **OK Wash** (#E6EBE6), mark **#8C9A92**: OK, Received, Covered. OK is intentionally quiet so exceptions stand out.

### Neutral
- **Paper** (#ECEFEA): page ground behind panels.
- **Surface** (#FFFFFF): panels, tables, inputs. **Surface Quiet** (#F6F8F5): nested cards inside a panel.
- **Ink** (#111A16), **Ink Secondary** (#3C4842), **Ink Muted** (#56635C): text, all at AA contrast on Surface.
- **Hairline** (#DCE1DA), **Hairline Strong** (#C0C8BE): dividers and control borders. **Hover Wash** (#F2F5F1), **Selected Wash** (#E3EEE9), **Track** (#E4E9E2) for meter and bar tracks.

### Dark theme
Same roles, stepped for a dark ground: paper #0B100E, surface #131A17, ink #E8EFEB, muted #8E9C95, hairline #222D29. Signals become chart-safe marks: Out #D63D6B, Low #BF8700, OK #5E7067; text variants Out #FF8D7E, Low #F0B84A. Both themes' Low/Out pair pass the colour-blind separation check.

### Named Rules
**The Colour Means State Rule.** Red and amber appear only on stock state and shortage. Nothing decorative may use them. If a screen has red on it, something is wrong.

**The Quiet Accent Rule.** Forest green covers under a tenth of any screen: sidebar, one primary action, selection. A second filled green button on the same view is a mistake.

**The Shape Plus Word Rule.** Status is never colour alone. Out is a square, Low a diamond, OK a dot, and each carries its word.

## Typography

**Display and Body Font:** Public Sans (with system-ui, Segoe UI, sans-serif)
**Label/Mono Font:** Spline Sans Mono (with ui-monospace, Consolas), used only for item codes, request and batch numbers.

**Character:** one workhorse sans carries everything, with tight tracking on large figures and open tracking on small uppercase labels. Mono appears only where a code must be read exactly.

### Hierarchy
- **Page title** (700, 22px, 1.2, -0.02em): the screen name in the top bar.
- **Item title** (700, 30px, 1.12, -0.025em): item, order, request and batch headers.
- **Figure** (600, 40px, 1.05, -0.035em, tabular): KPI counts and header figures. Proportional at display size, tabular in columns.
- **Panel title** (700, 15px): every panel and card heading.
- **Body** (400, 14px, 1.5): rows, form text. Table cells are 14px.
- **Small** (400, 12px): reason lines, secondary values, legends, timestamps.
- **Label** (600, 11px, 0.06em, uppercase): table column headers and nav group labels.
- **Code** (400, 12px mono): item codes and document numbers.

### Named Rules
**The Tabular Rule.** Any figure that sits in a column or is compared to another uses tabular numerals and is right-aligned.

**The One Family Rule.** No second display face. Hierarchy comes from size, weight and tracking.

## Layout

An 8-based rhythm with 20px as the working unit: panel padding 20px, grid and panel gaps 20px, page padding 32px (24px when the sidebar is a rail). The content area is capped at 1520px.

The shell is a left sidebar (232px) plus a sticky top bar (68px). Below 1360px the sidebar becomes a 72px icon rail, with a manual collapse toggle that is remembered. The dashboard and detail pages use a 12-column grid, 8/4 for main plus side. Below 1100px every panel stacks to one column and KPIs go two across. The minimum supported width is 1024px.

Tables and lists respond to their own panel width through container queries, not the viewport. Columns drop in priority order: supplier, then min and needed, then days left and created, then level and units. Item name and status never drop. Table text aligns with the panel title; row hover washes extend 12px into the panel padding.

Charts are drawn at the measured width of their container and redrawn when it changes, so type is always 1:1.

### Named Rules
**The Container Decides Rule.** A column hides because its panel is narrow, not because the window is. Never let a table scroll sideways or clip.

**The Aligned Edge Rule.** The left edge of table text, list text and panel titles is one line.

## Elevation & Depth

Flat by default. Depth comes from tonal layering (paper behind white panels) and 1px hairlines, not shadows. Panels carry only an almost invisible `0 1px 2px rgba(17,26,22,.04)`. Floating layers earn real shadows: popovers (`0 18px 48px -16px rgba(0,0,0,.4)`), the command palette (`0 24px 60px -20px rgba(0,0,0,.5)` over a 45% scrim with a 3px blur) and the sticky top bar (a translucent paper with a 10px backdrop blur so content passes under it cleanly).

### Named Rules
**The Flat Until Floating Rule.** Surfaces at rest have no shadow. Only layers that overlay content may cast one.

## Shapes

Soft, regular corners. Panels and KPI tiles 12px, buttons, inputs and tabs 10px, chips and tooltips 6px, bars and meters 4px, avatars full round. Borders are 1px. Bars and meters have rounded ends and a 2px gap between touching segments. Status glyphs are small shapes (square, diamond, dot) that double as the colour-independent cue.

## Components

### Buttons
- **Shape:** gently rounded (10px), 40px tall; small variant 32px for in-row actions.
- **Primary:** Forest Ink fill, white text, one per view. Hover brightens slightly; press nudges down 1px. Disabled turns to Hover Wash with muted text.
- **Secondary:** white with a 1px Hairline Strong border; hover darkens the border to Ink.
- **Danger text:** secondary shape with Out Signal text and Out Line border, for cancel actions.
- **Icon buttons:** 40px square, ghost until hover.

### Chips
- **Style:** 24px tall, 6px radius, soft wash background with matching text and a leading shape.
- **Stock:** Out (square, red), Low (diamond, amber), OK (dot, quiet green).
- **Workflow:** Requested amber, Ordered slate, Received quiet green, Cancelled grey; orders add In progress slate and Ready quiet green; batches Planned amber, In Production slate, Completed quiet green.
- **Stock cover:** Short n items (red), Waiting on stock (slate), Ready to build (green).

### Panels
- **Corner Style:** 12px. **Background:** white on Paper. **Border:** 1px Hairline. **Padding:** 20px.
- Every panel starts with a 15px title and optional right-aligned legend or control. Panels never nest.

### KPI tiles
- Out and Low tiles are washed in their status colour (Out Wash, Low Wash with their lines) and the figure takes the signal colour; other tiles are white. Each is a link with a status shape, a 40px figure and a small delta line. Hover lifts 2px.

### Inputs and segmented controls
- **Style:** 40px, 10px radius, 1px Hairline Strong border on white.
- **Focus:** border becomes Forest Ink with a 3px 20% forest ring. Read-only fields use Hover Wash.
- **Segmented control:** a white tray with the selected segment filled Ink; counts sit inside each segment.

### Navigation
- Dark forest sidebar, 42px items, icons at 18px. Active item is a white tile with forest text and bold weight. Badges show counts (stock needing attention, requests, orders). In rail mode labels hide, tooltips appear and badges become red corner counts.
- Top bar: page title, last-updated time, a search field that opens the command palette (Ctrl or Cmd K, or `/`), a primary New request button, theme toggle, notifications bell and account menu.

### Needs-attention row
The signature list. Each row carries the item name, a one-line reason in muted type with the order or batch reference in bold ("For ORD-3107 · Bluewater Panels", "For 3 orders and batches · 2,100 needed", or "Keeps minimum stock"), a 72px days-left bar with its value, the status chip and the action ("Request 800" or an "On order 1,877" tag). The bar's track is tinted red for 0 to 7 days and amber for 7 to 14.

### Needed-for panel
On every item page: a bar of on hand and on order against total needed, a "Short n" or "Covered" verdict, and a table of each order or batch with customer, product, units needed and due date.

### Level meter and charts
- **Meter:** 8px track with a fill in the status colour and a 2px ink tick at the minimum, which sits one third along on every row so rows compare.
- **Stock chart:** stepped line with receipts as dots, a labelled solid Min line, a red zone below it, a dashed projection to the run-out point with its label ("Out in about 4 d") and a "Today" divider. Gridlines are hairlines, tooltips on hover.
- **Division bars:** proportional Out, Low, OK segments with a 2px gap and counts printed beside, not inside.

### Status timeline
A vertical stepper for requests and orders: filled forest dots for completed steps with who and when, a ringed dot for the current step, muted for pending.

### Command palette and popovers
A 600px centred dialog with grouped results, arrow-key selection and an Enter hint. Notifications and the account menu are 380px popovers anchored under their buttons.

## Do's and Don'ts

### Do:
- **Do** show why an item is short wherever it is flagged: the order or batch reference, and the customer.
- **Do** pair every status colour with a shape and a word.
- **Do** right-align and tabulate any number a person compares.
- **Do** drop low-priority columns by container width and keep name and status.
- **Do** keep one primary button per view, in Forest Ink.
- **Do** label charts directly (end values, the minimum, the run-out) and size them to their container.
- **Do** keep copy minimal: show state, not explanations.

### Don't:
- **Don't** use red or amber for anything other than Out, Low, shortage or overdue.
- **Don't** add decoration: no gradients, glass, coloured side stripes, hard offset shadows or gradient text.
- **Don't** nest panels or stack same-size icon-and-text cards as page structure.
- **Don't** let a table scroll sideways, clip text or wrap an item name past two lines.
- **Don't** put a number in a bar segment that is too narrow to hold it.
- **Don't** use a second typeface or monospace outside codes and document numbers.
- **Don't** animate for decoration; motion only confirms state (bars growing in, a tile lifting, a toast).
