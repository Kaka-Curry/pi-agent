#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pkg/discovery/objective.py — 目标函数（Kaka 收益口径，不用 ICIR 主导）
====================================================================
⚠️ 这是本层与「通用顶层设计」最根本的分歧点，改动前务必读完整段。

通用设计给的因子目标函数是：
    Score = w1·ICIR + w2·t_IC + w3·Mono − w4·Turnover − w5·Corr − w6·Complexity
这是一个【截面稳健性】目标。本系统不采用它作为主目标，原因是数据层面的：

  IC / ICIR 是【秩相关】统计量，对尾部极端收益不敏感。
  把组合里的第一名从 +2% 换成 +30%，RankIC 几乎不动（名次没变）。
  而本系统的收益实际来源是【尾部】—— 主升浪、连板、弹性仓，
  不是截面平均。按 ICIR 优化会系统性选出「平均好但抓不到大票」的因子，
  与「收益最大化」的北极星方向相反。

本模块的口径：
  硬约束（不满足直接淘汰，不进打分）
    H1 样本期数      >= min_periods            防止短样本偶然
    H2 分年同号率    >= min_oos_same_sign      防止靠单一年份撑起来
    H3 盈亏平衡成本  >= min_breakeven_bps      防止 α 打不过交易成本
    H4 平均可用股票  >= min_universe           防止只在少数票上有效
    H5 净年化收益    >  0                      方向必须为正（可交易口径）
    H6 头部风格暴露  <= max_head_dev           TopK 不得是已知风格的代理
    H7 横截面区分度  >= min_cs_dispersion      因子不得是常数（信息量为零）
  主目标（收益最大化，尾部敏感）
    score = w_ann·净年化 + w_calmar·Calmar + w_win·月胜率
            − p_turnover·max(0, 换手 − 参考换手)
            − p_complexity·复杂度
  ICIR / rankIC 只作为【诊断字段】输出，不参与打分。

H6 的由来（2026-09-27 实测，务必连同上文的走-不走一起读）：
  前 5 条约束只看「绩效数字」，看不见「这些数字是怎么来的」。
  实测有一类候选：绩效漂亮，但它的 Top10 全部聚集在单一风格上——
  例如中性化后全截面 SIZE 暴露仅 0.083（判 independent），
  可 Top10 的 SIZE 平均分位是 0.742。全截面正交 ≠ 头部无暴露。
  而 TopK 组合恰恰只看头部 0.2%。故必须有【只看头部】的约束。
  详见 pkg/factor/style.py 的 head_exposure / HeadExposureMonitor。

⚠️ H6 的形式变更（2026-09-27 晚，Kaka 决策）：从【硬约束】改为【连续惩罚项】。
  原形式 `dev >= max_head_dev 即淘汰`，实测有两个毛病：
    (a) 阈值附近一刀切：dev=0.249 与 dev=0.251 的命运完全相反，
        而两者的实际区别在统计上不存在；
    (b) 同等头部暴露水平下，硬约束保留的收益明显低于惩罚项。
        离线重排实测（core 路径、同一种群）：
          硬约束 dev<0.25 → dev 中位 0.234，净年化中位 +13.2%
          惩罚   p=2.0     → dev 中位 0.240，净年化中位 +21.9%   (+8.7pp)
          硬约束 dev<0.30 → dev 中位 0.262，净年化中位 +17.2%
          惩罚   p=1.0     → dev 中位 0.271，净年化中位 +24.4%   (+7.2pp)
        即：**在相同的头部暴露水平上，惩罚项多留下 3.9~8.7pp 年化**。
        原因是硬约束会连「高收益 + 中等偏高暴露」的候选一起毙掉。
  故现在的形式为
      score −= p_head_dev · max(0, head_dev − head_dev_ref)
  且 max_head_dev 默认 None（关闭）。硬上限参数【保留】，供需要极致兜底时显式打开。

  ⚠️ p_head_dev 的默认值 1.0 由两个独立判据同时给出（不是拍脑袋）：
    判据① 量纲锚：惩罚项不得主导排序。主体分项
        w_ann·0.24 + w_win·0.58 + w_calmar·0.67 ≈ 0.63（core 路径实测），
        典型 dev≈0.30 ⇒ 令惩罚 ≤ 主体的一半 ⇒ p ≤ 0.5×0.63/0.30 ≈ 1.02。
        两个世界（H8 开/关）分别给 1.02 与 1.12，一致。
    判据② 后果锚：扫 p=0→8，两世界都在 p≈1.0~1.5 处出现
        「dev 中位下降 0.02~0.04 而净年化中位【完全不降】」的免费区间；
        p≥3 后惩罚项开始主导排序，收益被牺牲（_2021 +24.5%→+12.0%）。
    ⚠️ 但它【解决不了】候选族的构成问题：p=1.0 下候选仍是 15/15 含
       市值/流动性原子。头部暴露的可削减量很小（dev 中位 0.311→0.271，
       仍高于零模型最大值 0.184 达 47%）。真正限制在搜索空间层面。

