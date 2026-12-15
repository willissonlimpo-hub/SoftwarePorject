# Atrium visual migration

Visual reference: [Atrium Desktop](https://github.com/wynter-yaxley/atrium-desktop),
its DESIGN / CONTROLS documentation and official material / control-center examples.

- Original cream, coral, lilac and blue ribbon backdrop with light / dark variants.
- Shared 24 px glass panels, 20 px menus and height-based capsule controls.
- Background-only refraction, mild edge dispersion, directional highlights and shallow shadows.
- Single blue accent (`#0A84FF`); neutral hover/press surfaces and visible keyboard focus.
- Regional text/icon brightness uses the reference's 0.50 / 0.42 hysteresis.
- Existing pages, workflows, control positions, configuration bindings and media handling remain intact.

## Renderer scope

This is a native PyQt5 adaptation, not Atrium's Direct3D desktop compositor.
Glass samples an application-owned procedural background, never the user's desktop,
video frames or foreground text. Lens textures are cached per surface and invalidated
on movement, resize or theme changes; hover only repaints the state overlay.
Native OS file dialogs keep their operating-system appearance.

## Verification

`tests/test_atrium_material.py` covers material colors, lens caching/invalidation,
regional ink, native editing, workflow selection, popup paint and deleted-widget safety.
Use the existing feature tests to check file paths, fonts, exports and request history.
