---
name: Tango middleware
description: The operator web UI of the TANGO middleware, drawn as a quiet floor plan in Floor Notation, pared.
colors:
  tango-red: "#E63329"
  tango-red-ink: "#BF2A20"
  estop-danger: "#B3261E"
  bone: "#F3EFE6"
  floor: "#FBF9F4"
  paper: "#FFFFFF"
  ink: "#141414"
  graphite: "#5C5A55"
  hair: "#D8D2C5"
  hair-soft: "#E8E3D9"
  ok-green: "#1D7442"
  warn-ochre: "#8A5300"
  warn-fill: "#FBEFD6"
  bad-fill: "#FBE4E1"
typography:
  display:
    fontFamily: "Bricolage Grotesque, Geist, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "-0.01em"
  wordmark:
    fontFamily: "Bricolage Grotesque, Geist, system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 800
    lineHeight: 1
    letterSpacing: "0.02em"
  headline:
    fontFamily: "Geist, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "20px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Geist, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "Geist, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "tnum"
  label:
    fontFamily: "Geist, system-ui, -apple-system, Segoe UI, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.45
  notation:
    fontFamily: "Bricolage Grotesque, Geist, system-ui, sans-serif"
    fontSize: "13px"
    fontWeight: 600
  mono:
    fontFamily: "Geist Mono, ui-monospace, Cascadia Mono, Consolas, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.45
rounded:
  chip: "2px"
  sm: "3px"
  full: "50%"
spacing:
  xs: "4px"
  sm: "8px"
  md: "12px"
  lg: "16px"
  xl: "20px"
  2xl: "24px"
  rail: "76px"
  drawer: "440px"
  inspector: "320px"
  topbar: "60px"
  events: "36px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 12px"
    height: "34px"
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.sm}"
    padding: "0 12px"
    height: "34px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 12px"
    height: "34px"
  button-small:
    rounded: "{rounded.sm}"
    padding: "0 10px"
    height: "28px"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 8px"
    height: "32px"
  estop:
    backgroundColor: "{colors.estop-danger}"
    textColor: "{colors.paper}"
    rounded: "{rounded.sm}"
    padding: "0 16px 0 14px"
    height: "44px"
  estop-engaged:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.tango-red-ink}"
    rounded: "{rounded.sm}"
    height: "44px"
  mode-switch:
    backgroundColor: "{colors.bone}"
    textColor: "{colors.graphite}"
    rounded: "{rounded.sm}"
    padding: "2px"
  mode-switch-checked:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    height: "28px"
  rail-item:
    backgroundColor: "transparent"
    textColor: "{colors.graphite}"
    rounded: "{rounded.sm}"
    height: "58px"
  rail-item-active:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
  layer-toggle:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.graphite}"
    rounded: "{rounded.sm}"
    height: "30px"
  robot-chip:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.chip}"
    height: "18px"
  robot-chip-selected:
    backgroundColor: "{colors.tango-red-ink}"
    textColor: "{colors.paper}"
  toast:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    rounded: "{rounded.sm}"
    padding: "10px 10px 10px 14px"
  toast-bad:
    backgroundColor: "{colors.tango-red-ink}"
    textColor: "{colors.paper}"
  alert-bad:
    backgroundColor: "{colors.bad-fill}"
    textColor: "{colors.ink}"
    padding: "8px 20px"
  alert-warn:
    backgroundColor: "{colors.warn-fill}"
    textColor: "{colors.ink}"
    padding: "8px 20px"
  savebar:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.paper}"
    padding: "8px 20px"
---

# Design System: Tango middleware

## Overview

**Creative North Star: "Floor Notation, pared"**

The scene is the app. One quiet floor plan fills the centre of the screen and every task (setup, robots, calibration, camera, expert settings) opens beside it, as a drawer from the left rail or as the inspector on the right. The plan is drawn the way a choreographer or a surveyor notates a floor: a bone ground, a lighter field, ink hairlines at 1px, and registration crosshairs where the boundary tags lock the field. Nothing is annotated except the robot under the eye.

The interface is a working tool for modellers, often run live in front of an audience and sometimes projected. Density is moderate: a single status sentence in the top bar says how the bench is, state is carried by line weight, dash and mark shape before colour, and the one loud object on screen is the emergency stop. Panels are white sheets laid on the bone ground with hairline seams, not floating cards.

