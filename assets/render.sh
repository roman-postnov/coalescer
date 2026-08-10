#!/usr/bin/env bash
#
# Renders assets/social-preview.html to social-preview.png (1280x640, for GitHub
# Settings -> Social preview) and social-preview-small.png (640x320, embedded in
# README.md).
#
#   bash assets/render.sh
#
# Needs a network: the type comes from Google Fonts. A render whose fonts did not
# arrive carries a red banner across the top.
#
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Pinned: the renderer decides the output pixels.
npx --yes playwright@1.60.0 screenshot \
  --viewport-size="1280,640" \
  --wait-for-timeout=4000 \
  "file://$here/social-preview.html" \
  "$here/social-preview.png"

# Resampling the big render, not re-rendering the page at half size: that thins the
# 1px strokes to 0.5 and switches the type to subpixel antialiasing, which bakes
# colour fringes into the letter edges.
wrap="$(mktemp -t social-preview-small-XXXXXX.html)"
trap 'rm -f "$wrap"' EXIT
cat > "$wrap" <<HTML
<!doctype html><meta charset="utf-8">
<style>html, body { margin: 0; background: #050609 }
img { display: block; width: 640px; height: 320px }</style>
<img src="file://$here/social-preview.png">
HTML

npx --yes playwright@1.60.0 screenshot \
  --viewport-size="640,320" \
  --wait-for-timeout=800 \
  "file://$wrap" \
  "$here/social-preview-small.png"

# Width and height live at byte 16 and 20 of a PNG, big-endian uint32.
node -e '
  const fs = require("fs");
  for (const f of process.argv.slice(1)) {
    const b = fs.readFileSync(f);
    console.log(`${f}  ${b.readUInt32BE(16)}x${b.readUInt32BE(20)}  ${(b.length / 1024).toFixed(0)} KB`);
    if (b.length > 1024 * 1024) { console.error("!! over GitHub'"'"'s 1MB limit"); process.exit(1); }
  }
' "$here/social-preview.png" "$here/social-preview-small.png"
