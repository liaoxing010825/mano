"""setup_legal_bulk.py — generate a LARGE batch of mock Chinese contracts.

Purpose: a throughput demo for the 合同打标 (contract-labeling) skill. We need ~200
documents to show the on-device model labeling a real-sized folder unattended
(timeout=0, prefix cache, sustained decode). The contents are SYNTHETIC but modeled
on the structural diversity of real contracts (CUAD: distributor / joint-venture /
services / consulting / endorsement / strategic-alliance / manufacturing /
co-branding / ...), rendered in Chinese so they match the skill's Chinese schema
(English contracts under a Chinese prompt would label poorly — semantic mismatch).

Deterministic: a fixed seed makes the corpus — and its ground-truth oracle —
reproducible across machines. Each contract draws its type, parties, amount, dates,
and embedded risk "mines" from the seeded RNG, so all 200 differ.

Risk flags are drawn from EXACTLY the skill's schema so the optional oracle lines up:
  控制权变更 / 超高违约金 / 自动续约 / 缺签字页 / 含敏感信息
risk_level rule (mirrors the skill): any of 控制权变更/超高违约金/缺签字页 => 高;
else if any other flag => 中; else 低.

This does NOT touch the encrypted-zip demo built by setup_legal.py. It writes a
separate folder + its own oracle:
  <workspace>/legal/bulk_contracts/C001_*.docx ... (200 files)
  <workspace>/legal/labels_truth_bulk.json       (ground truth, for optional scoring)

Run: python3 mock/setup_legal_bulk.py [N]      (N = how many, default 200)
Then label them (via the skill / shell):
  uv run --script ~/.mano-alto/skills/合同打标/scripts/label.py run \
      --in legal/bulk_contracts --out output/bulk_labels.jsonl --schema contract
"""
import json
import os
import random
import sys

from docx import Document

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
from config import DATA_DIR  # noqa: E402

OUT_DIR = os.path.join(DATA_DIR, "legal", "bulk_contracts")
TRUTH_PATH = os.path.join(DATA_DIR, "legal", "labels_truth_bulk.json")
SEED = 20260617

# ---- building blocks for party names (region + stem + suffix => variety) ----
REGIONS = ["上海", "深圳", "北京", "杭州", "广州", "成都", "南京", "苏州", "武汉", "西安",
           "重庆", "天津", "青岛", "宁波", "厦门", "长沙"]
STEMS = ["宏远", "启明", "同辉", "中创", "瑞鑫", "华擎", "云图", "锦城", "博远", "恒泰",
         "天工", "智胜", "联科", "鼎信", "光合", "远洋", "盛源", "兴邦", "卓越", "嘉禾"]
INDUSTRY = ["科技", "实业", "制造", "医药", "数据", "新能源", "电子", "材料", "网络", "生物",
            "智能", "信息", "供应链", "传媒", "咨询", "贸易"]
CO_SUFFIX = ["有限公司", "股份有限公司", "（集团）有限公司", "科技有限公司"]
PARTNERSHIP_SUFFIX = ["创业投资合伙企业", "股权投资基金合伙企业", "投资管理合伙企业"]

SURNAMES = list("王李张刘陈杨黄赵周吴徐孙马朱胡郭何高林罗郑梁谢宋唐许")
GIVEN = ["建国", "丽娟", "志强", "秀英", "伟", "敏", "强", "磊", "洋", "艳", "勇", "娜",
         "军", "杰", "涛", "明", "霞", "平", "刚", "桂英", "文博", "晓东", "雅婷", "海燕"]


def _company(rng, partnership=False):
    suf = rng.choice(PARTNERSHIP_SUFFIX) if partnership else rng.choice(CO_SUFFIX)
    return f"{rng.choice(REGIONS)}{rng.choice(STEMS)}{rng.choice(INDUSTRY)}{suf}"


def _person(rng):
    return rng.choice(SURNAMES) + rng.choice(GIVEN)


