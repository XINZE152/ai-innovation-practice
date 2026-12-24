"""D7-02：离线接口文档与站点图标（真实 httpx + ASGI）。

背景：FastAPI 默认 `/docs` 从 cdn.jsdelivr.net 加载 Swagger UI 资源。该域名在
本项目取证机（以及部分校园网）**不可达**，实测整页空白——评审打开 `/docs` 会
看到白屏。D7 改为引用仓内 `frontend/static/vendor/swagger-ui/` 自托管资源。

本文件锁定三件事：
1. `/docs` 返回 200，引用本地 vendor 资源，且**不再出现** jsdelivr；
2. vendor 的 js/css、`/static/favicon.svg` 均 200；`/favicon.ico` 重定向到 SVG；
3. 9 个页面都声明了 favicon，`/docs` 与 `/favicon.ico` 不计入 OpenAPI（仍 19 条）。
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from app.main import create_app
from tests.helpers import TempDataMixin

STATIC_DIR = Path(__file__).resolve().parents[2] / "frontend" / "static"
VENDOR = STATIC_DIR / "vendor" / "swagger-ui"


class DocsOfflineTests(TempDataMixin, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app = create_app(self.settings())

    def _client(self):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://testserver",
        )

    # 1. /docs 用本地资源，不依赖 CDN
    def test_01_docs_uses_local_assets(self) -> None:
        self.assertTrue((VENDOR / "swagger-ui-bundle.js").is_file(),
                        "缺少本地 swagger-ui-bundle.js")
        self.assertTrue((VENDOR / "swagger-ui.css").is_file(),
                        "缺少本地 swagger-ui.css")

        async def scenario():
            async with self._client() as client:
                docs = await client.get("/docs")
                self.assertEqual(docs.status_code, 200, docs.text[:200])
                html = docs.text
                self.assertIn("/static/vendor/swagger-ui/swagger-ui-bundle.js", html)
                self.assertIn("/static/vendor/swagger-ui/swagger-ui.css", html)
                # 关键回归点：不能再引用外部 CDN
                for external in ("jsdelivr", "unpkg.com", "cdn."):
                    self.assertNotIn(external, html, f"/docs 仍依赖外部资源：{external}")
                js = await client.get("/static/vendor/swagger-ui/swagger-ui-bundle.js")
                css = await client.get("/static/vendor/swagger-ui/swagger-ui.css")
                self.assertEqual(js.status_code, 200)
                self.assertEqual(css.status_code, 200)
                self.assertIn("javascript", js.headers.get("content-type", ""))
                return {"docs": 200, "js_bytes": len(js.content),
                        "css_bytes": len(css.content)}

        print("D7 docs offline:", asyncio.run(scenario()))

    # 2. favicon：9 个页面都声明，/favicon.ico 重定向
    def test_02_favicon(self) -> None:
        pages = sorted(STATIC_DIR.glob("*.html"))
        self.assertGreaterEqual(len(pages), 9)
        for page in pages:
            text = page.read_text(encoding="utf-8")
            self.assertIn('rel="icon"', text, f"{page.name} 未声明 favicon")
            self.assertIn("/static/favicon.svg", text, f"{page.name} favicon 路径不对")

        async def scenario():
            async with self._client() as client:
                svg = await client.get("/static/favicon.svg")
                self.assertEqual(svg.status_code, 200)
                ico = await client.get("/favicon.ico")          # 不跟随重定向
                self.assertEqual(ico.status_code, 307)
                self.assertEqual(ico.headers.get("location"), "/static/favicon.svg")
                followed = await client.get("/favicon.ico", follow_redirects=True)
                self.assertEqual(followed.status_code, 200)
                return {"pages": len(pages), "svg": 200, "ico": 307}

        print("D7 favicon:", asyncio.run(scenario()))

    # 3. 文档路由不进 OpenAPI，路径数 26
    def test_03_docs_routes_not_in_schema(self) -> None:
        paths = sorted(self.app.openapi()["paths"])
        self.assertEqual(len(paths), 26)
        self.assertIn("/api/v1/logs/client", paths)
        self.assertNotIn("/docs", paths)
        self.assertNotIn("/favicon.ico", paths)
        self.assertEqual(self.app.openapi_url, "/openapi.json")

        async def scenario():
            async with self._client() as client:
                spec = await client.get("/openapi.json")
                self.assertEqual(spec.status_code, 200)
                self.assertEqual(len(spec.json()["paths"]), 26)
                docs = await client.get("/docs")
                self.assertIn("/openapi.json", docs.text)
                return {"paths": 26, "openapi": 200}

        print("D7 openapi paths:", asyncio.run(scenario()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
