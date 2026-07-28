#!/usr/bin/env python3
"""
统计所有 UP 主的全部视频，找出 DeepSeek V4 灰测相关但未被收录的视频
使用 WBI 签名调用 B 站 API
"""

import requests, hashlib, time, json, os, sys, re, urllib.parse
from functools import reduce
from datetime import datetime, timezone, timedelta

BJT = timezone(timedelta(hours=8))
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data')
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), 'scripts'))

MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52
]

SESSION = requests.Session()
SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Referer': 'https://www.bilibili.com/',
})

# 代理支持: 当 B 站对某 IP 风控 (HTTP 412) 时，自动轮换到下一个代理出口 IP 重试，
# 直到跑通或代理池耗尽，无需每次手动换 IP。
# 用法:
#   单个代理:  export BILI_PROXY="http://user:pass@host:port"   或  --proxy http://...
#   代理池:    export BILI_PROXY_POOL="http://a:1,http://b:2,http://c:3"  或  --proxy-pool "a,b,c"
#             (遇到 412 会依次轮换，跑完一轮仍未成功才放弃该 UP 主)
PROXY_POOL = []
_single = os.environ.get('BILI_PROXY')
if _single:
    PROXY_POOL = [_single]
_pool_env = os.environ.get('BILI_PROXY_POOL')
if _pool_env:
    PROXY_POOL.extend([p.strip() for p in _pool_env.split(',') if p.strip()])
_PROXY_IDX = 0

def set_proxy(idx=None):
    """设置/轮换 SESSION 的出口代理。idx 省略时切到下一个。返回当前代理或 None(直连)。"""
    global _PROXY_IDX
    if not PROXY_POOL:
        SESSION.proxies.pop('http', None)
        SESSION.proxies.pop('https', None)
        return None
    if idx is None:
        _PROXY_IDX = (_PROXY_IDX + 1) % len(PROXY_POOL)
    else:
        _PROXY_IDX = idx % len(PROXY_POOL)
    p = PROXY_POOL[_PROXY_IDX]
    SESSION.proxies.update({'http': p, 'https': p})
    return p

if PROXY_POOL:
    set_proxy(0)
    print(f"[proxy] 代理池大小: {len(PROXY_POOL)}，当前: {PROXY_POOL[_PROXY_IDX]}")
else:
    print("[proxy] 未设置代理 (BILI_PROXY / BILI_PROXY_POOL 为空)，直连请求。")

# 登录态支持：B 站的空间视频列表接口 (x/space/wbi/arc/search) 对未登录请求会返回
# HTTP 412 / code=-352（风控），此时刷新 WBI key 重试无效。提供 SESSDATA cookie 可解除。
# 用法：export BILI_SESSDATA="你的SESSDATA值"  再运行本脚本。
SESSDATA = os.environ.get('BILI_SESSDATA')
if SESSDATA:
    SESSION.cookies.set('SESSDATA', SESSDATA, domain='.bilibili.com', path='/')
    print(f"[cookie] 已注入 SESSDATA (长度 {len(SESSDATA)})")
else:
    print("[cookie] 未检测到 BILI_SESSDATA 环境变量，将以游客身份请求（空间接口可能被风控拦截）")

# Cache WBI keys
_WBI_KEYS = None

def get_wbi_keys():
    global _WBI_KEYS
    if _WBI_KEYS:
        return _WBI_KEYS
    r = SESSION.get('https://api.bilibili.com/x/web-interface/nav', timeout=10)
    wbi = r.json()['data']['wbi_img']
    img_key = wbi['img_url'].split('/')[-1].split('.')[0]
    sub_key = wbi['sub_url'].split('/')[-1].split('.')[0]
    _WBI_KEYS = (img_key, sub_key)
    return _WBI_KEYS

def get_mixin_key(orig):
    return reduce(lambda s, i: s + orig[i], MIXIN_KEY_ENC_TAB, '')[:32]

def enc_wbi(params):
    img_key, sub_key = get_wbi_keys()
    mixin_key = get_mixin_key(img_key + sub_key)
    curr_time = round(time.time())
    params['wts'] = curr_time
    params = dict(sorted(params.items()))
    params = {k: ''.join(filter(lambda chr: chr not in "!'()*", str(v))) for k, v in params.items()}
    query = urllib.parse.urlencode(params)
    params['w_rid'] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return params

