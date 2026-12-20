"""Commission Matter devices by manual code, finding each device's IP via mDNS (_matterc._udp) by discriminator,
then commission_on_network with ip_addr (python-matter-server WS). Args: name=code ..."""
import asyncio, json, sys, time, aiohttp
from zeroconf import Zeroconf, ServiceBrowser
def decode(code):
    c1, c2, c3 = int(code[0]), int(code[1:6]), int(code[6:10])
    return ((c1 & 0x3) << 2) | ((c2 >> 14) & 0x3), (c2 & 0x3FFF) | (c3 << 14)
found = {}
class L:
    def add_service(s, zc, t, n):
        i = zc.get_service_info(t, n, 3000)
        if i:
            D = int((i.properties.get(b"D") or b"-1").decode())
            found[n] = (D, [a for a in i.parsed_addresses() if ":" in a and not a.startswith("fe80")])
    update_service = add_service
    def remove_service(s, *a): pass
zc = Zeroconf(); ServiceBrowser(zc, "_matterc._udp.local.", L()); time.sleep(10); zc.close()
async def commission(ws, mid, pin, ip):
    await ws.send_json({"message_id": mid, "command": "commission_on_network", "args": {"setup_pin_code": pin, "ip_addr": ip}})
    while True:
        m = await asyncio.wait_for(ws.receive_json(), 900)
        if m.get("message_id") == mid:
            return m
async def main():
    async with aiohttp.ClientSession() as s, s.ws_connect("ws://localhost:5580/ws", max_msg_size=0) as ws:
        await ws.receive_json()
        for arg in sys.argv[1:]:
            name, code = arg.split("=", 1); short, pin = decode(code)
            cands = [(n, D, a) for n, (D, a) in found.items() if D >> 8 == short and a]
            if len(cands) != 1:
                print(json.dumps({"name": name, "ok": False, "error": f"{len(cands)} announcements match"})); continue
            n, D, addrs = cands[0]; t = time.time()
            m = await commission(ws, name, pin, addrs[0])
            r = m.get("result") or {}
            print(json.dumps({"name": name, "ip": addrs[0], "ok": "error_code" not in m, "error": m.get("details"),
                              "node_id": r.get("node_id"), "secs": round(time.time() - t)}), flush=True)
asyncio.run(main())
