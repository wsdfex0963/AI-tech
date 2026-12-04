#!/usr/bin/env python3
# 儀表板資料產生器：data/portfolio.json＋data/closes.csv＋data/notes.json → dashboard/data/*.json（6 個資料檔）。
# 頁面 dashboard/index.html 固定不動，每期只重跑這支、把 6 個檔上傳到儀表板換掉舊的。
# 成本與均價只留在 portfolio.json，不進任何輸出（輸出只有總報酬率與總損益）。
# 用法：python3 scripts/build_data.py [--asof YYYY-MM-DD] [--out 目錄]
import argparse, csv, json, math, os, datetime as dt
from statistics import NormalDist
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
Phi = NormalDist().cdf

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--asof'); ap.add_argument('--out', default=f'{ROOT}/dashboard/data'); a = ap.parse_args()
    P = json.load(open(f'{ROOT}/data/portfolio.json', encoding='utf-8'))
    NT = json.load(open(f'{ROOT}/data/notes.json', encoding='utf-8'))
    px = {}
    for r in csv.DictReader(open(f'{ROOT}/data/closes.csv', encoding='utf-8')):
        px.setdefault(r['date'], {})[r['symbol']] = float(r['close'])
    pos = P['positions']; syms = [p['symbol'] for p in pos]
    days = sorted(d for d in px if all(s in px[d] for s in syms))
    D = a.asof or days[-1]; prev = days[days.index(D) - 1]; base = dt.date.fromisoformat(D)
    c, c0 = px[D], px[prev]
    mv = {p['symbol']: p['shares'] * c[p['symbol']] for p in pos}
    MV = sum(mv.values()); COST = sum(p['cost'] for p in pos)
    M = P['model']; mu = math.log(1 + M['neutral_annual'])      # 中性：每年約 10%
    SIG = sum(mv[p['symbol']] * p['vol'] for p in pos) / MV      # 組合波動（市值加權，假設一起漲跌）
    yrs = lambda d: (dt.date.fromisoformat(d) - base).days / 365
    md = lambda d: f"{int(d[5:7])}/{int(d[8:])}"
    ymd = lambda d: f"{d[:4]}/{int(d[5:7])}/{int(d[8:])}"
    ret = lambda v: round((v / COST - 1) * 100, 1)

    # 三情境（§1-10）：每檔 P·exp(μt ± σ√t)，全部抱著
    def total(d, z):
        t = yrs(d); return sum(p['shares'] * c[p['symbol']] * math.exp(mu * t + z * p['vol'] * math.sqrt(t)) for p in pos)
    scen = [dict(date=D, label=f'現在（{md(D)}）', is_base=1, optimistic=round(MV), neutral=round(MV), pessimistic=round(MV),
                 opt_ret=ret(MV), neu_ret=ret(MV), pes_ret=ret(MV))]
    for d in M['dates']:
        o, n, w = total(d, 1), total(d, 0), total(d, -1)
        scen.append(dict(date=d, label=ymd(d), is_base=0, optimistic=round(o), neutral=round(n), pessimistic=round(w),
                         opt_ret=ret(o), neu_ret=ret(n), pes_ret=ret(w)))

    # 目標進度（§1-11）：行情與新投入分開記
    G = P['goal']; T = G['target']; trades = P['trades_since_goal_start']
    new_money = sum(t['amount'] for t in trades if t['date'] <= D)
    r = (1 + M['neutral_annual']) ** (1 / 12) - 1
    plan = []
    for d in M['goal_dates']:
        t = yrs(d); gr = math.exp(mu * t); n = max(1, round(t * 12)); fv = sum((1 + r) ** (n - k) for k in range(1, n + 1))
        prob = 1 - Phi((math.log(T / MV) - mu * t) / (SIG * math.sqrt(t)))
        plan.append(dict(target_date=d, label=ymd(d), lump_sum=round(T / gr - MV), monthly=round((T - MV * gr) / fv), months=n,
                         prob_pct=round(prob * 100), is_default=int(d == G['default_date'])))
    pf = lambda t, z: math.exp(mu * t + z * SIG * math.sqrt(t))
    def months_to(cash, z):                                       # 複利模式：每月投入一起滾，幾個月到目標
        for m in range(1, 121):
            if MV * pf(m / 12, z) + sum(cash * pf(m / 12, z) / pf(k / 12, z) for k in range(1, m + 1)) >= T: return m
        return None
    comp = [dict(monthly=cash, optimistic_months=months_to(cash, 1), neutral_months=months_to(cash, 0), pessimistic_months=months_to(cash, -1))
            for cash in M['monthlies']]

    # 短期倉：收盤或盤中最高碰到目標價就算到價
    S = P['short_term']; sc = c[S['symbol']]; alert = NT.get('intraday', {}).get(S['symbol']) or {}
    order = S.get('order') or {}
    status = 'done' if S.get('status') == 'sold' else 'ordered' if order.get('status') == 'open' else 'hit' if sc >= S['target'] else 'touched' if alert.get('high', 0) >= S['target'] else 'watch'
    prog = 100 if status != 'watch' else max(0, min(100, (sc - S['cost']) / (S['target'] - S['cost']) * 100))

    marks = P.get('week_marks') or [P['last_week']]                    # 上一期週報的日期與市值；取 D 之前最近的一筆
    LW = max((m for m in marks if m['date'] < D), key=lambda m: m['date']); wk = MV - LW['market_value'] - sum(t['amount'] for t in trades if LW['date'] < t['date'] <= D)
    grp = lambda g: sum(mv[p['symbol']] for p in pos if p['group'] == g) / MV * 100
    day = sum(p['shares'] * (c[p['symbol']] - c0[p['symbol']]) for p in pos)
    default_row = next(x for x in plan if x['is_default'])
    summary = [dict(
        as_of=D, as_of_label=md(D), n_holdings=len(pos), n_shares=sum(p['shares'] for p in pos),
        market_value=round(MV), day_change_pct=round(day / (MV - day) * 100, 1),
        pnl=round(MV - COST), return_pct=round((MV / COST - 1) * 100, 1),
        week_change_pct=round(wk / LW['market_value'] * 100, 1), week_base_label=md(LW['date']),
        semi_pct=round(grp('semi'), 1), musk_pct=round(grp('musk'), 1), tsm_shock_pct=round(mv['TSM'] * 0.3 / MV * 100, 1),
        goal_target=T, goal_pct=round(MV / T * 100, 1), goal_gap=round(T - MV),
        goal_start_label=md(G['start_date']), goal_start_mv=round(G['start_mv']),
        goal_market=round(MV - G['start_mv'] - new_money), goal_new_money=round(new_money),
        goal_default_label=default_row['label'], goal_default_monthly=default_row['monthly'],
        mu_status=status, mu_target=S['target'], mu_close=round(sc, 2), mu_gap_pct=round((S['target'] / sc - 1) * 100, 1),
        mu_progress_pct=round(prog), mu_order_price=order.get('price'), mu_order_gap_pct=round((order['price'] / sc - 1) * 100, 1) if order.get('price') else None, mu_last=alert.get('last'), mu_high=alert.get('high'), mu_time=alert.get('time', ''))]

    LABEL = {'green': '綠燈', 'amber': '黃燈', 'red': '紅燈'}; wk0 = px[LW['date']]
    holdings = []
    for p in sorted(pos, key=lambda p: -mv[p['symbol']]):
        s = p['symbol']; h = NT['holdings'].get(s, {}); light = h.get('light', 'green'); note = h.get('note', ''); cap = p.get('cap_pct'); cap_sh = p.get('cap_shares')
        if cap:                                                            # 佔比上限只擋加碼：算出離上限還能加幾股（加碼的錢也算進市值）
            room = max(0, int((cap / (100 - cap) * (MV - mv[s]) - mv[s]) // c[s]))
            note = (note + '。' if note else '') + f'上限 {cap}%：目前 {mv[s] / MV * 100:.1f}%，還能加約 {room} 股'
        if cap_sh:                                                         # 股數上限：還能加幾股、加滿約佔多少（加碼的錢也算進市值）
            room = max(0, cap_sh - p['shares']); full = cap_sh * c[s] / (MV + room * c[s]) * 100
            note = (note + '。' if note else '') + f'上限 {cap_sh} 股：目前 {p["shares"]} 股，還能加 {room} 股（加滿約佔 {full:.1f}%）'
        holdings.append(dict(symbol=s, shares=p['shares'], weight_pct=round(mv[s] / MV * 100, 1), close=round(c[s], 2),
                             day_pct=round((c[s] / c0[s] - 1) * 100, 1), week_pct=round((c[s] / wk0[s] - 1) * 100, 1),
                             light=light, light_label=LABEL[light], note=note))
    KIND = {'todos': 'todo', 'calendar': 'calendar', 'news': 'news'}
    notes = [dict(kind=KIND[k], key=x['key'], date_label=x.get('date_label', ''), title=x['title'], detail=x.get('detail', ''),
                  tone=x.get('tone', ''), url=x.get('url', '')) for k in ('todos', 'calendar', 'news') for x in NT.get(k, [])]

    # 台美合併：台股與匯率取 D 當天或之前最近一筆；全部換成台幣
    TWS = [t['symbol'] for t in P.get('tw_positions', [])]                    # 台股用自己市場最新一天的收盤（常比美股多一天）
    TD = max([d for d in px if all(s in px[d] for s in TWS)] or [D]) if TWS else D
    def last(sym, on=None):
        lim = on or (TD if sym in TWS else D)
        ds = [d for d in sorted(px) if d <= lim and sym in px[d]]; return px[ds[-1]][sym]
    wkp = lambda sym: round((last(sym) / last(sym, LW['date']) - 1) * 100, 1)
    fx = last('TWD=X'); TW = P.get('tw_positions', []); twv = {t['symbol']: t['shares'] * last(t['symbol']) for t in TW}
    us_twd = MV * fx; tw_twd = sum(twv.values()); ALL = us_twd + tw_twd; GT = P.get('twd_goal', 1000000)
    combined = [dict(symbol=p['symbol'], name=p['symbol'], market='美', shares=p['shares'], value_twd=round(mv[p['symbol']] * fx),
                     weight_pct=round(mv[p['symbol']] * fx / ALL * 100, 1), week_pct=wkp(p['symbol']), light=NT['holdings'].get(p['symbol'], {}).get('light', 'green')) for p in pos]
    combined += [dict(symbol=t['symbol'], name=t['name'], market='台', shares=t['shares'], value_twd=round(twv[t['symbol']]),
                      weight_pct=round(twv[t['symbol']] / ALL * 100, 1), week_pct=wkp(t['symbol']), light='green') for t in TW]
    combined.sort(key=lambda r: -r['value_twd'])
    tw_cost = sum(t.get('cost', 0) for t in TW)
    summary[0].update(tw_as_of_label=md(TD), tw_n=len(TW), tw_pnl=round(tw_twd - tw_cost) if tw_cost else None, tw_return_pct=round((tw_twd / tw_cost - 1) * 100, 1) if tw_cost else None,
                      headline=NT.get('headline', ''))
    summary[0].update(fx=round(fx, 2), total_twd=round(ALL), us_twd=round(us_twd), tw_twd=round(tw_twd), us_share_pct=round(us_twd / ALL * 100, 1),
                      tw_share_pct=round(tw_twd / ALL * 100, 1), us_goal_twd=GT, us_goal_pct=round(us_twd / GT * 100, 1), us_goal_gap_twd=round(GT - us_twd))
    r24 = (1 + M['neutral_annual']) ** (1 / 12) - 1; need = GT - us_twd * (1 + M['neutral_annual']) ** 2   # 兩年到目標：中性每年 10%，每月月底投入
    summary[0].update(goal2y_monthly_twd=max(0, round(need / (((1 + r24) ** 24 - 1) / r24))), goal2y_flat_monthly_twd=max(0, round((GT - us_twd) / 24)),
                      scen_label=scen[-1]['label'], scen_opt_twd=round(scen[-1]['optimistic'] * fx), scen_neu_twd=round(scen[-1]['neutral'] * fx), scen_pes_twd=round(scen[-1]['pessimistic'] * fx),
                      tw_week_pct=round(sum(twv[t['symbol']] * (1 - 1 / (1 + wkp(t['symbol']) / 100)) for t in TW) / (tw_twd - sum(twv[t['symbol']] * (1 - 1 / (1 + wkp(t['symbol']) / 100)) for t in TW)) * 100, 1))
    PM = P.get('plan_monthly_twd', 0)                                          # 使用者定的每月投入（台幣，月底投）
    def reach(rate):
        v, y, m = us_twd, base.year, base.month
        for _ in range(120):
            v = v * (1 + rate) ** (1 / 12) + PM; 
            if v >= GT: return f'{y}/{m}'
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return '十年以上'
    def at630(rate):
        v, y, m = us_twd, base.year, base.month
        while (y, m) <= (2027, 6): v = v * (1 + rate) ** (1 / 12) + PM; y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return v
    summary[0].update(plan_monthly_twd=PM, plan_reach_neu=reach(M['neutral_annual']), plan_reach_flat=reach(0), plan_630_twd=round(at630(M['neutral_annual'])), plan_630_gap_twd=max(0, round(GT - at630(M['neutral_annual']))))
    # 走勢：美股部位（台幣）＋每月月底投 PM，投入的錢跟著同一條情境路徑走；到 path_end
    import calendar
    ends = []; y, m = base.year, base.month
    while (y, m) <= tuple(P.get('path_end', [2027, 12])):
        ends.append(f'{y}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}'); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    KEY = set(P.get('path_keys', ['2027-06-30', '2027-12-31']))
    def pv(d, z): return total(d, z) * fx + sum(PM * total(d, z) / total(s, z) for s in ends if s <= d)
    path = [dict(date=D, label=f'現在（{md(D)}）', is_key=0, optimistic=round(us_twd), neutral=round(us_twd), pessimistic=round(us_twd), invested=0)]
    path += [dict(date=d, label=ymd(d), is_key=1 if d in KEY else 0, optimistic=round(pv(d, 1)), neutral=round(pv(d, 0)), pessimistic=round(pv(d, -1)),
                  invested=PM * sum(1 for s in ends if s <= d)) for d in ends if d > D]
    k630 = next((r for r in path if r['date'] == '2027-06-30'), None)                 # 文字與走勢圖用同一份數字
    if k630: summary[0].update(plan_630_twd=k630['neutral'], plan_630_gap_twd=max(0, GT - k630['neutral']))
    os.makedirs(a.out, exist_ok=True)
    for name, rows in dict(summary=summary, holdings=holdings, scenarios=scen, goal_plan=plan, compound=comp, notes=notes, combined=combined, path=path).items():
        json.dump(rows, open(f'{a.out}/{name}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    s0 = summary[0]
    print(f"asof {D} MV {MV:.2f} cost {COST:.2f} ret {s0['return_pct']}% day {s0['day_change_pct']}% week {s0['week_change_pct']}% | goal {s0['goal_pct']}% gap {s0['goal_gap']} market {s0['goal_market']} new {s0['goal_new_money']} | MU {status} prog {s0['mu_progress_pct']}% gap {s0['mu_gap_pct']}%")
    print('scen', [(x['label'], x['optimistic'], x['neutral'], x['pessimistic']) for x in scen[1:]], '| monthly', [x['monthly'] for x in plan], '| comp', [(x['monthly'], x['optimistic_months'], x['neutral_months'], x['pessimistic_months']) for x in comp])
main()