def get_up_videos(mid, max_retries=3):
    """获取某 UP 主的所有视频列表，返回 (视频列表, 总计数量)。
    遇到 HTTP 412 / code -352 (IP 风控) 时，若配置了代理池则自动轮换出口 IP 重试，
    跑通即继续；代理池耗尽仍失败才判定为风控放弃该 UP 主。"""
    all_videos = []
    total = 0
    risk_controlled = False  # 是否已判定为风控/未登录（不可靠重试）

    for pn in range(1, 5):
        for attempt in range(max_retries):
            try:
                time.sleep(3)
                params = enc_wbi({'mid': str(mid), 'ps': '30', 'pn': str(pn)})
                r = SESSION.get('https://api.bilibili.com/x/space/wbi/arc/search',
                                params=params, timeout=10)
                # 风控接口会直接返回 HTML (HTTP 412)，连 JSON 都不是
                if r.status_code == 412:
                    if PROXY_POOL and len(PROXY_POOL) > 1:
                        np = set_proxy()  # 轮换到下一个代理出口
                        print(f"    ⚠ HTTP 412 风控，轮换代理 -> {np}，重试...")
                        time.sleep(5)
                        continue
                    risk_controlled = True
                    break
                data = r.json()
                if data.get('code') == 0:
                    vlist = data['data']['list']['vlist']
                    total = data['data']['page'].get('count', 0)
                    all_videos.extend(vlist)
                    if len(vlist) < 30:
                        return all_videos, total
                    break
                elif data.get('code') == -352:
                    # -352 可能是 WBI 签名过期，也可能是风控。
                    if attempt == 0:
                        global _WBI_KEYS
                        _WBI_KEYS = None
                        time.sleep(5)
                        continue
                    if PROXY_POOL and len(PROXY_POOL) > 1:
                        np = set_proxy()
                        print(f"    ⚠ code -352 风控，轮换代理 -> {np}，重试...")
                        time.sleep(5)
                        continue
                    risk_controlled = True
                    break
                else:
                    print(f"    API error: {data.get('message','')}")
                    time.sleep(5)
                    continue
            except Exception as e:
                print(f"    Exception: {e}")
                time.sleep(5)
                continue
        if risk_controlled:
            break
        if attempt >= max_retries - 1:
            print(f"    Failed after {max_retries} retries for page {pn}")
            break

    if risk_controlled:
        print(f"  ⚠ 空间接口被风控 (HTTP 412 / code -352)，疑似未登录。")
        print(f"    解决：export BILI_SESSDATA=\"你的SESSDATA\" 后重试（从浏览器 Cookie 获取）。")

    return all_videos, total

def is_dsv4_video(title):
    """判断视频是否与 DSv4 灰测相关。
    与 bilibili_extractor.py 的 validate_title 保持一致——接受 'dsv4' 关键字
    (兼容 'DSv4GA' 等变体写法)，避免 audit 漏判此类标题。"""
    tl = title.lower()
    has_ds = 'deepseek' in tl or 'ds' in tl
    has_gray = '灰' in title
    has_official = '正式' in title
    has_dsv4 = 'dsv4' in tl
    return has_ds and (has_gray or has_official or has_dsv4)

def parse_failed_mids_from_log(log_path):
    """从一次审计日志中解析出被风控跳过 (获取失败，跳过) 的 UP 主 mid 列表。
    用于换 IP / 换 cookie 后只重跑失败的部分，避免重复请求已成功的 UP 主。"""
    failed = []
    cur_mid = None
    if not os.path.exists(log_path):
        print(f"[retry] 日志不存在: {log_path}")
        return failed
    with open(log_path, encoding='utf-8') as f:
        for line in f:
            m = re.match(r'^▶\s+.+?\(mid=(\d+)\)', line)
            if m:
                cur_mid = m.group(1)
            if cur_mid and '获取失败，跳过' in line:
                failed.append(cur_mid)
                cur_mid = None
    return failed

