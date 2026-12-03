"""固定的 T10 合成输入和独立对账预期。只使用制度、费率和十进制算术。"""
from decimal import Decimal, ROUND_HALF_UP
from math import prod


TERM = "2099-2100-1"
OTHER_TERM = "2099-2100-2"
MAIN, LOW, EXTERNAL, BOUNDARY, NO_RATE, MISSING = range(99001, 99007)
USERS = {
    MAIN: "酬金专任教授",
    LOW: "酬金专任讲师",
    EXTERNAL: "酬金外聘讲师",
    BOUNDARY: "酬金封顶教授",
    NO_RATE: "酬金无费率师",
    MISSING: "酬金缺性质教师",
}


def account(user_id):
    return f"PAY_T{user_id}"


def amount(*factors, places="0.01"):
    return prod(Decimal(str(factor)) for factor in factors).quantize(
        Decimal(places), rounding=ROUND_HALF_UP
    )


# 名称、类别、导入字段、最终算式、附件 1 原始因子单元格和结果列。
# G3 的 T 是按每 8 小时折算后的天数，模板以天数代入。另见验收矩阵中的待签收口径。
TASKS = [
    ("T10理论", "G1", {"计划学时": 200, "选课/指导人数": 151, "课程性质": "必修"},
     (200, "1.1", "1.1", 1, 1, "1.2"), dict(E=200, F=1.1, G=1.1, H=1, I=1, J=1, K=1.2), "L"),
    ("T10实践", "G2", {"计划学时": 40, "专业大类": "文史类"},
     (40, ".9", ".9", 1, 1), dict(M=40, N=.9, O=.9), "P"),
    ("T10实训", "G3", {"天数": 2.5, "重复次序": 2},
     ("2.5", 4, ".9", 1, 1), dict(Q=2.5, R=4, S=.9), "T"),
    ("T10课程设计", "G4", {"课程设计学分": 2, "选课/指导人数": 65},
     (2, 65, ".4"), dict(U=2, V=65), "W"),
    ("T10论文理工", "G5", {"选课/指导人数": 3},
     (3, 9), {}, "Y"),
    ("T10论文文史", "G5", {"选课/指导人数": 2, "专业大类": "文史类"},
     (2, 6), {}, "X"),
    ("T10集中实习", "G6", {"周数": 3, "选课/指导人数": 25},
     (3, 20, ".4"), dict(Z=3, AA=25), "AB"),
]

# 复用酬金夹具中的 A–G 场景，G 用 4.02 单位使总金额覆盖取整。
ALLOWANCES = [
    ("A", dict(feeSubtype="自学辅导", studentCount=5), amount(120)),
    ("B", dict(feeSubtype="分散", studentCount=10), amount(10, 10)),
    ("C", dict(studentCount=2), amount(2, 120)),
    ("D", dict(studentCount=60), amount(80)),
    ("E", dict(durationHours=1.5, lectureName="T10讲座"), amount("1.5", 60)),
    ("F", dict(days=2, classCount=3), amount(2 * 6 + 3, 30)),
    ("G", dict(workloadUnits=4.02), amount("4.02", 30)),
]

MAIN_G7 = sum(amount(*factors) for _, _, _, factors, _, _ in TASKS)
MAIN_OTHER = sum(value for _, _, value in ALLOWANCES)


def expected(g7, g8, g9, g11_raw, rate, other, eligible=True):
    g10 = g7 + g8 + g9
    g11 = min(g11_raw, 180)
    total = g10 + g11
    payable = max(min(total, 540) - 180, 0)
    performance = amount(payable, rate) if eligible else amount(0)
    return dict(g7=g7, g8=g8, g9=g9, g10=g10, g11=g11, totalWorkload=total,
                ratedWorkload=180, excessWorkload=max(total - 180, 0), workloadCap=540,
                isCapped=int(total > 540), payRate=rate, payableExcess=payable,
                performancePay=performance, otherPayTotal=other,
                totalPay=amount(performance + other, places="1"))


MAIN_FIRST = expected(MAIN_G7, Decimal("12.25"), Decimal("3.40"), 210.75, 70, MAIN_OTHER)
MAIN_FINAL = expected(MAIN_G7, Decimal("12.25"), Decimal("3.65"), 210.75, 70, MAIN_OTHER)
EXPECTED = {
    MAIN: MAIN_FINAL,
    LOW: expected(150, 0, 0, 0, 50, 30),
    EXTERNAL: expected(300, 0, 0, 0, 50, 0, eligible=False),
    BOUNDARY: expected(360, 0, 0, 180, 70, 0),
    NO_RATE: expected(300, 0, 0, 0, None, 0, eligible=False),
    MISSING: expected(300, 0, 0, 0, 50, 0, eligible=False),
}
