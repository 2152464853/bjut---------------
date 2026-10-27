"""Windows WLAN recovery shared by school adapters; no credentials are logged."""

import ctypes
import json
import os
import platform
import re
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET


class WifiError(RuntimeError):
    def __init__(self, message):
        super().__init__(message)
        self.safe_message = message


_PREPARE = r'''
$ErrorActionPreference = 'Stop'
try {
    $service = Get-Service WlanSvc
    if ($service.StartType -eq 'Disabled') { Set-Service WlanSvc -StartupType Manual }
    if ($service.Status -ne 'Running') { Start-Service WlanSvc }
    $adapters = @(Get-NetAdapter -Physical -IncludeHidden | Where-Object {
        $_.NdisPhysicalMedium -in 1,9 -and
        (!$env:CAMPUS_WIFI_INTERFACE -or $_.Name -eq $env:CAMPUS_WIFI_INTERFACE)
    })
    if (!$adapters.Count) { throw 'NO_WIFI_ADAPTER' }
    foreach ($adapter in $adapters) {
        if ($adapter.Status -eq 'Disabled') {
            Enable-NetAdapter -InputObject $adapter -Confirm:$false
        }
    }
    $items = @($adapters | Select-Object Name,InterfaceGuid)
    @{ok=$true; adapters=$items} | ConvertTo-Json -Depth 4 -Compress
} catch {
    $reason = if ($_.Exception.Message -eq 'NO_WIFI_ADAPTER') {'NO_WIFI_ADAPTER'} else {'ADMIN_OR_POLICY'}
    @{ok=$false; reason=$reason} | ConvertTo-Json -Compress
}
'''


def ensure_software_radio(interface_guids, repair=True):
    """Query PHY radios and enable software-disabled ones using wlanapi.dll.

    repair=False only reads state and is suitable for non-disruptive diagnostics.
    Hardware switches and airplane-mode hardware blocks cannot be overridden.
    """
    DWORD = ctypes.c_uint32
    HANDLE = ctypes.c_void_p

    class GUID(ctypes.Structure):
        _fields_ = [("a", DWORD), ("b", ctypes.c_uint16),
                    ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class Interface(ctypes.Structure):
        _fields_ = [("guid", GUID), ("description", ctypes.c_wchar * 256), ("state", DWORD)]

    class PhyRadio(ctypes.Structure):
        _fields_ = [("index", DWORD), ("software", DWORD), ("hardware", DWORD)]

    api = ctypes.WinDLL("wlanapi.dll")
    signatures = {
        "WlanOpenHandle": [DWORD, HANDLE, ctypes.POINTER(DWORD), ctypes.POINTER(HANDLE)],
        "WlanEnumInterfaces": [HANDLE, HANDLE, ctypes.POINTER(HANDLE)],
        "WlanQueryInterface": [HANDLE, ctypes.POINTER(GUID), DWORD, HANDLE,
                               ctypes.POINTER(DWORD), ctypes.POINTER(HANDLE), ctypes.POINTER(DWORD)],
        "WlanSetInterface": [HANDLE, ctypes.POINTER(GUID), DWORD, DWORD, HANDLE, HANDLE],
        "WlanCloseHandle": [HANDLE, HANDLE],
        "WlanFreeMemory": [HANDLE],
    }
    for name, arguments in signatures.items():
        getattr(api, name).argtypes = arguments
        getattr(api, name).restype = None if name == "WlanFreeMemory" else DWORD

    def checked(code):
        if code:
            hint = "请以管理员身份运行" if code == 5 else "检查无线服务、驱动或系统策略"
            raise WifiError("Windows WLAN 操作失败（代码 {}，{}）".format(code, hint))

    handle = HANDLE()
    version = DWORD()
    checked(api.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(handle)))
    interface_list = HANDLE()
    states = []
    wanted = {str(uuid.UUID(value.strip("{}"))).lower() for value in interface_guids}
    try:
        checked(api.WlanEnumInterfaces(handle, None, ctypes.byref(interface_list)))
        count = DWORD.from_address(interface_list.value).value
        for offset in range(count):
            interface = Interface.from_address(interface_list.value + 8 + offset * ctypes.sizeof(Interface))
            guid = str(uuid.UUID(bytes_le=bytes(interface.guid)))
            if wanted and guid.lower() not in wanted:
                continue
            data = HANDLE()
            size, opcode = DWORD(), DWORD()
            try:
                query_code = api.WlanQueryInterface(handle, ctypes.byref(interface.guid), 4, None,
                                                    ctypes.byref(size), ctypes.byref(data), ctypes.byref(opcode))
                if query_code == 50:  # Older drivers may not expose radio control.
                    states.append((0, 0))
                    continue
                checked(query_code)
                radio_count = DWORD.from_address(data.value).value
                if radio_count > 64 or size.value < 4 + radio_count * ctypes.sizeof(PhyRadio):
                    raise WifiError("Windows 返回了无效的无线电状态")
                for index in range(radio_count):
                    radio = PhyRadio.from_address(data.value + 4 + index * ctypes.sizeof(PhyRadio))
                    states.append((radio.software, radio.hardware))
                    if repair and radio.hardware != 2 and radio.software == 2:
                        desired = PhyRadio(radio.index, 1, radio.hardware)
                        checked(api.WlanSetInterface(handle, ctypes.byref(interface.guid), 4,
                                                       ctypes.sizeof(desired), ctypes.byref(desired), None))
            finally:
                if data.value:
                    api.WlanFreeMemory(data)
    finally:
        if interface_list.value:
            api.WlanFreeMemory(interface_list)
        api.WlanCloseHandle(handle, None)
    if not states:
        raise WifiError("尚未发现可用的 WLAN 接口；网卡可能正在启动，请稍后重试")
    if repair and all(hardware == 2 for _, hardware in states):
        raise WifiError("无线电被硬件开关或飞行模式阻止，请手动解除")
    return states


