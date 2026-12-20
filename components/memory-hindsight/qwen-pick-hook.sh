#!/command/with-contenv /bin/sh
# Hooks ~/.hermes/hindsight/qwen_pick.py (Nemo's memory recall: Qwen4 query rewrite + one search +
# Qwen4 pick) into the Hindsight plugin by appending a small block to its __init__.py.
# Idempotent. Mounted as /etc/cont-init.d/60-qwen-pick, so it runs at every Hermes container start
# and re-adds the block after a plugin update. By hand on the host:  sh ~/hermes/qwen-pick-hook.sh ~/.hermes
home="${1:-/opt/data}"
f="$home/plugins/hindsight/__init__.py"
if [ ! -f "$f" ] || [ ! -f "$home/hindsight/qwen_pick.py" ]; then
    echo "[qwen-pick] plugin or qwen_pick.py missing, nothing to do"
    exit 0
fi
if grep -q "hindsight_qwen_pick" "$f"; then
    exit 0
fi
cat >> "$f" <<'EOF'


# --- qwen_pick: Qwen4 query rewrite + memory pick (/opt/data/hindsight/qwen_pick.py). ---
# --- Added by ~/hermes/qwen-pick-hook.sh, which re-adds it at container start after an update. ---
try:
    import importlib.util as _qp_util
    import types as _qp_types

    _qp_spec = _qp_util.spec_from_file_location(
        "hindsight_qwen_pick", os.path.join(os.environ.get("HERMES_HOME", "/opt/data"), "hindsight", "qwen_pick.py")
    )
    _qp_module = _qp_util.module_from_spec(_qp_spec)
    _qp_spec.loader.exec_module(_qp_module)
    _qp_module.install(sys.modules.get(__name__) or _qp_types.SimpleNamespace(**globals()))
except Exception as _qp_exc:  # the plugin then runs unchanged
    logger.warning("qwen_pick not installed, Hindsight recall runs unchanged: %s", _qp_exc)
EOF
echo "[qwen-pick] hook added to $f"
