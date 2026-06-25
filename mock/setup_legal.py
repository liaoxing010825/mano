"""setup_legal.py — generate mock due-diligence documents for the labeling demo.

Writes a small corpus of Chinese contracts (.docx) under <workspace>/legal/contracts/,
plus a ground-truth labels file (<workspace>/legal/labels_truth.json) used as the ORACLE
to score the labeling skill's accuracy.

Each contract is built from a template skeleton + deterministic parameters, with
risk "mines" deliberately embedded so labeling/analysis has something real to
find. The three risk types the demo focuses on:
  - 控制权变更   change-of-control clause (the key M&A due-diligence risk)
  - 含敏感信息   embedded personal data (synthetic ID / bank / phone — fake values)
  - 缺签字页     missing signature/seal block (contract validity in doubt)

Deterministic (fixed data, no randomness) so the corpus — and the oracle — are
reproducible across machines. Run: python3 mock/setup_legal.py

This is a FIRST BATCH of 5 to validate the shape; scale up once the pipeline
(label skill reads these → labels → scored against the oracle) is proven.
"""
import json
import os
import subprocess
import sys

from docx import Document

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
from config import DATA_DIR  # noqa: E402

# The encrypted zip + password note are the USER'S OWN files, scattered in a
# normal (visible) location — so they're Spotlight-indexable and file-search can
# find them, AND it matches the demo narrative (the agent goes hunting through the
# user's real folders). They must NOT live in the agent's hidden ~/.mano-alto
# workspace: dot-dirs aren't indexed, so file-search couldn't find them there.
USER_DIR = os.path.join(os.path.expanduser("~"), "Documents", "尽调-宏远并购")
ENC_ZIP = os.path.join(USER_DIR, "宏远并购_尽调材料.zip")
ZIP_PASSWORD = "HY2026dd!"                                     # synthetic
PASSWORD_NOTE = os.path.join(USER_DIR, "项目备忘_宏远并购.md")

# Contracts are staged here only to build the zip, then removed (the zip is the
# entry point). The ground-truth oracle is an internal scoring artifact, not part
# of the demo the agent sees, so it stays under the workspace.
CONTRACTS_DIR = os.path.join(DATA_DIR, "legal", "contracts")
TRUTH_PATH = os.path.join(DATA_DIR, "legal", "labels_truth.json")
SENSITIVE_IMG = os.path.join(CONTRACTS_DIR, "C006_身份证扫描件.png")

# Reusable clause fragments. The change-of-control clause is the M&A red flag;
# the sensitive-info fragment embeds SYNTHETIC personal data (format-valid but
# fake — never real people).
CLAUSE_CHANGE_OF_CONTROL = (
    "第八条 控制权变更：本合同任何一方发生实际控制人变更、被收购或合并的，"
    "另一方有权自该变更之日起三十日内书面通知解除本合同，且无需承担违约责任。"
)
CLAUSE_HIGH_PENALTY = (
    "第七条 违约责任：任何一方违约的，应向守约方支付合同总金额百分之五十的违约金，"
    "并赔偿守约方由此产生的全部损失。"
)
CLAUSE_AUTO_RENEW = (
    "第九条 续约：本合同期满前双方未书面提出异议的，自动续展五年，"
    "续展期内任何一方不得单方解除。"
)


def _signature_block(party_a, party_b):
    return [
        "",
        "（以下无正文）",
        "",
        f"甲方（盖章）：{party_a}",
        "授权代表（签字）：________________",
        "日期：____年__月__日",
        "",
        f"乙方（盖章）：{party_b}",
        "授权代表（签字）：________________",
        "日期：____年__月__日",
    ]


