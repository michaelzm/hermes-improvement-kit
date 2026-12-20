#!/bin/bash
# Downloads the Qwen4 UD-IQ4_XS artifact and the 4-bit (IQ4_NL) n-gram table for ninfer-all,
# straight from Hugging Face (the image's "download" command would also fetch the 41 GB BF16 table).
# Hashes and sizes from ninfer-all's scripts/model-catalog.txt.
set -euo pipefail
cd "$(dirname "$0")/models"
dl() { curl -fsSL --retry 30 --retry-all-errors --retry-delay 5 -C - -o "$2" "https://huggingface.co/$1/resolve/main/$2"; }
dl WaveCut/Qwen4-35B-A3B-ngram-table-NInfer-all Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer &
dl WaveCut/Qwen4-35B-A3B-UD-IQ4_XS-NInfer-all Qwen4-35B-A3B-UD-IQ4_XS-ninfer-v3.ninfer &
wait
cat > SHA256SUMS <<'S'
3e80ff27db61a06ada8e8357b68be81318159396b86e38254c9fa235d56c7c24  Qwen4-35B-A3B-ngram-table-IQ4_NL-ninfer-v3.ninfer
27d44f12ff04f6609391fed9882408aea60644f7623cf0198d451cba17420e48  Qwen4-35B-A3B-UD-IQ4_XS-ninfer-v3.ninfer
S
sha256sum -c SHA256SUMS
