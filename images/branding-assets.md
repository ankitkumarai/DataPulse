# Header branding assets

- Icon source: `images/DataForge_logo.png` (already transparent).
- Header icon: `frontend/public/images/dataforge-logo.png` (unchanged copy).
- Wordmark source: `images/textlogo.png`.
- Transparent wordmark: `frontend/public/images/dataforge-wordmark-transparent.png`.
- Editing method: built-in image generation/editing tool, background extraction.
- Both original source images are preserved. Header CSS frames the transparent
  wordmark's visible bounds without modifying its pixels.

Final edit prompt:

> Use case: background-extraction. Edit target: supplied textlogo.png, a black serif wordmark reading exactly "DataForge AI". Produce the same black wordmark on a genuinely transparent alpha background as a PNG asset for a website header. Remove only the white background and the small clipped gray stray text at the very top edge. Preserve the exact lettering, typography, letter shapes, proportions, kerning, and black color of DataForge AI; do not redesign or add anything. Crop canvas snugly around the complete main wordmark with a small transparent margin. No shadows, no backdrop, no checkerboard pixels.

Verification: PNG alpha channel present; inspected browser preview at 390px with
no horizontal overflow; frontend typecheck and lint passed.
