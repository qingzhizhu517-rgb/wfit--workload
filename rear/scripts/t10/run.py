"""Run T10 against an explicitly bound loopback clone. Restart from a fresh clone on a failed write phase."""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

from samples import (ALLOWANCES, BOUNDARY, EXPECTED, EXTERNAL, LOW, MAIN,
                     MAIN_FIRST, MISSING, NO_RATE, OTHER_TERM, TASKS, TERM,
                     USERS, account, amount, expected)


ROOT = Path(__file__).resolve().parents[3]
TEACH = "/system/teachingTask"
POSITION = "/system/roleAssignment"
ITEM = "/system/workloadItem"
SUMMARY = "/system/workloadSummary"
CALC = "/system/calc"
REVIEW = "/system/auditRecord"
AUDIT = "/system/audit"
EXPORT = "/system/export"
ATT1 = EXPORT + "/attachment1"
ATT2 = EXPORT + "/paySummary"
ALLOWANCE = "/system/allowanceItem"
PAY = "/system/payRecord"
ROLE_NAMES = {"admin": "admin_test", "registry": "jiaowu_test", "teacher": account(MAIN)}
SQL_SUMMARY = dict(g7="G7", g8="G8", g9="G9", g10="G10", g11="G11",
                   totalWorkload="total_workload", ratedWorkload="rated_workload",
                   excessWorkload="excess_workload", isCapped="is_capped",
                   payRate="pay_rate", performancePay="performance_pay")
ATT1_TOTALS = dict(AC="g7", AD="g8", AE="g9", AG="g10", AH="g11",
                   AJ="totalWorkload", AK="ratedWorkload", AL="excessWorkload")
ATT2_FIELDS = dict(G="totalWorkload", H="ratedWorkload", I="excessWorkload",
                   K="payableExcess", L="payRate", M="performancePay",
                   N="otherPayTotal", O="totalPay")


def equal(actual, wanted):
    if isinstance(wanted, (int, float, Decimal)) and not isinstance(wanted, bool):
        assert actual is not None and Decimal(str(actual)) == Decimal(str(wanted)), (actual, wanted)
    else:
        assert actual == wanted, (actual, wanted)


def workbook(data):
    return load_workbook(io.BytesIO(data), data_only=True)


def params(user=MAIN, term=TERM, **extra):
    return dict(userId=user, semester=term, **extra)


