"""MCP sunucusuna kullanıcının token'ıyla bağlanan istemci."""
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


class McpAracIstemcisi:
    def __init__(self, url: str, token: str):
        self._c = Client(StreamableHttpTransport(url, headers={"Authorization": f"Bearer {token}"}))

    async def __aenter__(self):
        await self._c.__aenter__()
        return self

    async def __aexit__(self, *a):
        return await self._c.__aexit__(*a)

    @property
    def talimat(self) -> str:
        """Sunucunun kimliği: araç kullanım kuralları (initialize cevabından)."""
        # Yeni fastmcp: client.instructions. Eski sürümler: initialize_result.instructions.
        t = getattr(self._c, "instructions", None)
        if t is None:
            sonuc = getattr(self._c, "initialize_result", None)
            t = getattr(sonuc, "instructions", None) if sonuc else None
        return t or ""

    async def araclar(self) -> list[dict]:
        return [{"name": t.name, "description": t.description,
                 "inputSchema": getattr(t, "input_schema", None) or t.inputSchema}  # eski/yeni fastmcp
                for t in await self._c.list_tools()]

    async def cagir(self, ad: str, args: dict) -> dict:
        r = await self._c.call_tool(ad, args, raise_on_error=False)
        if r.is_error:
            return {"hata": True, "hata_kodu": "ARAC_HATASI", "mesaj": "Araç girdisi geçersiz ya da çalıştırılamadı."}
        if isinstance(r.data, dict):
            return r.data
        return r.structured_content or {"sonuc": r.data}
