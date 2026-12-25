#!/bin/sh
# Ranking model hs-rerank-1 (MIT, multilingual, 160 MB ONNX), pinned to one revision and checked
set -e
cd "$(dirname "$0")"; mkdir -p model; R=https://huggingface.co/hindsight-ai/hs-rerank-1/resolve/6bc7caf42bfcd5873ed76309cd0785cb1f550f51
for f in onnx/model.onnx tokenizer.json config.json; do curl -fL --retry 3 -o "model/$(basename $f)" "$R/$f"; done
cd model && sha256sum -c <<'SUM'
c866580692c6bf274b11ca622db4329f4cbfd6f08f96af964badc31d748ef243  model.onnx
609d8f4c067cd3950f88594c5a802616cea245823836ef5848ee4fc40aab5b6f  tokenizer.json
SUM
