---
name: Telafid
description: Daylight review board for one Quillharbor ledger action.
colors:
  water: "#d5e3ea"
  sheet: "#f4f8f6"
  ink: "#172226"
  ink-soft: "#3a4a50"
  rule: "#b4c5cc"
  magenta: "#9d1468"
  magenta-wash: "#f8e8f2"
  blue: "#0b5cab"
  recorded: "#0e6a42"
  reject: "#9d1230"
typography:
  body:
    fontFamily: "Public Sans, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.45
  heading:
    fontFamily: "Public Sans, Segoe UI, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: "-0.03em"
  data:
    fontFamily: "Red Hat Mono, ui-monospace, monospace"
    fontSize: "0.8125rem"
    fontWeight: 400
rounded:
  sm: "2px"
spacing:
  sm: "8px"
  md: "12px"
  lg: "16px"
components:
  button-primary:
    backgroundColor: "{colors.magenta}"
    textColor: "#ffffff"
    rounded: "{rounded.sm}"
    padding: "10px 16px"
  button-secondary:
    backgroundColor: "{colors.sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "10px 16px"
---

# Telafid

## Overview

A reviewer at a window-lit desk corrects one proposed ledger line before it is written. The board is the chart. Magenta is the correction, and it appears only on the value being changed and on the moment it is that person's turn.

## Colors

The ground is water (`#d5e3ea`). Panels are chart paper (`#f4f8f6`) with ink (`#172226`) and a softer ink (`#3a4a50`) for secondary text, both on the sheet at AA. Blue (`#0b5cab`) is in-progress. Green (`#0e6a42`) is recorded. Red (`#9d1230`) is a rejection. Magenta (`#9d1468`) is not a brand wash. It marks the overprint and the live decision.

## Typography

Public Sans for the interface. Red Hat Mono for scores, latencies, token counts, and the proposed value under a field. No display serif. No eyebrow above a heading. The smallest interface text is 13px.

## Layout

Idle and running: request, then the graph, then evidence, steps and tokens, then the decision. While a decision is open, the decision column moves first and the graph shortens. Below 1100px everything stacks. Buttons and inputs are at least 44px tall.

## Motion

The active, waiting, and done nodes draw a 3px rule from the left in 420ms. Waiting uses magenta, done uses green, active uses blue. `prefers-reduced-motion` shows the rule already drawn.

## Components

Panels are flat sheets with a 1px rule and a soft offset shadow. The primary button is magenta and names the write: Approve, Approve edited action, or Record the refusal. Each field keeps the model's original underneath in magenta when it differs. Citations are text buttons that scroll the matching chunk into view.
