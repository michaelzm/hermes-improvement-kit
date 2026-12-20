"""Deep-merge a YAML overlay into Hermes' config.yaml, keeping comments and order (ruamel.yaml from the Hermes venv).

    docker exec -u hermes hermes /opt/hermes/.venv/bin/python /opt/data/merge-config.py /opt/data/config-overlay.yaml [/opt/data/config.yaml]

Mappings are merged key by key; scalars and lists in the overlay replace the existing value. Writes a backup
config.yaml.bak-<unix time> next to the target first. Restart Hermes afterwards.
"""
import shutil, sys, time
from ruamel.yaml import YAML

overlay_path = sys.argv[1]
target = sys.argv[2] if len(sys.argv) > 2 else "/opt/data/config.yaml"
yaml = YAML()
yaml.preserve_quotes = True
yaml.width = 4096
cfg = yaml.load(open(target))
over = YAML(typ="safe").load(open(overlay_path))


def merge(dst, src, path=""):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            merge(dst[k], v, f"{path}{k}.")
        else:
            if dst.get(k) != v:
                print(f"set {path}{k}")
            dst[k] = v


merge(cfg, over)
shutil.copy2(target, f"{target}.bak-{int(time.time())}")
with open(target, "w") as f:
    yaml.dump(cfg, f)
print(f"merged {overlay_path} into {target}")
