# Third-party dependencies

The release archive contains project source code and research artifacts, but
does not bundle the following runtime packages.

| Package | Pinned version | Upstream licensing note |
|---|---:|---|
| PyQt5 | 5.15.11 | GPL v3 or Riverbank commercial license |
| openai | 1.79.0 | Apache License 2.0 |
| matplotlib | 3.10.3 | Matplotlib/PSF-compatible license |
| numpy | 2.2.6 | BSD 3-Clause license |
| Pillow | 11.2.1 | HPND license |

Users obtain these packages separately through `pip` according to
`requirements.lock`. Their upstream license texts and notices govern those
packages.

The GPL-3.0-only choice for this release is also consistent with use of the
GPL edition of PyQt5. Users holding a Riverbank commercial license remain
responsible for complying with its terms.
