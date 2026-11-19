import request from '@/utils/request'

// 查询岗位任职列表
export function listRoleAssignment(query) {
  return request({
    url: '/system/roleAssignment/list',
    method: 'get',
    params: query
  })
}

// 查询岗位任职详细
export function getRoleAssignment(id) {
  return request({
    url: '/system/roleAssignment/' + id,
    method: 'get'
  })
}

// 新增岗位任职
export function addRoleAssignment(data) {
  return request({
    url: '/system/roleAssignment',
    method: 'post',
    data: data
  })
}

// 修改岗位任职
export function updateRoleAssignment(data) {
  return request({
    url: '/system/roleAssignment',
    method: 'put',
    data: data
  })
}

// 删除岗位任职
export function delRoleAssignment(id) {
  return request({
    url: '/system/roleAssignment/' + id,
    method: 'delete'
  })
}

export function previewRoleAssignment(file) {
  const data = new FormData()
  data.append('file', file)
  return request({
    url: '/system/roleAssignment/importPreview',
    method: 'post',
    headers: { 'Content-Type': 'multipart/form-data', repeatSubmit: false },
    timeout: 60000,
    data
  })
}

export function confirmRoleAssignment(data) {
  return request({
    url: '/system/roleAssignment/importConfirm',
    method: 'post',
    headers: { repeatSubmit: false },
    timeout: 120000,
    data
  })
}
