package com.workload.system.controller;

import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import com.workload.common.annotation.Log;
import com.workload.common.core.controller.BaseController;
import com.workload.common.core.domain.AjaxResult;
import com.workload.common.enums.BusinessType;
import com.workload.common.utils.excel.ExcelReadUtil;
import com.workload.common.utils.excel.ImportResult;
import com.workload.system.domain.BizTeacherProfile;
import com.workload.system.domain.dto.TeacherProfileImportDTO;
import com.workload.system.service.IBizTeacherProfileService;
import com.workload.system.service.ITeacherProfileImportService;
import com.workload.common.utils.poi.ExcelUtil;
import com.workload.common.core.page.TableDataInfo;

/**
 * 教师业务档案Controller
 * 
 * @author wflg
 * @date 2026-07-20
 */
@RestController
@RequestMapping("/system/teacherProfile")
public class BizTeacherProfileController extends BaseController
{
    /** Excel 导入文件大小上限（MB） */
    @Value("${wfit.import.max-size:10}")
    private long importMaxSizeMb;

    @Autowired
    private IBizTeacherProfileService bizTeacherProfileService;

    @Autowired
    private ITeacherProfileImportService teacherProfileImportService;

    /**
     * 查询教师业务档案列表
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:list')")
    @GetMapping("/list")
    public TableDataInfo list(BizTeacherProfile bizTeacherProfile)
    {
        startPage();
        List<BizTeacherProfile> list = bizTeacherProfileService.selectBizTeacherProfileList(bizTeacherProfile);
        return getDataTable(list);
    }

    /**
     * 导出教师业务档案列表
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:export')")
    @Log(title = "教师业务档案", businessType = BusinessType.EXPORT)
    @PostMapping("/export")
    public void export(HttpServletResponse response, BizTeacherProfile bizTeacherProfile)
    {
        List<BizTeacherProfile> list = bizTeacherProfileService.selectBizTeacherProfileList(bizTeacherProfile);
        ExcelUtil<BizTeacherProfile> util = new ExcelUtil<BizTeacherProfile>(BizTeacherProfile.class);
        util.exportExcel(response, list, "教师业务档案数据");
    }

    /**
     * 导入教师业务档案
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:import')")
    @Log(title = "教师业务档案导入", businessType = BusinessType.IMPORT)
    @PostMapping("/importData")
    public AjaxResult importData(MultipartFile file, @RequestParam(defaultValue = "false") boolean updateSupport) throws Exception
    {
        // 上传安全校验：空文件/扩展名白名单/文件大小上限
        String invalidMsg = ImportFileValidator.validateExcelFile(file, importMaxSizeMb);
        if (invalidMsg != null)
        {
            return error(invalidMsg);
        }
        // 数据行序号（从 1 开始，与 ExcelImportListener 错误行号口径一致），用于行级校验错误定位
        final AtomicInteger rowSeq = new AtomicInteger(1);
        // 使用 batchSize=1，确保每行独立事务，单行失败不影响其他行
        ImportResult result = ExcelReadUtil.read(file.getInputStream(), TeacherProfileImportDTO.class,
                rows -> teacherProfileImportService.importTeacherProfiles(rows, file.getOriginalFilename(), updateSupport,
                        rowSeq.getAndAdd(rows.size())), 1);
        return success(result);
    }

    /**
     * 教师花名册字段白名单预检（Task 6，preview-only）。
     * <p>
     * 只解析、只统计、只脱敏报告，<b>不写任何业务表、不导入真实教师</b>；本任务不提供 confirm 端点。
     * 敏感列（身份证/住址等）只提示表头名，其值绝不读取或落库。权限使用 {@code system:teacherProfile:preview}，兼容已有教师档案导入权限。
     */
    @PreAuthorize("@ss.hasAnyPermi('system:teacherProfile:preview,system:teacherProfile:import')")
    @Log(title = "教师花名册字段预检", businessType = BusinessType.OTHER,
            isSaveResponseData = false)
    @PostMapping("/importPreview")
    public AjaxResult importPreview(@RequestParam("file") MultipartFile file) throws Exception
    {
        String invalidMsg = ImportFileValidator.validateExcelFile(file, importMaxSizeMb);
        if (invalidMsg != null)
        {
            return error(invalidMsg);
        }
        return success(teacherProfileImportService.previewRoster(file.getInputStream(), file.getOriginalFilename()));
    }

    /**
     * 下载导入模板
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:import')")
    @Log(title = "教师档案导入模板", businessType = BusinessType.EXPORT)
    @GetMapping("/importTemplate")
    public void importTemplate(HttpServletResponse response) throws Exception
    {
        response.setContentType("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
        response.setHeader("Content-Disposition", "attachment;filename=teacherProfileTemplate.xlsx");
        // 添加示例数据行
        List<TeacherProfileImportDTO> example = new java.util.ArrayList<>();
        TeacherProfileImportDTO sample = new TeacherProfileImportDTO();
        sample.setUserCode("T2024001");
        sample.setNickName("张三");
        sample.setDeptName("计算机学院");
        sample.setTitle("讲师");
        sample.setTeacherNature("专任");
        sample.setPhonenumber("13800138000");
        sample.setEmail("zhangsan@example.com");
        example.add(sample);
        com.alibaba.excel.EasyExcel.write(response.getOutputStream(), TeacherProfileImportDTO.class)
                .sheet("教师档案导入模板")
                .doWrite(example);
    }

    /**
     * 获取教师业务档案详细信息
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:query')")
    @GetMapping(value = "/{userId}")
    public AjaxResult getInfo(@PathVariable("userId") Long userId)
    {
        return success(bizTeacherProfileService.selectBizTeacherProfileByUserId(userId));
    }

    /**
     * 新增教师业务档案
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:add')")
    @Log(title = "教师业务档案", businessType = BusinessType.INSERT)
    @PostMapping
    public AjaxResult add(@RequestBody BizTeacherProfile bizTeacherProfile)
    {
        return toAjax(bizTeacherProfileService.insertBizTeacherProfile(bizTeacherProfile));
    }

    /**
     * 修改教师业务档案
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:edit')")
    @Log(title = "教师业务档案", businessType = BusinessType.UPDATE)
    @PutMapping
    public AjaxResult edit(@RequestBody BizTeacherProfile bizTeacherProfile)
    {
        return toAjax(bizTeacherProfileService.updateBizTeacherProfile(bizTeacherProfile));
    }

    /**
     * 删除教师业务档案
     */
    @PreAuthorize("@ss.hasPermi('system:teacherProfile:remove')")
    @Log(title = "教师业务档案", businessType = BusinessType.DELETE)
	@DeleteMapping("/{userIds}")
    public AjaxResult remove(@PathVariable Long[] userIds)
    {
        return toAjax(bizTeacherProfileService.deleteBizTeacherProfileByUserIds(userIds));
    }
}