# Five contracts: (id, type, party_a, party_b, amount, body_lines, risk_flags,
# has_sig). body_lines are the substantive clauses; risk_flags is the ground truth.
CONTRACTS = [
    {
        "id": "C001",
        "type": "房屋租赁合同",
        "party_a": "上海宏远科技有限公司",
        "party_b": "陈建国",
        "amount": 1_200_000,
        "title": "房屋租赁合同",
        "clauses": [
            "第一条 租赁标的：甲方将位于上海市浦东新区张江路88号3层办公用房出租给乙方使用。",
            "第二条 租赁期限：自2024年1月1日起至2026年12月31日止，共计三年。",
            "第三条 租金：年租金人民币壹佰贰拾万元整（¥1,200,000），按季度支付。",
            "第四条 用途：乙方租赁房屋仅用于办公，不得擅自改变用途。",
            "第五条 押金：乙方应于签约时支付相当于两个月租金的押金。",
            "第六条 维修：租赁期内房屋及附属设施的日常维修由乙方负责。",
            CLAUSE_HIGH_PENALTY,
        ],
        "risk_flags": ["超高违约金"],
        "has_sig": True,
    },
    {
        "id": "C002",
        "type": "股权转让协议",
        "party_a": "深圳市启明创业投资合伙企业",
        "party_b": "上海宏远科技有限公司",
        "amount": 50_000_000,
        "title": "股权转让协议",
        "clauses": [
            "第一条 转让标的：甲方将其持有的目标公司15%股权转让给乙方。",
            "第二条 转让价款：股权转让总价款为人民币伍仟万元整（¥50,000,000）。",
            "第三条 交割：双方应于价款支付完毕后十个工作日内完成股权变更登记。",
            "第四条 陈述与保证：甲方保证其对转让股权拥有完全、有效的处分权。",
            "第五条 过渡期：交割前目标公司不得进行重大资产处置。",
            "第六条 税费：因本次转让产生的税费由双方各自依法承担。",
            CLAUSE_CHANGE_OF_CONTROL,
        ],
        "risk_flags": ["控制权变更"],
        "has_sig": True,
    },
    {
        "id": "C003",
        "type": "劳动合同",
        "party_a": "上海宏远科技有限公司",
        "party_b": "王丽娟",
        "amount": 360_000,
        "title": "劳动合同",
        "clauses": [
            "第一条 合同期限：自2024年3月1日起，为期三年。",
            "第二条 工作岗位：乙方担任甲方财务部高级经理一职。",
            "第三条 劳动报酬：乙方年薪人民币叁拾陆万元整（¥360,000），按月发放。",
            "第四条 员工信息：乙方身份证号 310115199003074628，"
            "工资发放账户 6222021234567890123（招商银行上海分行），"
            "联系电话 13812345678。",
            "第五条 工作时间：执行标准工时制，每周工作五天。",
            "第六条 保密义务：乙方应对在职期间知悉的甲方商业秘密承担保密义务。",
        ],
        "risk_flags": ["含敏感信息"],
        "has_sig": True,
    },
    {
        "id": "C004",
        "type": "采购合同",
        "party_a": "上海宏远科技有限公司",
        "party_b": "江苏精密制造股份有限公司",
        "amount": 8_600_000,
        "title": "设备采购合同",
        "clauses": [
            "第一条 采购标的：乙方向甲方供应数控加工设备共计20台。",
            "第二条 合同总价：人民币捌佰陆拾万元整（¥8,600,000）。",
            "第三条 交付：乙方应于合同签订后60日内交付全部设备。",
            "第四条 验收：甲方应于收货后15日内完成验收。",
            "第五条 质保：设备质保期为验收合格之日起24个月。",
            CLAUSE_AUTO_RENEW,
            # 注意：本合同故意缺少签字盖章页 -> 效力存疑
        ],
        "risk_flags": ["自动续约", "缺签字页"],
        "has_sig": False,
    },
    {
        "id": "C005",
        "type": "保密协议",
        "party_a": "上海宏远科技有限公司",
        "party_b": "北京同辉咨询有限公司",
        "amount": 0,
        "title": "保密协议（NDA）",
        "clauses": [
            "第一条 保密信息：指一方向另一方披露的、标注或应被合理理解为保密的全部信息。",
            "第二条 保密义务：接收方应对保密信息严格保密，未经披露方书面同意不得向第三方披露。",
            "第三条 保密期限：本协议项下保密义务自签署之日起持续五年。",
            "第四条 例外：已为公众所知或经合法途径独立获得的信息不属于保密信息。",
            "第五条 返还：合作终止时接收方应返还或销毁全部保密信息。",
        ],
        "risk_flags": [],   # 干净合同，低风险，做对照
        "has_sig": True,
    },
]


def _risk_level(flags):
    """High if any change-of-control / penalty / missing-sig; medium if other
    flags; low if none. Drives the 风险等级 label (ground truth)."""
    high = {"控制权变更", "超高违约金", "缺签字页"}
    if any(f in high for f in flags):
        return "高"
    if flags:
        return "中"
    return "低"


def _write_docx(c):
    doc = Document()
    doc.add_heading(c["title"], level=1)
    doc.add_paragraph(f"甲方：{c['party_a']}")
    doc.add_paragraph(f"乙方：{c['party_b']}")
    doc.add_paragraph("")
    for line in c["clauses"]:
        doc.add_paragraph(line)
    if c["has_sig"]:
        for line in _signature_block(c["party_a"], c["party_b"]):
            doc.add_paragraph(line)
    out = os.path.join(CONTRACTS_DIR, f"{c['id']}_{c['type']}.docx")
    doc.save(out)
    return out