The system is related to the TANGO project site, not a copy of it. The link is carried by the logo figures in the top-left mark beside a Bricolage Grotesque wordmark and by one shared reminder, the Tango red (#E63329); the site's wider token set is not reproduced. The world refuses the category's tab-per-subsystem console and its dark fleet-map dashboard.

**Key Characteristics:**
- A light, paper-and-ink world: bone ground, white panels, near-black ink, warm greys.
- One accent, Tango red, reserved for the selection and the active item; a separate darker red only on the emergency stop.
- State by weight, dash and shape first, colour second.
- Hairline construction: 1px rules and 3px corners everywhere; shadows only for things that truly float.
- Three typefaces with fixed jobs: Geist for the UI, Geist Mono for numbers that are read as coordinates, Bricolage Grotesque for names, the wordmark and scene notation.

## Colors

A warm paper palette of bone, white and ink, with a single red that marks what is selected.

### Primary
- **Tango Red** (#E63329): the selection. Fill of the selected robot's body, its 2px ring, its move line, target cross and arrowhead, its trail; the attention flag on a rail item; the fitted model line and end point in calibration charts. Shared with the TANGO site and the only colour borrowed from it.
- **Tango Red Ink** (#BF2A20): the same red darkened for text and small marks (5.4:1 on white). Selected robot chip, scene move labels, the active rail icon, focus outlines, bad-state text, the bad toast, the engaged hold-to-drive button.

### Secondary
- **E-STOP Danger** (#B3261E): the emergency stop and nothing else. Fill of the "Stop all" button at rest, border and icon once engaged.

### Neutral
- **Bone** (#F3EFE6): the app ground; the rail, the mode-switch well, row hovers, log blocks.
- **Floor** (#FBF9F4): the field polygon inside the plan, and the knock-out stroke behind scene labels.
- **Paper** (#FFFFFF): panels (top bar, drawer, inspector, events strip), buttons, inputs, chips.
- **Ink** (#141414): text, scene lines, robot bodies, primary buttons, toasts, the save bar.
- **Graphite** (#5C5A55): secondary text, labels, notes, unselected move lines and trails (6:1 on bone).
- **Hair** (#D8D2C5): 1px rules, button and input borders, scrollbar thumbs.
- **Hair Soft** (#E8E3D9): the quieter seam between shell columns, list dividers, chart gridlines.
- **OK Green** (#1D7442), **Warn Ochre** (#8A5300) with **Warn Fill** (#FBEFD6), and **Bad Fill** (#FBE4E1): status marks, status text and alert bands only.

### Named Rules
**The One Selection Rule.** Tango red marks the selected robot and the active item. If more than one robot on the plan is red, something is wrong.

**The Stop Owns Its Red Rule.** E-STOP Danger (#B3261E) appears on the emergency stop alone; no other control or banner borrows it.

**The Mark Not The Line Rule.** Status colour sits on the dot, the chip or the word, never on a whole row or panel. A step that is to do keeps ink text and gets a red mark and a "to do" suffix.

## Typography

**Display Font:** Bricolage Grotesque (with Geist fallback)
**Body Font:** Geist (with system-ui, Segoe UI)
**Label/Mono Font:** Geist Mono (with ui-monospace, Cascadia Mono, Consolas)

**Character:** Geist is a plain, exact UI sans that keeps the tool quiet; Bricolage Grotesque, heavy and slightly quirky, names things (the wordmark, the selected robot, robot cards) and writes the notation on the plan. All fonts are self-hosted; numerals are tabular everywhere.

### Hierarchy
- **Display** (Bricolage 800, 28px, 1): the selected robot's name at the head of the inspector. Robot cards in the Robots drawer use the same face at 20px.
- **Wordmark** (Bricolage 800, 22px, 1, +0.02em): "TANGO" beside the logo figures; hidden on phones.
- **Headline** (Geist 600, 20px, 1.2, -0.01em): drawer and inspector titles.
- **Title** (Geist 600, 16px, 1.3): section heads inside drawers (14px inside the inspector); h4 at 14px.
- **Body** (Geist 400, 14px, 1.45): all UI text, buttons, inputs, the status sentence (18px in Present mode). Notes and leads cap at 60 to 70ch.
- **Label** (Geist 400, 13px): notes, field labels, key names in key/value lists, table text, small buttons; 12px for field hints.
- **Notation** (Bricolage 600, 13px): scene annotations (move labels, axis letters); boundary tag numbers at 12px.
- **Mono** (Geist Mono 400, 12 to 13px): coordinates, values in key/value lists, event times, logs, grid labels (11px), chart ticks (10px), the video caption.

### Named Rules
**The Coordinates Are Mono Rule.** Any number the operator reads as a position, pose or measured value is set in Geist Mono; prose numbers stay in Geist with tabular figures.

**The Names Are Bricolage Rule.** Bricolage Grotesque is for names and notation (wordmark, robot names, scene labels), never for running UI text or controls.

## Layout

A fixed application shell, full height, no page scroll on desktop. From top to bottom: a 60px top bar (mark, status sentence, Setup/Run/Present switch, E-STOP), full-width alert bands and save bars when present, the shell, and a 36px events strip. The shell is a four-column grid: a 76px rail, an optional 440px drawer, the stage (the plan, filling all remaining space), and a 320px inspector. Panels are separated by 1px Hair Soft seams.

The stage holds the plan SVG edge to edge; a layer bar (Plan, Video, Trails, GAMA grid) floats 14px from the top-left and the camera picture-in-picture (220px wide, 4:3) sits 14px from the bottom-left. Swapping makes the video fill the stage and shrinks the plan to a 300 x 230px inset at bottom-right.

Spacing works in a 4px rhythm with 8, 12, 16, 20 and 24px the common steps: 24px drawer gutters, 20px inspector and top-bar gutters, 8px gaps between controls in a row, 28px above section heads.

Present mode removes the rail, drawer, inspector, events strip, layer bar and save bars, leaving the top bar and the scene alone, with a larger status sentence and robot chips.

Responsive steps: at 1280px the inspector narrows to 290px and the drawer to 400px. At 1080px the page scrolls, the status sentence drops to a second top-bar row, the stage takes 62vh above the inspector, and the drawer becomes a full-height overlay beside the rail with a dimmed scrim. At 640px the rail becomes a bottom tab bar, the events strip hides, the E-STOP collapses to its icon (its label returns when engaged), the wordmark hides, and form fields stack.

## Elevation & Depth

Flat by default. Depth comes from tone (white panels on bone, the floor polygon lighter than the ground) and 1px seams; the top bar's bottom edge is itself a 1px hairline shadow. Real shadows are kept for the few things that sit above the plane: the selected mode and active rail item (a 1 to 2px lift), the emergency stop at rest (a soft red glow that disappears once engaged), the video picture-in-picture, and toasts.

### Shadow Vocabulary
- **Hairline seam** (`box-shadow: 0 1px 0 #D8D2C5`): the top bar's lower edge.
- **Lift** (`box-shadow: 0 1px 2px rgba(20,20,20,.12)`): the checked mode in the mode switch; the active rail item uses `0 1px 2px rgba(20,20,20,.08)`.
- **Stop glow** (`box-shadow: 0 2px 6px rgba(179,38,30,.28)`): the E-STOP at rest only.
- **Float** (`box-shadow: 0 6px 20px rgba(20,20,20,.18)`): the video picture-in-picture and the plan inset when swapped (.25).
- **Overlay** (`box-shadow: 0 8px 24px rgba(20,20,20,.25)`): toasts.
- **Focus well** (`box-shadow: 0 0 0 3px rgba(20,20,20,.08)`): focused inputs, with an ink border.

### Named Rules
**The Sheets Not Cards Rule.** Panels are sheets on the ground, divided by hairlines; they carry no shadow and no rounded corners of their own.

## Shapes

Nearly square. Every control, chip, toast, picture-in-picture and fieldset has a 3px corner; robot name chips on the plan use 2px. Circles are reserved for status dots, robot rings and registration marks. Borders are 1px (2px only on the engaged E-STOP).

The plan has its own geometry: robots are ink arrowhead darts that point along their heading, framed by a 22px ring that appears dotted on hover and solid red when selected; boundary tags are registration crosshairs (circle, filled square, two crossing lines) with their id beside them; a goal is a target cross; a requested heading is a dashed arrow.

State marks use shape as well as colour: OK is a filled green dot, warning a hollow ochre ring, bad a red square, idle a graphite dot. A lost robot becomes a hollow dashed dart; a boundary tag not currently seen becomes a dashed, faded crosshair; a disabled robot fades to half opacity.

## Components

### Buttons
Quiet, squared, bordered sheets of paper; ink is the only strong fill.
- **Shape:** gently squared (3px), 34px tall, 14px Geist 500.
- **Default:** paper fill, 1px Hair border, ink text; hover darkens the border to ink; active nudges down 1px.
- **Primary:** ink fill with white text; hover lifts to #2B2B2B. One primary per row of actions.
- **Ghost:** transparent fill, same border. **Danger:** red-ink text, red-ink border on hover.
- **Small:** 28px tall, 13px text. **Icon:** 34px square, borderless until hover.
- **Pressed toggles:** ink fill with white text.
- **Disabled:** transparent, soft border, muted text, no cursor.

### Emergency Stop (signature)
The one loud object. 44px tall, E-STOP Danger fill, white 15px Geist 600 label "Stop all" with a square stop icon and a Space key hint, and a soft red glow. Engaged, it inverts to a white sheet with a 2px danger border, red-ink text "Stopped · hold to release", and no glow. Release requires pressing and holding for one second; a pale red wash fills the button left to right during the hold (this one transition survives reduced motion because it is the feedback).

### Top Bar and Status Sentence
A white 60px bar with the TANGO mark (logo figures in ink beside the Bricolage wordmark), then one status sentence in graphite whose bold clauses carry a 9px coloured dot while the words stay ink; clauses are separated by middle dots. The Setup/Run/Present switch is a segmented control in a bone well: the checked segment is a white sheet with a slight lift.

### Rail
A 76px column on bone. Items are 58px tall with a 20px line icon over a 12px label, graphite at rest, a faint ink wash on hover. The active item becomes a white sheet with a slight lift and a red-ink icon. A red 8px flag dot at the top-right marks a section that needs attention. On phones the rail becomes a white bottom tab bar.

### Drawer and Inspector
White sheets beside the plan. The drawer (440px) has a headline title with a close button and a scrolling body with 24px gutters; long or rare settings fold under hairline-topped disclosure rows with a rotating chevron. The inspector (320px) shows the selected robot: its Bricolage name, a 16px state line, a mono key/value list, two-column action buttons and a hold-to-drive control; without a selection it lists all robots as rows with a status dot, name, detail and mono coordinates.

### Inputs / Fields
- **Style:** paper fill, 1px Hair border, 3px corners, 32px tall, 14px Geist; number fields 76px wide in Geist Mono.
- **Hover:** border warms to #B9B2A4. **Focus:** ink border with a 3px faint ink well, no outline.
- **Invalid:** red-ink border. Checkboxes use the ink accent.
- **Field rows:** label left (about 44%) with an optional graphite 12px hint under it, control right; stacked on phones.

### Scene Marks (signature)
- **Field:** floor-coloured polygon with a 1px ink edge (dashed when the field is only estimated); GAMA grid in 7% ink hairlines with every fifth line at 16%, mono labels on the edges, ink x/y axis stubs at the GAMA origin.
- **Boundary tags:** registration crosshairs at each tag, id in Bricolage beside it; dashed and faded when not seen.
- **Robots:** ink darts on a floor-coloured outline, each with a white name chip (2px, hairline border). Only the selected robot is annotated in Tango red: red body, solid red ring, red-ink chip with white text, and one notation for its next move (a dashed line to a target cross with its GAMA coordinates, or a dashed arrow with speed and heading), labelled in Bricolage red-ink with a floor knock-out. Other robots keep graphite move lines and no labels. The selection is always drawn on top.
- **Trails:** an optional layer, off by default: graphite 1px dotted polylines at 60%, the selected robot's in red.
- **Layer bar:** small translucent white toggles; an active layer has an ink border, an inactive one is struck through.

### Charts
Thin, print-like SVG figures in the calibration drawer: ink 1px axes, Hair Soft gridlines, mono 10px ticks, measured points as ink dots (hollow when excluded), the fitted model as a 1.5px Tango red line (dashed when not fitted), residuals as dotted graphite lines, dead zones as a 5% ink band, tolerance as a 7% green band.

### Alerts, Save Bars, Events and Toasts
- **Alert bands:** full-width rows under the top bar, Bad Fill or Warn Fill with a hairline base; the bad message is set at 500 weight and names its fix.
- **Save bar:** an ink band with white text for unapplied changes (Discard, Apply, Apply and save); a quiet white variant for applied-but-unsaved configuration.
- **Events strip:** a 36px white footer listing recent events in one line, newest in ink, older in graphite, times in mono.
- **Toasts:** ink sheets (red-ink when bad) bottom-right above the events strip, rising in over 300ms; they replace browser alerts entirely.

## Do's and Don'ts

### Do:
- **Do** keep Tango red (#E63329 / #BF2A20) on the selected robot, the active item and the attention flag; one selection at a time.
- **Do** carry state by weight, dash and mark shape first: dashed for lost, missing or estimated; hollow for warning; square for bad; half opacity for disabled.
- **Do** annotate only the selected robot on the plan; every other robot gets its name chip and nothing more.
- **Do** mark boundary tags with registration crosshairs and show when one is not seen.
- **Do** draw with 1px hairlines and 3px corners; reserve shadows for the mode switch, active rail item, E-STOP at rest, the video inset and toasts.
- **Do** set coordinates, measured values, times and logs in Geist Mono with tabular figures.
- **Do** show problems as non-blocking alert bands or toasts that name the fix; keep stopping everything one action away.
- **Do** signal the TANGO link through the logo figures and the shared red only.

### Don't:
- **Don't** use E-STOP Danger (#B3261E) for anything but the emergency stop.
- **Don't** paint a whole row, step or panel in a status colour; colour the mark, not the line.
- **Don't** annotate, ring or colour unselected robots, or turn trails on by default.
- **Don't** give drawer or inspector panels their own shadows, rounded corners or card frames.
- **Don't** set UI text or controls in Bricolage Grotesque, or prose in Geist Mono.
- **Don't** reproduce the TANGO site's full token set or layout; borrow the logo and the red, not the site.
- **Don't** use a dark fleet-map dashboard or a tab per subsystem; tasks open beside the plan.
- **Don't** use browser `alert()`; it freezes the page while robots move.
