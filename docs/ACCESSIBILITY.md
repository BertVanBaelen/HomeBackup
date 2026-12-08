# Accessibility

HomeBackup aims at WCAG 2.2 level AA inside the Home Assistant Ingress frame, in both themes and both languages (`release-0-6`, spec `accessibility`, design D5). An automated check finds part of the problems; the checklist below covers what needs a person.

## Automated checks

- **Matrix:** `npm run a11y` in `homebackup/frontend` builds the UI, starts the backend in demo mode (`HOMEBACKUP_DEMO=1`) on port 8099, and runs axe-core (tags `wcag2a wcag2aa wcag21a wcag21aa wcag22aa`) on every page at 1024, 820 and 390 px in the light and the dark theme. Pages: Dashboard, Item editor, Plan preview, Run details (a running and a failed run), History, Targets, the target sheet, Settings, and, with the API answering as a fresh install, the first-run guide and the empty History and Targets. Every violation is printed with its rule, the element and the colours or reason; any violation fails the run. The same run checks that a focused control is never covered by the item editor's sticky Save bar (2.4.11).
  - `PYTHON` is the interpreter with the backend installed (default `python`); locally that is the repo's `.venv/Scripts/python.exe`.
  - The browser is the installed Google Chrome (`channel: 'chrome'`); `A11Y_CHANNEL=msedge` uses Edge instead. Playwright downloads nothing.
- **Lint:** `npm run lint` includes oxlint's `jsx-a11y` rules (warnings, so they inform rather than block). Switched off or tuned: `prefer-tag-over-role` (swapping `role="status"` for `<output>` changes styling and gains nothing), `no-noninteractive-tabindex` allows scrollable `<pre>`, `region` and `tabpanel` (axe requires scrollable areas to be focusable), `label-has-associated-control` looks three levels deep, and `no-autofocus` ignores components (the sheet moves focus into itself on purpose).
- **Component tests** (`npm test`): hold-to-confirm by Enter, Space and pointer with early release cancelling (`HoldConfirm.test.tsx`); a sheet takes focus, keeps Tab inside and gives focus back to its trigger on Escape (`Targets.test.tsx`); live regions for the end of a run and for saving Settings (`RunDetail.test.tsx`, `Settings.test.tsx`); document language for Dutch and Automatic (`App.test.tsx`); empty states and the first-run guide in English and Dutch.

| Date | Check | Environment | Result |
|---|---|---|---|
| 2026-12-08 | `npm run a11y`, before fixes | Windows 11, Edge (Chrome is not installed here), demo mode | 12 of 48 page runs failed, all `color-contrast` on hold-to-confirm buttons: the empty hold fill counted as background, and the Dashboard's Cancel used the red variant's dark-theme colours on the green card |
| 2026-12-08 | `npm run a11y`, after fixes | same | 75 of 75 passed (54 page runs, 18 empty-state runs, 3 focus runs). Not covered: a hold-to-confirm button while it is being held (the label then sits on the fill) |
| 2026-12-08 | First CI run of the matrix (task 6.9) | GitHub | Pending: the job `a11y` is in `ci.yml`, nothing is pushed yet. The job relies on the Google Chrome that GitHub's Ubuntu runners include (`channel: 'chrome'`, nothing downloaded) |

## Manual checklist

Run each line in a browser inside Home Assistant (Ingress), with the keyboard only unless the line says otherwise. A line has a result and a date once a person has done it.

| Check | What to do | Result | Date |
|---|---|---|---|
| Hold to confirm by keyboard | Tab to Run now, Cancel, Delete and Turn on (mirror). Hold Enter for the full time: the action happens. Release early: nothing happens. Repeat with Space. The fill is visible while holding. | Pending: needs a person (the timing logic passes in component tests) | |
| Swipe tabs by keyboard | Section tabs in the header and the result filters in History and Run details: arrow keys move between tabs, the chosen tab is announced as selected, the page follows. | Pending: needs a person | |
| History filter reset | Filter History to a result with no runs, press Show all runs: say where focus lands (the button disappears, so focus may fall back to the page). | Pending: needs a person | |
| Sheets return focus | Open a target with Edit, press Escape: focus is back on that Edit link. Open the folder picker with Browse, press Cancel: focus is back on Browse. Tab inside a sheet never reaches the page behind it. | Pending: needs a person (passes in component tests) | |
| Folder picker | Open folders and pick one with the keyboard only; a screen reader announces open, closed and selected folders. | Pending: needs a person | |
| 2.4.11 Focus not obscured | Tab through every page at 390 px; no focused control is hidden behind the editor's Save bar or anything else. | Pending: needs a person (the item editor passes the automated focus check) | |
| 2.5.7 Dragging | Every drag has a single-pointer alternative: sheets close with Cancel or Escape, swipe tabs can be tapped. | Pending: needs a person | |
| 2.5.8 Target size | Controls are at least 24 by 24 px (inline links excepted). | Pending: needs a person (axe's `target-size` rule passes in the matrix) | |
| 3.2.6 Consistent help | Help and hints sit in the same place on every page. | Pending: needs a person | |
| 3.3.7 Redundant entry | No form asks twice for what the user already entered in the same flow. | Pending: needs a person | |
| 3.3.8 Accessible authentication | Not applicable: HomeBackup has no login; Home Assistant signs the user in. | Not applicable | 2026-12-08 |
| Status announcements | With a screen reader, start a dry run and stay on Run details: the end of the run is read out without moving focus. Save Settings, and save with an error: both are read out. | Pending: needs a person (the live-region text changes in component tests) | |
| Language | Settings on Nederlands, then Automatic with Home Assistant in Dutch: the screen reader reads Dutch with a Dutch voice. | Pending: needs a person (`lang` is set in component tests) | |
| Screen-reader pass in Ingress | One pass with NVDA or VoiceOver through Dashboard, Item editor, Targets and History inside the Home Assistant frame: headings, landmarks, names of buttons and links, the run strip's summary. | Pending: needs a person and a real Home Assistant | |
