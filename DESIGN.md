---
name: TANGO middleware
description: A black-and-white operator workspace for adjusting settings beside live evidence.
colors:
  ink: "#111"
  muted: "#555"
  line: "#d4d4d4"
  surface: "#f5f5f5"
  paper: "white"
  accent: "#ff2975"
  accent-hover: "#ff5d97"
  danger: "#ae1827"
  ok: "#17613c"
  warn: "#835300"
  button-hover: "#ededed"
  field-border: "#888"
  video-ground: "#e5e5e5"
  changes-ground: "#fff4f8"
  danger-ground: "#fff0f2"
  selection: "#ffc1d7"
typography:
  display:
    fontFamily: "Bricolage, Arial, sans-serif"
    fontSize: "42px"
    fontWeight: 750
    lineHeight: 1.1
    letterSpacing: "-0.035em"
  headline:
    fontFamily: "Bricolage, Arial, sans-serif"
    fontSize: "24px"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.02em"
  wordmark:
    fontFamily: "Bricolage, Arial, sans-serif"
    fontSize: "28px"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "16px"
    lineHeight: 1.35
  body:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  control-label:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 600
  help:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "13px"
    lineHeight: 1.5
  mono:
    fontFamily: "ui-monospace, Consolas, monospace"
    fontSize: "13px"
    lineHeight: 1.6
rounded:
  button: "11px"
  field: "8px"
  video: "16px"
  video-label: "6px"
  circle: "50%"
spacing:
  "8": "8px"
  "12": "12px"
  "16": "16px"
  "20": "20px"
  "24": "24px"
  "28": "28px"
  "42": "42px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.button}"
    padding: "10px 16px"
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.ink}"
    rounded: "{rounded.button}"
    padding: "10px 16px"
  button-primary-hover:
    backgroundColor: "{colors.accent-hover}"
  button-quiet:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.button}"
    padding: "10px 0"
  button-stop:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.danger}"
    rounded: "{rounded.button}"
    padding: "10px 16px"
  button-stop-engaged:
    backgroundColor: "{colors.danger}"
    textColor: "{colors.paper}"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.field}"
    padding: "9px 11px"
  step-current:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.button}"
    padding: "8px 13px"
  video:
    backgroundColor: "{colors.video-ground}"
    rounded: "{rounded.video}"
  changes:
    backgroundColor: "{colors.changes-ground}"
    textColor: "{colors.ink}"
    padding: "12px 4%"
  setting-comparison:
    textColor: "{colors.ink}"
    padding: "16px 0 0"
  message:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.button}"
    padding: "13px 20px"
---

# Design System: TANGO middleware

## Overview

**Creative North Star: "Régler et comprendre"**

The workspace makes a setting understandable by keeping its live evidence beside the control. Strong black-and-white contrast comes from the official TANGO identity; rounded controls and large Bricolage headings give a plain, approachable working surface. Pink identifies primary continuation and keeping the current settings. It is an interface accent, not an official TANGO brand colour.

The interface is moderately dense: the image has room to be read, while exact values, units, trade-offs and measured results stay available. Task sections are divided by fine grey rules rather than stacked decorative cards. The official supplied logo is used intact and credited to Eloi Landes. The rejected beige palette, floor-plan console and decorative rails do not define this system.

**Key Characteristics:**
- Black text, white ground, restrained grey separators and one pink action accent.
- Local Geist for controls and readable measurements; local Bricolage for headings and wordmark.
- Clear rounded controls and image frames with a visible black focus outline.
- Live evidence beside precise controls, followed by an explicit keep-or-undo decision.
- Responsive reading order: evidence first, contextual controls immediately after.

This is a code-led record of the implemented operator workspace, not an approved visual comp. The primary source is `tango_mw/web/static/workspace.css`, with structure and behaviour from `workspace.html` and `workspace.js`. The root route serves that workspace. `/tools` remains a compatibility surface using `tools.html`, its existing `style.css`, and the black/white/pink overrides in `tools-theme.css`; its older component geometry is not the model for new workspace screens.

## Colors

The palette is neutral and high contrast, with a vivid action accent and meaningful status colours. The frontmatter records source values; names describe their implemented use.

### Primary
- **Action Pink** (`accent`): continuation buttons, Keep settings and assigned tag markers. Its lighter hover is a button state, not another brand accent.

### Neutral
- **Ink / Paper** (`ink`, `paper`): text, selected navigation, focus and the main white ground; current steps invert these roles.
- **Muted / Line / Surface** (`muted`, `line`, `surface`): secondary text, fine separators and neutral notices or code surfaces.
- **Control Neutrals** (`button-hover`, `field-border`, `video-ground`): button hover, input strokes and the image loading ground.
- **Selection** (`selection`): selected text with ink text.

