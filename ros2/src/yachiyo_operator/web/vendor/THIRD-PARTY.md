# Third-party UI assets

These files are vendored so the operator gateway can keep
`script-src 'self'; style-src 'self'` and work without a CDN or internet access.

| Library | Version | License | Files |
|---|---|---|---|
| Tabler (UI kit, Bootstrap 5 base) | 1.0.0 | MIT | `tabler.min.css` |
| Tabler Icons (webfont) | 3.50.0 | MIT | `tabler-icons.min.css`, `fonts/tabler-icons-subset.woff2`, `fonts/tabler-icons-filled-subset.woff2` |
| Leaflet | 1.9.4 | BSD-2-Clause | `leaflet.esm.js`, `leaflet.css`, `images/` |
| nipplejs | 1.0.4 | MIT | `nipplejs.mjs` |
| noUiSlider | 15.8.1 | MIT | `nouislider.mjs`, `nouislider.min.css` |

License texts are kept in `licenses/`. The files are copied unmodified from the
published npm packages, with one exception: the Tabler Icons webfont is a glyph
subset of `@tabler/icons-webfont@3.50.0` (only the icons this UI uses, built with
`fonttools subset`) so the car does not ship a 509 KB font over its own Wi-Fi.

The robot-specific logic around them — operator leases, phone pairing, the physical
start button, the lock-stop heartbeat and the velocity chain — is project code, not
provided by any of these libraries.
