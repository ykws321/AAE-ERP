"""Takes the baked shadow out of a drip still of the palette hero (media/flow/<id>.webp).

usage: uv run --with pillow --with numpy python unshadow.py <still.webp> [<still.webp> ...]

Why: the hero moves a drip by shifting the lower part of the picture (shared/flow.js). A shadow
baked into the still stays behind and shows as grey blocks beside the moved drip. The page casts
the shadow itself from the shape it draws (flow.js SHADOW: offset 15 x 27 px of the 1032 px frame,
sigma 6.5 px, 38%, fitted on both stills). What: an alpha up to LO is shadow and goes to 0; above
it the product keeps its soft edge, the alpha is stretched from LO..255 to 0..255. The colour is
not touched. Run it once per new still: a second run takes the edge in again.
"""

import sys

import numpy as np
from PIL import Image

# the shadow of the stills never goes above alpha 0.40 (build_flow.py: shadow_cap 0.38)
LO = 0.42 * 255

for path in sys.argv[1:]:
    image = np.array(Image.open(path).convert("RGBA")).astype(np.float32)
    alpha = image[..., 3]
    image[..., 3] = np.clip((alpha - LO) * 255 / (255 - LO), 0, 255)
    out = Image.fromarray(np.round(image).astype(np.uint8), "RGBA")
    out.save(path, "WEBP", quality=92, alpha_quality=100, method=6)
    print(path, out.size)
