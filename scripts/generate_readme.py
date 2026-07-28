#!/usr/bin/env python3
"""
从 data/ 目录中的所有 JSON 文件重新生成 README.md
"""

import json, os
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from urllib.parse import urlparse

BJT = timezone(timedelta(hours=8))
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data')
README_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'README.md')


def shorten_url_text(url: str) -> str:
    """精简 URL 显示文本，让链接列表更紧凑可读。
    opncd/deepshare 链接只显示 share ID；其他显示域名+短路径。"""
    if '/share/' in url:
        return url.rsplit('/share/', 1)[-1]
    p = urlparse(url)
    path = p.path
    if len(path) > 20:
        path = path[:17] + '...'
    return p.netloc + path


def load_all_videos():
    """加载所有视频数据，按时间排序"""
    videos = []
    for fname in os.listdir(DATA_DIR):
        if not fname.endswith('.json'):
            continue
        try:
            with open(os.path.join(DATA_DIR, fname)) as f:
                d = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        if 'error' in d:
            continue
        videos.append(d)

    # 按发布时间排序（倒序）
    videos.sort(key=lambda v: v.get('pub_time_ts', 0), reverse=True)
    return videos


def _nice_upper_bound(value: int) -> int:
    """取一个略大于 value 的整齐上界（5 的倍数）"""
    return ((value + 4) // 5) * 5 + 5


def format_date_bar_chart(date_count: dict) -> str:
    """日期分布柱状图 (Mermaid xychart-beta)"""
    sorted_dates = sorted(date_count.keys())
    counts = [date_count[d] for d in sorted_dates]
    y_max = _nice_upper_bound(max(counts)) if counts else 10
    labels = ', '.join(f'"{d}"' for d in sorted_dates)
    values = ', '.join(str(c) for c in counts)
    return (
        "```mermaid\n"
        'xychart-beta\n'
        '    title "每日灰测视频数"\n'
        f'    x-axis [{labels}]\n'
        f'    y-axis "视频数" 0 --> {y_max}\n'
        f'    bar [{values}]\n'
        '```'
    )


def format_up_bar_chart(sorted_ups: list, top_n: int = 15) -> str:
    """UP主视频数横向条形图 (Mermaid xychart-beta horizontal)。
    注：horizontal 关键字只翻转渲染方向，语法与竖向一致——
    类别仍在 x-axis，数值仍在 y-axis。"""
    top = sorted_ups[:top_n]
    names = ', '.join(f'"{name}"' for _, name, _ in top)
    counts = ', '.join(str(c) for _, _, c in top)
    y_max = _nice_upper_bound(top[0][2]) if top else 10
    return (
        "```mermaid\n"
        'xychart-beta horizontal\n'
        f'    title "Top {top_n} UP主视频数"\n'
        f'    x-axis [{names}]\n'
        f'    y-axis "视频数" 0 --> {y_max}\n'
        f'    bar [{counts}]\n'
        '```'
    )


def format_growth_line_chart(date_count: dict) -> str:
    """累计视频数增长曲线 (Mermaid xychart-beta line)"""
    sorted_dates = sorted(date_count.keys())
    cumulative = []
    running = 0
    for d in sorted_dates:
        running += date_count[d]
        cumulative.append(running)
    y_max = _nice_upper_bound(running) if running else 10
    labels = ', '.join(f'"{d}"' for d in sorted_dates)
    values = ', '.join(str(c) for c in cumulative)
    return (
        "```mermaid\n"
        'xychart-beta\n'
        '    title "累计视频数增长"\n'
        f'    x-axis [{labels}]\n'
        f'    y-axis "累计" 0 --> {y_max}\n'
        f'    line [{values}]\n'
        '```'
    )


def format_readme(videos):
    lines = []

    up_count = len(set(v.get('up_mid') for v in videos))

    # 统计共享链接和下载链接
    all_share_links = []
    all_dl_links = []
    for v in videos:
        share = v.get('all_share_links', v.get('share_links', []))
        dl = v.get('all_download_links', v.get('download_links', []))
        all_share_links.extend(share)
        all_dl_links.extend(dl)

    # 去重
    all_share_links = list(set(all_share_links))
    all_dl_links = list(set(all_dl_links))

    # 链接覆盖视频数（含至少一条共享/下载链接的视频数）
    videos_with_share = sum(1 for v in videos if v.get('all_share_links', v.get('share_links', [])))
    videos_with_dl = sum(1 for v in videos if v.get('all_download_links', v.get('download_links', [])))

    lines.append("# DeepSeek V4 灰度测试 Bilibili 信息中心")
    lines.append("")
    lines.append("> **DeepSeek V4 正式版/灰度测试** 哔哩哔哩视频信息汇集")
    lines.append("")
    lines.append(f"`📹 灰测视频 {len(videos)}`　`👤 UP主 {up_count}`　`🔗 共享链接 {len(all_share_links)}`　`📦 下载链接 {len(all_dl_links)}`")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 目录 =====
    lines.append("## 📑 目录")
    lines.append("")
    lines.append("- [📅 日期分布](#-日期分布)")
    lines.append("- [📈 增长趋势](#-增长趋势)")
    lines.append("- [🏆 UP主排行榜](#-up主排行榜)")
    lines.append("- [📹 完整视频列表](#-完整视频列表-按时间倒序)")
    lines.append("- [🔧 解析工具](#-解析工具)")
    lines.append("- [🔗 共享对话链接](#-共享对话链接)")
    lines.append("- [📦 下载链接](#-下载链接)")
    lines.append("- [🛠 项目结构](#-项目结构)")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 日期分布 =====
    lines.append("## 📅 日期分布")
    lines.append("")

    date_count = defaultdict(int)
    for v in videos:
        ts = v.get('pub_time_ts', 0)
        dt = datetime.fromtimestamp(ts, tz=BJT)
        date_count[dt.strftime('%m-%d')] += 1

    lines.append(format_date_bar_chart(dict(date_count)))
    lines.append("")
    # 横排紧凑表格：每行 8 个日期，避免 16 行竖排太长
    sorted_dates = sorted(date_count.keys())
    lines.append('<div align="center">')
    lines.append("")
    for i in range(0, len(sorted_dates), 8):
        chunk = sorted_dates[i:i+8]
        lines.append("| " + " | ".join(chunk) + " |")
        lines.append("|" + "|".join([":---:"] * len(chunk)) + "|")
        lines.append("| " + " | ".join(f"**{date_count[d]}**" for d in chunk) + " |")
        if i + 8 < len(sorted_dates):
            lines.append("")
    lines.append("")
    lines.append("</div>")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 增长趋势 =====
    lines.append("## 📈 增长趋势")
    lines.append("")
    lines.append(format_growth_line_chart(dict(date_count)))
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== UP主排行榜 =====
    lines.append("## 🏆 UP主排行榜")
    lines.append("")

    up_stats = defaultdict(lambda: {'count': 0, 'share': 0, 'dl': 0, 'name': '', 'mid': ''})
    for v in videos:
        mid = v.get('up_mid', '')
        name = v.get('up_name', '')
        up_stats[mid]['count'] += 1
        up_stats[mid]['name'] = name
        up_stats[mid]['mid'] = mid
        share = v.get('all_share_links', v.get('share_links', []))
        dl = v.get('all_download_links', v.get('download_links', []))
        up_stats[mid]['share'] += 1 if share else 0
        up_stats[mid]['dl'] += 1 if dl else 0

    sorted_ups = sorted(up_stats.items(), key=lambda x: -x[1]['count'])

    # Top 15 横向条形图
    chart_data = [(info['mid'], info['name'], info['count']) for _, info in sorted_ups[:15]]
    lines.append(format_up_bar_chart(chart_data))
    lines.append("")

    lines.append('<div align="center">')
    lines.append("")
    lines.append("| # | UP主 | 视频数 | 共享链接 | 下载链接 |")
    lines.append("|:---:|:---:|:---:|:---:|:---:|")

    medals = ['🥇', '🥈', '🥉']
    for i, (mid, info) in enumerate(sorted_ups):
        rank = f"{i+1}" if i >= 3 else medals[i]
        share_str = f"{info['share']}🔗" if info['share'] > 0 else "-"
        dl_str = f"{info['dl']}📦" if info['dl'] > 0 else "-"
        lines.append(f"| {rank} | [{info['name']}](https://space.bilibili.com/{mid}) | {info['count']} | {share_str} | {dl_str} |")

    lines.append("")
    lines.append("</div>")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 完整视频列表 =====
    lines.append("## 📹 完整视频列表 (按时间倒序)")
    lines.append("")
    lines.append("> 🔗 = 含共享对话链接  📦 = 含下载链接")
    lines.append("")
    lines.append(f"<details><summary>展开查看全部 {len(videos)} 个视频</summary>")
    lines.append("")
    lines.append('<div align="center">')
    lines.append("")
    lines.append("| # | 日期 | UP主 | 标题 |")
    lines.append("|:---:|:---:|:---:|:---|")

    for i, v in enumerate(videos, 1):
        ts = v.get('pub_time_ts', 0)
        dt = datetime.fromtimestamp(ts, tz=BJT)
        date_str = dt.strftime('%m-%d %H:%M')

        up_name = v.get('up_name', '?')
        up_mid = v.get('up_mid', '?')
        title = v.get('title', '?')
        bvid = v.get('bvid', '?')

        share = v.get('all_share_links', v.get('share_links', []))
        dl = v.get('all_download_links', v.get('download_links', []))

        prefix = ""
        if share and dl:
            prefix = "🔗📦 "
        elif share:
            prefix = "🔗 "
        elif dl:
            prefix = "📦 "

        lines.append(f"| {i} | {date_str} | [{up_name}](https://space.bilibili.com/{up_mid}) | [{prefix}{title}](https://www.bilibili.com/video/{bvid}) |")

    lines.append("")
    lines.append("</div>")
    lines.append("")
    lines.append("</details>")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 解析工具 =====
    lines.append("## 🔧 解析工具")
    lines.append("")
    lines.append("> 由 UP 主 [离散性好色](https://space.bilibili.com/192177) 提供")
    lines.append("")
    lines.append("[**https://op.ovo.re/**](https://op.ovo.re/)")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 共享对话链接（按 UP 主分组）=====
    lines.append(f"## 🔗 共享对话链接")
    lines.append("")
    lines.append(f"共 **{len(all_share_links)}** 个（覆盖 {len(videos)} 个视频中的 {videos_with_share} 个）：")
    lines.append("")

    # 按 UP 主分组：每个 URL 全局去重，只列一次，关联到首次出现的视频
    # (videos 已按时间倒序，故"首次出现"=时间最新的那个视频)
    seen_share = set()
    up_share_groups = defaultdict(list)  # (up_mid, up_name) -> [(url, title, pub_ts)]
    for v in videos:
        share = v.get('all_share_links', v.get('share_links', []))
        if not share:
            continue
        up_mid = v.get('up_mid', '?')
        up_name = v.get('up_name', '?')
        title = v.get('title', '?')
        pub_ts = v.get('pub_time_ts', 0)
        for url in share:
            if url in seen_share:
                continue
            seen_share.add(url)
            up_share_groups[(up_mid, up_name)].append((url, title, pub_ts))

    # 组间按链接数倒序，每组用 <details> 折叠
    sorted_groups = sorted(up_share_groups.items(), key=lambda x: -len(x[1]))
    for (up_mid, up_name), items in sorted_groups:
        lines.append(f"<details><summary><b>{up_name}</b> ({len(items)} 条)</summary>")
        lines.append("")
        # 组内按视频时间倒序
        for url, title, _ in sorted(items, key=lambda x: -x[2]):
            lines.append(f"- [`{shorten_url_text(url)}`]({url}) — 「{title}」")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    lines.append("---")
    lines.append("")

    # ===== 下载链接（按 UP 主分组）=====
    lines.append(f"## 📦 下载链接")
    lines.append("")
    lines.append(f"共 **{len(all_dl_links)}** 个（覆盖 {len(videos)} 个视频中的 {videos_with_dl} 个）：")
    lines.append("")

    seen_dl = set()
    up_dl_groups = defaultdict(list)
    for v in videos:
        dl = v.get('all_download_links', v.get('download_links', []))
        if not dl:
            continue
        up_mid = v.get('up_mid', '?')
        up_name = v.get('up_name', '?')
        title = v.get('title', '?')
        pub_ts = v.get('pub_time_ts', 0)
        for url in dl:
            if url in seen_dl:
                continue
            seen_dl.add(url)
            up_dl_groups[(up_mid, up_name)].append((url, title, pub_ts))

    sorted_dl_groups = sorted(up_dl_groups.items(), key=lambda x: -len(x[1]))
    for (up_mid, up_name), items in sorted_dl_groups:
        lines.append(f"<details><summary><b>{up_name}</b> ({len(items)} 条)</summary>")
        lines.append("")
        for url, title, _ in sorted(items, key=lambda x: -x[2]):
            lines.append(f"- [`{shorten_url_text(url)}`]({url}) — 「{title}」")
        lines.append("")
        lines.append("</details>")
        lines.append("")

    lines.append("---")
    lines.append("")

    # ===== 项目结构 =====
    lines.append("## 🛠 项目结构")
    lines.append("")
    lines.append("```")
    lines.append("dsv4ga-news-gather/")
    lines.append("├── README.md")
    lines.append("├── requirements.txt")
    lines.append("├── scripts/")
    lines.append("│   ├── bilibili_extractor.py   # B站视频信息提取器")
    lines.append("│   ├── generate_readme.py      # 从 data/ 生成 README")
    lines.append("│   └── audit_missing.py        # 审计遗漏的灰测视频")
    lines.append("├── data/")
    lines.append("│   ├── BV*.json                # 视频结构化数据")
    lines.append("│   └── BV*.md                  # 视频 Markdown 摘要")
    lines.append("└── analysis/                   # 量化分析报告（基于 07-08~07-19 数据）")
    lines.append("```")

    return '\n'.join(lines)


def main():
    videos = load_all_videos()
    print(f"已加载 {len(videos)} 个视频")

    content = format_readme(videos)

    with open(README_PATH, 'w', encoding='utf-8') as f:
        f.write(content)

    print(f"已生成 README.md ({len(content)} 字符)")

    # Print summary
    up_names = set(v.get('up_name') for v in videos)
    print(f"\n统计:")
    print(f"  视频总数: {len(videos)}")
    print(f"  UP主数: {len(up_names)}")

    all_share = set()
    all_dl = set()
    for v in videos:
        all_share.update(v.get('all_share_links', v.get('share_links', [])))
        all_dl.update(v.get('all_download_links', v.get('download_links', [])))
    print(f"  共享链接: {len(all_share)}")
    print(f"  下载链接: {len(all_dl)}")


if __name__ == '__main__':
    main()
