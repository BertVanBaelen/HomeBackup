# Spec Delta

## Purpose

Makes every HomeBackup page usable with a keyboard, a screen reader and at small sizes, to WCAG 2.2 level AA, inside the Home Assistant Ingress frame, in both themes and both languages.

## ADDED Requirements

### Requirement: No automatically detectable AA violations
Every page SHALL pass an automated WCAG 2.2 A and AA check with zero violations at widths of 1024, 820 and 390 pixels in the light and the dark theme.

#### Scenario: Matrix
- **WHEN** the check opens each page (Dashboard, Item editor, Plan preview, Run details, History, Targets, Settings) at each of the three widths in each theme
- **THEN** it reports no violation, and CI fails otherwise

### Requirement: Keyboard operation
Every action SHALL be operable with the keyboard alone, including section tabs, selects, the folder picker, bottom sheets, and the hold-to-confirm controls. Sheets SHALL trap focus while open and return it to their trigger when closed.

#### Scenario: Hold to confirm by keyboard
- **WHEN** a keyboard user holds Enter or Space on a hold-to-confirm control for its full duration
- **THEN** the action is confirmed, and releasing early cancels it as with a pointer

#### Scenario: Sheet focus
- **WHEN** a user opens a target sheet and presses Escape
- **THEN** the sheet closes and focus returns to the control that opened it

### Requirement: Target size and visible focus
Interactive controls SHALL be at least 24 by 24 CSS pixels (inline text links excepted), and a focused control SHALL NOT be hidden behind sticky or overlaid content.

#### Scenario: Focus under the header
- **WHEN** a user tabs to a control near the top of a scrolled page
- **THEN** the control is scrolled into a position where it is fully visible

### Requirement: Status changes are announced
Run progress milestones, run completion, save results and errors SHALL be exposed to assistive technology without moving focus.

#### Scenario: Run finishes
- **WHEN** a run that the user is watching ends
- **THEN** a screen reader is told the result without the user moving focus (a manual check in `docs/ACCESSIBILITY.md`, with a component test that the live region text changes)

### Requirement: Page language
The document language SHALL follow the language chosen in Settings, or Home Assistant's language when Automatic.

#### Scenario: Dutch
- **WHEN** the language is Dutch
- **THEN** the document language is `nl` and every string the add-on itself defines comes from the Dutch catalogue (names of items, targets and scripts, and log lines, come from the user or Home Assistant and are shown as written)
