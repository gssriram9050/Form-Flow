"""Shared Cloudflare Workers KV byte helpers with CPython mock compatibility."""
from typing import Any, Optional


async def kv_put_bytes(kv_binding: Any, key: str, data: bytes) -> None:
    """Write raw bytes to Cloudflare Workers KV (or an async Python test binding)."""
    try:
        import js
        from workers.asgi import acquire_js_buffer

        with acquire_js_buffer(data) as js_buf:
            js_array = js.Uint8Array.new(js_buf)
        await kv_binding.put(key, js_array)
    except ImportError:
        await kv_binding.put(key, data)


async def kv_get_bytes(kv_binding: Any, key: str) -> Optional[bytes]:
    """Read raw bytes from Cloudflare Workers KV (or an async Python test binding)."""
    try:
        arr_buf = await kv_binding.get(key, "arrayBuffer")
    except TypeError:
        arr_buf = await kv_binding.get(key)
    if arr_buf is None:
        return None
    if type(arr_buf).__name__ in ("JsNull", "JsUndefined"):
        return None
    if isinstance(arr_buf, (bytes, bytearray)):
        return bytes(arr_buf)
    if hasattr(arr_buf, "to_bytes"):
        return arr_buf.to_bytes()
    import js

    return bytes(js.Uint8Array.new(arr_buf).to_py())


async def kv_delete_key(kv_binding: Any, key: str) -> None:
    """Delete a key from Cloudflare Workers KV safely."""
    if kv_binding is None or not key:
        return
    try:
        await kv_binding.delete(key)
    except Exception:
        pass
