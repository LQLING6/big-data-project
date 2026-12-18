# C03 受控来源运行与暂停恢复

本模块对应 C3，用离线模拟响应验证真实来源接入前的访问边界。当前台账没有 `allowed` 来源，普通运行和测试均不访问外部网站。

实现位置：

```text
backend/app/crawlers/source_run.py
backend/tests/test_source_run_control.py
```

## 1. 来源门禁

运行前先根据来源记录判断是否允许联网：

- `is_demo=true`：演示来源不参与真实网络采集；
- `policy_status=pending` 或 `rejected`：不发起请求；
- `policy_status=allowed` 且 `network_enabled=false`：不发起请求；
- 只有 `policy_status=allowed` 且 `network_enabled=true` 的真实来源才进入受控读取。

`fetch_policy_from_registry` 从台账生成网络策略，要求来源状态为 `allowed`，并校验 HTTPS 地址、允许路径、正数请求间隔和留存天数。超时、响应大小、重定向次数和 429 退避参数在生成策略时一并确定。

`SafeHttpFetcher` 对初始地址、每次跳转、解析后的 IP、`robots.txt`、登录/验证码标记和响应大小进行检查；401、403 及登录/验证码页面会触发暂停，429 按 `Retry-After` 决定等待或暂停。

## 2. 运行结果

| 状态 | 触发条件 | 是否继续请求 |
|---|---|---|
| `completed` | 读取列表和详情页，生成完整的待核验通知 | 否 |
| `fields_missing` | 详情页已读取，但字段或证据不完整 | 否 |
| `no_update` | 列表及详情页指纹与上次一致 | 否 |
| `empty_parse` | 列表页无链接或详情页正文为空 | 否 |
| `structure_changed` | 页面存在链接，但都不符合允许范围或关键词 | 否 |
| `paused_access_restricted` | 401、403、验证码或登录要求 | 是，暂停 |
| `paused_rate_limited` | 429 且超过允许等待时间 | 是，暂停 |
| `blocked_not_allowed` | 来源待确认或已拒绝 | 不发起请求 |
| `blocked_network_disabled` | 来源已准入但网络开关关闭 | 不发起请求 |
| `blocked_unsafe_url` | 初始地址不在允许域名或路径范围内 | 不发起请求 |
| `parser_not_ready` | 已获准读取，但尚未配置来源专用解析器 | 否 |

每次结果写入控制器日志；传入数据库会话时同时写入 `audit_logs`，`action` 为 `source_run_<状态>`，详情包含来源编号、列表地址、页面指纹、候选数量、就绪数量、失败原因和 429 等待时间。

## 3. 暂停、离线验证与恢复

触发暂停后，后续 `run_once()` 只返回 `skipped_paused`，不会再次调用网络传输。

恢复必须提交 `OfflineValidationRecord`：

- `sample_id`：离线验证样本编号；
- `sample_sha256`：样本文件或内容指纹；
- `passed=true`：样本回归必须通过；
- `checked_at`：带时区的验证时间；
- `notes`：验证说明。

验证不通过、缺少指纹或时间不带时区时，来源保持暂停。验证通过后写入 `offline_validated` 记录，下一次运行才允许重新发起受控请求。

## 4. 无获准来源时的本地检查

在 `backend/` 目录运行：

```powershell
python -m app.cli source-readiness
```

该命令只读取本地来源台账和 12 份离线样本，不访问网络，输出：

- 允许、待确认、拒绝来源数量；
- 每个阻塞来源的原因；
- 离线样本清单和数量；
- `network_used=false`。

当前预期结论为 `blocked_no_allowed_source`。在出现经审查的 `allowed` 来源之前，不执行真实网络采集。