### Functional states
- **Ready Green / Warning Ochre / Danger Red** (`ok`, `warn`, `danger`): status words; danger also outlines the global stop and fills its engaged state.
- **Live-change Tint / Danger Tint** (`changes-ground`, `danger-ground`): the live unsaved-settings strip and stopped/error notice.

**The Action and State Rule.** Pink identifies primary continuation, keeping settings and assigned image tags. Green, ochre and red communicate measured status or stop/error conditions; preserve their accompanying words.

## Typography

**Display Font:** local Bricolage (Bricolage Grotesque source file), with Arial and sans-serif fallbacks.
**Body Font:** local Geist, with Arial and sans-serif fallbacks.
**Mono Font:** platform monospace for preformatted output only.

The pairing gives task headings a strong silhouette while keeping controls and changing values plain. Numeric alignment comes from `font-variant-numeric: tabular-nums` on the root; measurements do not use a separate loaded mono family.

### Hierarchy
- **Display:** the task title; the frontmatter desktop role reduces to (34px) on phones. Titles are limited to (28ch).
- **Headline:** contextual section headings; reduces to (23px) on phones.
- **Wordmark:** TANGO beside the official image; reduces to (25px) on phones.
- **Title:** short subsection heads in the body face.
- **Body:** instructions and form controls; root size reduces to (15px) on phones. Ordinary paragraphs have a (72ch) maximum.
- **Control label:** exact-value headings, with a stronger label and adjacent numeric value.
- **Help:** consequences and trade-offs. Small video captions, units/endpoints and measurement notes use (12px); the footer uses (11px).

**The Two Voices Rule.** Use Bricolage for the wordmark and task headings. Use Geist for instructions, controls and measurements; tabular figures keep changing values readable.

## Layout

The primary workspace has a compact sticky header containing logo, project selection, full controls and global stop. A horizontal row of seven directly accessible setup steps follows it. Main content is centred within (1600px), padded (28px 4% 32px) on desktop. A task title and short explanation precede the working area.

The recurring desktop grid gives evidence and controls a (1.65fr / 1fr) split with a minimum control width of (320px) and a (42px) gap. Evidence is sticky at (112px), moving to (175px) while the live-changes strip is present. The project screen uses equal columns. Camera thumbnails use two columns; the primary video uses a contained image in an aspect-ratio frame (1.65), never a cropped decorative background.

At (1000px) and below, the workspace becomes one column with a (30px) gap, evidence stops sticking, and page padding becomes (24px). At (620px) and below, the header wraps, page padding becomes (23px 20px), camera thumbnails stack and the step row remains horizontally scrollable. The changes strip becomes part of the page flow. On wide recognition screens from (1250px), the evidence video is limited to (300px) high with ratio (2), leaving room for measurements.

Controls use repeated small gaps, labels above or beside values, and fine top rules between related groups. A section's final primary continuation is separated by a top rule. Recognition uses local section links and a longer control column; motion trial controls and downloadable recorded results remain within that flow.

## Elevation & Depth

The workspace is flat. White ground, grey rules, neutral notice backgrounds and black selected states establish hierarchy. Sticky positioning keeps evidence and live state visible without giving those sections shadows. The transient bottom-centred message alone uses the source shadow (`0 8px 24px #0002`).

**The Flat Workspace Rule.** Working sections stay flat, separated by spacing and fine rules. The transient message is the floating surface with a shadow.

## Shapes

Buttons and messages have the same clear rounded corners; input fields are slightly tighter, image frames broader, and image labels smaller. The precise radii live in the frontmatter. Controls and separators generally use a (1px) stroke. Current-step numbers are circular outlined markers (23px); current steps invert their number and button colours. Selected camera tiles use a (3px) black outline offset by (2px). Assigned image-tag labels are rounded capsules (20px radius), while crop selection is a direct pink rectangle over the image.

## Components

### Buttons
Bordered white buttons use ink strokes and text. Primary buttons add the pink fill and weight (650); stop buttons use danger text and border at the same weight. The engaged stop has white text on danger. Quiet actions retain an underline and transparent border. Hover uses the neutral fill except for the pink primary. Disabled buttons use grey text, fill and border and a default cursor. Keyboard focus is a (3px) ink outline offset (4px).

Background and border transitions run for (.16s ease) only when reduced motion is not requested. The source has no custom pressed transform.