def main():
    import argparse
    parser = argparse.ArgumentParser(description='审计遗漏的 DSv4 视频')
    parser.add_argument('--mids', nargs='+',
                        help='只审计指定的 mid 列表 (空格分隔)。换 IP/换 cookie 重跑失败部分时用。')
    parser.add_argument('--retry-log',
                        help='解析该审计日志中“获取失败，跳过”的 UP 主 mid，仅重跑它们。')
    parser.add_argument('--proxy',
                        help='为本次请求设置代理 (覆盖 BILI_PROXY 环境变量)，用于换出口 IP 绕过 HTTP 412 风控。')
    parser.add_argument('--proxy-pool',
                        help='代理池，逗号分隔多个出口 IP，遇到 412 自动轮换。例: "http://a:1,http://b:2"')
    parser.add_argument('--delay', type=float, default=0,
                        help='每个 UP 主之间的额外休眠秒数，降低触发风控的概率。')
    args = parser.parse_args()

    # 代理池: CLI 优先级最高，其次环境变量
    if args.proxy_pool:
        PROXY_POOL.clear()
        PROXY_POOL.extend([p.strip() for p in args.proxy_pool.split(',') if p.strip()])
        set_proxy(0)
        print(f"[proxy] 代理池大小: {len(PROXY_POOL)}，当前: {PROXY_POOL[_PROXY_IDX]}")
    elif args.proxy:
        PROXY_POOL.clear()
        PROXY_POOL.append(args.proxy)
        set_proxy(0)
        print(f"[proxy] 本次使用代理: {args.proxy}")

    # Step 1: 从现有 data 文件获取所有 UP 主信息
    print("="*60)
    print("第1步: 读取现有数据中的 UP 主信息")
    print("="*60)
    
    up_dict = {}  # mid -> {name, bvids_set}
    our_bvids = set()
    
    for fname in os.listdir(DATA_DIR):
        if not fname.endswith('.json'):
            continue
        fpath = os.path.join(DATA_DIR, fname)
        try:
            with open(fpath) as f:
                d = json.load(f)
        except:
            continue
        if 'error' in d:
            continue
        bvid = d.get('bvid', '')
        up_mid = str(d.get('up_mid', ''))
        up_name = d.get('up_name', '')
        if not up_mid:
            continue
        
        our_bvids.add(bvid)
        if up_mid not in up_dict:
            up_dict[up_mid] = {'name': up_name, 'bvids': set()}
        up_dict[up_mid]['bvids'].add(bvid)
    
    print(f"  现有视频: {len(our_bvids)} 个")
    print(f"  UP 主数量: {len(up_dict)} 个")
    print(f"  UP 主列表:")
    for mid, info in sorted(up_dict.items(), key=lambda x: -len(x[1]['bvids'])):
        print(f"    {info['name']} (mid={mid}): {len(info['bvids'])} 个视频")

    # 过滤模式: 仅审计指定/失败重跑的 UP 主
    if args.retry_log:
        failed = parse_failed_mids_from_log(args.retry_log)
        if failed:
            print(f"\n[retry] 从日志解析到 {len(failed)} 个失败 UP 主，仅重跑它们:")
            for m in failed:
                print(f"    mid={m}")
            up_dict = {mid: info for mid, info in up_dict.items() if mid in failed}
        else:
            print(f"\n[retry] 日志中未发现失败的 UP 主，无需重跑。")
            return []
    elif args.mids:
        wanted = set(args.mids)
        print(f"\n[filter] 仅审计指定的 {len(wanted)} 个 mid")
        up_dict = {mid: info for mid, info in up_dict.items() if mid in wanted}
        if not up_dict:
            print(f"  [filter] 警告: 指定 mid 均不在现有 UP 主列表中，退出。")
            return []

    # Step 2: 遍历每个 UP 主，获取完整视频列表
    print(f"\n{'='*60}")
    print("第2步: 遍历所有 UP 主，查找遗漏")
    print("="*60)
    
    total_missing = []
    
    for mid, info in sorted(up_dict.items(), key=lambda x: -len(x[1]['bvids'])):
        name = info['name']
        existing_bvids = info['bvids']

        if args.delay and total_missing is not None:
            # 在第一个之后的每个 UP 主前休眠，降低触发风控概率
            if mid != next(iter(up_dict)):
                time.sleep(args.delay)

        print(f"\n▶ {name} (mid={mid})")
        print(f"  已收录: {len(existing_bvids)} 个视频")
        
        all_videos, total_count = get_up_videos(mid)
        if not all_videos:
            print(f"  获取失败，跳过")
            continue
        
        print(f"  空间总数: {total_count} 个视频")
        
        # 找出 DSv4 相关但未收录的
        missing = []
        for v in all_videos:
            title = v['title'].replace('<em class="keyword">', '').replace('</em>', '')
            bvid = v.get('bvid', '')
            if is_dsv4_video(title) and bvid not in existing_bvids and bvid not in our_bvids:
                dt = datetime.fromtimestamp(v['created'], tz=BJT)
                missing.append({
                    'bvid': bvid,
                    'title': title,
                    'time': dt.strftime('%m-%d %H:%M'),
                    'up_name': name,
                    'up_mid': mid,
                })
                our_bvids.add(bvid)  # dedup
        
        if missing:
            print(f"  ⚠ 遗漏 {len(missing)} 个 DSv4 视频:")
            for m in missing:
                print(f"    {m['time']} | {m['bvid']} | {m['title']}")
            total_missing.extend(missing)
        else:
            ds_count = sum(1 for v in all_videos if is_dsv4_video(v['title'].replace('<em class="keyword">', '').replace('</em>', '')))
            print(f"  ✓ 已全覆盖 (共 {ds_count} 个 DSv4 视频)")
    
    # Step 3: 输出汇总
    print(f"\n{'='*60}")
    print("审计结果汇总")
    print("="*60)
    print(f"\n总共发现 {len(total_missing)} 个遗漏的 DSv4 视频:")
    print()
    
    # Group by UP主
    from collections import defaultdict
    by_up = defaultdict(list)
    for m in total_missing:
        by_up[m['up_name']].append(m)
    
    for up_name, videos in sorted(by_up.items(), key=lambda x: -len(x[1])):
        print(f"  {up_name}: {len(videos)} 个遗漏")
        for v in videos:
            print(f"    {v['time']} | {v['bvid']} | {v['title']}")
    
    # Output BVIDs for extraction
    if total_missing:
        bvids_str = ' '.join([m['bvid'] for m in total_missing])
        print(f"\n{'='*60}")
        print("提取命令 (复制执行):")
        print(f"{'='*60}")
        print(f"cd {os.path.dirname(os.path.dirname(__file__))}")
        print(f"python3 scripts/bilibili_extractor.py {bvids_str} --output ./data")
    
    return total_missing

if __name__ == '__main__':
    missing = main()
