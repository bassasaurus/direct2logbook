# direct2logbook.

A Logbook for Private, and Professional Pilots.

## Proprietary Software

Copyright © 2026 Direct2Logbook. All rights reserved.

This repository contains proprietary software, not open-source software. Public
access does not grant permission to reuse the covered code, operate a separate
instance, or incorporate it into another product or service, including a competing
product. See the [Direct2Logbook Proprietary License](LICENSE.md) for the full terms.

Permissions provided by GitHub’s Terms of Service and applicable law are preserved.
Third-party components remain governed by their own licenses; their license and
attribution notices remain in place. Permission requests may be sent to
admin@direct2logbook.com.

## Bootstrap and Theme Maintenance

The website serves Bootstrap 5.3.8 from `static/theme/dist/bootstrap/`.
For a Bootstrap update, replace the CSS and JS bundle (including source maps
and the MIT license) from the pinned npm release and update the references in
the base, landing, and standalone privacy templates. The site's
`static/theme/dist/theme.css` contains the site's customized theme rules.
The application loads Bootstrap separately; unused legacy demo bundles and
their obsolete build metadata have been removed.
