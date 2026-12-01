"""业务路由汇总：通用资源路由 + 跨模块协同路由。"""
from __future__ import annotations

from app.routers import resource, cross_module

# 跨模块固定路径必须先于通用资源路由注册：/api/{module}/{entry_id}
# 会把 /api/cross-module/stock-check 里的 stock-check 当成 entry_id。
ROUTERS = [cross_module, resource]