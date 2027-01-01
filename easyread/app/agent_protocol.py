"""Shared v1 errors and fixed identifiers."""

SUMMARY = {'kind': 'insight', 'title': 'AI 论文总结', 'agent_summary': 'public'}
ERRORS = {
    'PRIVATE_SCOPE_REQUIRED': (2, '此范围需要明确授权和 --private'),
    'VERSION_CONFLICT': (4, '已读内容或目标发生变化，请重新核对'),
    'INVALID_INPUT': (2, '参数或输入无效'),
    'NOT_FOUND': (3, '找不到论文或文件'),
    'SOURCE_UNAVAILABLE': (3, '无法取得可用 PDF'),
    'BUSY': (4, '任务已排队、运行中或待确认'),
    'PAGE_CAP': (4, '本次新增译页超过单篇上限，请在 EasyRead 中确认翻译范围'),
    'PREVIOUS_FAILURE': (4, '上次任务未完成，请先在 EasyRead 中核实'),
    'PENDING_BOUNDARIES': (4, '请先在 EasyRead 中核对跨页句'),
    'SERVER_UNAVAILABLE': (4, '请先启动对应文献库的 EasyRead 后台'),
    'OUTCOME_UNKNOWN': (4, '无法确认写入结果，请先查询状态'),
    'UNSUPPORTED_DATA': (5, '数据或当前设置不支持此操作'),
    'INTERNAL': (5, '操作未完成'),
}


class Failure(Exception):
    def __init__(self, code, pid=None, *, retryable=False):
        self.exit_code, message = ERRORS[code]
        self.error = dict(code=code, retryable=retryable, message=message)
        if pid:
            self.error['id'] = pid
