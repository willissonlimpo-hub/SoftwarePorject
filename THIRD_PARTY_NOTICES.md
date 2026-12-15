# Third-party design attribution

## rust-glass

The active interface uses rust-glass 0.4.0 as its GPU glass material engine,
vendored at upstream commit `92ca11a5902f4804cac4dda4d287b0f44c18914d`:
https://github.com/MasterKPG/rust-glass

Original engine sources and shaders are under `native/vendor/rust-glass/`.
The upstream project is dual-licensed MIT OR Apache-2.0; both complete license
texts are retained there and included in desktop distributions under
`licenses/rust-glass/`. The bridge is application-owned code. Neutral ribbon
wallpaper is original vector artwork, not an upstream screenshot or logo.
This project is not affiliated with MasterKPG.

## Atrium Desktop

The earlier visual tokens and retained fallback material algorithms in
`videocaptioner/ui/common/atrium_material.py`, `rust_glass_material.py`
and `studio_theme.py` were adapted from Atrium Desktop's design specification:
https://github.com/wynter-yaxley/atrium-desktop (docs/DESIGN.md and docs/design-tokens.json).
The application backdrop is original vector artwork; reference screenshots and logos
are not distributed. This project is not affiliated with Atrium Desktop.

MIT License

Copyright (c) 2026 wynter-yaxley and Atrium Desktop contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## HarmonyOS Sans Fonts

HarmonyOS Sans SC Regular, Medium and Bold are distributed in
`resource/gui_fonts/HarmonyOS_Sans_SC/` under the original HarmonyOS Sans Fonts
License Agreement, Copyright Huawei Device Co., Ltd. The complete unmodified
license is included as `resource/gui_fonts/HarmonyOS_Sans_SC/LICENSE.txt`.
These files provide interface typography; subtitle font selection remains independent.
