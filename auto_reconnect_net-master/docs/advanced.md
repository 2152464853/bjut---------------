# 配置与实现

日常操作见[使用说明](../readme.md)。

## 运行入口

`monitor.py` 是单次执行入口，不询问用户、不注册任务、不创建自身的后台副本。`net_test.py` 是兼容别名。`campus.py` 仅辅助生成和检查配置。

支持 `--config`、`--school`、可重复的 `--url`、`--timeout` 和只显示任务填写信息的 `--task-info`。未指定配置时读取项目目录的 `config.json`；不存在时返回错误，不再默认选择某个学校。

显式传入的相对配置路径按当前工作目录解析；任务计划程序建议使用绝对路径。`.env` 和日志固定放在项目目录，与当前工作目录无关。`.env` 中的值覆盖同名进程环境变量，每次执行重新读取。

## 配置

学校模板为 `config.bit.example.json`、`config.example.json`。一般只需选择学校、填写凭据，保留学校默认参数。

| 字段 | 作用 |
| --- | --- |
| `school` | 适配器代码，例如 `bit` 或 `bjut` |
| `account_env` / `password_env` | 账号密码对应的环境变量名称 |
| `check_urls` | 网络探测地址，任一个返回 2xx 且最终域名不变即通过；不等于学校登录状态，也不保证所有网站或 UU 服务可达 |
| `timeout` | 单次互联网请求超时秒数 |
| `school_settings` | 该学校的门户及无线参数 |
| `uu_remote.enabled` | 是否检查 UU，模板默认为 false |
| `uu_remote.auto_start` | 未运行时是否尝试启动 |
| `uu_remote.executable` | `GameViewer.exe` 绝对路径；空字符串表示自动查找 |
| `uu_remote.restart_cooldown_seconds` | 两次启动请求的最短间隔，默认 60 秒，至少 15 秒 |

配置示例中的 UU 部分：

```json
"uu_remote": {
  "enabled": true,
  "auto_start": true,
  "executable": "",
  "restart_cooldown_seconds": 60
}
```

也可通过配置工具启用，并指定路径：

```powershell
python .\campus.py uu enable --executable 'D:\Program Files\Netease\GameViewer\GameViewer.exe'
```

`check_interval_seconds` 是旧版字段，不再生效；频率统一由任务计划程序设置。

## 检测与恢复

互联网检测使用多个地址及失败确认，保留 HTTPS 证书验证，排除跳转到其他主机的响应。检测绕过环境代理。一次网络处理结束后继续检查 UU，即使前者失败也不跳过应用检查。

BIT 适配器在 Windows 上依次尝试恢复 WLAN 服务、启用无线网卡、打开软件无线电、连接目标 Wi-Fi、等待 IPv4、按需续租 DHCP。随后通过 `/cgi-bin/rad_user_info` 查询认证状态，只有 `error=ok` 且含在线用户名才确认已登录；外网可访问也不能跳过该检查。未登录或状态未知时提交 Srun 认证，再查询状态并复查外网；未确认登录时网络检查失败、退出码不为 0。已确认登录时不重复提交认证。门户默认参数见 BIT 配置模板。

无线参数包括 `wifi_ssid`、`wifi_profile`、`wifi_interface`、`wifi_connect_timeout`、`dhcp_wait_timeout`。仅确认是开放网络时使用 `wifi_security=open`，以允许创建丢失的无线配置。不覆盖静态 IP，不重置以太网或 VPN。

BJUT 适配器包装原来的认证逻辑，目前不具备同等无线恢复能力。硬件开关、驱动、学校服务故障及账号限制仍可能需要人工处理。

UU 自动查找 Windows 卸载注册信息和常见安装目录，不匹配 UU 加速器。检测核对客户端名称、安装路径及 Windows 会话，兼容启动器和 `bin/GameViewer.exe`；单独的后台服务不算客户端。权限不足时记为未知，避免重复启动。启动请求成功后最多等待约 5 秒；仍未确认时本轮返回 1。

## 运行文件与边界

`.runtime/monitor.lock` 为操作系统文件锁，阻止重叠执行，进程结束即释放。`.runtime/status.json` 保存最近一轮结果，`.runtime/uu_attempt.json` 保存启动时间，使 UU 冷却间隔跨定时任务调用生效。该目录不包含账号密码。

日志同时输出到终端和 `run_log.txt`，约 1 MiB 轮转，保留 3 份备份。异常日志不输出完整认证 URL、密码或 challenge。单次检查退出后，已打开的 UU 客户端继续独立运行。

任务计划程序负责调度、权限、禁用和手动结束。脚本不管理任务，不提供 start、stop 或 autostart 命令。任务执行耗时可能超过调度间隔，因此需设置“不启动新实例”。

## 添加学校与验证

通用网络检测在 `connectivity.py`，学校处理流程在 `runner.py`；在 `reconnect/adapters/` 新建模块，实现 `Adapter(SchoolAdapter)` 的 `authenticate(account, password)`，需要接入网络时实现 `connect_access_network()`。通用 Windows 无线恢复在 `windows_wifi.py`。

应用检测独立于学校：`applications.py` 负责进程与启动，`uu_remote.py` 负责 UU 发现与配置。增加学校时无需重写 UU 处理。

运行测试：

```powershell
python -m unittest discover -s tests -v
```

测试隔离真实校园网认证和 UU 启动，覆盖单次退出、错误隔离、退出码、重叠保护、跨执行冷却及已有网络恢复逻辑。定时任务在实际 Windows 登录及权限环境中的运行仍需保存任务后手动验证。
