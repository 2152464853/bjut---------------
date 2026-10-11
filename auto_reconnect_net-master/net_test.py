import requests
import io
import sys
import os
import time
#sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 【新增以下三行代码】：将后台运行的结果写进一个记事本日志里，防止报错
log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'run_log.txt')
sys.stdout = open(log_path, 'a', encoding='utf-8')
sys.stderr = sys.stdout

import pandas as pd

# 禁用https警告
import urllib3
urllib3.disable_warnings()


url_result_success = []
url_result_failed = []
url = ["https://www.baidu.com"]
# url = ["https://www.machunjie.com"]


for i in url:
    try:
        response = requests.get(i.strip(), verify=False, allow_redirects=True, timeout=8)
        if response.status_code != 200:
            raise requests.RequestException(u"Status code error: {}".format(response.status_code))
        url_result_success.append(url)
        print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()), "打开成功")
    except:
        try:
            response = requests.get(i.strip(), verify=False, allow_redirects=True, timeout=8)
            if response.status_code != 200:
                raise requests.RequestException(u"Status code error: {}".format(response.status_code))
            url_result_success.append(url)
            print(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()), "打开成功")
        except requests.RequestException as e:
            url_result_failed.append(url)


result_len1 = len(url_result_failed)
result_len2 = len(url_result_success)


if result_len2==0:
    print(time.strftime('%Y-%m-%d %H:%M:%S') + " 检测到断网，直接在内存中调用登录模块...")
    try:
        # 彻底抛弃 os.system，直接导入写好的库
        from bjutNet.bjutNet import bjutNet 

        # 【务必修改】：填入你手动测试成功的账号（带@campus）和密码
        net = bjutNet('S202588108@campus', 'Beigongda!123')
        res = net.login_ipv4()

        print("后台登录执行完毕，返回结果：", res, "\n")
    except Exception as e:
        print(">>> 后台调用登录模块时报错：", e, "\n")
    