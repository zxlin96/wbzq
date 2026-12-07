#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成邮件通知报告 (generate_email_report.py)

读取策略运行结果，生成 email_report.html 供邮件通知使用。

数据源：
  - reports.json            → 选股数量概览
  - html/dca/dca_summary.json → ETF 定投汇总
  - strategy_state.json     → 情绪反弹策略状态
  - hints/multi_indicator_hints_*.json → 策略3 超阈值行业提示

使用方式：
    python generate_email_report.py
    python generate_email_report.py --status success
    python generate_email_report.py --status failure
"""

import argparse
import json
import os
import glob
import logging
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
VALUATION_REMINDER_STATE = Path('valuation_reminder_state.json')


def load_reports_json():
    """加载 reports.json"""
    path = "reports.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def load_strategy_state():
    """加载情绪反弹策略状态"""
    path = "strategy_state.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def load_dca_summary():
    """加载 ETF 定投汇总"""
    path = "html/dca/dca_summary.json"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return None


def load_4pct_summary():
    """加载 4%定投策略（估值门版）摘要"""
    path = "html/dca_4pct/strategy_summary.json"
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logging.warning("读取4%定投摘要失败: %s", e)
    return None


def load_multi_indicator_hints():
    """加载最新的超阈值行业提示 JSON 文件。

    Returns:
        list: 提示清单 list[dict]；文件缺失或损坏时返回 []。
    """
    from generate_multi_indicator_trend_html import scan_hints_files
    files = scan_hints_files()
    if not files:
        return []
    latest = files[-1][1]
    try:
        with open(latest, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logging.warning("加载超阈值行业提示失败 (%s): %s", latest, e)
        return []
    if not isinstance(data, list):
        logging.warning("超阈值行业提示文件 %s 内容非 list 类型: %s", latest, type(data).__name__)
        return []
    return data


def escape_html(text):
    """转义 HTML 特殊字符"""
    if not isinstance(text, str):
        text = str(text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _position_return_info(position, etf_last_price=0):
    """获取单轮持仓的累计收益率、投入金额、持有市值"""
    return_pct = position.get("return_pct")
    total_invested = position.get("total_invested", 0) or 0
    shares = position.get("shares", 0) or 0
    last_price = etf_last_price or position.get("last_price", 0)
    # 组合策略（存量资金）带 portfolio_value：应显示"组合总值"（含现金），
    # 只显示持仓市值会漏掉减仓后的现金，严重低估
    pv = position.get("portfolio_value")
    if pv:
        holding_value = round(float(pv), 2)
    else:
        holding_value = round(shares * last_price, 2) if shares > 0 and last_price > 0 else 0
    if return_pct is not None:
        return float(return_pct), total_invested, holding_value
    # 兼容旧数据：没有 return_pct 时用浮盈浮亏
    avg_cost = position.get("avg_cost")
    if avg_cost and avg_cost > 0 and last_price > 0:
        return (last_price - avg_cost) / avg_cost * 100, total_invested, holding_value
    return 0, total_invested, holding_value


def _dca_buy_note(position, etf):
    if position.get('action') not in ('buy', 'invest_remaining'):
        return ''
    detail = escape_html(position.get('action_detail', ''))
    week = escape_html(etf.get('signal_week_date') or '')
    source = f'依据{week}收盘周线；' if week else ''
    return (f'<div style="font-size:11px;font-weight:normal;margin-top:4px">{detail}'
            f'<br>{source}同一信号仅执行一次，已执行请勿重复买入。</div>')


def generate_dca_section(dca_summary):
    """生成 ETF 定投汇总 HTML（支持多轮持仓）"""
    if not dca_summary:
        return "<p>暂无 ETF 定投数据</p>"

    etf_list = dca_summary.get("etf_list", [])
    if not etf_list:
        return "<p>暂无 ETF 定投数据</p>"

    rows = ""
    for etf in etf_list:
        positions = etf.get("positions", [])
        name = escape_html(etf.get("name", ""))
        ts_code = escape_html(etf.get("ts_code", ""))
        ret_pct = etf.get("return_pct", 0) or 0
        invested = etf.get("total_invested", 0) or 0
        last_price = etf.get("last_price", 0) or 0

        ret_str = f"+{ret_pct:.2f}%" if ret_pct > 0 else f"{ret_pct:.2f}%"
        ret_color = "#27ae60" if ret_pct >= 0 else "#e74c3c"

        if not positions:
            # 空仓 — 单行显示
            rows += f"""
            <tr>
                <td><strong>{name}</strong><br><span style="color:#999;font-size:11px">{ts_code}</span></td>
                <td style="color:#95a5a6;font-weight:bold">空仓等待</td>
                <td>—</td>
                <td>—</td>
            </tr>"""
        elif len(positions) == 1:
            # 单轮 — 单行显示
            pos = positions[0]
            color = pos.get("action_color", "#333")
            label = escape_html(pos.get("action_label", ""))
            pos_ret, pos_invested, pos_remaining = _position_return_info(pos, last_price)
            pos_ret_str = f"+{pos_ret:.2f}%" if pos_ret > 0 else f"{pos_ret:.2f}%"
            pos_ret_color = "#27ae60" if pos_ret >= 0 else "#e74c3c"

            rows += f"""
            <tr>
                <td><strong>{name}</strong><br><span style="color:#999;font-size:11px">{ts_code}</span></td>
                <td style="color:{color};font-weight:bold">{label}{_dca_buy_note(pos, etf)}</td>
                <td style="color:{pos_ret_color};font-weight:bold">{pos_ret_str}</td>
                <td>{pos_remaining:.0f}元</td>
            </tr>"""
        else:
            # 多轮 — 汇总行 + 每轮子行（长期持有轮合并为一行，仅逐行展示操作中的轮）
            # 长期持有轮合并为一行：V1H 用 hold_long_term，V6H 用 v6h_stage_3（已卖满50%）
            long_term_actions = ("hold_long_term", "v6h_stage_3")
            long_term = [p for p in positions if p.get("action") in long_term_actions]
            active = [p for p in positions if p.get("action") not in long_term_actions]
            total_remaining = sum(
                _position_return_info(pos, last_price)[2] for pos in positions
            )
            rows += f"""
            <tr>
                <td><strong>{name}</strong><br><span style="color:#999;font-size:11px">{ts_code}</span></td>
                <td style="color:#666;font-size:12px">{len(positions)}轮持仓</td>
                <td>—</td>
                <td>{total_remaining:.0f}元</td>
            </tr>"""
            # 长期持有轮合并汇总（v1h 卖满3次后剩余1/2长持的轮次）
            if long_term:
                lt_shares = sum(p.get("shares", 0) or 0 for p in long_term)
                lt_invested = sum(p.get("total_invested", 0) or 0 for p in long_term)
                lt_value = sum(
                    _position_return_info(p, last_price)[2] for p in long_term
                )
                # 收益率须与单轮行同口径（整轮收益=已卖出回收+剩余市值-投入）；
                # 长持轮次已卖掉一半仓位，只拿剩余市值对投入算会严重低估甚至假负
                lt_profit = 0.0
                for p in long_term:
                    inv = p.get("total_invested", 0) or 0
                    rp = p.get("return_pct")
                    if rp is not None:
                        lt_profit += inv * float(rp) / 100
                    else:
                        lt_profit += _position_return_info(p, last_price)[2] - inv
                lt_ret = lt_profit / lt_invested * 100 if lt_invested > 0 else 0.0
                lt_ret_str = f"+{lt_ret:.2f}%" if lt_ret >= 0 else f"{lt_ret:.2f}%"
                lt_ret_color = "#27ae60" if lt_ret >= 0 else "#e74c3c"
                rows += f"""
            <tr style="background:#fafafa">
                <td style="padding-left:24px;color:#888;font-size:12px">↳ 永久持有×{len(long_term)}轮 | {lt_shares:.0f}份</td>
                <td style="color:#888;font-size:12px">不再卖出</td>
                <td style="color:{lt_ret_color};font-size:12px">{lt_ret_str}</td>
                <td style="font-size:12px;color:#666">{lt_value:.0f}元</td>
            </tr>"""
            # 操作中的轮次子行
            for pos in active:
                round_id = pos.get("round_id", "")
                color = pos.get("action_color", "#333")
                label = escape_html(pos.get("action_label", ""))
                shares = pos.get("shares", 0)
                pos_ret, pos_invested, pos_remaining = _position_return_info(pos, last_price)
                pos_ret_str = f"+{pos_ret:.2f}%" if pos_ret > 0 else f"{pos_ret:.2f}%"
                pos_ret_color = "#27ae60" if pos_ret >= 0 else "#e74c3c"
                avg_cost = pos.get("avg_cost", 0) or 0

                rows += f"""
            <tr style="background:#fafafa">
                <td style="padding-left:24px;color:#888;font-size:12px">↳ R{round_id} | {shares:.0f}份 | 成本{avg_cost:.3f}</td>
                <td style="color:{color};font-size:12px">{label}{_dca_buy_note(pos, etf)}</td>
                <td style="color:{pos_ret_color};font-size:12px">{pos_ret_str}</td>
                <td style="font-size:12px;color:#666">{pos_remaining:.0f}元</td>
            </tr>"""

    return f"""
    <table style="border-collapse:collapse;width:100%;font-size:13px;margin-bottom:16px">
        <tr style="background:#f5f5f5">
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">ETF</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">操作建议</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:right">收益率</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:right">持有市值</th>
        </tr>
        {rows}
    </table>"""


def generate_4pct_section(pct_summary):
    """生成 4%定投策略（估值门版）汇总 HTML"""
    if not pct_summary or not pct_summary.get("pool"):
        return "<p style='color:#999'>暂无 4%定投策略数据</p>"

    rows = ""
    for etf in pct_summary["pool"]:
        name = escape_html(etf.get("name", ""))
        ts_code = escape_html(etf.get("ts_code", ""))
        color = etf.get("action_color", "#333")
        label = escape_html(etf.get("action_label", ""))
        parts = f"{etf.get('parts_bought', 0)}/{etf.get('n_parts', 0)}份"

        today = etf.get("today_action")
        if today:
            verb = "买入" if today.get("action") == "BUY" else "卖出"
            today_txt = f"<b style='color:{color}'>{verb} {today.get('amount', 0):.0f}元</b>"
        else:
            today_txt = "—"

        pe_pct = etf.get("pe_pct")
        if pe_pct is not None:
            pe_txt = f"{pe_pct:.0f}%"
            pe_color = "#27ae60" if pe_pct < 50 else ("#e67e22" if pe_pct < 70 else "#e74c3c")
            gate = "门开" if etf.get("gate_open") else "门关"
        else:
            pe_txt, pe_color, gate = "无PE门", "#999", "—"

        next_desc = escape_html(etf.get("next_desc", ""))
        rows += f"""
        <tr>
            <td><strong>{name}</strong><br><span style="color:#999;font-size:11px">{ts_code}</span></td>
            <td style="color:{color};font-weight:bold">{label}</td>
            <td>{today_txt}</td>
            <td>{parts}</td>
            <td style="color:{pe_color};font-weight:bold">{pe_txt}
                <span style="font-size:11px;color:#999">({gate})</span></td>
            <td style="font-size:12px;color:#666">{next_desc}</td>
        </tr>"""

    return f"""
    <table style="border-collapse:collapse;width:100%;font-size:13px;margin-bottom:8px">
        <tr style="background:#f5f5f5">
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">ETF</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">阶段</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">今日动作</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">份额</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">PE分位</th>
            <th style="padding:6px 8px;border:1px solid #ddd;text-align:left">下一触发</th>
        </tr>
        {rows}
    </table>
    <p style="font-size:12px;color:#888;margin-top:0">
        纪律：指数PE_TTM五年分位&lt;50%才开新一轮 → 每较上次买入价跌4%补1份（只买跌）→
        涨超成本15%进止盈观察期 → 自高点回撤4%全卖 → 盈利滚动。池内标的均带估值门控。
    </p>"""


def generate_sentiment_section(state, latest_date=""):
    """按报告当天的信号给出下一交易日操作，买入金额和级别以信号记录为准。"""
    if not state:
        return "<p>暂无情绪反弹策略数据</p>"

    position = state.get("position", 0)
    trades = state.get("trades", [])

    # 最近一笔交易
    last_trade = trades[-1] if trades else None
    last_trade_str = "无交易记录"
    next_action = "继续持有，等待新信号。" if position > 0 else "保持空仓，等待新信号。"
    action_note = f"截至 {latest_date} 暂无新增买卖信号。"
    action_background = "#f5f5f5"
    action_color = "#444"
    if not latest_date:
        next_action = "报告日期缺失，请核对最新信号后操作。"
        action_note = ""

    if last_trade:
        action = last_trade.get("action", "")
        date = last_trade.get("date", "")
        reason = last_trade.get("reason", "")
        price = last_trade.get("price", "")
        if price:
            last_trade_str = f"{date} {action} @ {price}（{reason}）"
        else:
            last_trade_str = f"{date} {action}（{reason}）"

        # 当天信号用于下一交易日执行；升级后的档位只供后续新信号参考。
        if latest_date and date == latest_date and action in ("BUY", "SELL"):
            action_note = f"执行 {date} 的本次信号；已执行则无需重复操作。"
            action_background = "#fff3cd"
            action_color = "#e65100"
            if action == "BUY":
                buy_amount = last_trade.get("amount")
                buy_level = last_trade.get("level")
                if buy_amount is not None and buy_level is not None:
                    next_action = f"买入 ¥{buy_amount:,}（第 {buy_level} 级）。"
                else:
                    next_action = "本次买入信号缺少金额或级别，请核对完整报告。"
            else:
                sell_ratio = last_trade.get("ratio")
                if sell_ratio == 1:
                    next_action = "全部卖出，清仓。"
                elif sell_ratio is not None and 0 < sell_ratio < 1:
                    next_action = f"卖出当前持仓的 {sell_ratio:.0%}。"
                else:
                    next_action = "本次卖出信号缺少有效卖出比例，请核对完整报告。"

    action_html = f"""
        <tr>
            <td colspan="2" style="padding:12px;background:{action_background};border:2px solid {action_color};border-radius:6px;color:{action_color};font-size:15px;font-weight:bold;text-align:center">
                下一交易日操作：{escape_html(next_action)}
                <div style="font-size:12px;font-weight:normal;margin-top:6px">{escape_html(action_note)}</div>
            </td>
        </tr>"""

    position_str = f"{position} 份" if position > 0 else "空仓"

    return f"""
    <table style="border-collapse:collapse;font-size:13px;margin-bottom:16px;width:100%">
        {action_html}
        <tr>
            <td style="padding:4px 12px"><strong>当前持仓:</strong></td>
            <td style="padding:4px 12px">{position_str}</td>
        </tr>
        <tr>
            <td style="padding:4px 12px"><strong>历史交易:</strong></td>
            <td style="padding:4px 12px">{len(trades)} 笔</td>
        </tr>
        <tr>
            <td style="padding:4px 12px"><strong>最近交易:</strong></td>
            <td style="padding:4px 12px">{escape_html(last_trade_str)}</td>
        </tr>
    </table>"""


def generate_multi_indicator_hint_section(hints, etf_map=None):
    """生成策略3超阈值行业提示板块 HTML（不含 h3 标题）。

    除行业与入选数量外，附加该行业对应的行业 ETF（名称 + 代码），
    用于在出现信号时提醒用户具体可关注的相关 ETF。

    Args:
        hints: 提示清单 list[dict]，每条含 {industry, count}
        etf_map: 行业→ETF 映射 dict（来自 backtest_industry_etf_config.json）

    Returns:
        str: HTML 片段字符串。
    """
    from email_digest import table

    if etf_map is None:
        etf_map = load_backtest_etf_map()

    if not hints:
        return '<p style="color:#718096;font-size:14px">暂无超阈值行业</p>'

    rows = []
    for h in hints:
        industry = escape_html(h.get("industry", ""))
        count = h.get("count", 0)
        etf_info = etf_map.get(industry, {})
        etf_name = etf_info.get("name", "")
        ts_code = etf_info.get("ts_code", "")
        if etf_name and ts_code:
            etf_cell = (f"<strong style='color:#304665'>{escape_html(etf_name)}</strong> "
                        f"<span style='color:#718096;font-size:12px'>({escape_html(ts_code)})</span>")
        elif etf_name:
            etf_cell = escape_html(etf_name)
        else:
            etf_cell = "<span style='color:#718096'>暂无对应ETF</span>"
        rows.append([industry, escape_html(count), etf_cell])

    return table(['行业', '入选数量', '相关行业ETF'], rows)


def load_backtest_etf_map():
    """加载行业→ETF映射配置，供邮件提醒展示相关ETF。"""
    try:
        cfg_path = os.path.join(HERE, "backtest_industry_etf_config.json")
        if os.path.exists(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            # 配置结构：{"说明": ..., "industry_etf_map": {行业: {...}}}
            if isinstance(cfg, dict) and "industry_etf_map" in cfg:
                return cfg["industry_etf_map"]
            return cfg
    except Exception as e:
        logging.warning("加载行业ETF映射失败: %s", e)
    return {}


def generate_backtest_c_section(start_date: str, end_date: str):
    """生成行业ETF回测板块（策略C：no-repeat + 知行多空过滤）。

    Args:
        start_date: 回测起始日 YYYYMMDD
        end_date: 回测结束日 YYYYMMDD

    Returns:
        str: HTML 片段；失败或无数据时返回空字符串/提示。
    """
    try:
        import backtest_industry_etf as bie
        import pandas as pd
    except Exception as e:
        logging.warning("导入 backtest_industry_etf 失败: %s", e)
        return ""

    try:
        industry_etf_map = bie.load_backtest_config(bie.DEFAULT_CONFIG_PATH)
        if not industry_etf_map:
            return '<p style="color:#999;font-size:13px">行业ETF回测：未找到行业→ETF映射配置</p>'

        signals = bie.load_hints(start_date, end_date)
        if signals.empty:
            return (f'<p style="color:#999;font-size:13px">行业ETF回测（知行多空过滤）：'
                    f'{start_date}~{end_date} 区间内无超阈值信号</p>')

        trades = bie.run_backtest(
            signals, industry_etf_map, start_date, end_date,
            no_repeat=True, filter_zhixing_ok=True,
        )
        if trades.empty:
            return (f'<p style="color:#999;font-size:13px">行业ETF回测（知行多空过滤）：'
                    f'{start_date}~{end_date} 区间内无可交易标的</p>')

        stats = bie.compute_stats(trades)

        rows = ""
        for day in [1, 3, 5, 10]:
            s = stats.get(day)
            if not s:
                continue
            rows += f"""
            <tr>
                <td style="padding:6px 8px;border:1px solid #ddd">T+{day}</td>
                <td style="padding:6px 8px;border:1px solid #ddd">{s['count']}</td>
                <td style="padding:6px 8px;border:1px solid #ddd">{s['win_rate']:.1f}%</td>
                <td style="padding:6px 8px;border:1px solid #ddd;color:{'#27ae60' if s['avg_return']>=0 else '#e74c3c'}">{s['avg_return']:+.2f}%</td>
                <td style="padding:6px 8px;border:1px solid #ddd">{s['max_return']:+.2f}%</td>
                <td style="padding:6px 8px;border:1px solid #ddd">{s['min_return']:+.2f}%</td>
            </tr>"""

        latest = trades.sort_values("signal_date").tail(3)
        latest_items = ""
        for _, r in latest.iterrows():
            t1 = r.get("return_t1", float("nan"))
            t1_str = f"{t1:+.2f}%" if pd.notna(t1) else "—"
            latest_items += (
                f"<li>{r['signal_date']} 信号 → {r['industry']} / "
                f"{r['etf_name']}（买入日 {r['buy_date']}，T+1 {t1_str}）</li>"
            )

        return f"""
        <p style="color:#666;font-size:13px;margin:4px 0">
            规则：行业超阈值信号 → 次日开盘买入对应行业ETF；<b>同一ETF持仓期只首仓</b>，
            且买入日需 <b>中期线&gt;多空线 且 收盘≥多空线</b>（仅参与多头趋势）。区间 {start_date}~{end_date}。
        </p>
        <table style="border-collapse:collapse;width:100%;max-width:680px;font-size:13px;margin-bottom:12px">
            <tr style="background:#f5f5f5">
                <th style="padding:6px 8px;border:1px solid #ddd">持有期</th>
                <th style="padding:6px 8px;border:1px solid #ddd">笔数</th>
                <th style="padding:6px 8px;border:1px solid #ddd">胜率</th>
                <th style="padding:6px 8px;border:1px solid #ddd">平均收益</th>
                <th style="padding:6px 8px;border:1px solid #ddd">最大</th>
                <th style="padding:6px 8px;border:1px solid #ddd">最小</th>
            </tr>
            {rows}
        </table>
        <p style="color:#666;font-size:13px;margin:6px 0 2px"><b>最近信号：</b></p>
        <ul style="color:#444;font-size:13px;margin:2px 0">{latest_items}</ul>
        """
    except Exception as e:
        logging.warning("生成行业ETF回测板块失败: %s", e)
        return ""


def generate_email_report(status="success", repo="", ref="", run_url="", as_of=None, *, daily_valuation=None):
    """Render a read-only digest; as_of controls notification windows, not strategy runs."""
    from email_digest import (report_time, date_key, enrich_archived_summary, enrich_valuation_summary, load_market_context,
                              collect_events, collect_portfolio_actions, collect_weekly_sell_actions,
                              render_actions, render_market, render_holdings,
                              render_valuation, fmt)
    from html import escape
    from datetime import timedelta
    stamp = report_time(as_of)
    reports = load_reports_json() or {}
    state = load_strategy_state() or {}
    summary = enrich_archived_summary(load_dca_summary() or {})
    valuation = enrich_valuation_summary(load_4pct_summary() or {})
    latest_date = date_key(reports.get('latestDate'))
    context = load_market_context('.', latest_date)
    events = collect_events(summary, state, valuation, latest_date, stamp, include_week_history=True)
    signal_date = min(latest_date, stamp.strftime('%Y%m%d'))
    current_events = (collect_portfolio_actions(summary,latest_date,stamp)
                      + collect_weekly_sell_actions(summary,latest_date,stamp)
                      + [e for e in events if e['date'] == signal_date
                         and (daily_valuation is None or e['strategy'] != '估值定投')])
    if daily_valuation is not None:
        current_events.extend(daily_valuation.values())
    status_text = {'success':'运行成功','failure':'运行失败','cancelled':'运行取消'}.get(status,status)
    status_background, status_color = {
        'success': ('#e2ebfb', '#456faf'),
        'failure': ('#fce7e4', '#a04e50'),
    }.get(status, ('#eef1f6', '#6d788d'))
    total = reports.get('totalStocks')
    count_text = str(total) if total is not None else '—'
    def section(title, content, *, highlighted=False, anchor=''):
        background = '#ffffff' if highlighted else '#ffffff'
        border = '#dce5f2' if highlighted else '#e7ebf2'
        section_id=f' id="{escape(anchor,quote=True)}"' if anchor else ''
        return (f'<section{section_id} style="margin-top:18px;padding:18px 14px;background:{background};'
                f'border:1px solid {border};border-radius:10px">'
                f'<h2 style="font-size:18px;line-height:1.5;color:#304665;margin:0 0 12px;'
                f'border-left:3px solid #b1c4e5;padding-left:10px">{title}</h2>{content}</section>')
    holdings = render_holdings(summary, latest_date)
    position = fmt(state.get('position'), 2) if state else '暂无数据'
    sentiment = (f'<p style="font-size:14px;margin:14px 0 0;padding:12px;background:#f5f7fb;'
                 f'border-left:3px solid #c3d0e5;border-radius:8px">中证2000ETF（563300.SH） · '
                 f'数据截至 {escape(str(state.get("last_trade_date") or "—"))} · '
                 f'仓位 {position} 个记账单位 · 红柱 {fmt(state.get("red_bar_count"),0)} · '
                 f'绿柱 {fmt(state.get("green_bar_count"),0)}</p>')
    action_title = '本次操作' + (f'（{len(current_events)}项）' if current_events else '')
    signal_label = f'{signal_date[:4]}-{signal_date[4:6]}-{signal_date[6:8]}' if signal_date else '暂无数据'
    current_note = f'最新已收盘数据日 {signal_label} 的操作信号。'
    if daily_valuation:
        current_note = f'主策略报告数据日 {signal_label}。'
    if stamp.weekday() == 6:
        week_start = (stamp - timedelta(days=stamp.weekday())).strftime('%Y%m%d')
        if signal_date >= week_start:
            friday = (stamp - timedelta(days=2)).strftime('%Y%m%d')
            origin = '周五已确认信号' if signal_date == friday else '最近数据日信号'
            current_note = f'{origin}（{signal_label}），供下周操作准备。'
        else:
            current_note = f'最新数据日 {signal_label}；尚无本周新数据。'
    current_note += ' 周线卖出：本周最后交易日收盘确认，跨档合并，下一交易日开盘执行；成交按执行日提醒。周线买入周五提醒、周日复核。'
    if daily_valuation:
        current_note += ' 估值定投按 ETF 收盘数据每日检查，提醒卡片标注原记录日。'
    body = section(action_title, render_actions(current_events, current_note), highlighted=True)
    body += section('周线定投', holdings)
    body += section('市场情绪与持仓', render_market(context)+sentiment)
    body += section('估值定投 · 独立检查', render_valuation(valuation, latest_date), anchor='valuation')
    body += section('选股与行业提示',f'<p style="font-size:14px">主策略选股：{escape(count_text)}只</p>'+
                    generate_multi_indicator_hint_section(load_multi_indicator_hints(), load_backtest_etf_map()))
    if stamp.weekday() in (4, 6):
        start = stamp - timedelta(days=stamp.weekday())
        end = start + timedelta(days=6)
        label = '本周信号复核' if stamp.weekday() == 6 else '本周记录核对'
        week_note = (f'{start:%Y-%m-%d} 至 {end:%Y-%m-%d} · {label}。'
                     '汇总周线定投、情绪反弹和估值定投，含本次已列记录。')
        week_title = '本周操作汇总／复核' + (f'（{len(events)}项记录）' if events else '')
        body += section(week_title, render_actions(events, week_note, '本周暂无操作记录'))
    else:
        body += section('本周操作汇总／复核', '<p style="font-size:14px;color:#718096">周五、周日提供本周操作汇总。</p>')
    run_link = (f' · <a href="{escape(run_url,quote=True)}" style="color:#5478b4;'
                f'text-decoration:underline">查看执行详情</a>') if run_url else ''
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;background:#f7f9fc;color:#3d4c62;font-family:Arial,'Microsoft YaHei',sans-serif;font-size:14px;line-height:1.65">
<div style="max-width:720px;margin:0 auto;padding:20px 12px">
<div style="padding:26px 20px;background:#edf3fc;border:1px solid #dce5f4;border-radius:14px">
<h1 style="font-size:26px;line-height:1.4;color:#304665;margin:0 0 12px">股票策略日报</h1>
<p style="font-size:12px;line-height:2.2;color:#6f809a;margin:0">生成于 {stamp.strftime('%Y-%m-%d %H:%M')} 北京时间 · <span style="display:inline-block;padding:1px 8px;border-radius:4px;font-weight:600;background:{status_background};color:{status_color}">{escape(status_text)}</span><br>最新报告数据：{escape(latest_date or '暂无')}</p>
</div>
{body}
<p style="text-align:center;margin:26px 0"><a href="https://zxlin96.github.io/wbzq/" style="display:inline-block;max-width:100%;box-sizing:border-box;background:#5478b4;color:#ffffff;padding:14px 20px;font-size:14px;font-weight:600;text-decoration:none;border-radius:10px">查看全部持仓与完整报告 →</a></p>
<div style="padding:14px;background:#f1f4f9;border:1px solid #e2e8f1;border-radius:10px;font-size:12px;line-height:1.8;color:#718096;overflow-wrap:anywhere">
<p style="margin:0 0 10px">记录日期为策略记录日期，不代表券商成交确认。同一信号仅执行一次，已执行请勿重复操作。周日是本周信号复核；历史交易和图表见完整报告。</p>
<p style="margin:0">{escape(repo)} · {escape(ref)}{run_link}</p>
</div>
</div></body></html>'''


def _write_reminder_ids(path, reminder_ids):
    path.write_text(json.dumps(sorted(reminder_ids), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    from email_digest import collect_valuation_reminders, enrich_valuation_summary, report_time

    parser = argparse.ArgumentParser(description="生成邮件通知报告")
    parser.add_argument("--status", type=str, default="success",
                        help="执行状态: success/failure/cancelled")
    parser.add_argument("--repo", type=str, default="",
                        help="仓库名")
    parser.add_argument("--ref", type=str, default="",
                        help="分支")
    parser.add_argument("--run-url", type=str, default="",
                        help="Action Run URL")
    parser.add_argument("--as-of", help="邮件生成时点（ISO时间；无时区按北京时间），用于复现提醒窗口")
    reminder_mode = parser.add_mutually_exclusive_group()
    reminder_mode.add_argument('--init-valuation-reminders', action='store_true', help='以当前策略记录为提醒起点')
    reminder_mode.add_argument('--valuation-reminder-batch', type=Path, help='导出本封邮件包含的估值提醒编号')
    reminder_mode.add_argument('--record-valuation-reminders', type=Path, help='登记已发送的估值提醒编号')
    args = parser.parse_args()

    stamp = report_time(args.as_of)
    reminder_state = VALUATION_REMINDER_STATE
    state_exists = reminder_state.is_file()
    sent = set()
    if state_exists and (args.record_valuation_reminders or args.valuation_reminder_batch):
        sent = set(json.loads(reminder_state.read_text(encoding='utf-8')))

    if args.init_valuation_reminders:
        if not state_exists:
            valuation = enrich_valuation_summary(load_4pct_summary() or {})
            _write_reminder_ids(reminder_state, collect_valuation_reminders(valuation, sent, stamp))
        return

    if args.record_valuation_reminders:
        batch = set(json.loads(args.record_valuation_reminders.read_text(encoding='utf-8')))
        if batch - sent:
            _write_reminder_ids(reminder_state, sent | batch)
        return

    daily_valuation = None
    if args.valuation_reminder_batch:
        valuation = enrich_valuation_summary(load_4pct_summary() or {})
        daily_valuation = collect_valuation_reminders(valuation, sent, stamp) if state_exists else {}

    html = generate_email_report(
        status=args.status,
        repo=args.repo,
        ref=args.ref,
        run_url=args.run_url,
        as_of=stamp,
        daily_valuation=daily_valuation,
    )

    output_path = "email_report.html"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

    if args.valuation_reminder_batch:
        _write_reminder_ids(args.valuation_reminder_batch, daily_valuation)

    print(f"邮件报告已生成: {output_path}")


if __name__ == "__main__":
    main()