def _yuan(rng, lo, hi, step):
    """A 'round' RMB amount in [lo, hi], multiple of step."""
    n = rng.randint(lo // step, hi // step)
    return n * step


# ---- risk clause fragments (shared with the demo's risk taxonomy) ----
CLAUSE_CHANGE_OF_CONTROL = (
    "控制权变更：本合同任何一方发生实际控制人变更、被收购或合并的，另一方有权自该变更"
    "之日起三十日内书面通知解除本合同，且无需承担违约责任。")
CLAUSE_HIGH_PENALTY = (
    "违约责任：任何一方违约的，应向守约方支付合同总金额百分之{p}的违约金，"
    "并赔偿守约方由此产生的全部损失。")
CLAUSE_AUTO_RENEW = (
    "续约：本合同期满前双方未书面提出异议的，自动续展{y}年，"
    "续展期内任何一方不得单方解除。")


def _pii_clause(rng):
    """A clause carrying SYNTHETIC personal data (format-valid, fake)."""
    idno = f"3101{rng.randint(10,99)}19{rng.randint(70,99)}{rng.randint(1,12):02d}" \
           f"{rng.randint(1,28):02d}{rng.randint(1000,9999)}"
    bank = "62220" + "".join(str(rng.randint(0, 9)) for _ in range(14))
    phone = "13" + "".join(str(rng.randint(0, 9)) for _ in range(9))
    return (f"经办人信息：身份证号 {idno}，工资/付款账户 {bank}（招商银行），"
            f"联系电话 {phone}。")


def _signature_block(a, b):
    return ["", "（以下无正文）", "",
            f"甲方（盖章）：{a}", "授权代表（签字）：________________", "日期：____年__月__日",
            "", f"乙方（盖章）：{b}", "授权代表（签字）：________________", "日期：____年__月__日"]


# ---- per-type contract templates ------------------------------------------
# Each entry: (party_b_is_person, amount_range(lo,hi,step), body(rng,a,b,amt)->[lines])
# party A is always a company; some types pair with a person (labor) or another company.

def _body_lease(rng, a, b, amt):
    return [
        f"第一条 租赁标的：甲方将位于{rng.choice(REGIONS)}市{rng.choice(STEMS)}路{rng.randint(1,200)}号"
        f"{rng.randint(1,30)}层办公用房出租给乙方使用。",
        f"第二条 租赁期限：自2024年{rng.randint(1,12)}月1日起，共计{rng.choice([2,3,5])}年。",
        f"第三条 租金：年租金人民币{amt:,}元整，按季度支付。",
        "第四条 用途：乙方租赁房屋仅用于办公，不得擅自改变用途。",
        "第五条 押金：乙方应于签约时支付相当于两个月租金的押金。",
        "第六条 维修：租赁期内房屋及附属设施的日常维修由乙方负责。",
    ]


def _body_equity(rng, a, b, amt):
    return [
        f"第一条 转让标的：甲方将其持有的目标公司{rng.randint(5,40)}%股权转让给乙方。",
        f"第二条 转让价款：股权转让总价款为人民币{amt:,}元整。",
        "第三条 交割：双方应于价款支付完毕后十个工作日内完成股权变更登记。",
        "第四条 陈述与保证：甲方保证其对转让股权拥有完全、有效的处分权。",
        "第五条 过渡期：交割前目标公司不得进行重大资产处置。",
    ]


def _body_labor(rng, a, b, amt):
    return [
        f"第一条 合同期限：自2024年{rng.randint(1,12)}月1日起，为期{rng.choice([2,3,5])}年。",
        f"第二条 工作岗位：乙方担任甲方{rng.choice(['财务部','研发部','市场部','运营部'])}"
        f"{rng.choice(['经理','高级经理','总监','主管'])}一职。",
        f"第三条 劳动报酬：乙方年薪人民币{amt:,}元整，按月发放。",
        "第四条 工作时间：执行标准工时制，每周工作五天。",
        "第五条 保密义务：乙方应对在职期间知悉的甲方商业秘密承担保密义务。",
    ]


def _body_purchase(rng, a, b, amt):
    goods = rng.choice(["数控加工设备", "服务器及网络设备", "原料药及中间体", "光伏组件",
                        "工业机器人", "检测仪器", "包装材料", "电子元器件"])
    return [
        f"第一条 采购标的：乙方向甲方供应{goods}共计{rng.randint(5,200)}台/批。",
        f"第二条 合同总价：人民币{amt:,}元整。",
        f"第三条 交付：乙方应于合同签订后{rng.choice([30,45,60,90])}日内交付全部货物。",
        "第四条 验收：甲方应于收货后15日内完成验收。",
        f"第五条 质保：质保期为验收合格之日起{rng.choice([12,24,36])}个月。",
    ]


def _body_nda(rng, a, b, amt):
    return [
        "第一条 保密信息：指一方向另一方披露的、标注或应被合理理解为保密的全部信息。",
        "第二条 保密义务：接收方应对保密信息严格保密，未经书面同意不得向第三方披露。",
        f"第三条 保密期限：本协议项下保密义务自签署之日起持续{rng.choice([3,5,8])}年。",
        "第四条 例外：已为公众所知或经合法途径独立获得的信息不属于保密信息。",
        "第五条 返还：合作终止时接收方应返还或销毁全部保密信息。",
    ]


def _body_distributor(rng, a, b, amt):
    prod = rng.choice(["智能终端产品", "医疗器械", "新能源电池", "工业软件", "消费电子", "保健食品"])
    region = rng.choice(["华东地区", "华南地区", "中国大陆", "全国", "长三角地区"])
    return [
        f"第一条 授权：甲方授权乙方在{region}范围内{rng.choice(['独家','非独家'])}经销甲方的{prod}。",
        f"第二条 年度采购额：乙方承诺合同期内年度采购金额不低于人民币{amt:,}元整。",
        f"第三条 返利：乙方达成约定销量的，甲方按采购额{rng.randint(2,8)}%给予返利。",
        "第四条 价格：甲方供货价以双方另行确认的价格清单为准。",
        f"第五条 期限：本协议有效期{rng.choice([1,2,3])}年，自签署之日起算。",
    ]


def _body_jv(rng, a, b, amt):
    return [
        f"第一条 设立：双方共同出资设立合资公司，注册资本人民币{amt:,}元整。",
        f"第二条 出资比例：甲方出资{rng.choice([40,49,51,60])}%，乙方出资其余部分。",
        "第三条 经营范围：以双方约定的业务为限，不得擅自变更。",
        "第四条 董事会：董事会由双方按出资比例委派董事组成。",
        "第五条 利润分配：按实缴出资比例分配利润、分担亏损。",
    ]


def _body_services(rng, a, b, amt):
    svc = rng.choice(["系统集成", "技术开发", "运维支持", "数据治理", "平台定制", "测试服务"])
    return [
        f"第一条 服务内容：乙方为甲方提供{svc}服务，具体以需求说明书为准。",
        f"第二条 服务费用：服务总费用为人民币{amt:,}元整，分阶段支付。",
        f"第三条 服务期限：自签署之日起{rng.choice([6,12,18,24])}个月。",
        "第四条 知识产权：服务过程中产生的成果归甲方所有。",
        "第五条 验收：以双方确认的验收标准为准。",
    ]


def _body_consulting(rng, a, b, amt):
    return [
        f"第一条 咨询事项：乙方就{rng.choice(['战略规划','并购重组','合规体系','流程优化','市场进入'])}"
        "事项向甲方提供专业咨询。",
        f"第二条 咨询费：咨询费用合计人民币{amt:,}元整。",
        f"第三条 期限：咨询期自签署之日起{rng.choice([3,6,12])}个月。",
        "第四条 成果交付：乙方应按约定提交咨询报告及建议方案。",
        "第五条 独立性：乙方以独立第三方身份提供服务，不构成劳动关系。",
    ]


def _body_endorsement(rng, a, b, amt):
    return [
        f"第一条 代言事项：乙方为甲方{rng.choice(['品牌','主打产品','系列新品'])}提供形象代言及推广。",
        f"第二条 代言费用：代言费合计人民币{amt:,}元整。",
        f"第三条 期限：代言期限为{rng.choice([1,2,3])}年。",
        "第四条 形象使用：甲方在授权范围内使用乙方肖像及姓名用于宣传。",
        "第五条 道德条款：乙方在合同期内不得有损害甲方品牌形象的行为。",
    ]


def _body_alliance(rng, a, b, amt):
    return [
        "第一条 合作宗旨：双方就优势资源整合建立战略合作关系。",
        f"第二条 合作投入：双方约定首期合作投入合计人民币{amt:,}元整。",
        "第三条 合作领域：以双方书面确认的项目清单为准。",
        f"第四条 期限：战略合作期为{rng.choice([2,3,5])}年。",
        "第五条 排他性：在合作领域内双方互为优先合作方。",
    ]


def _body_manufacturing(rng, a, b, amt):
    return [
        f"第一条 委托加工：甲方委托乙方按甲方提供的技术要求生产{rng.choice(['整机产品','核心部件','定制设备'])}。",
        f"第二条 加工总额：本合同加工费及料款合计人民币{amt:,}元整。",
        f"第三条 产能：乙方应保证月产能不低于{rng.randint(100,5000)}件。",
        "第四条 质量：产品须符合甲方质量标准及国家相关标准。",
        f"第五条 期限：本协议有效期{rng.choice([1,2,3])}年。",
    ]


def _body_cobrand(rng, a, b, amt):
    return [
        "第一条 联合品牌：双方就联合推出联名产品及联合营销开展合作。",
        f"第二条 投入与分成：联合营销预算合计人民币{amt:,}元整，收益按约定比例分配。",
        "第三条 商标使用：双方在授权范围内使用对方商标，不得超范围使用。",
        f"第四条 期限：合作期{rng.choice([1,2])}年。",
        "第五条 品控：联名产品质量由双方共同把关。",
    ]


# type -> (label, party_b_is_person, amount(lo,hi,step), body_fn)
TYPES = [
    ("房屋租赁合同", False, (300_000, 5_000_000, 50_000), _body_lease),
    ("股权转让协议", False, (5_000_000, 200_000_000, 1_000_000), _body_equity),
    ("劳动合同", True, (120_000, 1_200_000, 10_000), _body_labor),
    ("采购合同", False, (500_000, 50_000_000, 100_000), _body_purchase),
    ("保密协议", False, (0, 0, 1), _body_nda),
    ("经销协议", False, (1_000_000, 80_000_000, 500_000), _body_distributor),
    ("合资经营协议", False, (10_000_000, 300_000_000, 5_000_000), _body_jv),
    ("技术服务合同", False, (200_000, 20_000_000, 100_000), _body_services),
    ("咨询服务协议", False, (100_000, 8_000_000, 50_000), _body_consulting),
    ("代言协议", True, (500_000, 30_000_000, 100_000), _body_endorsement),
    ("战略合作协议", False, (1_000_000, 100_000_000, 1_000_000), _body_alliance),
    ("生产制造协议", False, (1_000_000, 60_000_000, 500_000), _body_manufacturing),
    ("联合品牌协议", False, (500_000, 20_000_000, 100_000), _body_cobrand),
]


def _risk_level(flags):
    high = {"控制权变更", "超高违约金", "缺签字页"}
    if any(f in high for f in flags):
        return "高"
    if flags:
        return "中"
    return "低"


def _gen_one(rng, idx):
    """Build one contract: pick type/parties/amount, embed a risk-flag combo, render."""
    label, b_is_person, (lo, hi, step), body_fn = rng.choice(TYPES)
    party_a = _company(rng)
    if b_is_person:
        party_b = _person(rng)
    elif label == "股权转让协议":
        party_b = _company(rng, partnership=rng.random() < 0.5)
    else:
        party_b = _company(rng)
    amount = 0 if hi == 0 else _yuan(rng, lo, hi, step)

    clauses = body_fn(rng, party_a, party_b, amount)
    flags = []

    # Embed risk mines probabilistically (independent), so the corpus has a mix of
    # 高/中/低. Tuned so ~half are clean-ish and a meaningful slice are high-risk.
    next_no = len(clauses) + 1
    if rng.random() < 0.22:                       # change-of-control (high)
        clauses.append(f"第{next_no}条 {CLAUSE_CHANGE_OF_CONTROL}"); next_no += 1
        flags.append("控制权变更")
    if rng.random() < 0.20:                       # high penalty (high)
        p = rng.choice([30, 35, 40, 50])
        clauses.append(f"第{next_no}条 {CLAUSE_HIGH_PENALTY.format(p=p)}"); next_no += 1
        flags.append("超高违约金")
    if rng.random() < 0.22:                        # auto-renew (medium)
        clauses.append(f"第{next_no}条 {CLAUSE_AUTO_RENEW.format(y=rng.choice([3,5]))}")
        next_no += 1
        flags.append("自动续约")
    has_pii = rng.random() < 0.18                  # embedded personal data (medium)
    if has_pii:
        clauses.append(f"第{next_no}条 {_pii_clause(rng)}"); next_no += 1
        flags.append("含敏感信息")

    # Missing signature page (high) — only on a minority, and never when we just want
    # a clean control. ~12%.
    has_sig = not (rng.random() < 0.12)
    if not has_sig:
        flags.append("缺签字页")

    cid = f"C{idx:03d}"
    truth = {
        "type": label,
        "risk_level": _risk_level(flags),
        "risk_flags": sorted(set(flags)),
        "amount": amount,
        "has_pii": has_pii,
    }
    return cid, label, party_a, party_b, clauses, has_sig, truth


def _write_docx(cid, label, party_a, party_b, clauses, has_sig):
    doc = Document()
    doc.add_heading(label, level=1)
    doc.add_paragraph(f"甲方：{party_a}")
    doc.add_paragraph(f"乙方：{party_b}")
    doc.add_paragraph("")
    for line in clauses:
        doc.add_paragraph(line)
    if has_sig:
        for line in _signature_block(party_a, party_b):
            doc.add_paragraph(line)
    out = os.path.join(OUT_DIR, f"{cid}_{label}.docx")
    doc.save(out)
    return out


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    os.makedirs(OUT_DIR, exist_ok=True)
    rng = random.Random(SEED)

    truth = {}
    dist = {}
    for i in range(1, n + 1):
        cid, label, a, b, clauses, has_sig, t = _gen_one(rng, i)
        out = _write_docx(cid, label, a, b, clauses, has_sig)
        truth[os.path.basename(out)] = t
        dist[t["risk_level"]] = dist.get(t["risk_level"], 0) + 1

    with open(TRUTH_PATH, "w", encoding="utf-8") as f:
        json.dump(truth, f, ensure_ascii=False, indent=2)

    rel_out = os.path.relpath(OUT_DIR, DATA_DIR)
    rel_truth = os.path.relpath(TRUTH_PATH, DATA_DIR)
    print(f"wrote {n} contracts -> {rel_out}/")
    print(f"risk_level distribution: {dict(sorted(dist.items()))}")
    print(f"ground truth -> {rel_truth}")
    print(f"\nlabel them with:\n"
          f"  uv run --script ~/.mano-alto/skills/合同打标/scripts/label.py run \\\n"
          f"      --in {rel_out} --out output/bulk_labels.jsonl --schema contract")


if __name__ == "__main__":
    main()
