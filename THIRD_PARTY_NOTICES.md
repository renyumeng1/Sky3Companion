# Windows runtime

The Windows installer includes the following components. Their notices and
license texts are included in the runtime directory and installed alongside
the companion. The SteamOS package uses system libraries instead.

| Component | Source | License file in the Windows runtime |
| --- | --- | --- |
| CPython 3.12.10, embeddable x64 distribution | [Python](https://www.python.org/downloads/release/python-31210/) | `LICENSE.txt` |
| Pycairo 1.29.2 | [Pycairo](https://pypi.org/project/pycairo/1.29.2/#files) | `licenses/pycairo.txt` |
| Cairo 1.18.6 | [Cairo](https://cairographics.org/releases/cairo-1.18.6.tar.xz) | `licenses/cairo.txt` |
| Miniaudio 1.73 | [Python bindings](https://pypi.org/project/miniaudio/1.73/#files) | `licenses/miniaudio.txt` |
| CFFI 2.1.1 | [CFFI](https://pypi.org/project/cffi/2.1.1/#files) | `licenses/cffi.txt` |

The Pycairo and Cairo license files also contain links to the corresponding
source archives. No modifications were made to their library code.

# Anime4K

Sky3Companion uses the upscaling coefficients from [Anime4K v3.2 CNN x2 S](https://github.com/bloc97/Anime4K/blob/7684e9586f8dcc738af08a1cdceb024cc184f426/glsl/Upscale/Anime4K_Upscale_CNN_x2_S.glsl). The in-game texture sampler and alpha processing are specific to this project.

MIT License

Copyright (c) 2019-2021 bloc97
All rights reserved.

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
