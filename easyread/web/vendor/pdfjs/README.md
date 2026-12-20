# PDF.js runtime

Unmodified files from Mozilla's `pdfjs-dist@6.5.438` npm distribution.
Archive SHA-256 `7461aefcd27c4ef0dd76f9ca5760f09466eb6b3f934432670c12132e7b3d6faa`.

To refresh, use `npm pack pdfjs-dist@6.5.438`. Copy `package/build/pdf.min.mjs`,
`package/build/pdf.worker.min.mjs` and `package/LICENSE` here, plus the
`cmaps`, `standard_fonts` and `wasm` subdirectories with their licenses.
Omit QuickJS files (including its license files). The reader does not run
PDF scripts. Keep the library and worker at the same version.

These files ship with the Python package and desktop app so displaying a
local PDF needs neither a Node build nor a CDN.
