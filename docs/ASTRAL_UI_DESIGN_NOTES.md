# FlowOS 1 Astral — UI design research and implementation direction

Design direction: premium, clear, native, unmistakably FlowOS. Zoesch Technologies owns the Astral visual identity. Do not imitate another operating system's logos, icons, windows or art. Study their interaction patterns and adapt them to our actual capabilities.

## Observations from platform guidance
These are design lessons inferred from the platform maintainers' official guidance, not empirical claims about why a platform became commercially successful.

| Platform | Useful pattern | Astral decision |
|---|---|---|
| macOS | Predictable menu bar, convenient Dock, consistent interaction and personalization; clear window controls. | Stable system menu and dock, consistent keyboard actions. Use Astral's own palette and original icons. |
| Windows | Visible pins vs recent recommendations, clear visual hierarchy, scalable interfaces and keyboard access. | Functional shortcuts in left grid, recent app/doc access separated from pins, consistent control treatment and resolution-aware layout. |
| GNOME | Simplicity and progressive disclosure; start with the constrained display. | Show everyday tasks first. Move diagnostics out of the desktop, test 720p before 1080p. |
| KDE Plasma | Simple defaults but genuine user-configurable workflows and advanced controls. | Hide/show useful widgets; keep diagnostics accessible in Settings/FlowBench, not visually dominant. |
| ChromeOS | Fast launcher and configurable pinned shelf; uncluttered workspace. | One stable app launcher and dock, with future search across real applications and files. |

## Astral's visual system
* Use deep navy, cyan and violet accents consistent with the original Astral wallpaper. Keep the center open. Avoid laying text directly on high-luminance regions without contrast backing.
* Uniform icon scale, optical alignment, consistent text baseline and spacing. Remove redundant borders, labels, and decorative boxes; simple glass panels only where they convey grouping or improve legibility. Real functional control on every visible button; explicit unavailable state where support is incomplete.
* Left app grid, right glanceable widgets, centered dock, thin stable top bar. Widgets show one meaningful primary value and a concise secondary detail. Avoid desktop diagnostics dumps, fake clock values, fake active-state indicators, or nonfunctional navigation.
* Keyboard and mouse actions must lead to the same destinations from visible labels; provide obvious selected/focus states where supported; do not communicate status using color alone.
* Responsive geometry: 1280×720 is the constrained target, 1920×1080 the full layout. Use shared draw/hitbox calculations; avoid clip, overlap, low contrast, or tiny controls. Screenshots must come from the executing native kernel.
* Dirty-region updates and view cache preserve responsiveness. Limit alpha/blur, redraws and motion to necessary regions. Never defer input, Wi-Fi, or storage to make a visual animation last longer.
* User's original full-screen boot logo animation + 3.5s celestial hum is the approved design direction; HDMI playback is hardware-gated and not certified before physical test.

## Release phases
1. Now: functional native dock/launcher/grid, widget collapse/refresh, save-state honesty, real Files/Notes routes, useful Settings and hidden development diagnostics, 720p and 1080p emulator layout checks and physical validation.
2. Once OS services support it: persistent pin/widget preferences, live time/calendar, searchable app/file launcher, accessible focus traversal, consistent context menus, notifications, richer storage/file persistence and native audio controls.
3. After genuine multitasking/window management exists: multiple windows, task switching, snap and tiling, virtual workspaces; don't fake these with decorative controls.

## Sources (official guidance, consulted December 30, 2026)
- Apple: [Designing for macOS](https://developer.apple.com/design/human-interface-guidelines/designing-for-macos), [Design principles](https://developer.apple.com/design/human-interface-guidelines/design-principles), [Dock menus](https://developer.apple.com/design/human-interface-guidelines/dock-menus).
- Microsoft: [Windows design principles](https://learn.microsoft.com/windows/apps/design/signature-experiences/design-principles), [Start pins/recommendations](https://learn.microsoft.com/windows-hardware/customize/desktop/customize-the-windows-11-start-menu), [Inclusive visual design](https://learn.microsoft.com/windows/apps/design/accessibility/designing-inclusive-software), [Keyboard interactions](https://learn.microsoft.com/windows/apps/design/input/keyboard-interactions).
- GNOME: [Design principles](https://developer.gnome.org/hig/principles.html), [Scaling and adaptiveness](https://developer.gnome.org/hig/guidelines/adaptive.html).
- KDE: [Simple by default](https://develop.kde.org/hig/simple_by_default/), [Powerful when needed](https://develop.kde.org/hig/powerful_when_needed/).
- ChromeOS: [Shelf customization](https://support.google.com/chromebook/answer/3113576), [Launcher](https://support.google.com/chromebook/answer/15470775).
