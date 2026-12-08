# -*- coding: utf-8 -*-
"""路由层（Blueprint）注册入口。

按「域」拆分，每个模块只暴露一组同主题接口：
  common   公共工具（参数解析 / 浮点容错 / logger）
  auth     认证：登录 / 登出 / 当前登录态
  settings 设置中心：LLM / 用户权限 / 监控策略 / 运行日志
  market   行情：ETF / 资金流向 / 新闻 / 大盘 / 同花顺数据中心
  monitor  监控：监控池 / 信号日志 / 扫描
  stats    回测与策略统计
  agent    AI 问答 / 简报 / 每日行情总结

app.py 只保留应用外壳（配置、中间件、静态页、后台服务启动）并调用
``register_blueprints(app)``；所有路由路径与原实现完全一致。
"""
from __future__ import annotations

from flask import Flask


def register_blueprints(app: Flask) -> None:
    """把所有域 Blueprint 注册到应用（路由路径不含前缀，与原实现保持一致）。"""
    from routes import agent, auth, market, monitor, momentum, research, settings, stats, strategy

    for bp in (auth.bp, settings.bp, market.bp, monitor.bp, stats.bp,
               strategy.bp, agent.bp, momentum.bp, research.bp):
        app.register_blueprint(bp)
