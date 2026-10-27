"""School-independent reconnect orchestration."""

from dataclasses import dataclass
from typing import Optional

from .connectivity import ConnectivityChecker, ConnectivityResult


@dataclass(frozen=True)
class RunResult:
    initial: ConnectivityResult
    authentication_attempted: bool = False
    authentication_succeeded: bool = False
    final: Optional[ConnectivityResult] = None
    authentication_verified: Optional[bool] = None

    @property
    def online(self):
        connection = self.final if self.final is not None else self.initial
        return self.authentication_verified is not False and connection.online


def run_once(adapter, account, password, check_urls, timeout=8.0, logger=None):
    """Check connectivity and delegate only school-specific login to adapter."""
    log = logger or _print_logger
    checker = ConnectivityChecker(check_urls, timeout=timeout)
    initial = checker.check()
    verify = getattr(adapter, "requires_authentication_verification", False) is True
    unverified = False if verify else None

    if initial.online and not verify:
        log("网络探测通过（检查地址：{}）；本轮未提交门户认证，未核实学校登录状态。".format(initial.successful_url))
        return RunResult(initial=initial)

    adapter_name = adapter.__class__.__module__.rsplit(".", 1)[-1]
    if verify:
        log("准备连接 {} 网络并核实校园网认证状态；外网探测通过也不能替代认证检查。".format(adapter_name))
    else:
        log("当前无法访问检查地址，准备连接 {} 网络并进行认证。".format(adapter_name))
    try:
        access_ready = bool(adapter.connect_access_network())
    except Exception as exc:
        safe_message = getattr(exc, "safe_message", None)
        detail = safe_message or type(exc).__name__
        log("连接校园无线网失败：{}。".format(detail))
        return RunResult(initial=initial, authentication_verified=unverified)
    if not access_ready:
        log("校园无线网未连接，停止认证。")
        return RunResult(initial=initial, authentication_verified=unverified)

    after_access = checker.check()
    status = _authentication_status(adapter, log) if verify else None
    if verify and status is True:
        log("校园网认证状态已确认：已登录；外网探测{}。".format("通过" if after_access.online else "未通过"))
        return RunResult(initial=initial, final=after_access, authentication_verified=True)
    if after_access.online and not verify:
        log("连接 Wi-Fi 后网络探测通过（检查地址：{}）；本轮未提交门户认证，未核实学校登录状态。".format(after_access.successful_url))
        return RunResult(initial=initial, final=after_access)

    if not account or not password:
        log("未配置账号或密码；请设置对应环境变量后再试。")
        return RunResult(initial=initial, authentication_verified=unverified)

    try:
        log("正在提交校园网认证。" if verify else "接入网络已就绪，但仍无法访问互联网，正在提交校园网认证。")
        authenticated = bool(adapter.authenticate(account, password))
    except Exception as exc:
        # Avoid logging exception text: some HTTP clients include request URLs,
        # and a school's authentication URL may contain credentials.
        safe_message = getattr(exc, "safe_message", None)
        detail = safe_message or type(exc).__name__
        log("校园网适配器执行失败：{}。".format(detail))
        return RunResult(initial=initial, authentication_attempted=True, authentication_verified=unverified)

    if not authenticated:
        log("校园网认证未成功。")
        return RunResult(
            initial=initial,
            authentication_attempted=True,
            authentication_succeeded=False,
            authentication_verified=unverified,
        )

    if verify and _authentication_status(adapter, log) is not True:
        log("认证请求已返回，但未确认网关已登录，本轮不能判为网络可用。")
        return RunResult(initial=initial, authentication_attempted=True,
                         authentication_succeeded=True, authentication_verified=False)

    if verify:
        log("校园网认证状态已确认：已登录。")
    log("认证请求已完成，正在复查网络连接。")
    final = checker.check()
    if final.online:
        log("网络已恢复（检查地址：{}）".format(final.successful_url))
    else:
        log("认证后仍无法访问检查地址。")
    return RunResult(
        initial=initial,
        authentication_attempted=True,
        authentication_succeeded=True,
        final=final,
        authentication_verified=True if verify else None,
    )


def _authentication_status(adapter, log):
    try:
        status = adapter.authentication_status()
    except Exception as exc:
        log("校园网认证状态查询失败（{}），不能确认已登录。".format(type(exc).__name__))
        return None
    if status is False:
        log("校园网认证状态：未登录。")
    elif status is not True:
        log("校园网认证状态：无法确认。")
    return status


def _print_logger(message):
    print(message)
