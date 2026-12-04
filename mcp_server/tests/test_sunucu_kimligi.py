import asyncio

from fastmcp import Client

from kampus_mcp.server import SURUM, TALIMAT, mcp


def _kimlik():
    async def al():
        async with Client(mcp) as c:
            t = c.instructions
            if t is None and getattr(c, "initialize_result", None):  # eski fastmcp
                t = c.initialize_result.instructions
            return c.server_info.name, c.server_info.version, t
    return asyncio.run(al())


def test_sunucu_kimligi_ve_talimati_istemciye_bildirilir():
    ad, surum, talimat = _kimlik()
    assert ad == "akilli-kampus-asistani" and surum == SURUM and talimat == TALIMAT


def test_talimat_her_araci_adiyla_anar():
    async def adlar():
        async with Client(mcp) as c:
            return [t.name for t in await c.list_tools()]
    for ad in asyncio.run(adlar()):
        assert ad in TALIMAT, f"{ad} sunucu talimatında yok"
