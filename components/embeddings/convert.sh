#!/bin/sh
# Build models/harrier-oss-v1-0.6b-Q8_0.gguf from the official safetensors (no ready-made GGUF was published).
# Runs everything in throwaway containers; needs ~3 GB temporary disk in ./build. Usage: sh convert.sh
set -eu
cd "$(dirname "$0")"
mkdir -p build models
docker run --rm -v "$PWD/build:/out" python:3.12-slim sh -c '
  pip -q install huggingface_hub 2>/dev/null &&
  python -c "
from huggingface_hub import snapshot_download, HfApi
print(\"revision\", HfApi().model_info(\"microsoft/harrier-oss-v1-0.6b\").sha)
snapshot_download(\"microsoft/harrier-oss-v1-0.6b\", local_dir=\"/out/harrier-oss-v1-0.6b\",
                  allow_patterns=[\"*.json\", \"*.safetensors\", \"*.txt\", \"*.model\", \"*.jinja\", \"1_Pooling/*\"])
" && chown -R '"$(id -u):$(id -g)"' /out'
docker run --rm --entrypoint sh -v "$PWD/build:/b" ghcr.io/ggml-org/llama.cpp:full -c '
  cd /app && python3 convert_hf_to_gguf.py /b/harrier-oss-v1-0.6b --outtype q8_0 --outfile /b/harrier-oss-v1-0.6b-Q8_0.gguf &&
  chown '"$(id -u):$(id -g)"' /b/*.gguf'
mv build/harrier-oss-v1-0.6b-Q8_0.gguf models/
sha256sum models/harrier-oss-v1-0.6b-Q8_0.gguf
echo "reference build (HF revision f9b9dc8d...): d6a186dc97a429bcd98bd18c9e38c42ede09cecd726f5be0ca54960469d1ffda"
echo "Keep build/harrier-oss-v1-0.6b for check_vs_reference.py, then: rm -rf build"
