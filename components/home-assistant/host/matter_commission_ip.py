"""Commission a Matter device by IP (skips mDNS discovery): matter_commission_ip.py <manual-code> <ipv6>.
Talks to the python-matter-server WebSocket API; Home Assistant picks the new node up by itself."""
import asyncio, json, sys, aiohttp
def pin_from_manual(code):
    c2, c3 = int(code[1:6]), int(code[6:10])
    return (c2 & 0x3FFF) | (c3 << 14)
async def main(code, ip):
    async with aiohttp.ClientSession() as s, s.ws_connect("ws://localhost:5580/ws", max_msg_size=0, timeout=aiohttp.ClientWSTimeout(ws_close=10)) as ws:
        await ws.receive_json()  # server info
        await ws.send_json({"message_id": "c1", "command": "commission_on_network",
                            "args": {"setup_pin_code": pin_from_manual(code), "ip_addr": ip}})
        while True:
            m = await asyncio.wait_for(ws.receive_json(), 600)
            if m.get("message_id") == "c1":
                r = m.get("result") or {}
                print(json.dumps({"ok": "error_code" not in m, "error": m.get("details") or m.get("error_code"),
                                  "node_id": r.get("node_id"), "available": r.get("available")}))
                return
asyncio.run(main(sys.argv[1], sys.argv[2]))
