"""Browse for cameras with python-zeroconf, the library Home Assistant uses.

Run inside the test container:  docker exec -i ha-test python3 - < zc_browse.py
Prints what the library hands over for each _cloudcam._tcp service (the id's
first six digits left out).
"""
import asyncio

from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

TYPE = "_cloudcam._tcp.local."


async def main():
    azc = AsyncZeroconf()
    seen = []

    def on_change(zeroconf, service_type, name, state_change):
        seen.append((name, state_change))

    browser = AsyncServiceBrowser(azc.zeroconf, [TYPE], handlers=[on_change])
    await asyncio.sleep(6)
    print("events:", [(n, c.name) for n, c in seen])
    for name in {n for n, c in seen if c is not ServiceStateChange.Removed}:
        info = AsyncServiceInfo(TYPE, name)
        ok = await info.async_request(azc.zeroconf, 3000)
        props = {k.decode(): (v.decode() if v else v) for k, v in (info.properties or {}).items()}
        if "id" in props and props["id"]:
            props["id"] = "<six digits>" + props["id"][6:]
        print("resolved:", ok, "| server:", info.server, "| port:", info.port, "| addresses:",
              info.parsed_addresses(), "| properties:", props)
    await browser.async_cancel()
    await azc.async_close()


asyncio.run(main())
