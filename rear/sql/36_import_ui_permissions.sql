-- T09. Add separate hidden permissions for the two new import entry points.
-- Existing teacher-profile direct import permissions are left in place.
INSERT INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component, is_frame,
    is_cache, menu_type, visible, status, perms, icon, create_by, create_time)
SELECT 20036, '岗位减免导入', 2003, 6, '', '', 1, 0, 'F', '0', '0',
    'system:roleAssignment:import', '#', 'admin', NOW()
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE perms = 'system:roleAssignment:import');

INSERT INTO sys_menu (menu_id, menu_name, parent_id, order_num, path, component, is_frame,
    is_cache, menu_type, visible, status, perms, icon, create_by, create_time)
SELECT 20017, '教师花名册预检', 2001, 7, '', '', 1, 0, 'F', '0', '0',
    'system:teacherProfile:preview', '#', 'admin', NOW()
WHERE NOT EXISTS (SELECT 1 FROM sys_menu WHERE perms = 'system:teacherProfile:preview');

INSERT IGNORE INTO sys_role_menu (role_id, menu_id)
SELECT r.role_id, m.menu_id
FROM sys_role r
JOIN sys_menu m ON m.perms IN ('system:roleAssignment:import', 'system:teacherProfile:preview')
    AND m.menu_type = 'F' AND m.status = '0'
WHERE r.role_key IN ('admin', 'biz_admin', 'assistant', 'jiaowu')
    AND r.status = '0' AND r.del_flag = '0';
