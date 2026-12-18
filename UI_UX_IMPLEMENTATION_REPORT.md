# VPadConnect desktop UI/UX implementation report

> **Historical report:** This document records the earlier desktop UI/UX redesign pass. Statements below that say mobile clients were unchanged or that no changes were committed apply only to that historical pass. The later `feature/remote-companion-background-sync` branch adds Android Companion functionality and a dedicated File Transfer workspace/File Manager. The Hotkey editor also now uses the semantic desktop palette on this branch.

## Design direction and theme system

The redesign prioritizes the current profile, navigation, and controller status. It separates the full-width window chrome from the working surface, uses compact controls for frequent actions, and reserves stronger fills for primary actions, selection, and destructive feedback.

`ui/desktop_palette.py` defines the semantic roles; `ui/themes/desktop.qss` supplies shared spacing, hierarchy, and interactive states. The existing `ThemeManager` composes and caches each stylesheet, applies a Qt palette for native controls and viewports, and refreshes widgets with local theme hooks. The shared template replaces the two duplicated application-wide stylesheets. The existing PyInstaller specs collect the entire theme directory, including the new arrow SVGs.

| Role | Dark | Light |
|---|---|---|
| Canvas | `#111821` | `#edf1f7` |
| Chrome | `#151e29` | `#f7f9fc` |
| Surface | `#1a2532` | `#ffffff` |
| Primary text | `#f0f5fc` | `#192a40` |
| Secondary text | `#b1c0d2` | `#4c6079` |
| Focus | `#92c2ff` | `#245fbe` |
| Primary action | `#225fb3` | `#245fbe` |

The dark theme uses layered slate-blue surfaces and high-luminance text. The light theme uses a cool canvas, white working surfaces, darker blue focus/accents, and distinct pale-blue hover and selection states. Lists, scrollbars, controls, menus and standard dialogs share these roles. This is not a formal accessibility conformance claim.

## Desktop improvements

- **Header and navigation:** The caption spans the central window width, with Minimize → Maximize/Restore → Close flush to the top right. The caption has accessible labels and tooltips; its interactive controls are excluded from drag handling. Empty caption regions support drag and double-click; Qt system movement and resizing are preferred where supported. Navigation retains the existing page destinations.
- **Theme switcher:** The compact header control rotates and crossfades sun/moon icons using a short, owned Qt animation. It honors the existing reduced-motion preference. The choice is saved through existing settings, synchronized to the Settings page, and applied without committing unrelated pending controls. Animation state is read through the explicit `QAbstractAnimation.State.Running` enum.
- **Profile selector and Profiles page:** The selector elides long names, exposes the full name in a tooltip, and uses a menu with a clear checked current profile. Real images use a DPI-aware circular center crop; Default and missing images have no fabricated avatar. The Profiles page separates the master list from editable details and clarifies active, missing-image, and empty-selection states. Existing profile actions and file formats are retained.
- **Controller Emulation and HidHide:** HidHide is an inline section instead of a prominent outer card. The focusable disclosure animates its chevron when motion is enabled. The section shows device status separately from action controls. Detection, hide/unhide, cleanup, and worker paths were retained. The Add Controller dialog distinguishes detected devices from output choices, supports rescan and an actionable empty state, and disables confirmation until both selections are valid. Localized labels do not replace underlying output identifiers.
- **Controllers / Input Test:** Shared control, view, and focus styling is applied; existing live input cards, polling, battery/rumble controls, and raw HID terminal behavior were not rewritten.
- **Hotkeys:** Shared button, dialog, list, and focus styling applies to the existing capture and editing flow; shortcut handling is unchanged.
- **Remote Companion:** Shared control and dialog styling applies to the existing pairing and server controls; the browser frontend and phone/Vita clients are unchanged.
- **Settings and About:** Shared headings, form styles, and feedback states improve consistency. Settings retains the existing save and runtime behavior. English source labels and Persian/Spanish translations are provided for the added chrome and dialog strings.

## Engineering and compatibility

| Files | Purpose |
|---|---|
| `ui/desktop_palette.py`, `ui/theme_manager.py`, `ui/themes/desktop.qss`, `ui/themes/arrow-*.svg` | Reusable semantic palette, stylesheet, theme application, and theme-specific selector assets |
| `ui/theme_switch.py`, `ui/profile_thumbnail.py` | Reduced-motion-aware caption control and DPI-aware profile crop |
| `ui/main_window.py`, `ui/pages/settings.py` | Caption geometry, profile menu, navigation styling, persistent header theme selection |
| `ui/pages/profiles.py`, `ui/pages/controller_emulation.py`, `ui/pages/modal/add_controller.py`, `ui/i18n.py` | Profile management layout, HidHide presentation, device chooser, and translations |
| `core/web_remote.py` | Windows console suppression for the existing firewall subprocess path |

The Remote Companion change adds `CREATE_NO_WINDOW` to the relevant Windows `netsh` and PowerShell subprocesses, and uses `-WindowStyle Hidden` for the elevated `netsh.exe` child. The `allow_prompt` gate and `RunAs` consent path are retained. Captured output, timeouts, and the local fallback are retained; this is not a firewall permission expansion. The separate Windows firewall helper already used `CREATE_NO_WINDOW`, and both PyInstaller entries already used `console=False`.

Theme changes are event-driven, with cached QSS per theme; the small glyph animations run on interaction, not continuously. Thumbnail rendering requests downscaled decoding where supported. No new runtime dependencies, settings schema changes, controller protocol changes, or changes to controller workers and polling intervals were introduced. The mobile and Vita client directories were checked against the supplied ZIP and were byte-for-byte unchanged. Nothing was committed or pushed.

## Verification performed

- `python -m compileall -q ui core tests main.py` passed after the final theme-switch enum correction.
- `node --test tests/test_web_frontend.cjs`: 35 passed, 0 failed.
- Current-session targeted Python regression run: 28 passed across Windows firewall logic, profile management, remote security, and startup splash tests.
- The current-session attempt to include `tests/test_web_remote.py` could not collect because Flask is not installed in the active runtime (`ModuleNotFoundError: flask`). No failing assertions were reported by that run.
- The active runtime does not have PySide6 installed, so a Qt application launch, rendered screenshot review, and live theme interaction were not possible in this session.
- The source package's earlier validation notes recorded 58 targeted Python passes and four additional mocked Remote Companion firewall cases; those results are retained as source-package records and were not rerun here.
- The package contains 210 source/resource files. Its ZIP CRCs were checked after repackaging. Mobile and Vita source files match the existing branch tree and were not modified by the desktop redesign.

## Known limits and remaining manual verification

Linux can exercise Qt drawing and application logic but cannot confirm Windows-native caption behavior, driver operations, firewall/UAC prompts, or the absence of visible console flashes. No Windows installer or executable was built in this environment. The ZIP is the full source project, including the installer scripts, specs, assets, tests, and both unmodified clients.

On Windows, check caption drag/snap, edge resizing, double-click maximize/restore, minimize and close/tray behavior, and visual alignment at 100%, 125%, 150%, and 200% system scaling. Check live theme switching and restart persistence, keyboard focus, long profile names and thumbnails, Persian and Spanish clipping, and open dialogs in both themes. With real devices, test Add Controller, HidHide detection/hide/unhide/cleanup, and controller input/rumble. On a private network, check Remote Companion start/stop, HTTPS and pairing, firewall decline/accept and UAC, and confirm that the legitimate UAC dialog appears without a separate console flash.