⚠️ H6/H6' 的政策选择（fail-closed，硬约束与惩罚项【都要】）：
  若开了 H6（max_head_dev 非 0/None）或开了惩罚（p_head_dev > 0），
  而评估结果里【没有】头部暴露字段（例如调用方没传风格基准），
  则判为「无法验证」并【淘汰】，而不是放行、也不是「不罚」。
  理由：这类约束的价值全在「不能绕过」；一旦缺失即放行，
  任何忘记传基准的调用路径都会静默退化成无约束，正是要防的事。
  ⚠️ 特别地，惩罚项若在缺字段时「不罚」，就退化成 fail-open——
    那会让一整条「忘记传基准」的路径悄悄拿到满分，比硬约束更危险。

H7 的由来（2026-09-27 实测）：
  H6 解决的是「头部是不是已知风格」，但没解决「因子本身有没有信息」。
  实测一个【数学上恒等于常数】的表达式通过了 H1..H6 全部约束，
  并在 11 条候选中排第 3：ts_corr(illiq, illiq, 120) ≡ 1。
  它在双精度下是 1 ± 1e-12 的浮点噪声，于是 TopK 的 nlargest(10)
  忠实挑出「浮点尾数最大的 10 只」——选择完全由 double 第 12 位小数决定。
  这类候选的绩效无法复现、无法解释、也无法迁移，必须在硬约束阶段拦掉。
  详见 pkg/factor/evaluate.cross_section_dispersion。
  与 H6 同样 fail-closed。

H8 的由来（2026-09-27 实测；口径已于当晚由 Kaka 定为【进生产】）：
  H7 之后做「全开收口」时发现：core 路径留下的 10 条候选里，
  **8 条的中性化前净年化为负**（−6.9% ~ −22.5%），中性化 R² 仅 0.003~0.138，
  却把净年化由负翻正（「解释掉」129%~307%）。
  也就是说这些候选**本身是亏钱的**，赚的是「减去一个与未来收益负相关的
  风格投影」这个减法本身。
  H8 的命题：一个候选的**原始**（未中性化）多头组合必须自己赚钱，
  不许靠减去负相关成分来获得正收益。

  ⚠️ 2026-09-27 晚 Kaka 决策：H8 **进生产**，默认值 0.0（不再是 None）。
    注意「残差多头组合算不算合法 alpha」曾经是【建模口径决策】而非数据问题，
    所以此前默认关闭、必须显式打开；现在口径已定，改为默认开。
    这【会改变历史结论】：core 路径通过数 166 → 65，最终候选 15 → 5（H6 硬约束下）。
    历史报告（_1818/_1849/_2000/_2008 等）均按旧默认产生，引用时须注意。

  ⚠️ 它与 H6 的分工（实测 2×2，四格同参数同种子）：
      H6 单独：候选原始净年化<0 的条数 10/15 → 9/15（**几乎无效**）
      H8 单独：→ 0/15，且最佳 score 反升 +8.9%（0.7384 → 0.8040）
      H6 拒 191 条 / H8 拒 194 条 / 两者【重合仅 131】⇒ 互补而非冗余。
    机制：**H6 守「被打分因子的头部」，H8 守「原始因子的盈利性」**。
    被 H8 单独拦下的 10 条，原始净年化中位 −10.5%、100% 中性化后为正、
    而 head_dev 中位仅 0.149 —— H6 根本看不见它们
    （H6 测的是中性化【后】的 TopK，而钱来自中性化那一步减法）。
  与 H6/H7 同样 fail-closed：开了 H8 但拿不到原始净年化 ⇒ 淘汰。

  ⚠️ 当 neutralize_set = "none" 时，原始截面 == 被打分截面，
  H8 与 H5 完全等价，不产生任何额外约束（实测 none 路径 15 → 15 条）。
  这不是 bug，是恒等式：中性化关掉时「原始」与「打分」是同一次评估。
  ⚠️ 推论：H8 关闭时【不计算】原始净年化 ⇒ 报告的 evaluated_diag 里
    raw_net_ann 为 None、也就无法离线重放 H8 阈值。
    现在 H8 默认开，该缺口在生产配置下自然消失；
    但做「H8 关」的对照实验时，那一格的 raw 字段必然全空，别误读成「无法计算」。