class WindowsWifi:
    def __init__(self, settings=None):
        self.settings = settings or {}

    def _run(self, args, timeout=15, env=None):
        try:
            args = list(args)
            encoding = "oem"
            if os.path.basename(args[0]).lower() == "powershell.exe":
                encoding = "utf-8"
                position = args.index("-Command") + 1
                args[position] = (
                    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
                    + args[position]
                )
            result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=timeout, check=False, env=env)
            return result.returncode, result.stdout.decode(encoding, errors="replace")
        except (OSError, subprocess.SubprocessError) as exc:
            raise WifiError("Windows 无线命令失败（{}）".format(type(exc).__name__)) from None

    def prepare(self):
        if platform.system() != "Windows":
            raise WifiError("自动连接无线网络目前仅支持 Windows")
        environment = dict(os.environ)
        environment["CAMPUS_WIFI_INTERFACE"] = str(self.settings.get("wifi_interface", ""))
        code, output = self._run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PREPARE],
            timeout=30, env=environment,
        )
        try:
            data = json.loads(output.lstrip("\ufeff"))
        except ValueError:
            raise WifiError("无法读取 Windows 无线网卡状态") from None
        if code or not data.get("ok"):
            if data.get("reason") == "NO_WIFI_ADAPTER":
                raise WifiError("找不到无线网卡；检查驱动或 wifi_interface 配置")
            raise WifiError("无法启动无线服务或启用网卡，请以管理员身份运行 PowerShell")
        adapters = data["adapters"]
        ensure_software_radio([item["InterfaceGuid"] for item in adapters])
        return adapters

    def connected_ssids(self):
        code, output = self._run(["netsh", "wlan", "show", "interfaces"])
        if code:
            raise WifiError("无法查询无线连接；检查 WLAN 服务及 Windows 位置访问权限")
        return {m.group(1).strip().casefold()
                for m in re.finditer(r"(?im)^\s*SSID\s*:\s*(.*?)\s*$", output)
                if m.group(1).strip()}

    def ensure_profile(self, profile, ssid):
        code, _ = self._run(["netsh", "wlan", "show", "profile", "name=" + profile])
        if code == 0:
            return
        if self.settings.get("wifi_security") != "open":
            raise WifiError("无线配置不存在；请先手动连接一次，或为已确认的开放网络设置 wifi_security=open")
        root = ET.Element("WLANProfile", xmlns="http://www.microsoft.com/networking/WLAN/profile/v1")
        ET.SubElement(root, "name").text = profile
        ssid_config = ET.SubElement(root, "SSIDConfig")
        ET.SubElement(ET.SubElement(ssid_config, "SSID"), "name").text = ssid
        ET.SubElement(root, "connectionType").text = "ESS"
        ET.SubElement(root, "connectionMode").text = "auto"
        auth = ET.SubElement(ET.SubElement(ET.SubElement(root, "MSM"), "security"), "authEncryption")
        for name, value in (("authentication", "open"), ("encryption", "none"), ("useOneX", "false")):
            ET.SubElement(auth, name).text = value
        with tempfile.TemporaryDirectory(prefix="campus-wifi-") as directory:
            filename = os.path.join(directory, "profile.xml")
            ET.ElementTree(root).write(filename, encoding="utf-8", xml_declaration=True)
            code, _ = self._run(["netsh", "wlan", "add", "profile", "filename=" + filename, "user=current"])
        if code:
            raise WifiError("无法建立开放 Wi-Fi 配置；检查系统权限或无线网络策略")

    def wait_for_ipv4(self, adapters):
        # Renew only the selected wireless interfaces, without releasing leases
        # or touching Ethernet/VPN settings. Valid static IPv4 addresses are kept.
        names = [item["Name"] for item in adapters]
        environment = dict(os.environ)
        environment["CAMPUS_WIFI_NAMES"] = json.dumps(names)
        script = r'''
$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 can wrap a JSON array passed through the pipeline.
# Direct input preserves the string array needed by the adapter-name filter.
$names = ConvertFrom-Json -InputObject $env:CAMPUS_WIFI_NAMES
$items = @(Get-NetAdapter | Where-Object { $_.Name -in $names -and $_.Status -eq 'Up' } | ForEach-Object {
    $a = $_
    $ips = @(Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notmatch '^(169\.254\.|127\.|0\.)' -and $_.AddressState -eq 'Preferred' })
    $dhcp = Get-NetIPInterface -InterfaceIndex $a.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue
    @{name=$a.Name; ready=($ips.Count -gt 0); dhcp=($dhcp.Dhcp -eq 'Enabled')}
})
ConvertTo-Json -InputObject $items -Compress
'''
        renewed = set()
        deadline = time.monotonic() + float(self.settings.get("dhcp_wait_timeout", 30))
        while time.monotonic() < deadline:
            code, output = self._run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], env=environment)
            try:
                items = json.loads(output)
            except ValueError:
                raise WifiError("无法查询 Wi-Fi 的 IPv4 地址") from None
            if code:
                raise WifiError("无法查询 Wi-Fi 的 IPv4 地址")
            if any(item["ready"] for item in items):
                return
            for item in items:
                if item["dhcp"] and item["name"] not in renewed:
                    renewed.add(item["name"])
                    self._run(["ipconfig", "/renew", item["name"]], timeout=20)
            time.sleep(2)
        raise WifiError("Wi-Fi 已连接但未获得有效 IPv4；可能是 DHCP、信号或校园网故障")

    def connect(self):
        ssid = str(self.settings.get("wifi_ssid", "BIT-Web"))
        profile = str(self.settings.get("wifi_profile", ssid))
        adapters = self.prepare()
        if ssid.casefold() in self.connected_ssids():
            self.wait_for_ipv4(adapters)
            return True
        self.ensure_profile(profile, ssid)
        deadline = time.monotonic() + float(self.settings.get("wifi_connect_timeout", 60))
        command = ["netsh", "wlan", "connect", "name=" + profile, "ssid=" + ssid]
        if self.settings.get("wifi_interface"):
            command.append("interface=" + self.settings["wifi_interface"])
        attempts = 0
        while attempts < 3 and time.monotonic() < deadline:
            self._run(command)
            attempts += 1
            next_attempt = min(deadline, time.monotonic() + 15)
            while time.monotonic() < next_attempt:
                if ssid.casefold() in self.connected_ssids():
                    self.wait_for_ipv4(adapters)
                    return True
                time.sleep(1)
        raise WifiError("无线连接超时；确认网络在范围内、保存配置存在且名称正确，或检查位置访问权限")
