# UI handoff · 2026-12-05

This handoff records the engineering-side UI and CAM changes made against the Claude UI/UX audit. Existing HTML IDs and public DOM selectors were preserved.

## CAM origin, depth preview and histogram

- The orange reference is now a single marker for the selected XY origin. The old persistent centre dot and second origin target are removed.
- The marker position is derived from the active normalized origin and mapped into the rendered viewport dimensions.
- V-Carve depth preview keeps a full stock-sized coordinate canvas. The machined patch is painted at its original pixel offset within that canvas; transparent pixels remain outside the patch. This avoids shifting the stock origin/grid when the depth image is tightly cropped to machined pixels.
- Depth hover maps screen coordinates into the cropped depth-data array while reporting X/Y in the full stock coordinate frame.
- Grid stroke widths, labels and label padding are based on CSS-pixel size rather than the source bitmap resolution.
- The histogram composites transparent source pixels against white, draws across the full histogram width, and uses a square-root height scale so sparse tones remain visible. The threshold line is mapped from 0–255 to the actual canvas width.
- V-Carve and Z-Depth design status changes from “Esperando imagen” after import and reports the calculated state after CAM generation.
- The header workflow indicator is updated from actual mode/image/output state rather than a permanently fixed step.

## NC Studio and accessibility

- The NC toolbar retains the primary actions (open, save, validate, calculate stock); secondary actions are grouped in a compact “Más herramientas” disclosure on narrow screens.
- At tablet/mobile breakpoints the simulation panel is ordered before the editor, so the interactive preview is visible before a long code editor.
- Common input labels and data fields use more readable sizes; touch controls and the 3×3 origin selector target at least 44 px on touch layouts.
- The 3D WebGL fallback reserves vertical room for the bottom statistics overlay.
- The tool/material editor's material profile card is kept in normal flow with explicit margins, and the form scrolls as a single column.
- Accessible names were added to `ncGridPreset` and `ncToolType` without changing their IDs.
- Loading an NC file resets cursor and scroll to the start; the warning status uses singular “1 aviso”.
- Reduced-motion preferences are respected.

## Scope not included in this pass

The audit also proposes larger product changes that need their own design/implementation iterations: resizable editor/simulation split panes and three desktop layouts; the full bottom mobile navigation and fixed contextual action bar; a CAM step workflow with bottom sheets; a light “Aula” theme; a redesigned SVG illustration library; a complete simulation transport/timeline redesign; centreline contouring and a cut/entry/rapid time breakdown. This branch does not claim those features are implemented.

## Validation

Automated tests cover origin marker uniqueness, depth-frame alignment, depth-hover indexing, grid sizing, histogram scaling, workflow status, NC cursor reset, warning grammar, mobile layout ordering, touch sizes, WebGL fallback spacing and accessible names. These checks do not replace visual validation on real desktop and mobile devices.
