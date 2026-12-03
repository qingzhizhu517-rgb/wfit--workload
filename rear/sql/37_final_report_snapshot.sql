-- 保存 37 迁移后终审生成的附件 1/2 数据。存量完结汇总保留原证据，不回填。
CREATE TABLE IF NOT EXISTS biz_workload_report_snapshot (
    summary_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    semester VARCHAR(20) NOT NULL,
    review_batch_no VARCHAR(50) NOT NULL,
    data_version BIGINT NOT NULL,
    payload_json LONGTEXT NOT NULL,
    payload_hash CHAR(64) NOT NULL,
    created_by VARCHAR(64) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (summary_id),
    UNIQUE KEY uk_report_teacher_semester (user_id, semester),
    CONSTRAINT ck_report_version CHECK (data_version > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='终审归档的附件1与附件2数据';