"""
from __future__ import annotations

from .expression import complexity as expr_complexity

DEFAULT_CFG: dict = {
    # ---- 硬约束
    "min_periods": 36,
    "min_oos_same_sign": 0.6,
    "min_breakeven_bps": 20.0,
    "min_universe": 800,
    # H6：TopK 头部在某风格基准上的平均分位，偏离 0.5 的幅度上限。
    # ⚠️ 2026-09-27 晚起【默认关闭】：H6 已改为连续惩罚项（见 p_head_dev）。
    #    本参数保留，供需要「极致兜底」时显式打开（例如监管/风控口径要求硬限）。
    #    设 None / 0 表示关闭。开启时 fail-closed（拿不到 head_dev 即淘汰）。
    #
    # ⚠️⚠️ 同一个配置字典里，`0` 对不同约束含义【相反】，别照着抄：
    #     max_head_dev      = 0    ⇒ 【关闭】（阈值型上限，0 无意义）
    #     min_cs_dispersion = 0    ⇒ 【关闭】H7（同上）
    #     min_raw_net_ann   = 0    ⇒ 【打开】H8 且是最该开的那一档（"必须 > 0"）
    #     p_head_dev        = 0    ⇒ 【关闭】惩罚项（惩罚系数，0 无意义）
    #   原因是语义方向不同：H6/H7 是"上限/下限的数值本身有意义"，
    #   而 H8 要表达的命题恰好就是"严格大于零"，0 就是它唯一有意义的取值。
    #   已由 test_zero_means_off_for_h6_but_on_for_h8 锁住；
    #   若有人把三者"统一"成一种语义，那条测试会红。
    "max_head_dev": None,
    # H6'：头部风格暴露的【连续惩罚】系数（单位：每 1.0 单位 max_dev 扣多少分）。
    # 默认 1.0 由量纲锚 + 后果扫描两个独立判据同时给出（推导见模块顶部 H6 段）。
    # p_head_dev = 0 ⇒ 关闭惩罚项。> 0 时 fail-closed（拿不到 head_dev 即淘汰）。
    "p_head_dev": 1.0,
    # 起罚点：dev <= 该值不罚，超过部分才线性罚。
    # 默认 0.0（从"完全无暴露"起罚）。语义上也可设成零模型分位
    # （真实原子列置换零模型的 p95=0.131 / max=0.184），
    # 但实测 p<=2 时 ref 取 0/0.131/0.184 结果完全相同
    # （top15 的 dev 全落在 0.23+，与 ref 无关），故取最简的 0.0。
    "head_dev_ref": 0.0,
    # H7：横截面区分度下限 = median(std_cs) / (1 + median(mean_cs|x|))。
    # 阈值 1e-6 由实测标定：退化的 3 条 <= 4.6e-11，最近的正常候选 9.2e-3，
    # 8 个数量级间隔 ⇒ [1e-9, 1e-4] 内取任何值都零误杀，取几何中点 1e-6。
    # None / 0 表示关闭 H7。
    "min_cs_dispersion": 1e-6,
    # H8：【中性化前】净年化下限。0.0 = 生产配置（Kaka 2026-09-27 决定）。
    # 打开后语义为「原始净年化必须 > 该值」，即一个候选必须【自己】赚钱，
    # 不许靠减去负相关的风格投影来把负收益翻正。
    # ⚠️ 0.0 是【合法且唯一有意义】的取值，判读必须写 `is not None`，
    #    不能写 `if mrn:`（那会把最该开的那档静默关掉）。
    # 传 None 可关闭（仅对照实验用）。
    "min_raw_net_ann": 0.0,
    # ---- 主目标权重
    "w_ann": 1.0,
    "w_calmar": 0.15,
    "w_win": 0.5,
    # ---- 惩罚
    "p_turnover": 0.25,
    "turnover_ref": 0.35,
    "p_complexity": 0.012,
    # ---- 评估口径
    "top_k": 10,
    "cost_one_way_bps": 15.0,
    "min_amount": None,
}

DIAGNOSTIC_ONLY = ["ICIR", "rankIC_mean", "rankIC_std", "t_stat", "monotonicity"]


def describe(cfg: dict | None = None) -> str:
    """目标函数定义（写进报告，方便人工审阅）。"""
    c = {**DEFAULT_CFG, **(cfg or {})}
    mhd = c.get("max_head_dev")
    phd = c.get("p_head_dev")
    ref = c.get("head_dev_ref") or 0.0
    # H6 现在是三态：硬约束（旧形式）/ 连续惩罚（现行生产形态）/ 全关。
    if mhd:
        h6 = f"头部暴露<= {mhd}(旧硬约束)"
    elif phd:
        h6 = f"头部暴露(连续惩罚 {phd:g}·max(0,dev-{ref:g}))"
    else:
        h6 = "头部暴露(已关闭)"
    mcd = c.get("min_cs_dispersion")
    h7 = (f"横截面区分度>= {mcd:g}" if mcd else "横截面区分度(已关闭)")
    # ⚠️ 这里必须用 `is not None`，不能写 `if mrn:`——
    # H8 的合法取值包含 0.0（语义为「原始净年化必须 > 0」），
    # 用真值判断会把 0.0 静默当成「关闭」，恰好把最该开的那档关掉。
    mrn = c.get("min_raw_net_ann")
    h8 = (f"中性化前净年化> {mrn:g}" if mrn is not None
          else "中性化前净年化(已关闭)")
    pen_head = (f" − {phd:g}·max(0,头部暴露−{ref:g})" if phd else "")
    return (
        "硬约束(H1..H8): "
        f"期数>={c['min_periods']} | 分年同号率>={c['min_oos_same_sign']} | "
        f"盈亏平衡单边成本>={c['min_breakeven_bps']}bp | "
        f"平均可用股票>={c['min_universe']} | 净年化>0 | {h6} | {h7} | {h8}\n"
        "主目标: "
        f"{c['w_ann']}·净年化 + {c['w_calmar']}·Calmar + {c['w_win']}·月胜率 "
        f"− {c['p_turnover']}·max(0,换手−{c['turnover_ref']})"
        f"{pen_head} "
        f"− {c['p_complexity']}·复杂度\n"
        "仅诊断(不参与打分): " + ", ".join(DIAGNOSTIC_ONLY)
    )


def score_candidate(ev: dict, expr, cfg: dict | None = None) -> dict:
    """
    ev: pkg/factor/evaluate.evaluate_factor 的返回
    expr: 表达式树（用于复杂度惩罚）
    返回 {passed, score, rejects, components, diagnostics, constraint_pass}

    ⚠️ components / score 在【被拒】时也会照算（只要 H4/H5 的输入可用）：
      它们是「假如这条约束不存在，它会得多少分」，另存为 score_if_passed。
      有了它，H6 这类阈值约束就能做【离线阈值扫描】——
      对同一批已评估候选重放不同阈值，不必重跑搜索。
      （重跑搜索是另一回事：H6 会改变精英选择 ⇒ 改变 RNG 流 ⇒ 换一批种群。
       两者必须分开做，混在一起就是失控对照，见 README 的说明。）
    """
    c = {**DEFAULT_CFG, **(cfg or {})}
    rejects: list[str] = []
    cpss: dict[str, bool] = {}

    if not ev or ev.get("insufficient"):
        return {"passed": False, "score": None,
                "rejects": ["样本不足"], "components": {},
                "score_if_passed": None, "diagnostics": {},
                "constraint_pass": {}}

    ic = ev.get("ic") or {}
    lon = ev.get("long_only_net") or {}
    be = ev.get("breakeven_cost_one_way_bps")

    # ---- H1 期数
    n = int(ic.get("n_periods") or 0)
    cpss["H1"] = n >= c["min_periods"]
    if not cpss["H1"]:
        rejects.append(f"H1 期数 {n} < {c['min_periods']}")

    # ---- H2 分年同号率
    ssr = ic.get("oos_same_sign_ratio")
    if ssr is None:
        cpss["H2"] = False
        rejects.append("H2 分年同号率缺失")
    else:
        cpss["H2"] = ssr >= c["min_oos_same_sign"]
        if not cpss["H2"]:
            rejects.append(f"H2 同号率 {ssr} < {c['min_oos_same_sign']}")

    # ---- H3 盈亏平衡成本
    if be is None:
        cpss["H3"] = False
        rejects.append("H3 盈亏平衡成本不可算")
    else:
        cpss["H3"] = be >= c["min_breakeven_bps"]
        if not cpss["H3"]:
            rejects.append(f"H3 盈亏平衡成本 {be}bp < {c['min_breakeven_bps']}bp")

    # ---- H4 / H5 可交易性
    ann = calmar = win = turn = None
    if lon.get("insufficient"):
        cpss["H4"] = cpss["H5"] = False
        rejects.append("H4 long-only 样本不足")
    else:
        uni = int(lon.get("avg_universe") or 0)
        cpss["H4"] = uni >= c["min_universe"]
        if not cpss["H4"]:
            rejects.append(f"H4 平均可用股票 {uni} < {c['min_universe']}")
        ann = lon.get("net_ann_ret")
        calmar = lon.get("net_Calmar")
        win = lon.get("win_rate_monthly")
        turn = lon.get("mean_turnover")
        if ann is None:
            cpss["H5"] = False
            rejects.append("H5 净年化不可算")
        elif not (ann > 0):
            # ⚠️ 写成 not (ann > 0) 而不是 ann <= 0：
            # 两者对有限值完全等价，但对 NaN 不同——
            # NaN <= 0 为 False ⇒ 一个 NaN 净年化会【静默通过】H5。
            # 与 H7 同一类漏洞（见 H7 的说明），2026-09-27 一并补上。
            cpss["H5"] = False
            rejects.append(f"H5 净年化 {ann} <= 0（方向为负）")
        else:
            cpss["H5"] = True

    # ---- H6 头部风格暴露（两种形态：旧硬约束 / 现行连续惩罚）
    hd = ev.get("head_exposure") or {}
    dev = hd.get("max_dev")
    max_dev = c.get("max_head_dev")
    # ⚠️ 惩罚系数用 `> 0` 判开启（0 = 关闭），这与 H8 的 `is not None` 又相反：
    #    这里是"系数"，0 表示不罚；H8 那里 0 是命题本身。
    #    （同一个配置字典里第三处 0 语义相反，见 DEFAULT_CFG 的说明。）
    p_hd = float(c.get("p_head_dev") or 0.0)
    ref = float(c.get("head_dev_ref") or 0.0)
    if max_dev or p_hd > 0:
        if dev is None:
            # fail-closed：无法验证即淘汰（见模块顶部 H6 政策说明）。
            # ⚠️ 惩罚项【也必须】在这里 fail-closed：若缺字段时「不罚」，
            #    就退化成 fail-open——一条忘记传基准的路径会静默拿到满分。
            cpss["H6"] = False
            rejects.append("H6 头部暴露无法验证（未传风格基准）")
        else:
            d = float(dev)
            ok = True
            if max_dev:
                # 用 >= 而非 >：与 style.head_exposure 的 verdict 判据
                # （dev >= HEAD_TILT_THRESH 即 head_tilt）保持严格一致。
                # 否则 dev 恰等于阈值时，报告会出现「该候选被标为 head_tilt、
                # 却同时通过了 H6」的自相矛盾状态。
                ok = not (d >= float(max_dev))
                if not ok:
                    rejects.append(
                        f"H6 头部暴露 {hd.get('max_style')} 偏离 {d} >= {max_dev}")
            cpss["H6"] = ok

    # ---- H7 横截面区分度（因子不得是常数）
    min_disp = c.get("min_cs_dispersion")
    if min_disp:
        disp = ev.get("cs_dispersion")
        if disp is None:
            # fail-closed：同 H6。算不出区分度 = 无法验证 = 淘汰。
            # 注意此处【不能】用「NaN 视为通过」的宽松处理：
            # 恰好是常量因子最容易让下游统计量变成 NaN。
            cpss["H7"] = False
            rejects.append("H7 横截面区分度无法计算")
        elif not (float(disp) >= float(min_disp)):
            # 写成「not (>=)」而不是「<」是刻意的：NaN < x 恒为 False，
            # 若写成 < ，一个 NaN 区分度会静默通过这道约束——
            # 而恰好是常量因子最容易让统计量退化成 NaN，正是要拦的对象。
            cpss["H7"] = False
            rejects.append(
                f"H7 横截面区分度 {float(disp):.3e} < {float(min_disp):g}"
                "（因子近似为常数＝无信息）")
        else:
            cpss["H7"] = True

    # ---- H8 中性化【前】净年化 > 阈值（默认关闭，见模块顶部口径说明）
    mrn = c.get("min_raw_net_ann")
    if mrn is not None:
        raw = ev.get("raw_long_only_net")
        if raw is None or raw.get("insufficient"):
            # fail-closed：与 H6/H7 同政策。开了 H8 却拿不到原始绩效
            # ⇒「无法验证」，淘汰。否则任何漏传原始绩效的调用路径
            # 都会让 H8 静默失效——而静默失效的约束等于没有约束。
            cpss["H8"] = False
            rejects.append("H8 中性化前净年化无法计算")
        else:
            ra = raw.get("net_ann_ret")
            if ra is None:
                cpss["H8"] = False
                rejects.append("H8 中性化前净年化缺失")
            elif not (float(ra) > float(mrn)):
                cpss["H8"] = False
                rejects.append(
                    f"H8 中性化前净年化 {float(ra) * 100:.1f}%"
                    f" <= {float(mrn) * 100:.1f}%"
                    "（本身不赚钱，靠减去负相关的风格投影翻正）")
            else:
                cpss["H8"] = True

    # ---- 打分分量：即使被拒也照算，供离线阈值扫描使用
    comp: dict = {}
    score = None
    if ann is not None:
        cplx = expr_complexity(expr)
        comp = {
            "net_ann": float(ann),
            "calmar": float(calmar or 0.0),
            "win_rate": float(win or 0.0),
            "turnover": float(turn or 0.0),
            "complexity": float(cplx),
        }
        over = max(0.0, comp["turnover"] - c["turnover_ref"])
        # H6' 连续惩罚项（现行生产形态）。
        # ⚠️ dev 为 None 时不罚（该项已在上面 fail-closed 淘汰）——
        #    所以此时 score 是"不含暴露惩罚"的分，被记进 score_if_passed。
        pen_hd = 0.0
        if p_hd > 0 and dev is not None:
            d = float(dev)
            comp["head_dev"] = d
            pen_hd = p_hd * max(0.0, d - ref)
        score = round(float(
            c["w_ann"] * comp["net_ann"]
            + c["w_calmar"] * max(0.0, comp["calmar"])
            + c["w_win"] * comp["win_rate"]
            - c["p_turnover"] * over
            - pen_hd
            - c["p_complexity"] * comp["complexity"]), 5)

    diag = _diag(ic, ev, c)
    diag["raw_net_ann"] = (ev.get("raw_long_only_net") or {}).get("net_ann_ret")
    diag["constraint_pass"] = cpss
    comp_r = {k: round(v, 5) for k, v in comp.items()}

    if rejects:
        return {"passed": False, "score": None, "rejects": rejects,
                "components": comp_r, "score_if_passed": score,
                "diagnostics": diag, "constraint_pass": cpss}

    return {"passed": True, "score": score, "rejects": [],
            "components": comp_r, "score_if_passed": score,
            "diagnostics": diag, "constraint_pass": cpss}


def _diag(ic: dict, ev: dict, c: dict) -> dict:
    """只做诊断的字段：明确标记不参与打分。"""
    lon = ev.get("long_only_net") or {}
    by_year = lon.get("by_year_net") or {}
    hd = ev.get("head_exposure") or {}
    return {
        "ICIR(diagnostic)": ic.get("ICIR"),
        "rankIC_mean(diagnostic)": ic.get("rankIC_mean"),
        "rankIC_std(diagnostic)": ic.get("rankIC_std"),
        "t_stat(diagnostic)": ic.get("t_stat"),
        "monotonicity(diagnostic)": ev.get("monotonicity"),
        "net_t_stat": lon.get("net_t_stat"),
        "net_MDD": lon.get("net_MDD"),
        "by_year_net": by_year,
        "worst_year_net": min(by_year.values()) if by_year else None,
        # H6 的实际取值，便于在报告里复核「为什么这条被拒/被留」
        "head_style": hd.get("max_style"),
        "head_dev": hd.get("max_dev"),
        # H7 的实际取值（退化候选的诊断指纹）
        "cs_dispersion": ev.get("cs_dispersion"),
    }