class Acceptance:
    def __init__(self, args):
        if not __debug__:
            raise RuntimeError("Run T10 with assertions enabled")
        self.db = args.database
        assert re.fullmatch(r"wfit_t10_\d{8}(?:_r\d+)?", self.db), self.db
        assert 18090 <= args.port <= 18109, "Use a dedicated T10 application port"
        self.url = f"http://127.0.0.1:{args.port}"
        self.out = args.out
        self.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.log = self.out / "assertions.jsonl"
        self.tokens = {}
        self.connection = json.loads(args.connection.read_text())
        assert (self.connection["host"], self.connection["port"]) == ("127.0.0.1", 13306)
        self.sql_flags = ["--no-defaults", "--protocol=TCP", "-h127.0.0.1", "-P13306",
                          "-u" + self.connection["user"]]
        self.guard()

    def guard(self):
        port, directory, schema = self.query("SELECT @@port,@@datadir,DATABASE()").split("\t")
        assert port == "13306" and schema == self.db
        assert Path(directory).resolve() == Path(self.connection["datadir"]).resolve()

    def query(self, statement):
        p = subprocess.run(["mysql", *self.sql_flags, "-NBr", self.db], input=statement,
                           env=dict(os.environ, MYSQL_PWD=self.connection["password"]),
                           text=True, capture_output=True, check=True, timeout=30)
        return p.stdout.rstrip("\n")

    def record(self, label, **values):
        with self.log.open("a") as log:
            log.write(json.dumps(dict(check=label, **values), ensure_ascii=False, default=str) + "\n")

    def request(self, path, *, method="GET", actor="registry", query=None, raw=None,
                body=None, multipart=None):
        headers = {}
        if actor is not None:
            if actor not in self.tokens:
                who = ROLE_NAMES[actor]
                password = os.environ["WFIT_T10_TEST_PASSWORD"]
                login = self.call("/login", method="POST", actor=None,
                                  body=dict(username=who, password=password))
                self.tokens[actor] = login["token"]
                self.record("role", actor=actor, roles=self.call("/getInfo", actor=actor)["roles"])
                self.verify_app_binding()
            headers["Authorization"] = "Bearer " + self.tokens[actor]
        if body is not None:
            headers["Content-Type"] = "application/json"
            raw = json.dumps(body, default=float).encode()
        if multipart is not None:
            filename, data = multipart
            boundary = uuid.uuid4().hex
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
            raw = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"'
                   f'\r\nContent-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
                   f'\r\n\r\n').encode() + data + f"\r\n--{boundary}--\r\n".encode()
        if query:
            path += "?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(self.url + path, headers=headers, method=method, data=raw)
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                return response.read(), response.headers
        except urllib.error.HTTPError as error:
            return error.read(), error.headers

    def verify_app_binding(self):
        # Authenticated read of a unique marker proves that the HTTP app uses the same clone.
        if not hasattr(self, "_bound") and "admin" in self.tokens:
            marker = self.query("SELECT config_value FROM sys_config WHERE config_key='wfit.t10.clone'")
            assert re.fullmatch(r"[a-f0-9]{32}", marker)
            response, _ = self.request("/system/config/configKey/wfit.t10.clone", actor="admin")
            equal(json.loads(response)["msg"], marker)
            self._bound = True

    def call(self, path, *, code=200, **kwargs):
        if not hasattr(self, "_bound") and path not in ("/login", "/getInfo"):
            if "admin" not in self.tokens:
                self.call("/getInfo", actor="admin")
            self.verify_app_binding()
        raw, _ = self.request(path, **kwargs)
        result = json.loads(raw, parse_float=Decimal)
        self.record(path, method=kwargs.get("method", "GET"), actor=kwargs.get("actor", "registry"),
                    params=kwargs.get("query"), code=result.get("code"),
                    message=result.get("msg") if path != "/login" else None)
        assert result["code"] in (code if isinstance(code, tuple) else (code,)), (path, result)
        return result

    def post(self, path, **kwargs):
        return self.call(path, method="POST", **kwargs)

    def binary(self, path, name, **kwargs):
        if not hasattr(self, "_bound"):
            self.call("/getInfo", actor="admin")
        data, headers = self.request(path, **kwargs)
        assert data.startswith(b"PK"), (path, data[:600])
        disposition = urllib.parse.unquote(headers["Content-Disposition"])
        self.record("download", path=path, local=name, disposition=disposition,
                    sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        (self.out / name).write_bytes(data)
        return data, disposition

    def seed(self):
        assert self.query("SELECT COUNT(*) FROM sys_user WHERE user_id BETWEEN 99001 AND 99006") == "0"
        assert self.query(f"SELECT COUNT(*) FROM biz_workload_item WHERE semester IN ('{TERM}','{OTHER_TERM}')") == "0"
        fixture = ROOT / "rear/workload-system/src/test/resources/fixtures/pay_acceptance_fixture.sql"
        # Reuse teacher/role/profile fixture only. All detail, settlement and pay rows go through HTTP.
        identity = fixture.read_text().split("-- ---- 2. sys_user", 1)[1].split("-- ---- 5.", 1)[0]
        identity = identity[identity.index("\n"):]
        marker = uuid.uuid4().hex
        self.guard()
        self.query(f"""
START TRANSACTION;
{identity}
INSERT INTO sys_user (user_id, dept_id, user_name, nick_name, user_type, status, del_flag, create_by)
VALUES ({MISSING},103,'{account(MISSING)}','{USERS[MISSING]}','00','0','0','t10');
INSERT INTO sys_user_role VALUES ({MISSING},4);
INSERT INTO biz_teacher_profile (user_id,title,teacher_nature,special_status,dept_id,create_by)
VALUES ({MISSING},'讲师',NULL,'正常',103,'t10');
UPDATE sys_user t JOIN sys_user f ON f.user_id=1003
SET t.password=f.password, t.pwd_update_date=NOW() WHERE t.user_id={MAIN};
INSERT INTO sys_config (config_name, config_key, config_value, config_type, create_by)
VALUES ('T10隔离库绑定','wfit.t10.clone','{marker}','N','t10');
INSERT INTO biz_workload_rule (rule_code,rule_value,rule_desc,effective_from,effective_to,status)
VALUES ('RATED_WORKLOAD',180,'T10 固定额定','2099-09-01','2100-07-15',1),
       ('CAP_200PCT',540,'T10 固定上限','2099-09-01','2100-07-15',1);
INSERT INTO biz_pay_rate (title,rate,effective_from,effective_to,status)
VALUES ('讲师',50,'2099-09-01','2100-07-15',1);
COMMIT;
""")
        self.record("seed", teachers=list(USERS), database=self.db)

    def make_import(self, template, filename, rows):
        wb = workbook(template)
        equal(wb.sheetnames, ["示例与说明", "导入数据"])
        ws = wb["导入数据"]
        headers = [cell.value for cell in ws[1]]
        for row in rows:
            assert row.keys() <= set(headers), row
            ws.append([row.get(header) for header in headers])
        path = self.out / filename
        wb.save(path)
        return path.read_bytes()

    def preview_import(self, endpoint, filename, data, count, blocked=0):
        answer = self.post(endpoint + "/importPreview", multipart=(filename, data))["data"]
        equal(answer["readyCount"], count)
        equal(answer["blockedCount"], blocked)
        self.record("import preview", endpoint=endpoint, batch=answer["batchId"],
                    ready=count, blocked=blocked)
        return answer

    def confirm_import(self, endpoint, preview, **kwargs):
        result = self.post(endpoint + "/importConfirm", body=dict(
            batchId=preview["batchId"], confirmToken=preview["confirmToken"], updateSupport=False),
            **kwargs)
        self.record("import receipt", batch=preview["batchId"], data=result.get("data"))
        return result.get("data")

    @staticmethod
    def teaching_row(user, name, category, code, inputs, term=TERM):
        row = {"学年学期": term, "教师工号": account(user), "教师姓名": USERS[user],
               "课程名称": name, "课程代码": code, "工作量类别": category, "授课层次": "本科",
               "专业大类": "理工类", "课程性质": "选修", "教学评价": "合格",
               "班级": "T10合成班", "重复次序": 1}
        return row | inputs

    def imports(self):
        template, _ = self.binary(TEACH + "/importTemplate", "teaching-template.xlsx", method="POST")
        rows = [self.teaching_row(MAIN, name, category, f"T10-{n}", inputs)
                for n, (name, category, inputs, *_) in enumerate(TASKS, 1)]
        invalid = self.make_import(template, "teaching-blocked.xlsx",
                                   [rows[0] | {"计划学时": None}])
        blocked = self.preview_import(TEACH, "teaching-blocked.xlsx", invalid, 0, 1)
        self.confirm_import(TEACH, blocked, code=(400, 409, 500))
        equal(self.query(f"SELECT COUNT(*) FROM biz_teaching_task WHERE semester='{TERM}'"), "0")
        for uid, hours in ((LOW, 150), (BOUNDARY, 180), (EXTERNAL, 300),
                           (NO_RATE, 300), (MISSING, 300), (BOUNDARY, 180)):
            rows.append(self.teaching_row(uid, f"T10任务{len(rows)+1}", "G1",
                                         f"T10-{len(rows)+1}", {"计划学时": hours}))
        rows.append(self.teaching_row(MAIN, "T10另一学期", "G1", "T10-OTHER", {"计划学时": 24},
                                     OTHER_TERM))
        data = self.make_import(template, "teaching-input.xlsx", rows)
        ready = self.preview_import(TEACH, "teaching-input.xlsx", data, len(rows))
        equal(self.query(f"SELECT COUNT(*) FROM biz_teaching_task WHERE semester='{TERM}'"), "0")
        self.confirm_import(TEACH, ready)
        equal(self.query(f"SELECT COUNT(*) FROM biz_teaching_task WHERE semester='{TERM}'"), str(len(rows)-1))
        equal(self.query(f"SELECT COUNT(*) FROM biz_teaching_task WHERE semester='{OTHER_TERM}'"), "1")

        template, _ = self.binary(POSITION + "/importTemplate", "position-template.xlsx", method="POST")
        positions = [{"教师工号": account(uid), "教师姓名": USERS[uid], "学年学期": TERM,
                      "岗位减免工作量（本学期）": value, "职务名称": "T10岗位", "备注": "T10合成"}
                     for uid, value in ((MAIN, 210.75), (BOUNDARY, 180))]
        data = self.make_import(template, "position-input.xlsx", positions)
        ready = self.preview_import(POSITION, "position-input.xlsx", data, 2)
        self.confirm_import(POSITION, ready)
        for uid in (MAIN, BOUNDARY):
            self.post(CALC + "/genG11", query=params(uid))

    def items(self, user=MAIN, term=TERM):
        return self.call(ITEM + "/list", query=params(user, term, pageNum=1, pageSize=100))["rows"]

    def summary(self, uid=MAIN, term=TERM):
        rows = self.call(SUMMARY + "/list", query=params(uid, term))["rows"]
        assert len(rows) == 1, rows
        return self.call(f"{SUMMARY}/{rows[0]['id']}")["data"]

    def manual(self, category, workload, suffix=""):
        self.post(ITEM, actor="teacher", body=params(
            itemType=category, courseName="T10申报" + category + suffix,
            calculatedWorkload=workload, description="T10合成申报"))

    def check_summary(self, summary, wanted):
        for key in [*SQL_SUMMARY, "workloadCap"]:
            actual = summary.get(key.upper() if key in {"g7", "g8", "g9", "g10", "g11"} else key)
            equal(actual, wanted[key])

    def reconcile(self, uid, wanted, term=TERM):
        summary = self.summary(uid, term)
        self.check_summary(summary, wanted)
        scope = f"user_id={uid} AND semester='{term}'"
        values = json.loads(self.query("SELECT JSON_ARRAY(" + ",".join(SQL_SUMMARY.values())
                                       + f") FROM biz_workload_summary WHERE {scope}"))
        for key, value in zip(SQL_SUMMARY, values, strict=True):
            equal(value, wanted[key])
        pay = self.call(PAY + "/list", actor="admin", query=params(uid, term))["rows"]
        assert len(pay) == 1
        pay = pay[0]
        stored = json.loads(self.query("SELECT JSON_ARRAY(course_hour_pay,other_pay_total,total_pay)"
                                       f" FROM biz_pay_record WHERE {scope}"))
        for api_key, key, value in zip(("courseHourPay", "otherPayTotal", "totalPay"),
                                       ("performancePay", "otherPayTotal", "totalPay"), stored, strict=True):
            equal(pay[api_key], wanted[key])
            equal(value, wanted[key])
        assert pay["settlementSnapshotId"] == summary["settlementSnapshotId"]
        actual = {key: value for key, value in zip(SQL_SUMMARY, values, strict=True)}
        actual.update(zip(("performancePay", "otherPayTotal", "totalPay"), stored, strict=True))
        actual["workloadCap"] = summary["workloadCap"]
        self.record("database and API amounts", user_id=uid, summary_id=summary["id"],
                    version=summary["dataVersion"], status=summary["status"], actual=actual)
        return summary

    def calculate(self):
        self.manual("G8", 12.25)
        self.manual("G9", 3.4)
        for fee_type, inputs, value in ALLOWANCES:
            self.post(ALLOWANCE, actor="admin", body=params(feeType=fee_type, **inputs, remark="T10合成"))
        self.post(ALLOWANCE, actor="admin", body=params(feeType="A", feeSubtype="跟班重修",
                                                         amount=9999, status=0, remark="T10停用"))
        self.post(ALLOWANCE, actor="admin", body=params(LOW, feeType="A", feeSubtype="跟班重修", amount=30))
        allowances = self.call(ALLOWANCE + "/list", actor="admin", query=params())["rows"]
        active = {a["feeType"]: a for a in allowances if a["status"] == 1}
        for fee_type, _, value in ALLOWANCES:
            row = active[fee_type]
            equal(row["amount"], value)
            equal(row["calculationEvidenceStatus"], "COMPLETE")
            equal(self.query(f"SELECT amount FROM biz_allowance_item WHERE id={int(row['id'])}"), value)
        assert sum(a["status"] == 0 for a in allowances) == 1
        self.record("A–G DB/API amounts", amounts={k: v["amount"] for k, v in active.items()})

        theory = next(row for row in self.items() if row["courseName"] == TASKS[0][0])
        equal(theory["calculatedWorkload"], amount(200, 1, "1.1", 1, 1, "1.2"))
        self.post(CALC + "/recalcAll", actor="admin", query=params())
        application = self.post("/system/coefficientAdjustment", actor="teacher",
                                body=dict(itemId=theory["id"], category="G1", factorCode="C1",
                                          requestedValue=1.1, reason="T10合成系数审批"))["data"]
        self.post(f"/system/coefficientAdjustment/{application}/approve", actor="admin",
                  body=dict(reviewReason="T10教务批准"))
        self.post(CALC + "/recalcAll", actor="admin", query=params())
        details = {row["courseName"]: row for row in self.items()}
        for name, category, _, formula, _, _ in TASKS:
            item = details[name]
            equal(item["calculatedWorkload"], amount(*formula))
            equal(item["isOverLimit"], int(category in ("G4", "G6")))
            item_id = int(item["id"])
            row = self.query(f"SELECT calculated_workload,is_over_limit FROM biz_workload_item WHERE id={item_id}")
            db_amount, flag = row.split("\t")
            equal(db_amount, amount(*formula))
            equal(flag, int(category in ("G4", "G6")))
            formula_api = self.call(f"{ITEM}/{item_id}")["data"]["factorFormula"]
            equal(formula_api["evidenceStatus"], "COMPLETE")
            if category == "G1":
                proof = json.loads(self.query(f"SELECT factor_provenance_json FROM biz_workload_item WHERE id={item_id}"))
                equal(proof["factors"]["C1"]["kind"], "APPROVED_OVERRIDE")
                equal(proof["factors"]["C1"]["value"], Decimal("1.1"))
            self.record("item DB/API", name=name, id=item_id, workload=db_amount,
                        over_limit=flag, calculation_version=item["calculationVersion"],
                        snapshot_hash=formula_api["snapshotHash"], factors=formula_api["factors"],
                        expression=formula_api["expression"], decisions=formula_api["decisionEvidence"])
        self.calculate_check()

    def calculate_check(self):
        equal(self.query(f"SELECT calculated_workload FROM biz_workload_item WHERE user_id={MAIN}"
                         f" AND semester='{TERM}' AND item_type='G11'"), Decimal("210.75"))
        self.reconcile(MAIN, MAIN_FIRST)
        receipt = self.post(CALC + "/runBatch", actor="admin", query=dict(semester=TERM),
                            body=dict(userIds=[LOW, BOUNDARY, EXTERNAL, NO_RATE, MISSING]))["data"]
        equal(receipt["successCount"], 2)
        equal(receipt["failCount"], 3)
        equal({int(failure["userId"]) for failure in receipt["failures"]}, {EXTERNAL, NO_RATE, MISSING})
        assert all(failure["stage"] == "RECALC_SUMMARY" and failure["reason"] for failure in receipt["failures"])
        self.record("batch calculation receipt", result=receipt)
        for uid in (LOW, BOUNDARY):
            self.reconcile(uid, EXPECTED[uid])
        for uid in (EXTERNAL, NO_RATE, MISSING):
            preview = self.call(CALC + "/preview", actor="admin", query=params(uid))["data"]["summary"]
            self.check_summary(preview, EXPECTED[uid])
            equal(preview["settlementEvidenceStatus"], "PREVIEW_INELIGIBLE")
            equal(self.query(f"SELECT COUNT(*) FROM biz_workload_summary WHERE user_id={uid} AND semester='{TERM}'"), "0")
            self.record("ineligible settlement", user_id=uid, reason=preview["eligibilityReason"])
        self.post(CALC + "/recalcAll", actor="admin", query=params(MAIN, OTHER_TERM))
        self.reconcile(MAIN, expected(24, 0, 0, 0, 70, 0), OTHER_TERM)

    def check_items(self, uid):
        for item in self.items(uid):
            if item["status"] == 0:
                self.post(f"{ITEM}/{item['id']}/confirm",
                          body=dict(expectedVersion=item["calculationVersion"],
                                    expectedWorkload=item["calculatedWorkload"]))

    def review_items(self, sid, **query):
        return self.call(f"{SUMMARY}/{sid}/reviews", query=dict(pageNum=1, pageSize=50) | query)["rows"]

    def submit(self, summary, actor):
        self.post(AUDIT + "/submit", actor=actor, query=dict(id=summary["id"]))
        return self.summary(summary["userId"])

    def review(self):
        for uid in (MAIN, LOW, BOUNDARY):
            self.check_items(uid)
        pending = self.submit(self.summary(), "teacher")
        sid = pending["id"]
        first_batch = pending["reviewBatchNo"]
        members = self.review_items(sid)
        assert len(members) == 10 and all(row["result"] == "PENDING" for row in members)
        self.post(AUDIT + "/approve", query=dict(id=sid), code=409)
        self.post(f"{REVIEW}/{members[0]['id']}/reject", body=dict(version=0, reason="T10补录后重提"))
        self.post(AUDIT + "/reject", query=dict(id=sid, reason="T10补录后重提"))
        equal(self.summary()["status"], 0)
        self.manual("G9", .25, "补录")
        self.post(CALC + "/recalcAll", query=params(), actor="admin")
        changed = self.reconcile(MAIN, EXPECTED[MAIN])
        assert changed["dataVersion"] > pending["dataVersion"]
        self.check_items(MAIN)
        current = self.submit(changed, "teacher")
        assert current["reviewBatchNo"] != first_batch
        history = self.review_items(sid, batchNo=first_batch)
        assert len(history) == 10 and any(row["result"] == "REJECT" for row in history)
        self.post(f"{REVIEW}/{members[1]['id']}/pass", body=dict(version=0), code=409)
        current_members = self.review_items(sid)
        partial = self.post(REVIEW + "/batch/pass", body=dict(items=[
            dict(id=current_members[-1]["id"], version=0),
            dict(id=current_members[-2]["id"], version=99),
        ]))["data"]
        equal(partial["successCount"], 1)
        equal(partial["failCount"], 1)
        equal(len(partial["failDetails"]), 1)
        self.record("batch review receipt", result=partial)
        self.record("reject and resubmit", old_batch=first_batch, new_batch=current["reviewBatchNo"],
                    old_version=pending["dataVersion"], new_version=current["dataVersion"])
        self.submit(self.summary(LOW), "admin")
        self.submit(self.summary(BOUNDARY), "admin")

    def finalize(self):
        for uid in (MAIN, LOW, BOUNDARY):
            summary = self.summary(uid)
            sid = summary["id"]
            members = self.review_items(sid)
            for row in members:
                if row["result"] == "PENDING":
                    self.post(f"{REVIEW}/{row['id']}/pass", body=dict(version=row["version"]))
            if uid == MAIN:
                self.post(AUDIT + "/teacherConfirm", query=dict(id=sid), actor="teacher")
                self.approval_retry(summary)
            self.post(AUDIT + "/approve", query=dict(id=sid))
            finished = self.reconcile(uid, EXPECTED[uid])
            equal(finished["status"], 2)
            matching = self.review_items(sid)
            assert all(r["result"] == "PASS" and r["version"] == 1 for r in matching)
            detail = self.call(f"{SUMMARY}/{sid}/detail")["data"]
            equal(detail["currentBatch"]["summaryDataVersion"], finished["dataVersion"])
            for key in SQL_SUMMARY:
                equal(detail["summarySnapshot"][key], EXPECTED[uid][key])
            for api_key, expected_key in (("courseHourPay", "performancePay"),
                                          ("otherPayTotal", "otherPayTotal"), ("totalPay", "totalPay")):
                equal(detail["paySnapshot"][api_key], EXPECTED[uid][expected_key])
            db = self.query("SELECT summary_data_version,data_hash FROM biz_workload_review_batch"
                            f" WHERE summary_id={int(sid)} AND review_batch_no='{finished['reviewBatchNo']}'")
            equal(db.split("\t"), [str(finished["dataVersion"]), detail["currentBatch"]["dataHash"]])
            self.record("locked review evidence", user_id=uid, batch=finished["reviewBatchNo"],
                        version=finished["dataVersion"], members=len(matching), sha256=db.split("\t")[1])
        sid = self.summary()["id"]
        self.post(CALC + "/recalcAll", actor="admin", query=params(), code=(409, 500))
        self.post(CALC + "/genG11", actor="admin", query=params(), code=(409, 500))
        self.post(AUDIT + "/unlock", actor="admin", query=dict(id=sid), code=409)
        self.post(ITEM, actor="teacher", body=params(itemType="G8", courseName="T10拒写",
                                                     calculatedWorkload=1), code=(409, 500))
        self.post(ALLOWANCE, actor="admin", body=params(feeType="A", amount=1), code=(409, 500))
        self.reconcile(MAIN, EXPECTED[MAIN])

    def approval_retry(self, summary):
        sid = int(summary["id"])
        batch = str(uuid.UUID(summary["reviewBatchNo"]))
        version = int(summary["dataVersion"])
        self.guard()
        self.query(f"INSERT INTO biz_workload_report_snapshot(summary_id,user_id,semester,review_batch_no,"
                   "data_version,payload_json,payload_hash,created_by) "
                   f"VALUES ({sid},{MAIN},'{TERM}','{batch}',{version},'{{}}',REPEAT('0',64),'T10-retry-probe')")
        try:
            self.post(AUDIT + "/approve", query=dict(id=sid), code=(409, 500))
            equal(self.query(f"SELECT CONCAT(status,':',lock_time IS NULL) FROM biz_workload_summary WHERE id={sid}"),
                  "1:1")
            equal(self.query(f"SELECT COUNT(*) FROM biz_audit_log WHERE summary_id={sid} AND action='approve'"), "0")
            self.record("approval rollback on archive write failure", summary_id=sid, persisted_status=1)
        finally:
            self.query(f"DELETE FROM biz_workload_report_snapshot WHERE summary_id={sid} AND user_id={MAIN} "
                       f"AND semester='{TERM}' AND created_by='T10-retry-probe' AND payload_hash=REPEAT('0',64)")

    def partial(self):
        template, _ = self.binary(TEACH + "/importTemplate", "teaching-retry-template.xlsx", method="POST")
        rows = [
            self.teaching_row(MAIN, "T10冻结拒写", "G1", "T10-LOCKED", {"计划学时": 40}),
            self.teaching_row(EXTERNAL, "T10部分成功", "G1", "T10-SUCCESS", {"计划学时": 20}, OTHER_TERM),
            self.teaching_row(MAIN, "T10理论", "G1", "T10-1", TASKS[0][2]),
        ]
        filename = "teaching-partial.xlsx"
        data = self.make_import(template, filename, rows)
        ready = self.preview_import(TEACH, filename, data, 3)
        reply = self.confirm_import(TEACH, ready)
        for key in ("successCount", "skipCount", "failCount"):
            equal(reply[key], 1)
        batch_id = int(ready["batchId"])
        result = self.query(f"SELECT status FROM biz_import_row WHERE batch_id={batch_id} ORDER BY row_no")
        equal(result.splitlines(), ["FAILED", "IMPORTED", "SKIPPED"])
        for course, count in [("T10冻结拒写", "0"), ("T10部分成功", "1"), ("T10理论", "1")]:
            equal(self.query(f"SELECT COUNT(*) FROM biz_teaching_task WHERE course_name='{course}'"), count)
        self.confirm_import(TEACH, ready, code=(400, 409, 500))
        self.reconcile(MAIN, EXPECTED[MAIN])

    def check_attachment1(self, data, uid, term=TERM):
        sheet = workbook(data).worksheets[0]
        equal(sheet["B5"].value, USERS[uid])
        assert term[:9] in sheet["A1"].value
        if term == OTHER_TERM:
            equal(sheet["C5"].value, "T10另一学期")
            equal(sheet["L5"].value, 24)
            equal(sheet["AJ5"].value, 24)
            return
        checked = {}
        if uid == MAIN:
            for r, (name, _, _, formula, cells, result) in enumerate(TASKS, 5):
                for col, value in dict(C=name, D="本科", **cells, **{result: amount(*formula)}).items():
                    equal(sheet[f"{col}{r}"].value, value)
                    checked[f"{col}{r}"] = sheet[f"{col}{r}"].value
            equal(sheet["AJ12"].value, EXPECTED[uid]["totalWorkload"])
            equal(sheet["AM5"].value, account(uid))
            assert "210.75" in str(sheet["AI5"].value) and "180/学期封顶" in str(sheet["AI5"].value)
            checked["AI5"] = sheet["AI5"].value
        for col, key in ATT1_TOTALS.items():
            equal(sheet[f"{col}5"].value, EXPECTED[uid][key])
            checked[f"{col}5"] = sheet[f"{col}5"].value
        self.record("attachment 1 cells", user_id=uid, cells=checked)

    def check_attachment2(self, data, only=None):
        sheet = workbook(data).worksheets[0]
        expected_users = (only,) if only else (MAIN, LOW, BOUNDARY)
        rows = {row[0].value: row for row in sheet.iter_rows(min_row=2) if row[0].value}
        assert set(rows) == {account(uid) for uid in expected_users}, set(rows)
        for uid in expected_users:
            row = rows[account(uid)]
            values = {cell.column_letter: cell.value for cell in row}
            equal(values["B"], USERS[uid])
            equal(values["D"], TERM)
            equal(values["F"], "专任")
            equal(values["J"], "是" if uid == MAIN else "否")
            equal(values["P"], "已完结")
            assert "隔离验收" in values["Q"]
            if uid == MAIN:
                assert "540" in values["Q"]
            for column, key in ATT2_FIELDS.items():
                equal(values[column], EXPECTED[uid][key])
            self.record("attachment 2 cells", user_id=uid, row=row[0].row, values=values)

    def exports(self):
        for uid in (MAIN, LOW, BOUNDARY):
            data, filename = self.binary(ATT1, f"att1-{uid}.xlsx", query=params(uid))
            assert TERM in filename and filename.rstrip('"').endswith(".xlsx"), filename
            self.check_attachment1(data, uid)
        data, filename = self.binary(ATT2, "att2.xlsx", query=dict(semester=TERM))
        assert f"绩效酬金统计_{TERM}.xlsx" in filename
        self.check_attachment2(data)
        data, _ = self.binary(ATT1, "att1-cross-user-teacher.xlsx", actor="teacher", query=params(BOUNDARY))
        self.check_attachment1(data, MAIN)
        self.call(ATT2, actor="teacher", query=dict(semester=TERM), code=403)
        data, filename = self.binary(ATT1, "att1-cross-semester.xlsx", query=params(MAIN, OTHER_TERM))
        assert OTHER_TERM in filename
        self.check_attachment1(data, MAIN, OTHER_TERM)

        path = ATT1 + "/batch"
        chosen = dict(semester=TERM, userIds=[MAIN, BOUNDARY])
        pages = [self.call(SUMMARY + "/list", query=dict(semester=TERM, pageNum=n, pageSize=1))["rows"]
                 for n in (1, 2, 3)]
        ids = [int(page[0]["userId"]) for page in pages]
        equal(set(ids), {MAIN, LOW, BOUNDARY})
        self.record("cross-page teacher selection", page_size=1, user_ids=ids)
        one, _ = self.binary(path, "att1-batch-one.xlsx", method="POST", body=chosen | dict(userIds=[MAIN]))
        self.check_attachment1(one, MAIN)
        many, name = self.binary(path, "att1-batch.xlsx", method="POST", body=chosen)
        assert f"表一批量_{TERM}_2人.xlsx" in name
        books = workbook(many)
        assert books.sheetnames[-1] == "_失败清单" and len(books.sheetnames) == 3
        equal([ws["AJ5"].value for ws in books.worksheets[:-1]], [642.7, 540])
        bad = 99999
        partial = chosen | dict(userIds=[BOUNDARY, bad, MAIN])
        mixed, name = self.binary(path, "att1-batch-partial.xlsx", method="POST", body=partial)
        assert f"表一批量_{TERM}_3人.xlsx" in name
        partial_book = workbook(mixed)
        equal(partial_book.sheetnames, [USERS[BOUNDARY], USERS[MAIN], "_失败清单"])
        errors = partial_book["_失败清单"]
        equal(errors["A2"].value, bad)
        assert errors["C2"].value
        zipped, name = self.binary(path, "att1-batch-partial.zip", method="POST",
                                body=partial | dict(format="ZIP"))
        assert f"表一批量_{TERM}_3人.zip" in name
        with ZipFile(io.BytesIO(zipped)) as archive:
            files = archive.namelist()
            reports = [name for name in files if name != "失败清单.xlsx"]
            assert len(reports) == 2 and all(TERM in name for name in reports)
            for uid in (MAIN, BOUNDARY):
                report = next(name for name in reports if USERS[uid] in name)
                self.check_attachment1(archive.read(report), uid)
            failed = workbook(archive.read("失败清单.xlsx")).worksheets[0]
            equal(failed["A2"].value, bad)
            assert failed["C2"].value
            self.record("batch partial zip", filenames=files, failures=[bad])
        self.post(path, actor="teacher", body=chosen, code=(403, 500))
        for fmt, size in (("XLSX", 21), ("ZIP", 101)):
            result = self.post(path, body=dict(semester=TERM, userIds=list(range(1, size+1)), format=fmt),
                               code=(400, 500))
            assert str(size-1) in result["msg"]

    @staticmethod
    def cells(data):
        with ZipFile(io.BytesIO(data)) as archive:
            if "[Content_Types].xml" not in archive.namelist():
                return {name: Acceptance.cells(archive.read(name)) for name in archive.namelist()}
        return {
            ws.title: {cell.coordinate: cell.value for row in ws for cell in row if cell.value is not None}
            for ws in workbook(data).worksheets
        }

    def historical(self):
        if not hasattr(self, "_bound"):
            self.call("/getInfo", actor="admin")
        inputs = (
            (ATT1, "historical-att1", dict(query=params())),
            (ATT2, "historical-att2", dict(query=dict(semester=TERM))),
            (ATT1 + "/batch", "historical-batch", dict(method="POST", body=dict(
                semester=TERM, userIds=[MAIN, BOUNDARY]))),
            (ATT1 + "/batch", "historical-zip", dict(method="POST", body=dict(
                semester=TERM, userIds=[MAIN, BOUNDARY], format="ZIP"))),
        )
        def capture(phase):
            return {name: (self.cells(data), disposition) for path, name, args in inputs
                    for ext in [".zip" if name == "historical-zip" else ".xlsx"]
                    for data, disposition in [self.binary(path, name + "-" + phase + ext, **args)]}

        old = capture("before")
        main = self.summary()
        sid = int(main["id"])
        original = self.call(f"{SUMMARY}/{sid}/detail")["data"]
        task = int(next(item["taskId"] for item in self.items() if item["courseName"] == TASKS[0][0]))
        cap = self.query("SELECT id FROM biz_workload_rule WHERE rule_code='CAP_200PCT' AND rule_desc='T10 固定上限'")
        assert cap.isdigit()
        scope = f"user_id={MAIN}"
        dept = int(self.query(f"SELECT dept_id FROM sys_user WHERE {scope}"))
        assert self.query(f"SELECT nick_name FROM sys_user WHERE {scope}") == USERS[MAIN]
        self.guard()
        rule = "/system/workloadRule"
        try:
            self.query(f"""
START TRANSACTION;
UPDATE sys_user SET nick_name='T10当前档案改名',dept_id=105 WHERE {scope};
UPDATE biz_teacher_profile SET teacher_nature='外聘' WHERE {scope};
UPDATE biz_teaching_task SET course_name='T10当前源课名' WHERE id={task} AND {scope} AND semester='{TERM}';
COMMIT;
""")
            self.call(rule, method="PUT", actor="admin", body=dict(id=int(cap), ruleValue=600))
            live = self.call(CALC + "/preview", actor="admin", query=params(EXTERNAL))["data"]["summary"]
            equal(live["workloadCap"], 600)
            self.check_summary(self.summary(), EXPECTED[MAIN])
            reread = self.call(f"{SUMMARY}/{sid}/detail")["data"]
            for key in ("summarySnapshot", "paySnapshot", "currentBatch"):
                equal(reread[key], original[key])
            new = capture("after")
            diffs = {}
            for name, (old_sheets, old_disposition) in old.items():
                new_sheets, new_disposition = new[name]
                if name == "historical-zip":
                    diffs[name] = [] if old_sheets == new_sheets and old_disposition == new_disposition else [
                        ["ZIP entries or cells", list(old_sheets), list(new_sheets)]]
                    continue
                differences = []
                if old_disposition != new_disposition:
                    differences.append(["filename", old_disposition, new_disposition])
                for sheet in sorted(old_sheets.keys() | new_sheets.keys()):
                    first, second = old_sheets.get(sheet, {}), new_sheets.get(sheet, {})
                    for cell in sorted(first.keys() | second.keys()):
                        if first.get(cell) != second.get(cell):
                            differences.append([sheet, cell, first.get(cell), second.get(cell)])
                diffs[name] = differences
            self.record("historical report drift", changed=dict(cap=600, nature="外聘",
                        current_name="T10当前档案改名", dept=105, task_name="T10当前源课名"), diffs=diffs)
            assert not any(diffs.values()), diffs
        finally:
            self.query(f"""
START TRANSACTION;
UPDATE sys_user SET nick_name='{USERS[MAIN]}',dept_id={dept} WHERE {scope};
UPDATE biz_teacher_profile SET teacher_nature='专任' WHERE {scope};
UPDATE biz_teaching_task SET course_name='{TASKS[0][0]}' WHERE id={task} AND {scope} AND semester='{TERM}';
COMMIT;
""")
            self.call(rule, method="PUT", actor="admin", body=dict(id=int(cap), ruleValue=540))

    def pages(self):
        """Add only second-semester drafts after the primary reconciliation, to exercise real UI paging."""
        assert self.query("SELECT COUNT(*) FROM sys_user WHERE user_id BETWEEN 99010 AND 99019") == "0"
        user_ids = range(99010, 99020)
        self.guard()
        self.query("START TRANSACTION;\n" + "\n".join(
            f"INSERT INTO sys_user(user_id,dept_id,user_name,nick_name,user_type,status,del_flag,create_by)"
            f" VALUES ({uid},103,'{account(uid)}','T10分页教师{uid}','00','0','0','t10');\n"
            f"INSERT INTO biz_teacher_profile(user_id,title,teacher_nature,special_status,dept_id,create_by)"
            f" VALUES ({uid},'教授','专任','正常',103,'t10');"
            for uid in user_ids
        ) + "\nCOMMIT;")
        template, _ = self.binary(TEACH + "/importTemplate", "paging-template.xlsx", method="POST")
        rows = [self.teaching_row(MAIN, f"T10分页课程{uid}", "G1", f"T10-P{uid}",
                                  {"计划学时": 12, "教师工号": account(uid),
                                   "教师姓名": f"T10分页教师{uid}"}, OTHER_TERM) for uid in user_ids]
        filename = "paging-input.xlsx"
        data = self.make_import(template, filename, rows)
        ready = self.preview_import(TEACH, filename, data, 10)
        equal(self.confirm_import(TEACH, ready)["successCount"], 10)
        result = self.post(CALC + "/runBatch", actor="admin", query=dict(semester=OTHER_TERM),
                           body=dict(userIds=list(user_ids)))["data"]
        equal(result["successCount"], 10)
        rows = self.call(SUMMARY + "/list", query=dict(semester=OTHER_TERM, pageNum=2, pageSize=10))
        equal(rows["total"], 11)
        equal(len(rows["rows"]), 1)
        self.record("second-semester paging fixtures", user_ids=list(user_ids))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("seed", "imports", "calculate", "calculate_check",
                                          "review", "finalize", "exports", "partial", "historical", "pages"))
    parser.add_argument("--connection", type=Path, required=True)
    parser.add_argument("--database", default="wfit_t10_20261203")
    parser.add_argument("--port", type=int, default=18090)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    runner = Acceptance(args)
    getattr(runner, args.phase)()
    runner.record("phase passed", phase=args.phase)
    print(f"T10 {args.phase} passed")


if __name__ == "__main__":
    main()
