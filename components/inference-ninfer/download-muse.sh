#!/bin/bash
# Downloads Muse Glimmer 1.5 30B (NVFP4, with vision tower and DFlash2 drafter) for ninfer-all from Hugging Face.
# Size and hash from ninfer-all's scripts/model-catalog.txt. Resumes a partial download.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/models"
f=Muse-Glimmer-1.5-30B-NVFP4-ninferall-v4.ninfer
curl -fsSL --retry 30 --retry-all-errors --retry-delay 5 -C - -o "$f" \
  "https://huggingface.co/WaveCut/Muse-Glimmer-1.5-30B-NVFP4-NInfer-all/resolve/main/$f"
echo "8233f24ad7c3e6c3572f78cb4946a2f8f8c2b12426ab5721e39ef08fc0de86da  $f" | sha256sum -c -