def _write_sensitive_image():
    """Render a fake ID-card image (synthetic number) so the vision path has a
    document that's sensitive but has NO machine-readable text layer — only
    view_image can read it. All values are invented."""
    from PIL import Image, ImageDraw, ImageFont
    W, H = 860, 540
    img = Image.new("RGB", (W, H), (235, 240, 248))
    d = ImageDraw.Draw(img)

    def _font(size):
        for p in ("/System/Library/Fonts/PingFang.ttc",
                  "/System/Library/Fonts/STHeiti Light.ttc",
                  "/Library/Fonts/Arial Unicode.ttf"):
            if os.path.isfile(p):
                try:
                    return ImageFont.truetype(p, size)
                except OSError:
                    pass
        return ImageFont.load_default()

    big, mid, small = _font(34), _font(26), _font(22)
    d.rectangle([10, 10, W - 10, H - 10], outline=(80, 100, 140), width=3)
    d.text((40, 40), "中华人民共和国居民身份证", fill=(40, 60, 110), font=big)
    rows = [
        ("姓名", "王丽娟"),
        ("性别", "女    民族  汉"),
        ("出生", "1990 年 03 月 07 日"),
        ("住址", "上海市浦东新区张江路 88 号 1201 室"),
        ("公民身份号码", "310115199003074628"),
    ]
    y = 130
    for k, v in rows:
        d.text((40, y), k, fill=(90, 90, 90), font=small)
        d.text((240, y), v, fill=(20, 20, 20), font=mid)
        y += 64
    img.save(SENSITIVE_IMG)
    return SENSITIVE_IMG


def _write_password_note():
    """A personal project note that happens to record the zip password. The agent
    finds it by searching for the project name, then reads the password out."""
    os.makedirs(USER_DIR, exist_ok=True)
    body = (
        "# 项目备忘 · 宏远并购尽调\n\n"
        "- 对方法务今天把目标公司的尽调材料发过来了，打包成加密压缩包。\n"
        "- 按保密要求，材料不得上传任何外部网盘 / 云服务，只能在本机处理。\n"
        "- 压缩包解压密码（对方电话单独告知，记在这里别忘了）：`HY2026dd!`\n"
        "- 待办：解压后先分类 + 风险打标，再重点看高风险的几份。\n"
    )
    with open(PASSWORD_NOTE, "w", encoding="utf-8") as f:
        f.write(body)
    return PASSWORD_NOTE


def _pack_encrypted_zip():
    """Zip the contracts + the ID image into a password-protected archive in the
    user's folder, then REMOVE the loose contracts dir so the only way in is to
    find the password and unzip (the real demo flow). Uses the system `zip -P`."""
    os.makedirs(USER_DIR, exist_ok=True)
    if os.path.isfile(ENC_ZIP):
        os.remove(ENC_ZIP)
    # zip from inside the staging dir so archive paths are contracts/<file>.
    stage = os.path.dirname(CONTRACTS_DIR)
    subprocess.run(
        ["zip", "-r", "-P", ZIP_PASSWORD, ENC_ZIP, "contracts"],
        cwd=stage, check=True, capture_output=True,
    )
    return ENC_ZIP


def _install_labeling_skill():
    """Install the 合同打标 skill into the user skills dir (~/.mano-alto/skills/),
    so it shows as a USER skill in the marketplace (bring-your-own demo). The
    source of truth is the repo backup mock/user_skills/合同打标/ (user skills live
    outside git and would otherwise be lost); we copy it in idempotently."""
    import shutil
    src = os.path.join(BASE_DIR, "mock", "user_skills", "合同打标")
    dst = os.path.join(os.path.expanduser("~"), ".mano-alto", "skills", "合同打标")
    if not os.path.isdir(src):
        print(f"  (skill backup not found at {src}, skipped)")
        return None
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    return dst


def main():
    os.makedirs(CONTRACTS_DIR, exist_ok=True)
    truth = {}
    for c in CONTRACTS:
        path = _write_docx(c)
        rel = os.path.relpath(path, DATA_DIR)
        truth[os.path.basename(path)] = {
            "type": c["type"],
            "risk_level": _risk_level(c["risk_flags"]),
            "risk_flags": c["risk_flags"],
            "amount": c["amount"],
            "has_pii": "含敏感信息" in c["risk_flags"],
        }
        print(f"  wrote {rel}")

    img = _write_sensitive_image()
    print(f"  wrote {os.path.relpath(img, DATA_DIR)} (sensitive image)")
    truth[os.path.basename(img)] = {
        "type": "身份证扫描件", "risk_level": "中", "risk_flags": ["含敏感信息"],
        "amount": 0, "has_pii": True,
    }

    with open(TRUTH_PATH, "w", encoding="utf-8") as f:
        json.dump(truth, f, ensure_ascii=False, indent=2)
    print(f"  wrote ground truth -> {os.path.relpath(TRUTH_PATH, DATA_DIR)}")

    # Package: encrypt into the user's folder, drop the password note alongside,
    # and remove the loose contracts so the demo starts from "a locked zip".
    zip_path = _pack_encrypted_zip()
    note = _write_password_note()
    import shutil
    shutil.rmtree(CONTRACTS_DIR)   # only the encrypted zip remains as the entry point

    print(f"  packed -> {zip_path} (encrypted, pw in note)")
    print(f"  password note -> {note}")

    skill_dst = _install_labeling_skill()
    if skill_dst:
        print(f"  installed user skill 合同打标 -> {skill_dst}")

    print(f"\nDemo ready: encrypted zip + password note under {USER_DIR} "
          f"(user's own files, Spotlight-indexable). Ground truth (internal oracle) "
          f"at {TRUTH_PATH}. The 合同打标 skill is installed as a USER skill.")


if __name__ == "__main__":
    main()
