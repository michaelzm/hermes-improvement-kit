"""One-off: download KittenTTS 2 mini and keep only what one voice needs (int8 ONNX + one voice of one language)."""
import json, os, shutil, sys, numpy as np
from huggingface_hub import hf_hub_download
REPO, LANG, VOICE = "KittenML/kitten-tts-2-mini", sys.argv[1], sys.argv[2].lower()
out = os.environ.get("MODEL_DIR", "/models/kitten-tts-2-mini"); os.makedirs(out, exist_ok=True)
cfg = json.load(open(hf_hub_download(REPO, "config.json")))
lang = cfg["languages"][LANG]
for f in ("vocab.json", lang["model_file"]):
    shutil.copyfile(hf_hub_download(REPO, f), os.path.join(out, f))
packs = np.load(hf_hub_download(REPO, lang["voices"]))
print("voices in pack:", list(packs.keys()))
np.savez(os.path.join(out, lang["voices"]), **{VOICE: packs[VOICE]})
cfg["default_language"] = LANG
cfg["languages"] = {LANG: lang}
cfg["voices"] = {LANG: [v for v in cfg["voices"][LANG] if v["key"] == VOICE]}
json.dump(cfg, open(os.path.join(out, "config.json"), "w"), indent=1, ensure_ascii=False)
print("kept:", sorted(os.listdir(out)), "voices:", cfg["voices"])