### Inputs / Fields
White fields use a grey border, the field radius and visible keyboard outline. Native black-accent range sliders accompany numeric entry, units, endpoint labels where useful, and help text. Numeric values stay editable; automatic or unsupported values are explained rather than replaced with invented measurements. Full settings remain available in native disclosures. Checkboxes use native controls at (18px).

### Navigation
Setup steps are direct navigation, with a black current-step capsule and numbered circle. They stay horizontally scrollable on small screens. Contextual tabs use muted text and a (3px) black bottom rule for selection. Robot selectors use bordered buttons and black selected states. These are task controls, not a decorative navigation rail.

### Live Evidence and Precise Controls
The selected camera and “View all cameras” control sit above the dominant live image. A small source label identifies the source and simulation state. Below it, the footer separates preview limits from actual processing, and the cadence strip links to recognition/performance. Both camera adjustment and recognition show an applying/settling message, scene coverage and a disclosure of each robot’s fresh update rate and observation age. Coverage states how many enabled robots were observed in the last second; a scene cycle requires a fresh observation of every enabled robot. Phone sources show independently measured receiver FPS before recognition; other sources explicitly say that independently received FPS is unavailable. Recognition adds a paired label/value measurement list for analysis work, recognition, global searches, local decoding and oldest observation age. Empty video uses an explanatory waiting message.

Each adjustment pairs a label with an exact numeric value and its unit, a native range where appropriate, and the effect/trade-off beneath. All-camera mode renders selectable image tiles and a source-specific processed rate. KLT global/local frame-interval controls also show an estimated nominal duration and frequency derived from settled processed throughput. The estimate waits while measurements settle. Tracking failures or the decoding-age limit can cause earlier local checks; an image-gap reset triggers a whole-image search. On small screens this evidence precedes its controls in the same DOM order.

### Live Changes
Changing settings reveals an explicit live, unsaved status strip with Undo changes and pink Keep settings. Applying changes has its own wording and disables keeping until the request completes. The strip is sticky below the header on desktop and flows naturally on phones. It does not imply that a requested setting has already produced a measured improvement.

The evidence column adds a flat “Before / current” comparison while settings are dirty. The first edit freezes the preceding configuration and measurement snapshot; valid settled values supply the Before column, while stale or unsettled values say “Not yet measured”. Current processed rate and analysis work update after settling. A native disclosure lists each exact old and current setting. Keep clears the baseline after saving; Undo restores the changed values and clears the comparison. The view states that these observations are not a controlled trial.

The comparison is separated by a fine top rule, with (20px) top margin and (16px) top padding. It reuses the compact trial-table treatment and a small subsection title, without a new card or shadow. Exact changed-value text wraps rather than widening the evidence column.

### Recorded Trials and Status
Motion trials sit in the recognition workspace with tag selection, action, speed and duration, visible start/stop recording actions, a compact results table and a previous-trials disclosure. History lists the protocol/settings context and a report download. Tables preserve readable numeric columns through horizontal overflow when needed. Simulation and missing evidence use explicit words rather than a fabricated chart or benchmark.

### Notices / Messages
Neutral connection notices and tinted stop/live-change bands span the page width. Status rows pair a descriptive label with a state word, including green, warning or danger where meaningful. Transient messages appear bottom-centred, ink with white text; errors use the darker source error fill. A short (.18s ease-out) entrance is enabled only without reduced-motion preference.

## Do's and Don'ts

### Do:
- Do preserve the exact supplied black-and-white TANGO logo and the Eloi Landes credit.
- Do use pink for primary continuation and keeping live settings, with black text.
- Do pair adjustable continuous values with numeric entry, units and explanatory trade-offs.
- Do keep the relevant image and observed results adjacent to controls on wide screens and before them on narrow screens.
- Do expose keyboard focus with the implemented black outline and preserve reduced-motion behaviour.
- Do label simulated evidence, unavailable measurements and live unsaved changes explicitly.

### Don't:
- Don't restore the rejected beige palette, decorative rails, textures or hatching.
- Don't describe the pink accent or the replaced red accent as an official TANGO brand colour.
- Don't substitute decorative imagery for the live video or hide precise values behind coarse presets.
- Don't turn ordinary work sections into shadowed cards or remove status wording in favour of colour alone.

## Guided project workspace

The project chooser is the start screen. An opened project centres its live field plan, with the next observable setup action alongside it and expandable contextual settings below. Setup connects sources before tag reading, field assignment and camera placement. Compact goal headings occupy the evidence column on desktop so the controls can begin higher. Reading checks are measured per tag; placement checks require the four assigned corner IDs in the selected camera. An animated present-and-hold cue respects reduced motion. Detailed settings and recorded robustness trials remain accessible.
