# Parameter range sources

The offline numeric lookup in `helixbridge/ranges.json` uses the raw limits and
control types from [Helix Viewer, revision 18fc8b8](https://github.com/adman234/helix-viewer/blob/18fc8b8639d095603d979e8efa942f88be1798b4/html/models.js).
That project identifies HX Edit 3.82 as its source. The table covers selected
numeric controls on models with no device restriction or explicit Floor support.
Delay Time rows with a fourth value use that maximum in stereo and the second
value in mono. Missing or ambiguous mode flags use the overlap. Other controls
with stereo-specific limits or display types, choice lists and unknown display
types are excluded.
The values are file units. They do not guarantee compatibility with every firmware.

To rebuild, download the pinned raw file as `models.js` and run
`python tools/build_ranges.py models.js`. The generator checks the input hash.
The application never downloads the source file or executes JavaScript.

## Helix Viewer notice

MIT License

Copyright (c) 2026 adman234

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
