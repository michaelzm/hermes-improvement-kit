"""Run Home Assistant WebSocket admin commands: python3 ha_ws.py '<json list of commands>'.
Token: HA_SETUP_TOKEN from secrets.env (never printed). Prints each result as JSON."""
import asyncio, json, os, sys, aiohttp
def token():
    for line in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "secrets.env")):
        if line.startswith("HA_SETUP_TOKEN="): return line.split("=", 1)[1].strip()
async def main(cmds):
    async with aiohttp.ClientSession() as s, s.ws_connect("http://localhost:8123/api/websocket", max_msg_size=0) as ws:
        await ws.receive_json(); await ws.send_json({"type": "auth", "access_token": token()})
        if (await ws.receive_json())["type"] != "auth_ok": sys.exit("auth failed")
        for i, c in enumerate(cmds, 1):
            await ws.send_json({"id": i, **c})
            while True:
                m = await ws.receive_json()
                if m.get("id") == i and m.get("type") == "result": break
            print(json.dumps({"cmd": c["type"], "success": m["success"], "result": m.get("result"), "error": m.get("error")}, ensure_ascii=False))
asyncio.run(main(json.loads(sys.argv[1])))
