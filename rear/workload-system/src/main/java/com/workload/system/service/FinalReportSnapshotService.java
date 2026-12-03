package com.workload.system.service;

import java.io.IOException;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.workload.common.core.domain.audit.AuditFields;
import com.workload.common.exception.ServiceException;
import com.workload.common.utils.StringUtils;
import com.workload.system.calc.SettlementSnapshotService;
import com.workload.system.calc.rule.PolicyHash;
import com.workload.system.domain.BizWorkloadSummary;
import com.workload.system.domain.dto.Attachment1RowDTO;
import com.workload.system.domain.dto.Attachment1TeacherDTO;
import com.workload.system.domain.dto.PaySummaryExportDTO;
import com.workload.system.mapper.BizExportMapper;

@Service
public class FinalReportSnapshotService
{
    private static final ObjectMapper JSON = new ObjectMapper()
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private static final int FORMAT_VERSION = 1;

    private final BizExportMapper exports;
    private final SettlementSnapshotService settlements;

    public FinalReportSnapshotService(BizExportMapper exports, SettlementSnapshotService settlements)
    {
        this.exports = exports;
        this.settlements = settlements;
    }

    /** Called under the same teacher/semester lock and transaction as final approval. */
    @Transactional(propagation = Propagation.MANDATORY)
    public void capture(BizWorkloadSummary summary)
    {
        Long userId = summary.getUserId();
        String semester = summary.getSemester();
        List<PaySummaryExportDTO> payRows = exports.selectPaySummaryExport(semester, userId);
        Attachment1TeacherDTO teacher = exports.selectAttachment1Teacher(userId, semester);
        if (teacher == null || payRows.size() != 1 || !summary.getId().equals(payRows.get(0).getSummaryId()))
        {
            throw invalid("终审报表缺少汇总或酬金");
        }
        settlements.decorate(summary);
        if (StringUtils.isNotEmpty(summary.getRemark()))
        {
            for (String remark : summary.getRemark().split("；"))
            {
                if (remark.startsWith("G11 管理服务累计 "))
                {
                    teacher.setG11Remark(StringUtils.isEmpty(teacher.getG11Remark())
                            ? remark : teacher.getG11Remark() + "；" + remark);
                }
            }
        }
        PaySummaryExportDTO pay = payRows.get(0);
        explainPay(pay, summary, false);
        List<Attachment1RowDTO> rows = exports.selectAttachment1Rows(userId, semester);
        Report report = new Report(FORMAT_VERSION, summary.getId(), userId, semester,
                summary.getReviewBatchNo(), summary.getDataVersion(), teacher, rows, pay);
        try
        {
            String payload = JSON.writeValueAsString(report);
            if (exports.insertFinalReport(new Snapshot(report.summaryId(), report.userId(), report.semester(),
                    report.reviewBatchNo(), report.dataVersion(), payload, PolicyHash.hash(payload),
                    AuditFields.current().getBy())) != 1)
            {
                throw invalid("终审报表归档失败");
            }
        }
        catch (IOException e)
        {
            throw invalid("终审报表无法编码");
        }
    }

    public Map<Long, Snapshot> find(String semester, List<Long> userIds)
    {
        return exports.selectFinalReports(semester, userIds).stream()
                .collect(Collectors.toMap(Snapshot::userId, Function.identity()));
    }

    public Report read(Snapshot stored)
    {
        String payload = stored.payloadJson();
        if (payload == null || !PolicyHash.hash(payload).equals(stored.payloadHash()))
        {
            throw invalid("历史报表内容校验失败");
        }
        try
        {
            Report report = JSON.readValue(payload, Report.class);
            if (report == null || report.formatVersion() != FORMAT_VERSION
                    || !Objects.equals(report.summaryId(), stored.summaryId())
                    || !Objects.equals(report.userId(), stored.userId())
                    || !Objects.equals(report.semester(), stored.semester())
                    || !Objects.equals(report.reviewBatchNo(), stored.reviewBatchNo())
                    || !Objects.equals(report.dataVersion(), stored.dataVersion())
                    || report.teacher() == null || report.rows() == null || report.pay() == null
                    || !Objects.equals(report.pay().getSummaryId(), stored.summaryId()))
            {
                throw invalid("历史报表与终审批次不符");
            }
            return report;
        }
        catch (IOException e)
        {
            throw invalid("历史报表无法读取");
        }
    }

    public static void explainPay(PaySummaryExportDTO row, BizWorkloadSummary summary, boolean legacyFinal)
    {
        BigDecimal cap = summary == null ? null : summary.getWorkloadCap();
        String nature = summary == null ? null : summary.getTeacherNature();
        boolean capped = Integer.valueOf(1).equals(row.getCapped());
        row.setTeacherNature(nature);
        row.setCappedLabel(capped ? "是" : "否");
        if (row.getTotalWorkload() != null && row.getRatedWorkload() != null && cap != null)
        {
            row.setPayableExcess(row.getTotalWorkload().min(cap).subtract(row.getRatedWorkload()).max(BigDecimal.ZERO));
        }

        List<String> notes = new ArrayList<>();
        if (cap == null) notes.add("历史结算证据缺失，人员性质及具体封顶阈值未知");
        if (StringUtils.isNotEmpty(nature) && !"专任".equals(nature))
        {
            notes.add("人员性质「" + nature + "」不计发绩效酬金");
        }
        if (capped && cap != null)
        {
            notes.add("总工作量已触 200% 上限 " + cap.stripTrailingZeros().toPlainString() + "，绩效按封顶值计发");
        }
        if (row.getTotalPay() == null) notes.add("尚未核算酬金，请先执行一键核算");
        if (summary != null)
        {
            if (summary.getEligibilityReason() != null) notes.add(summary.getEligibilityReason());
            if ("STALE".equals(summary.getSettlementEvidenceStatus()))
            {
                notes.add("需重新结算：本表金额为已保存旧版");
                if (StringUtils.isNotEmpty(summary.getSettlementMissingReason()))
                    notes.add(summary.getSettlementMissingReason());
            }
            if ("ISOLATED_VERIFICATION_ONLY".equals(summary.getSettlementMode()))
                notes.add("隔离验收记录：该学期尚未获得正式启用批准");
        }
        if (legacyFinal) notes.add("此历史记录未归档报表，姓名和院部为导出时资料");
        row.setRemark(notes.isEmpty() ? "-" : String.join("；", notes));
    }

    private static ServiceException invalid(String message)
    {
        return new ServiceException(message, 409);
    }

    public record Snapshot(Long summaryId, Long userId, String semester, String reviewBatchNo,
                           Long dataVersion, String payloadJson, String payloadHash, String createdBy) {}

    public record Report(int formatVersion, Long summaryId, Long userId, String semester, String reviewBatchNo,
                         Long dataVersion, Attachment1TeacherDTO teacher, List<Attachment1RowDTO> rows,
                         PaySummaryExportDTO pay) {}
}
